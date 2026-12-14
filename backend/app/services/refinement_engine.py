import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Set, Tuple
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    LEGAL_MATTERS,
    LegalMatter,
    get_matter_or_default,
    resolve_matter_id,
)
from app.domain.ruling_guards import format_court_full_name, is_blacklisted_ruling
from app.schemas.strategy import (
    AlcanceYRealismoJuridico,
    DerivacionMateria,
    JurisprudenciaRefinamiento,
    PasoProcedimental,
    PosturaLitigio,
    RefinementItem,
    RefinementRequest,
    SeccionDestinoEstrategia,
    SolucionAlternativaRealista,
    StrategyPayload,
    VerifiedLegalResearchBundle,
)
from app.services.gemini_client import generate_structured_with_gemini
from app.services.live_jurisprudence_fetcher import (
    FALLBACK_RULINGS_BY_MATTER,
    JURISPRUDENCE_OFFICIAL_DOMAINS,
)
from app.services.live_norm_researcher import ECUADOR_OFFICIAL_DOMAINS
from app.services.search_client import tavily_search_with_retry
from app.services.statute_guard import (
    detect_statute_misattributions_and_vague_rulings,
    format_statute_anchors_for_prompt,
    sanitize_or_annotate_misattributions,
)
from app.services.strategy_engine import _CORE_RULING_CODE_RE, audit_and_redact_text_block

logger = logging.getLogger("app.refinement_engine")

_RULING_EXTRACT_RE = re.compile(
    r"\b(?:\d{1,4}-\d{2}-[A-Z]{2,4}/\d{2,4}|\d{1,4}-\d{2}-S[A-Z]{2,3}-CC|\d{1,4}-\d{2}-SEP-CC|"
    r"No\.\s*\d{1,4}-\d{2,4}(?:-[A-Z0-9]+)?|Resoluci[oó]n\s+(?:No\.?\s*)?\d{1,3}-\d{4})\b",
    re.IGNORECASE,
)


class _GeminiRefinementOutput(BaseModel):
    tipo_detectado: Literal[
        "ESTRATEGICA",
        "PROBATORIA",
        "PROCEDIMENTAL",
        "SANCION_O_RESPONSABILIDAD",
        "DERIVACION_MATERIA",
    ]
    respuesta_juridica: str = Field(..., min_length=20)
    peso_probatorio_o_alcance: str = Field(default="")
    pasos_procedimentales: List[PasoProcedimental] = Field(default_factory=list)
    documentos_a_presentar: List[str] = Field(default_factory=list)
    derivacion_materia: DerivacionMateria = Field(default_factory=DerivacionMateria)
    elemento_defensa_incorporado: str = Field(default="")
    seccion_destino: SeccionDestinoEstrategia = "defensa_de_fondo"
    normas_citadas: List[str] = Field(default_factory=list)
    jurisprudencia_verificada_citada: List[JurisprudenciaRefinamiento] = Field(default_factory=list)
    alcance_y_realismo: AlcanceYRealismoJuridico = Field(default_factory=AlcanceYRealismoJuridico)


class RefinementEngine:
    """Motor iterativo para preguntas probatorias, procedimentales, de sanción/derivación y afinamiento de defensa con verificación normativa estricta."""

    @property
    def settings(self):
        return get_settings()

    async def answer_and_refine(
        self,
        *,
        materia_id: str,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        problema_juridico: str,
        bundle: VerifiedLegalResearchBundle,
        estrategia_actual: StrategyPayload,
        refinamientos_previos: List[RefinementItem],
        request: RefinementRequest,
        telemetry: CaseTelemetry,
    ) -> RefinementItem:
        matter = get_matter_or_default(materia_id)

        verified_rulings_map = self._collect_verified_rulings(bundle, matter)
        live_norm_snippets, live_juris_snippets = await self._research_live_for_refinement(
            question=request.pregunta,
            matter=matter,
            verified_rulings_map=verified_rulings_map,
        )
        allowed_ruling_codes = set(verified_rulings_map.keys())
        anchors_block = format_statute_anchors_for_prompt(
            f"{request.pregunta} {problema_juridico} {relato_hechos}",
            matter.id,
        )

        if self.settings.use_live_llm:
            parsed, model_used = await self._call_gemini_refinement(
                matter=matter,
                canton=canton,
                postura=postura,
                relato_hechos=relato_hechos,
                problema_juridico=problema_juridico,
                bundle=bundle,
                estrategia_actual=estrategia_actual,
                refinamientos_previos=refinamientos_previos,
                request=request,
                telemetry=telemetry,
                anchors_block=anchors_block,
                live_norm_snippets=live_norm_snippets,
                live_juris_snippets=live_juris_snippets,
                verified_rulings_map=verified_rulings_map,
            )
            parsed, alerts = await self._audit_and_repair_output(
                parsed=parsed,
                matter=matter,
                allowed_ruling_codes=allowed_ruling_codes,
                anchors_block=anchors_block,
                telemetry=telemetry,
                verified_rulings_map=verified_rulings_map,
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
        else:
            parsed = self._deterministic_refinement(
                matter=matter,
                canton=canton,
                postura=postura,
                relato_hechos=relato_hechos,
                request=request,
            )
            parsed, alerts = self._sanitize_parsed_output_deterministic(
                parsed=parsed,
                matter=matter,
                allowed_ruling_codes=allowed_ruling_codes,
                verified_rulings_map=verified_rulings_map,
            )
            model_used = "deterministic_fallback"
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = model_used

        derivacion = parsed.derivacion_materia
        if derivacion.materia_destino_id:
            resolved_dest = resolve_matter_id(derivacion.materia_destino_id)
            dest_matter = get_matter_or_default(resolved_dest)
            derivacion.materia_destino_id = dest_matter.id
            if not derivacion.materia_destino_nombre:
                derivacion.materia_destino_nombre = dest_matter.nombre

        return RefinementItem(
            id=str(uuid.uuid4())[:8],
            pregunta=request.pregunta.strip(),
            tipo_detectado=parsed.tipo_detectado,
            respuesta_juridica=parsed.respuesta_juridica,
            peso_probatorio_o_alcance=parsed.peso_probatorio_o_alcance,
            pasos_procedimentales=parsed.pasos_procedimentales,
            documentos_a_presentar=parsed.documentos_a_presentar,
            derivacion_materia=derivacion,
            elemento_defensa_incorporado=parsed.elemento_defensa_incorporado,
            seccion_destino=parsed.seccion_destino,
            incorporado_en_estrategia=request.incorporar_a_estrategia and bool(parsed.elemento_defensa_incorporado.strip()),
            normas_citadas=parsed.normas_citadas,
            jurisprudencia_verificada_citada=parsed.jurisprudencia_verificada_citada,
            alcance_y_realismo=parsed.alcance_y_realismo,
            alertas_exactitud_normativa=alerts,
            model_used=model_used,
            created_at=datetime.now(timezone.utc).isoformat(),
        )

    def _collect_verified_rulings(
        self,
        bundle: VerifiedLegalResearchBundle,
        matter: LegalMatter,
    ) -> Dict[str, Dict[str, str]]:
        rulings: Dict[str, Dict[str, str]] = {}
        for s in bundle.sentencias_favorables + bundle.sentencias_adversas_criticas:
            num = (s.numero_sentencia or "").strip()
            if not num:
                continue
            blocked, _ = is_blacklisted_ruling(
                num, f"{s.ratio_decidendi} {s.extracto_literal_verificado}", s.url_oficial
            )
            if blocked:
                continue
            rulings[num] = {
                "organo": format_court_full_name(s.organo),
                "numero_sentencia": num,
                "fecha_sentencia": s.fecha_sentencia or "",
                "ubicacion_extracto": s.ubicacion_extracto or "Cuerpo del fallo verificado",
                "extracto_literal_verificado": s.extracto_literal_verificado or s.ratio_decidendi or "",
                "criterio": s.ratio_decidendi or s.extracto_literal_verificado or "",
                "como_citar_en_escrito": getattr(s, "como_citar_en_escrito", "") or "",
                "url_fuente": s.url_oficial or "",
            }
        for s in FALLBACK_RULINGS_BY_MATTER.get(matter.id, []):
            num = (s.get("numero_sentencia") or "").strip()
            if not num or num in rulings:
                continue
            texto_s = s.get("texto_fuente") or s.get("ratio_decidendi") or ""
            url_s = s.get("url_oficial") or s.get("url_fuente") or ""
            blocked, _ = is_blacklisted_ruling(num, texto_s, url_s)
            if blocked:
                continue
            rulings[num] = {
                "organo": format_court_full_name(s.get("organo") or "CCE / CNJ"),
                "numero_sentencia": num,
                "fecha_sentencia": s.get("fecha_sentencia") or "",
                "ubicacion_extracto": s.get("ubicacion_sugerida") or "Cuerpo del fallo verificado",
                "extracto_literal_verificado": texto_s,
                "criterio": texto_s,
                "como_citar_en_escrito": "",
                "url_fuente": url_s,
            }
        # Referencias oficiales verificadas transversales frecuentes en medidas cautelares/alimentos
        if matter.id == "familia_ninez":
            rulings.setdefault(
                "Absolución de Consulta Presidencia CNJ — Oficio Circular No. 00603-SP-CNJ-2018 (24-04-2018)",
                {
                    "organo": "Corte Nacional de Justicia del Ecuador",
                    "numero_sentencia": "Absolución de Consulta Presidencia CNJ — Oficio Circular No. 00603-SP-CNJ-2018 (24-04-2018)",
                    "fecha_sentencia": "2018-04-24",
                    "ubicacion_extracto": "Respuesta a Consulta y Conclusión (Págs. 1-2)",
                    "extracto_literal_verificado": (
                        "La interpretación que manda la Corte Constitucional que se haga del Art. 25 de la Ley Reformatoria "
                        "al Título V, Libro II del Código de la Niñez y Adolescencia, es en cuanto a los obligados de alimentos, "
                        "más no en cuanto al momento que se puede ordenar la prohibición de ausentarse del territorio nacional "
                        "como medida cautelar (primera providencia). Conclusión.- Al encontrarse vigente el art. 25 de la Ley "
                        "Reformatoria al Código de la Niñez y Adolescencia y conforme a la Resolución de la Corte Constitucional, "
                        "la prohibición de la salida del país constituye una medida cautelar que puede ordenarse desde la "
                        "calificación de la demanda hasta antes de la audiencia única."
                    ),
                    "criterio": (
                        "La prohibición de salida del país del Art. Innumerado 25 CONA constituye una medida cautelar "
                        "que puede ordenarse desde la calificación de la demanda hasta antes de la audiencia única."
                    ),
                    "como_citar_en_escrito": (
                        "Conforme a la Absolución de Consulta de la Presidencia de la Corte Nacional de Justicia (Oficio Circular "
                        "No. 00603-SP-CNJ-2018 de 24-04-2018, Respuesta a Consulta y Conclusión, Págs. 1-2), la prohibición de "
                        "salida del país del Art. Innumerado 25 CONA puede ordenarse desde la calificación de la demanda."
                    ),
                    "url_fuente": "https://www.cortenacional.gob.ec/resources/consultas_absueltas/No_Penales/Familia/15.pdf",
                },
            )
            rulings.setdefault(
                "Sentencia No. 012-17-SIN-CC",
                {
                    "organo": "Corte Constitucional del Ecuador",
                    "numero_sentencia": "Sentencia No. 012-17-SIN-CC",
                    "fecha_sentencia": "2017-05-10",
                    "ubicacion_extracto": "Regla de constitucionalidad condicionada Art. 25 CONA y Art. 137-138 COGEP",
                    "extracto_literal_verificado": (
                        "La Corte Constitucional en Resolución No. 12-2017-CC (Sentencia No. 012-17-SIN-CC), de fecha 10 de mayo "
                        "de 2017, declara la constitucionalidad condicionada de este artículo, por lo que se entenderá constitucional "
                        "solo con la siguiente interpretación: “La prohibición de la salida del país, como medida de apremio personal "
                        "se dispondrá únicamente respecto de los obligados principales a satisfacer el derecho a alimentos”. Asimismo, "
                        "respecto del Art. 137 COGEP señaló: “No cabe apremio personal en contra de las o los obligados subsidiarios "
                        "ni garantes; o, en contra de personas discapacitadas o que padezcan una enfermedad catastrófica o de alta "
                        "complejidad que le impidan el ejercicio de actividades laborales.”"
                    ),
                    "criterio": (
                        "Constitucionalidad condicionada de la prohibición de salida del país (solo obligados principales) y de los "
                        "límites de apremio personal en alimentos (Arts. 25 CONA y 137 COGEP)."
                    ),
                    "como_citar_en_escrito": (
                        "Conforme ha establecido la Corte Constitucional del Ecuador en Sentencia No. 012-17-SIN-CC (10 de mayo "
                        "de 2017, Regla de constitucionalidad condicionada sobre Art. 25 CONA y Art. 137 COGEP), la prohibición de "
                        "salida del país procede únicamente respecto de los obligados principales."
                    ),
                    "url_fuente": "https://www.cortenacional.gob.ec/resources/consultas_absueltas/No_Penales/Civil/14.pdf",
                },
            )
        return rulings

    async def _research_live_for_refinement(
        self,
        *,
        question: str,
        matter: LegalMatter,
        verified_rulings_map: Dict[str, Dict[str, str]],
    ) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
        if not self.settings.use_live_search:
            return [], []

        norm_query = f"Ecuador {matter.normativa_principal[0] if matter.normativa_principal else ''} {question[:180]} artículo vigente"
        juris_query = f"site:corteconstitucional.gob.ec OR site:cortenacional.gob.ec Ecuador {question[:180]} sentencia"

        async def _safe_search(query: str, domains: List[str]) -> List[Dict[str, str]]:
            try:
                res = await asyncio.wait_for(
                    tavily_search_with_retry(
                        stage="capa_6_refinamiento_live",
                        query=query,
                        include_domains=domains,
                        max_results=4,
                    ),
                    timeout=10.0,
                )
                return res.get("results", []) if isinstance(res, dict) else []
            except Exception as exc:
                logger.warning("Búsqueda en vivo omitida en afinamiento (%s): %s", type(exc).__name__, exc)
                return []

        norm_hits, juris_hits = await asyncio.gather(
            _safe_search(norm_query, ECUADOR_OFFICIAL_DOMAINS),
            _safe_search(juris_query, JURISPRUDENCE_OFFICIAL_DOMAINS),
        )

        norm_out: List[Dict[str, str]] = []
        for h in norm_hits[:4]:
            norm_out.append(
                {
                    "title": str(h.get("title") or "")[:120],
                    "url": str(h.get("url") or ""),
                    "snippet": str(h.get("content") or "")[:450],
                }
            )

        juris_out: List[Dict[str, str]] = []
        for h in juris_hits[:4]:
            title = str(h.get("title") or "")
            content = str(h.get("content") or "")
            url = str(h.get("url") or "")
            if len(content.strip()) < 120:
                continue
            found_ids = _RULING_EXTRACT_RE.findall(f"{title} {content} {url}")
            valid_ids: List[str] = []
            for rid in found_ids:
                rid_clean = rid.strip()
                if not rid_clean:
                    continue
                blocked, _ = is_blacklisted_ruling(rid_clean, f"{title} {content} {question}", url)
                if blocked:
                    continue
                valid_ids.append(rid_clean)
                if rid_clean not in verified_rulings_map:
                    organo_live = (
                        "Corte Nacional de Justicia del Ecuador"
                        if ("cortenacional" in url.lower() or "resolución" in rid_clean.lower())
                        else "Corte Constitucional del Ecuador"
                    )
                    m_loc = re.search(
                        r"(P[áa]rrs?\.?\s*\d+(?:\.\d+)?(?:\s*[-y,]\s*\d+(?:\.\d+)?)*|Art(?:[íi]culo|\.)\s*\d+|Considerando\s+[A-Za-zÁÉÍÓÚÑáéíóúñ0-9]+|Decisi[oó]n(?:\s+numeral\s+\d+)?)",
                        content,
                        re.IGNORECASE,
                    )
                    ubic_live = m_loc.group(1) if m_loc else "Fragmento recuperado de ficha oficial en vivo"
                    verified_rulings_map[rid_clean] = {
                        "organo": organo_live,
                        "numero_sentencia": rid_clean,
                        "fecha_sentencia": "",
                        "ubicacion_extracto": ubic_live,
                        "extracto_literal_verificado": content[:550],
                        "criterio": content[:260],
                        "url_fuente": url,
                    }
            if not valid_ids and found_ids:
                continue
            juris_out.append(
                {
                    "title": title[:120],
                    "url": url,
                    "ruling_ids": ", ".join(valid_ids[:3]) if valid_ids else "Sin número explícito",
                    "snippet": content[:420],
                }
            )
        return norm_out, juris_out

    async def _call_gemini_refinement(
        self,
        *,
        matter: LegalMatter,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        problema_juridico: str,
        bundle: VerifiedLegalResearchBundle,
        estrategia_actual: StrategyPayload,
        refinamientos_previos: List[RefinementItem],
        request: RefinementRequest,
        telemetry: CaseTelemetry,
        anchors_block: str,
        live_norm_snippets: List[Dict[str, str]],
        live_juris_snippets: List[Dict[str, str]],
        verified_rulings_map: Dict[str, Dict[str, str]],
    ) -> tuple[_GeminiRefinementOutput, str]:
        matters_catalog = [
            {"id": m.id, "nombre": m.nombre, "regimen": m.regimen_procesal}
            for m in LEGAL_MATTERS
        ]
        historial = [
            {"pregunta": r.pregunta, "elemento_incorporado": r.elemento_defensa_incorporado}
            for r in refinamientos_previos[-5:]
        ]

        allowed_sections = (
            "pretension_tecnica, medidas_cautelares_o_preventivas, mapa_riesgos_excepciones"
            if postura == "ACCIONANTE"
            else "defensa_de_fondo, ataque_prueba_motivacion, nulidades_procesales, excepciones_previas, reconvencion_o_salidas_alternativas"
        )

        system_instruction = (
            "Eres un abogado litigante senior de la República del Ecuador, especialista en derecho procesal y casos difíciles. "
            "Respondes consultas jurídicas con EXACTITUD NORMATIVA ABSOLUTA: "
            "1) JAMÁS cambies la materia o naturaleza de un artículo (ejemplo crítico: Art. 332 COGEP regula el Procedimiento Sumario, "
            "NUNCA es regla general de medidas cautelares; las providencias preventivas constan en Arts. 124-133 COGEP y la prohibición "
            "de salida en alimentos en Art. Innumerado 25 CONA desde la primera providencia judicial; un mediador Art. 47 LAM NO dicta medidas coercitivas). "
            "2) PROHIBIDO invocar jurisprudencia en abstracto ('la jurisprudencia constitucional admite...'); SOLO puedes citar sentencias con "
            "número exacto que consten en las sentencias verificadas entregadas en el contexto. PROHIBIDO citar 'Sentencia No. 2120-19-EP/21' (no existe) "
            "o atribuir la Sentencia No. 2120-19-JP/21 a pensiones alimenticias (trata sobre movilidad humana de NNA). En cada fallo citado en "
            "`jurisprudencia_verificada_citada`, DEBES incluir el órgano exacto (Corte Constitucional del Ecuador o Corte Nacional de Justicia del Ecuador), "
            "el número exacto, `ubicacion_extracto` (párrafo/artículo/considerando) y `extracto_literal_verificado` copiado del contexto verificado. "
            "3) PRINCIPIO DE REALISMO ANTI-COMPLACENCIA: Si ni la norma ni la jurisprudencia verificada garantizan la pretensión ideal del cliente, "
            "diló con honestidad frontal, evalúa `solucion_total_disponible_en_ley_o_jurisprudencia=false` y propón soluciones alternativas concretas y viables, "
            "aunque consigan solo un resultado parcial o gradual. "
            f"RÉGIMEN PROCESAL DEL CASO ACTUAL: {matter.regimen_procesal}. "
            f"PROHIBICIONES: {' | '.join(matter.prohibiciones_regimen)}. "
            "PROHIBIDO citar leyes derogadas o leyes extranjeras."
        )

        prompt = f"""
CONTEXTO DEL CASO EN LITIGIO:
- Materia actual: {matter.nombre} (id: {matter.id}, régimen: {matter.regimen_procesal})
- Postura del cliente: {postura}
- Cantón: {canton}
- Problema jurídico: {problema_juridico}
- Relato original: {relato_hechos}
- Estrategia actual (resumen y bloque): {json.dumps(estrategia_actual.model_dump(), ensure_ascii=False)[:4000]}
- Historial previo de afinamiento: {json.dumps(historial, ensure_ascii=False)}
- Catálogo oficial de materias para derivación: {json.dumps(matters_catalog, ensure_ascii=False)}

{anchors_block}

SENTENCIAS VERIFICADAS DISPONIBLES PARA CITAR (PROHIBIDO INVENTAR OTRAS — COPIAR UBICACIÓN Y EXTRACTO LITERAL):
{json.dumps(list(verified_rulings_map.values()), ensure_ascii=False)[:4200]}

EVIDENCIA NORMATIVA EN VIVO (.gob.ec):
{json.dumps(live_norm_snippets, ensure_ascii=False)[:2200]}

EVIDENCIA JURISPRUDENCIAL EN VIVO (CCE/CNJ):
{json.dumps(live_juris_snippets, ensure_ascii=False)[:2200]}

PREGUNTA DEL ABOGADO (enfoque sugerido: {request.tipo_consulta}):
"{request.pregunta}"

INSTRUCCIONES OBLIGATORIAS:
1. Responde con rigor técnico ecuatoriano vigente y exacto al artículo real que regula la materia consultada. Si mencionas el Art. 332 del COGEP, precisa expresamente que trata sobre el Procedimiento Sumario (ej. num. 3 alimentos) y nunca sobre medidas cautelares.
2. Si la ley literal no otorga la defensa ideal o el alcance esperado, busca y cita únicamente entre las SENTENCIAS VERIFICADAS DISPONIBLES aquella que respalde o delimite la salida jurídica real y colócala en `jurisprudencia_verificada_citada` CON `organo` completo, `numero_sentencia`, `fecha_sentencia`, `ubicacion_extracto` y `extracto_literal_verificado` fiel al texto oficial.
3. Evalúa honestamente en `alcance_y_realismo`:
   - Si no existe ni norma ni jurisprudencia que asegure el resultado total deseado, fija `"solucion_total_disponible_en_ley_o_jurisprudencia": false`, `"nivel_expectativa_real": "PARCIAL"` o `"LIMITADO_O_INVIABLE_DIRECTO"`, explica por qué en `"diagnostico_realista"` y llena `"soluciones_alternativas"` con 2 a 3 rutas concretas viables aunque el resultado sea parcial o por etapas.
   - Si sí existe cobertura legal/jurisprudencial directa y total, fija `"solucion_total_disponible_en_ley_o_jurisprudencia": true`, `"nivel_expectativa_real": "COMPLETO"`, y opcionalmente agrega una ruta alternativa prudencial.
4. Si la pregunta versa sobre peso probatorio, derivación a otra materia (ej. sanción disciplinaria/daños fuera del proceso actual) o procedimiento paso a paso, llena `pasos_procedimentales`, `documentos_a_presentar` y `derivacion_materia` con precisión territorial ({canton}).
5. En `elemento_defensa_incorporado`, redacta un argumento procesal sin contaminación de régimen y elige `seccion_destino` exclusivamente entre: {allowed_sections}.
6. Devuelve ÚNICAMENTE JSON válido conforme al esquema requerido.
"""
        return await generate_structured_with_gemini(
            stage="capa_6_refinamiento",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=_GeminiRefinementOutput,
            preferred_model=self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.1,
        )

    def _sanitize_parsed_output_deterministic(
        self,
        *,
        parsed: _GeminiRefinementOutput,
        matter: LegalMatter,
        allowed_ruling_codes: Set[str],
        verified_rulings_map: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> Tuple[_GeminiRefinementOutput, List[str]]:
        all_warnings: List[str] = []
        blocked_derogated: List[str] = []
        blocked_foreign: List[str] = []
        blocked_rulings: List[str] = []
        verified_used: List[str] = []
        regime_violations: List[str] = []

        normalized_allowed_rulings: Set[str] = set()
        for code in allowed_ruling_codes:
            low = (code or "").strip().lower()
            if low:
                normalized_allowed_rulings.add(low)
            for m in _CORE_RULING_CODE_RE.finditer(code or ""):
                normalized_allowed_rulings.add(m.group(0).lower())

        def _clean(text: str) -> str:
            if not text or not text.strip():
                return text
            step1, statute_warnings = sanitize_or_annotate_misattributions(
                text, allowed_ruling_codes=allowed_ruling_codes
            )
            for w in statute_warnings:
                if w not in all_warnings:
                    all_warnings.append(w)
            step2 = audit_and_redact_text_block(
                step1,
                allowed_codes=normalized_allowed_rulings,
                regimen_procesal=matter.regimen_procesal,
                blocked_derogated=blocked_derogated,
                blocked_foreign=blocked_foreign,
                blocked_rulings=blocked_rulings,
                verified_rulings_used=verified_used,
                regime_violations=regime_violations,
                redact_unverified_rulings=True,
            )
            return step2

        cleaned = parsed.model_copy(deep=True)
        cleaned.respuesta_juridica = _clean(cleaned.respuesta_juridica)
        cleaned.peso_probatorio_o_alcance = _clean(cleaned.peso_probatorio_o_alcance)
        cleaned.elemento_defensa_incorporado = _clean(cleaned.elemento_defensa_incorporado)
        cleaned.alcance_y_realismo.diagnostico_realista = _clean(
            cleaned.alcance_y_realismo.diagnostico_realista
        )
        for paso in cleaned.pasos_procedimentales:
            paso.accion = _clean(paso.accion)
            paso.fundamento_legal = _clean(paso.fundamento_legal)
        for alt in cleaned.alcance_y_realismo.soluciones_alternativas:
            alt.titulo = _clean(alt.titulo)
            alt.via_y_base_legal = _clean(alt.via_y_base_legal)
            alt.resultado_esperado = _clean(alt.resultado_esperado)
            alt.riesgos_o_condiciones = _clean(alt.riesgos_o_condiciones)

        # Valida jurisprudencia_verificada_citada contra códigos realmente verificados y lista negra
        filtered_juris: List[JurisprudenciaRefinamiento] = []
        allowed_low = {c.lower() for c in allowed_ruling_codes if c}
        rmap_low = {k.strip().lower(): v for k, v in (verified_rulings_map or {}).items()}
        for j in cleaned.jurisprudencia_verificada_citada:
            blocked_j, block_msg = is_blacklisted_ruling(
                j.numero_sentencia,
                f"{j.criterio_aplicable} {j.extracto_literal_verificado}",
                j.url_fuente or "",
            )
            if blocked_j:
                all_warnings.append(f"JURISPRUDENCIA_BLOQUEADA: {block_msg}")
                continue
            num_low = j.numero_sentencia.strip().lower()
            is_verified = (
                num_low in allowed_low
                or any(num_low in a or a in num_low for a in allowed_low)
            )
            if is_verified:
                src_meta = rmap_low.get(num_low) or next(
                    (v for k, v in rmap_low.items() if num_low and (num_low in k or k in num_low)),
                    {},
                )
                filtered_juris.append(
                    JurisprudenciaRefinamiento(
                        organo=format_court_full_name(j.organo or src_meta.get("organo", "")),
                        numero_sentencia=j.numero_sentencia,
                        fecha_sentencia=j.fecha_sentencia or src_meta.get("fecha_sentencia", ""),
                        criterio_aplicable=_clean(j.criterio_aplicable),
                        ubicacion_extracto=(j.ubicacion_extracto or src_meta.get("ubicacion_extracto", "") or "Cuerpo del fallo verificado"),
                        extracto_literal_verificado=(j.extracto_literal_verificado or src_meta.get("extracto_literal_verificado", "")),
                        como_citar_en_escrito=(j.como_citar_en_escrito or src_meta.get("como_citar_en_escrito", "")),
                        url_fuente=j.url_fuente or src_meta.get("url_fuente") or None,
                    )
                )
            else:
                all_warnings.append(
                    f"JURISPRUDENCIA_NO_VERIFICADA_REMOVIDA: Se excluyó cita '{j.numero_sentencia}' por no contar con respaldo en fuentes verificadas."
                )
        cleaned.jurisprudencia_verificada_citada = filtered_juris

        for b in blocked_rulings:
            msg = f"CITA_SENTENCIA_BLOQUEADA: {b}"
            if msg not in all_warnings:
                all_warnings.append(msg)
        for rv in regime_violations:
            msg = f"VIOLACION_REGIMEN_BLOQUEADA: {rv}"
            if msg not in all_warnings:
                all_warnings.append(msg)

        return cleaned, all_warnings

    async def _audit_and_repair_output(
        self,
        *,
        parsed: _GeminiRefinementOutput,
        matter: LegalMatter,
        allowed_ruling_codes: Set[str],
        anchors_block: str,
        telemetry: CaseTelemetry,
        verified_rulings_map: Optional[Dict[str, Dict[str, str]]] = None,
    ) -> Tuple[_GeminiRefinementOutput, List[str]]:
        combined_text = "\n".join(
            [
                parsed.respuesta_juridica,
                parsed.peso_probatorio_o_alcance,
                parsed.elemento_defensa_incorporado,
                parsed.alcance_y_realismo.diagnostico_realista,
                *[p.accion + " " + p.fundamento_legal for p in parsed.pasos_procedimentales],
            ]
        )
        findings = detect_statute_misattributions_and_vague_rulings(
            combined_text, allowed_ruling_codes=allowed_ruling_codes
        )
        candidate = parsed
        if findings:
            correction_notes = "\n".join(
                f"- ERROR ({f['code']}): {f['summary']} -> CORRECCIÓN OBLIGATORIA: {f['correction']}"
                for f in findings
            )
            repair_prompt = f"""
Reescribe el siguiente JSON de respuesta jurídica ecuatoriana corrigiendo DE RAÍZ estos errores graves detectados por el auditor normativo:

{correction_notes}

{anchors_block}

JSON ORIGINAL A CORREGIR:
{parsed.model_dump_json()}

Reglas de corrección:
- Corrige cualquier referencia equivocada (p. ej. Art. 332 COGEP regula el Procedimiento Sumario y NO medidas cautelares).
- Elimina afirmaciones genéricas sobre jurisprudencia no verificada ni sentencias prohibidas (jamás cites 2120-19-EP/21); si no hay sentencia verificada, indícalo con franqueza y sé realista en `alcance_y_realismo`.
- Mantén el mismo esquema JSON exacto.
"""
            try:
                repaired, _ = await generate_structured_with_gemini(
                    stage="capa_6_refinamiento_autocorreccion",
                    system_instruction=(
                        f"Eres un auditor procesal ecuatoriano estricto ({matter.regimen_procesal}). "
                        "Devuelve únicamente el JSON corregido sin errores de atribución normativa ni sentencias inventadas."
                    ),
                    prompt=repair_prompt,
                    schema_cls=_GeminiRefinementOutput,
                    preferred_model=self.settings.GEMINI_MODEL_FAST,
                    telemetry=telemetry,
                    temperature=0.05,
                )
                candidate = repaired
            except Exception as exc:
                logger.warning("Autocorrección Gemini falló (%s); aplicando saneamiento determinista.", exc)

        return self._sanitize_parsed_output_deterministic(
            parsed=candidate,
            matter=matter,
            allowed_ruling_codes=allowed_ruling_codes,
            verified_rulings_map=verified_rulings_map,
        )

    def _deterministic_refinement(
        self,
        *,
        matter: LegalMatter,
        canton: str,
        postura: PosturaLitigio,
        relato_hechos: str,
        request: RefinementRequest,
    ) -> _GeminiRefinementOutput:
        q = request.pregunta.lower()
        default_section: SeccionDestinoEstrategia = (
            "pretension_tecnica" if postura == "ACCIONANTE" else "defensa_de_fondo"
        )

        # Caso A: Alimentos / Prohibición de salida del país / Mediación / Juicio previo / Art. 332 vs CONA 25 vs COGEP 124-133
        if any(
            k in q
            for k in (
                "prohibicion de salida",
                "prohibición de salida",
                "salida del pais",
                "salida del país",
                "arraigo",
                "mediacion",
                "mediación",
                "juicio de alimentos",
                "alimentos",
            )
        ) and (
            matter.id == "familia_ninez"
            or any(
                k in q
                for k in ("alimentos", "prohibicion de salida", "prohibición de salida", "mediacion", "mediación")
            )
        ):
            return _GeminiRefinementOutput(
                tipo_detectado="PROCEDIMENTAL",
                respuesta_juridica=(
                    "SÍ es necesario, en la práctica judicial ecuatoriana, iniciar un juicio de alimentos ante el Juez de Familia, "
                    "Mujer, Niñez y Adolescencia para obtener de forma segura y eficaz la prohibición de salida del país; NO es "
                    "jurídicamente posible decretarla ni obtenerla a través de un procedimiento de mediación.\n\n"
                    "1. Regla específica en alimentos (Art. Innumerado 25 del CONA): Establece expresamente que, a petición de parte "
                    "y en la primera providencia, la jueza o juez decretará sin notificación previa la prohibición de ausentarse del "
                    "territorio nacional del obligado principal y lo comunicará de inmediato a Migración. Conforme a la Absolución de "
                    "Consulta de la Presidencia de la Corte Nacional de Justicia (24-04-2018), esta prohibición constituye una medida "
                    "cautelar propia de alimentos que puede ordenarse desde la calificación de la demanda hasta antes de la audiencia única.\n\n"
                    "2. Precisión exacta sobre el Art. 332 del COGEP vs. Providencias Preventivas (Arts. 124, 131 y 133 COGEP): El Art. 332 "
                    "del COGEP regula exclusivamente la procedencia del Procedimiento Sumario (incluidas las pretensiones de alimentos en su "
                    "numeral 3), y NO constituye una regla general de medidas cautelares ni autoriza medidas urgentes autónomas. Por su parte, "
                    "las providencias preventivas civiles (Art. 124 y Art. 131 sobre arraigo) exigen acreditar la calidad de acreedor de una "
                    "obligación exigible y peligro de elusión, y están sujetas a caducidad fatal si no se propone la demanda en lo principal "
                    "dentro del término de quince días (Art. 133 COGEP); además, en materia de alimentos sin título ni pensión previamente "
                    "fijada, los jueces de familia suelen exigir la presentación de la demanda sumaria principal (Art. 66 num. 14 CRE sobre "
                    "reserva judicial para restringir la libre circulación y Art. Innumerado 25 CONA).\n\n"
                    "3. Por qué la mediación NO sirve para decretar prohibición de salida: De acuerdo con el Art. 47 de la Ley de Arbitraje y "
                    "Mediación y el Art. 363 num. 3 del COGEP, el acta de mediación tiene fuerza de sentencia ejecutoriada y es título de "
                    "ejecución, pero un centro de mediación y el mediador carecen de imperium (potestad coercitiva) para restringir la libertad "
                    "de tránsito u oficiar a Migración. Si se suscribe un acta de mediación, solo se podrá acudir ante un juez a pedir arraigo o "
                    "apremios en fase de ejecución si el alimentante posteriormente incumple."
                ),
                peso_probatorio_o_alcance=(
                    "Realismo procesal: Ni la ley ni la jurisprudencia vigente permiten que un mediador decrete prohibición de salida del país, "
                    "ni garantizan un arraigo autónomo permanente sin demanda principal. La vía realmente efectiva es presentar la demanda de alimentos "
                    "en procedimiento sumario (Art. 332 num. 3 COGEP) pidiendo la prohibición de salida en la primera providencia (Art. Innumerado 25 CONA)."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion=(
                            f"Presentar de inmediato la demanda de fijación de pensión alimenticia (Formulario Único / demanda Art. 142 y Art. 332 num. 3 COGEP) "
                            "incluyendo en un otrosí expreso la solicitud de prohibición de salida del país para la primera providencia."
                        ),
                        autoridad_o_ventanilla=f"Unidad Judicial de Familia, Mujer, Niñez y Adolescencia ({canton})",
                        documentos_requeridos=[
                            "Partida o certificado de nacimiento del niño, niña o adolescente",
                            "Copia de cédula del actor/representante legal y datos de ubicación del demandado",
                            "Demanda o formulario de alimentos con petición expresa del Art. Innumerado 25 CONA",
                        ],
                        fundamento_legal="Art. 332 num. 3 y Art. 146 COGEP; Art. Innumerado 25 CONA; Absolución CNJ 24-04-2018",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion=(
                            "Impulsar la calificación de la demanda (término referencial de hasta 5 días, Art. 146 COGEP) para que el juzgador dicte "
                            "la primera providencia fijando pensión provisional y ordenando el oficio inmediato a la Dirección Nacional de Migración."
                        ),
                        autoridad_o_ventanilla=f"Secretaría / Juez de Familia ({canton})",
                        documentos_requeridos=["Auto de calificación de la demanda", "Oficio judicial dirigido a Migración"],
                        fundamento_legal="Art. Innumerado 25 CONA; Art. 66 num. 14 y Art. 44 CRE",
                    ),
                    PasoProcedimental(
                        paso=3,
                        accion=(
                            "Verificar que el oficio de impedimento de salida haya sido enviado o retirarlo para ingreso físico en Migración si el "
                            "despacho judicial requiere impulso de parte."
                        ),
                        autoridad_o_ventanilla="Ministerio del Interior / Subsecretaría de Migración y Ventanilla Judicial",
                        documentos_requeridos=["Oficio judicial original o electrónico con firma electrónica"],
                        fundamento_legal="Art. Innumerado 25 CONA",
                    ),
                ],
                documentos_a_presentar=[
                    "Formulario Único o demanda sumaria de alimentos (Art. 332 num. 3 COGEP)",
                    "Certificado de nacimiento íntegro del alimentado",
                    "Copia de cédula y papeleta de votación del accionante",
                    "Pruebas de riesgo de ausencia del país si se intenta preventivamente (pasajes, renuncia laboral, movimientos migratorios)",
                ],
                elemento_defensa_incorporado=(
                    "Petición de Prohibición de Salida desde la Primera Providencia (Art. 332 num. 3 COGEP y Art. Innumerado 25 CONA): "
                    "Al iniciar la demanda sumaria de alimentos (descartando la mediación como vía idónea para medidas coercitivas), requerir en "
                    "el acto de calificación de la demanda que se decrete sin notificación previa la prohibición de salida del país del obligado "
                    "principal y se oficie de inmediato a Migración conforme al Art. Innumerado 25 del CONA y la Absolución de Consulta de "
                    "Presidencia CNJ (24-04-2018)."
                ),
                seccion_destino="medidas_cautelares_o_preventivas" if postura == "ACCIONANTE" else default_section,
                normas_citadas=[
                    "Art. 332 num. 3 y Art. 146 COGEP (Procedimiento Sumario en Alimentos)",
                    "Arts. 124, 131 y 133 COGEP (Providencias Preventivas, Arraigo y Caducidad de 15 días)",
                    "Art. Innumerado 25 CONA (Prohibición de salida en primera providencia)",
                    "Art. 47 LAM y Art. 363 num. 3 COGEP (Acta de mediación como título de ejecución sin potestad coercitiva del mediador)",
                    "Art. 66 num. 14 CRE (Reserva legal y judicial para restricción de salida del país)",
                ],
                jurisprudencia_verificada_citada=[
                    JurisprudenciaRefinamiento(
                        organo="Corte Nacional de Justicia del Ecuador",
                        numero_sentencia="Absolución de Consulta Presidencia CNJ — Oficio Circular No. 00603-SP-CNJ-2018 (24-04-2018)",
                        fecha_sentencia="2018-04-24",
                        criterio_aplicable=(
                            "La prohibición de salida del país del Art. Innumerado 25 CONA es medida cautelar ordenable desde la "
                            "calificación de la demanda de alimentos hasta antes de la audiencia única."
                        ),
                        ubicacion_extracto="Respuesta a Consulta y Conclusión (Págs. 1-2)",
                        extracto_literal_verificado=(
                            "La interpretación que manda la Corte Constitucional que se haga del Art. 25 de la Ley Reformatoria "
                            "al Título V, Libro II del Código de la Niñez y Adolescencia, es en cuanto a los obligados de alimentos, "
                            "más no en cuanto al momento que se puede ordenar la prohibición de ausentarse del territorio nacional "
                            "como medida cautelar (primera providencia). Conclusión.- Al encontrarse vigente el art. 25 de la Ley "
                            "Reformatoria al Código de la Niñez y Adolescencia y conforme a la Resolución de la Corte Constitucional, "
                            "la prohibición de la salida del país constituye una medida cautelar que puede ordenarse desde la "
                            "calificación de la demanda hasta antes de la audiencia única."
                        ),
                        como_citar_en_escrito=(
                            "Conforme a la Absolución de Consulta de la Presidencia de la Corte Nacional de Justicia del Ecuador "
                            "(Oficio Circular No. 00603-SP-CNJ-2018 de 24-04-2018, Respuesta a Consulta y Conclusión, Págs. 1-2), "
                            "la prohibición de salida del país prevista en el Art. Innumerado 25 del CONA procede desde la calificación de la demanda."
                        ),
                        url_fuente="https://www.cortenacional.gob.ec/resources/consultas_absueltas/No_Penales/Familia/15.pdf",
                    ),
                    JurisprudenciaRefinamiento(
                        organo="Corte Constitucional del Ecuador",
                        numero_sentencia="Sentencia No. 012-17-SIN-CC",
                        fecha_sentencia="2017-05-10",
                        criterio_aplicable=(
                            "Regula los límites constitucionales y la proporcionalidad de los apremios y medidas coercitivas en materia de alimentos."
                        ),
                        ubicacion_extracto="Regla de constitucionalidad condicionada Art. 25 CONA y Art. 137-138 COGEP",
                        extracto_literal_verificado=(
                            "La Corte Constitucional en Resolución No. 12-2017-CC (Sentencia No. 012-17-SIN-CC), de fecha 10 de mayo de 2017, "
                            "declara la constitucionalidad condicionada de este artículo, por lo que se entenderá constitucional solo con la siguiente "
                            "interpretación: “La prohibición de la salida del país, como medida de apremio personal se dispondrá únicamente respecto de "
                            "los obligados principales a satisfacer el derecho a alimentos”. Asimismo, respecto del Art. 137 COGEP señaló: “No cabe "
                            "apremio personal en contra de las o los obligados subsidiarios ni garantes; o, en contra de personas discapacitadas o que "
                            "padezcan una enfermedad catastrófica o de alta complejidad que le impidan el ejercicio de actividades laborales.”"
                        ),
                        como_citar_en_escrito=(
                            "Según la Corte Constitucional del Ecuador en Sentencia No. 012-17-SIN-CC (10 de mayo de 2017, constitucionalidad "
                            "condicionada del Art. 25 CONA y Art. 137 COGEP), la prohibición de salida del país procede respecto de los obligados principales."
                        ),
                        url_fuente="https://www.cortenacional.gob.ec/resources/consultas_absueltas/No_Penales/Civil/14.pdf",
                    ),
                ],
                alcance_y_realismo=AlcanceYRealismoJuridico(
                    solucion_total_disponible_en_ley_o_jurisprudencia=False,
                    nivel_expectativa_real="PARCIAL",
                    diagnostico_realista=(
                        "Limitación jurídica real: No existe en la ley ni en la jurisprudencia verificada un mecanismo que permita "
                        "obtener prohibición de salida del país en mediación ni una medida cautelar 'autónoma sin juicio posterior'. "
                        "Incluso el arraigo civil preventivo previo a la demanda (Arts. 124 y 131 COGEP) caduca fatalmente en 15 días si no "
                        "se presenta la demanda principal (Art. 133 COGEP) y corre alto riesgo de rechazo si no existe aún crédito líquido o "
                        "pensión fijada."
                    ),
                    soluciones_alternativas=[
                        SolucionAlternativaRealista(
                            titulo="Ruta Óptima: Demanda sumaria de alimentos inmediata + Prohibición de salida en primera providencia",
                            via_y_base_legal="Art. 332 num. 3 COGEP + Art. Innumerado 25 CONA + Absolución CNJ 24-04-2018",
                            resultado_esperado="Consigue la prohibición de salida sin audiencia ni notificación previa apenas el juez califique la demanda.",
                            riesgos_o_condiciones="Implica iniciar juicio formal (no mediación previa) y depende de la celeridad del despacho (~3 a 5 días).",
                        ),
                        SolucionAlternativaRealista(
                            titulo="Ruta de Emergencia: Providencia preventiva de arraigo civil previo a la demanda",
                            via_y_base_legal="Arts. 124, 131 y 133 COGEP (acreditar peligro inminente de fuga para eludir obligación)",
                            resultado_esperado="Bloqueo temporal excepcional sujeto a presentar la demanda principal dentro de 15 días término.",
                            riesgos_o_condiciones="Riesgo procesal alto: varios jueces de familia niegan el Art. 131 COGEP antes de existir juicio de alimentos o deuda liquidada.",
                        ),
                        SolucionAlternativaRealista(
                            titulo="Ruta Gradual (Resultado Parcial): Mediación rápida solo para título + Ejecución judicial posterior",
                            via_y_base_legal="Art. 47 LAM + Art. 363 num. 3 COGEP",
                            resultado_esperado="Fija pensión exigible en días mediante acuerdo, aunque NO impide la salida del país hoy.",
                            riesgos_o_condiciones="Resultado parcial: solo habilita apremios y prohibición de salida ante el juez si el alimentante incumple pagos después.",
                        ),
                    ],
                ),
            )

        # Caso 1: Pregunta probatoria (testimonio / entrevista / prueba en audiencia) en Tránsito/Penal
        if (
            matter.id in ("transito", "penal", "penal_vif")
            and (
                request.tipo_consulta == "PROBATORIA"
                or any(k in q for k in ("testimonio", "pasajero", "peso probatorio", "prueba", "entrevista", "testigo"))
            )
        ):
            return _GeminiRefinementOutput(
                tipo_detectado="PROBATORIA",
                respuesta_juridica=(
                    "En el procedimiento expedito contravencional (Art. 644 COIP), la prueba testimonial practicada en audiencia única "
                    "bajo juramento e inmediación (Arts. 501 y 502 COIP) tiene valor probatorio pleno para acreditar hechos percibidos "
                    "directamente por el testigo. Al declarar el pasajero que no existió pago de tarifa ni retribución alguna y que los "
                    "aportes fueron exclusivamente para diésel y peaje pagados a terceros, su testimonio no solo goza de credibilidad "
                    "intrínseca sino que concuerda con la entrevista previa levantada por el propio agente, destruyendo el nexo causal (Art. 455 COIP) "
                    "y consolidando la duda razonable y presunción de inocencia (Arts. 5.3 y 5.4 COIP; Art. 76.2 CRE)."
                ),
                peso_probatorio_o_alcance=(
                    "Valor probatorio decisivo cuando converge con prueba documental (facturas de combustible/peaje y estatuto de la fundación): "
                    "impide que el juzgador alcance certeza sobre el elemento normativo de 'contraprestación económica' (Art. 57 LOTTTSV)."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="Anunciar al pasajero como testigo dentro del escrito de impugnación (término de 3 días) o hasta antes de la audiencia única del Art. 644 COIP, precisando su número de cédula y los hechos sobre los que declarará.",
                        autoridad_o_ventanilla=f"Unidad Judicial de Contravenciones de Tránsito ({canton})",
                        documentos_requeridos=["Escrito de impugnación y anuncio probatorio", "Copia de cédula del testigo", "Copia del parte policial donde consta su entrevista"],
                        fundamento_legal="Arts. 453, 501, 502 y 644 COIP",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion="Durante el interrogatorio en audiencia, contrastar su testimonio presencial con el parte informativo/entrevista del agente y exhibir las facturas de diésel y peajes.",
                        autoridad_o_ventanilla=f"Audiencia Única - Juez de Contravenciones ({canton})",
                        documentos_requeridos=["Facturas de combustible y comprobantes de peaje", "Certificación de la fundación sin fines de lucro"],
                        fundamento_legal="Arts. 5.3, 5.4, 454 y 455 COIP; Art. 76.2 y 76.7.h CRE",
                    ),
                ],
                documentos_a_presentar=[
                    "Nómina y copia de cédula del pasajero testigo",
                    "Parte policial / entrevista previa levantada por el agente",
                    "Facturas de combustible y recibos de peaje",
                ],
                elemento_defensa_incorporado=(
                    "Refuerzo Probatorio en Audiencia (Arts. 501-502 y 455 COIP): Anunciar e interrogar al pasajero entrevistado por el propio agente "
                    "para ratificar bajo juramento la inexistencia de tarifa o lucro y confirmar el pago directo de diésel y peaje, "
                    "destruyendo la hipótesis contravencional por falta de contraprestación económica (Art. 57 LOTTTSV) y aplicando duda a favor del procesado (Art. 5.3 COIP)."
                ),
                seccion_destino="ataque_prueba_motivacion" if postura == "ACCIONADO" else default_section,
                normas_citadas=["Arts. 5.3, 5.4, 453, 455, 501, 502 y 644 COIP", "Art. 57 LOTTTSV", "Art. 76.2 CRE"],
                alcance_y_realismo=AlcanceYRealismoJuridico(
                    solucion_total_disponible_en_ley_o_jurisprudencia=True,
                    nivel_expectativa_real="COMPLETO",
                    diagnostico_realista=(
                        "El anuncio oportuno del testigo presencial y su contraste documental gozan de plena cobertura legal "
                        "en procedimiento expedito (Arts. 501, 502 y 644 COIP)."
                    ),
                ),
            )

        # Caso 2: Sanción al agente / gasto económico / derivación a otra materia
        if request.tipo_consulta in ("SANCION_O_RESPONSABILIDAD", "DERIVACION_MATERIA") or any(
            k in q for k in ("sancion", "sanción", "agente", "gasto", "daño", "perjuicio", "indemniz", "otra materia")
        ):
            return _GeminiRefinementOutput(
                tipo_detectado="SANCION_O_RESPONSABILIDAD",
                respuesta_juridica=(
                    "Dentro del procedimiento expedito de impugnación de contravención de tránsito (Art. 644 COIP), la competencia del Juez de Contravenciones "
                    "se limita a ratificar o revocar el estado de inocencia respecto a la citación y ordenar la devolución del vehículo retenido (y exoneración de valores cuando la retención fue ilegal). "
                    "NO es procedente imponer sanciones administrativas disciplinarias ni condenar al pago de daños y perjuicios contra el agente dentro de la misma audiencia contravencional. "
                    "Lo que SÍ puedes solicitar al Juez en la sentencia ratificatoria de inocencia es que oficie / compulse copias a la entidad de control (AMT/CTE) o a Fiscalía si existiera falsedad o abuso de autoridad, "
                    "y paralelamente iniciar la vía ADMINISTRATIVA disciplinaria y/o de responsabilidad patrimonial del Estado."
                ),
                peso_probatorio_o_alcance=(
                    "La sentencia ejecutoriada que ratifica tu inocencia y declara atípica la retención vehicular constituye prueba documental clave "
                    "para sustentar la queja disciplinaria (COESCOP / COA) y la reclamación de reparación por deficiente prestación de servicio público (Art. 11.9 CRE)."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="En la audiencia del Art. 644 COIP, solicitar que conste en acta y sentencia que la detención/retención careció de sustento típico al existir entrevista previa favorable ignorada por el agente, pidiendo se oficie al órgano de control interno.",
                        autoridad_o_ventanilla=f"Juez de Contravenciones de Tránsito ({canton})",
                        documentos_requeridos=["Audio/acta de audiencia", "Sentencia ratificatoria de inocencia"],
                        fundamento_legal="Art. 644 COIP; Art. 76.7.l CRE; Sentencia CCE 106-20-IN/24",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion="Con la sentencia ejecutoriada, presentar queja/denuncia administrativa disciplinaria contra el agente ante Asuntos Internos / Dirección de Talento Humano (AMT/CTE) y/o reclamo administrativo de responsabilidad estatal (COA) o acción ante el TDCA.",
                        autoridad_o_ventanilla=f"AMT / CTE ({canton}) y Tribunal Distrital de lo Contencioso Administrativo",
                        documentos_requeridos=["Copia certificada de sentencia absolutoria", "Facturas de gastos causados (grúa/garaje/transporte alternativo)", "Parte policial y boleta"],
                        fundamento_legal="Art. 11 num. 9 y Art. 233 CRE; Código Orgánico Administrativo (COA); COESCOP; Art. 326 COGEP",
                    ),
                ],
                documentos_a_presentar=[
                    "Copia certificada de la sentencia ratificatoria de inocencia (Art. 644 COIP)",
                    "Comprobantes de gastos económicos sufridos (garaje, grúa, movilización)",
                    "Copia de la boleta de citación, parte policial y hoja de ingreso/egreso del patio de retención",
                ],
                derivacion_materia=DerivacionMateria(
                    requiere_otra_materia=True,
                    materia_destino_id="administrativo",
                    materia_destino_nombre="Administrativo y Contencioso Administrativo",
                    puede_ventilarse_en_mismo_proceso=False,
                    via_y_proceso_sugerido="Procedimiento Disciplinario Interno (COESCOP/COA) ante AMT/CTE + Reclamo Administrativo de Responsabilidad Patrimonial del Estado (COA) o Acción Subjetiva/Reparación ante el TDCA (Art. 326 COGEP).",
                    motivo="El Juez de Tránsito en audiencia expedita del Art. 644 COIP carece de competencia para imponer sanciones disciplinarias al agente o liquidar indemnizaciones por daños y tiempo perdido; debe ventilarse por vía Administrativa / Contencioso Administrativa una vez obtenida la sentencia de inocencia.",
                ),
                elemento_defensa_incorporado=(
                    "Solicitud Accesoria en Sentencia y Reserva de Acciones (Art. 11.9 CRE / Sentencia 106-20-IN/24): Solicitar al Juez de Contravenciones que, "
                    "al ratificar la inocencia por atipicidad manifiesta (entrevista ignorada en el parte), disponga oficiar a la unidad de control disciplinario de la institución de tránsito "
                    "y deje a salvo el derecho de reclamar en sede Administrativa / Contencioso Administrativa los gastos ocasionados por la retención arbitraria."
                ),
                seccion_destino="reconvencion_o_salidas_alternativas" if postura == "ACCIONADO" else default_section,
                normas_citadas=["Art. 11 num. 9 y Art. 233 CRE", "COA", "COESCOP", "Art. 644 COIP", "Sentencia CCE 106-20-IN/24"],
                jurisprudencia_verificada_citada=[
                    JurisprudenciaRefinamiento(
                        organo="Corte Constitucional del Ecuador",
                        numero_sentencia="Sentencia No. 106-20-IN/24",
                        fecha_sentencia="2024-08-22",
                        criterio_aplicable="Modulación de constitucionalidad condicionada del Art. 386 párrafo tercero num. 1 del COIP (transporte sin autorización y retención vehicular máxima de siete días).",
                        ubicacion_extracto="Resumen (Pág. 1) y Párrs. 42-43 (Pág. 13)",
                        extracto_literal_verificado=(
                            "La Corte Constitucional acepta parcialmente la acción pública de inconstitucionalidad presentada en contra del "
                            "artículo 386 párrafo tercero numeral 1 del COIP. En su análisis, determina que: (i) el extracto de la norma "
                            "impugnada que prescribe “que realice un servicio diferente para el que fue autorizado”, será constitucional siempre "
                            "que se entienda que el servicio de transporte de pasajeros o bienes que realice el conductor cuente con una "
                            "regulación que prevea la posibilidad de obtener la respectiva autorización; y, (ii) el extracto que reza "
                            "“y retención del vehículo por el plazo mínimo de siete días”, es inconstitucional (...) por lo tanto, se lo "
                            "sustituye por el siguiente texto “y retención del vehículo por el plazo máximo de siete días”."
                        ),
                        como_citar_en_escrito=(
                            "Conforme ha resuelto la Corte Constitucional del Ecuador en Sentencia No. 106-20-IN/24 (22 de agosto de 2024, "
                            "Resumen Pág. 1 y Párrs. 42-43 Pág. 13), la retención del vehículo prevista en el Art. 386 COIP tiene un plazo "
                            "máximo —no mínimo— de siete días y exige verificar el régimen habilitante de la LOTTTSV."
                        ),
                        url_fuente="https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOicxOThiNjMxMy0yYzZkLTQ3OTctOTM0My1mYTg0OGQxNGRkYzcucGRmJ30=",
                    )
                ],
                alcance_y_realismo=AlcanceYRealismoJuridico(
                    solucion_total_disponible_en_ley_o_jurisprudencia=False,
                    nivel_expectativa_real="PARCIAL",
                    diagnostico_realista=(
                        "El Juez de Tránsito NO puede sancionar administrativamente al agente ni liquidar indemnizaciones en la "
                        "audiencia expedita del Art. 644 COIP; el resarcimiento económico y la sanción disciplinaria requieren un segundo proceso administrativo/contencioso."
                    ),
                    soluciones_alternativas=[
                        SolucionAlternativaRealista(
                            titulo="Sentencia ratificatoria + compulsa de copias a control interno",
                            via_y_base_legal="Art. 644 COIP + COESCOP",
                            resultado_esperado="Cierra primero el riesgo de multa/prisión/retención y genera prueba base para el reclamo administrativo.",
                        ),
                        SolucionAlternativaRealista(
                            titulo="Reclamo patrimonial extracontractual ante la entidad y TDCA",
                            via_y_base_legal="Art. 11 num. 9 CRE + COA + Art. 326 COGEP",
                            resultado_esperado="Recuperación posterior de gastos acreditados de grúa/garaje/lucro cesante.",
                        ),
                    ],
                ),
            )

        # Caso 3: Procedimental de Tránsito (vehículo / boleta / impugnación)
        if matter.id == "transito" or any(k in q for k in ("vehiculo", "vehículo", "furgoneta", "crv", "boleta", "transito", "tránsito")):
            return _GeminiRefinementOutput(
                tipo_detectado="PROCEDIMENTAL",
                respuesta_juridica=(
                    f"La liberación de un vehículo retenido bajo el Art. 386 COIP debe tramitarse de forma inmediata ante el Juez de Contravenciones de Tránsito de {canton} "
                    "dentro del procedimiento expedito de impugnación (Art. 644 COIP, presentado dentro de los 3 días hábiles desde la citación). "
                    "Invocando la Sentencia CCE 106-20-IN/24 (proporcionalidad y legalidad de la retención) y la atipicidad manifiesta acreditada por la entrevista del pasajero, "
                    "se debe pedir la devolución inmediata del automotor en la misma resolución de audiencia y la emisión del oficio dirigido al Centro de Retención Vehicular (CRV / AMT / CTE)."
                ),
                peso_probatorio_o_alcance=(
                    "La orden judicial expresa en sentencia o auto motivado es el único título habilitante para que el patio de retención vehicular "
                    "entregue el vehículo sin exigir el cumplimiento de los 7 días de retención punitiva."
                ),
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="Presentar el escrito de impugnación de la boleta dentro del término perentorio de 3 días (Art. 644 COIP), solicitando expresamente audiencia oral urgente y medida de devolución del vehículo por atipicidad manifiesta.",
                        autoridad_o_ventanilla=f"Ventanilla de Sorteos - Unidad Judicial de Contravenciones de Tránsito ({canton})",
                        documentos_requeridos=["Escrito de impugnación firmado por abogado", "Original/copia de boleta de citación", "Copia de matrícula y cédula del propietario"],
                        fundamento_legal="Art. 644 COIP; Sentencia CCE 106-20-IN/24",
                    ),
                    PasoProcedimental(
                        paso=2,
                        accion="Comparecer a la audiencia única, evacuar testimonio del pasajero y comprobantes de diésel/peaje; tras obtener resolución oral ratificando la inocencia, solicitar en el mismo acto que se gire el oficio de liberación vehicular.",
                        autoridad_o_ventanilla=f"Sala de Audiencias - Juez de Contravenciones ({canton})",
                        documentos_requeridos=["Comprobantes de combustible/peaje", "Estatuto o certificado de la fundación", "Autorización de comparecencia"],
                        fundamento_legal="Arts. 25, 386 y 644 COIP; Art. 76.2 CRE",
                    ),
                    PasoProcedimental(
                        paso=3,
                        accion="Retirar el oficio judicial de devolución y copia certificada de la sentencia/acta en la Judicatura.",
                        autoridad_o_ventanilla=f"Secretaría de la Unidad Judicial de Tránsito ({canton})",
                        documentos_requeridos=["Cédula de ciudadanía del propietario o poder especial", "Credencial del abogado"],
                        fundamento_legal="Art. 644 COIP",
                    ),
                    PasoProcedimental(
                        paso=4,
                        accion="Entregar el oficio judicial y documentación del automotor en el Centro de Retención Vehicular (AMT / CTE) para retirar la furgoneta, dejando constancia de exoneración/reclamo si pretendieran cobrar garaje tras declararse la inocencia.",
                        autoridad_o_ventanilla=f"Centro de Retención Vehicular (CRV - AMT / CTE {canton})",
                        documentos_requeridos=["Oficio judicial original de liberación", "Copia certificada de la sentencia/resolución", "Matrícula original vigente", "Cédula y licencia vigente del propietario/conductor autorizado", "Hoja de inventario de ingreso al patio"],
                        fundamento_legal="Art. 644 COIP; Sentencia CCE 106-20-IN/24; Ordenanza / Reglamento CRV",
                    ),
                ],
                documentos_a_presentar=[
                    "Escrito de impugnación dentro de los 3 días (Art. 644 COIP)",
                    "Matrícula original vigente del vehículo y revisión técnica",
                    "Cédula de ciudadanía del propietario (o poder notarial si retira un tercero)",
                    "Licencia de conducir vigente de quien retira el vehículo",
                    "Boleta de citación e inventario de ingreso al Centro de Retención Vehicular",
                    "Oficio judicial de liberación + copia certificada de la resolución de inocencia",
                ],
                elemento_defensa_incorporado=(
                    "Petición Procedimental de Liberación Inmediata (Art. 644 COIP / Sentencia CCE 106-20-IN/24): Solicitar al Juez de Contravenciones que, "
                    "al declarar la atipicidad y ratificar la inocencia, ordene en la misma audiencia la emisión inmediata del oficio de liberación al Centro de Retención Vehicular "
                    "dejando sin efecto la retención de 7 días y exonerando de valores derivados de una retención sin sustento típico."
                ),
                seccion_destino="nulidades_procesales" if postura == "ACCIONADO" else default_section,
                normas_citadas=["Art. 386 y Art. 644 COIP", "Sentencia CCE 106-20-IN/24"],
                jurisprudencia_verificada_citada=[
                    JurisprudenciaRefinamiento(
                        organo="Corte Constitucional del Ecuador",
                        numero_sentencia="Sentencia No. 106-20-IN/24",
                        fecha_sentencia="2024-08-22",
                        criterio_aplicable="Modulación de constitucionalidad condicionada del Art. 386 párrafo tercero num. 1 del COIP (transporte sin autorización y retención vehicular máxima de siete días).",
                        ubicacion_extracto="Resumen (Pág. 1) y Párrs. 42-43 (Pág. 13)",
                        extracto_literal_verificado=(
                            "La Corte Constitucional acepta parcialmente la acción pública de inconstitucionalidad presentada en contra del "
                            "artículo 386 párrafo tercero numeral 1 del COIP. En su análisis, determina que: (i) el extracto de la norma "
                            "impugnada que prescribe “que realice un servicio diferente para el que fue autorizado”, será constitucional siempre "
                            "que se entienda que el servicio de transporte de pasajeros o bienes que realice el conductor cuente con una "
                            "regulación que prevea la posibilidad de obtener la respectiva autorización; y, (ii) el extracto que reza "
                            "“y retención del vehículo por el plazo mínimo de siete días”, es inconstitucional (...) por lo tanto, se lo "
                            "sustituye por el siguiente texto “y retención del vehículo por el plazo máximo de siete días”."
                        ),
                        como_citar_en_escrito=(
                            "Conforme ha resuelto la Corte Constitucional del Ecuador en Sentencia No. 106-20-IN/24 (22 de agosto de 2024, "
                            "Resumen Pág. 1 y Párrs. 42-43 Pág. 13), la retención del vehículo prevista en el Art. 386 COIP tiene un plazo "
                            "máximo —no mínimo— de siete días y exige verificar el régimen habilitante de la LOTTTSV."
                        ),
                        url_fuente="https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOicxOThiNjMxMy0yYzZkLTQ3OTctOTM0My1mYTg0OGQxNGRkYzcucGRmJ30=",
                    )
                ],
            )

        # Caso 4: General multi-materia (cuando la pregunta no corresponde a Tránsito ni Alimentos)
        leyes_txt = ", ".join(matter.normativa_principal[:3]) if matter.normativa_principal else "Normativa ecuatoriana vigente"
        return _GeminiRefinementOutput(
            tipo_detectado="ESTRATEGICA",
            respuesta_juridica=(
                f"En la materia {matter.nombre} (régimen procesal: {matter.regimen_procesal}), la cuestión consultada —\"{request.pregunta.strip()}\"— "
                f"debe resolverse estrictamente bajo las reglas de competencia y vía de {leyes_txt}. "
                "Cuando la norma sustantiva no concede de forma automática la medida o pretensión total buscada, corresponde evaluar la "
                "existencia de precedentes constitucionales o de casación aplicables al punto exacto o activar la vía principal adecuada con solicitud "
                "cautelar accesoria fundamentada en el relato fáctico concreto."
            ),
            peso_probatorio_o_alcance=(
                f"En modo sin conexión en vivo se aplica control estricto de competencia y vía dentro de {matter.regimen_procesal} en {canton}."
            ),
            pasos_procedimentales=[
                PasoProcedimental(
                    paso=1,
                    accion=f"Verificar competencia territorial y de materia en {canton} y estructurar la petición principal dentro de la vía procesal correspondiente ({matter.regimen_procesal}).",
                    autoridad_o_ventanilla=f"Unidad Judicial competente en materia {matter.nombre} ({canton})",
                    documentos_requeridos=["Demanda o escrito principal debidamente fundamentado", "Documentos habilitantes y anuncio de prueba"],
                    fundamento_legal=leyes_txt,
                )
            ],
            documentos_a_presentar=[
                "Escrito o petición técnica conforme a los requisitos formales del régimen procesal",
                "Prueba documental y anuncio probatorio pertinente",
            ],
            elemento_defensa_incorporado=(
                f"Precisión Procesal ({matter.regimen_procesal}): Encauzar la petición planteada dentro de la vía estricta de {leyes_txt}, "
                "respetando las competencias del juzgador y acompañando prueba documental pertinente."
            ),
            seccion_destino=default_section,
            normas_citadas=list(matter.normativa_principal[:3]),
            alcance_y_realismo=AlcanceYRealismoJuridico(
                solucion_total_disponible_en_ley_o_jurisprudencia=True,
                nivel_expectativa_real="PARCIAL",
                diagnostico_realista=(
                    "Análisis ejecutado sin proveedor LLM en vivo. Para contraste jurisprudencial ampliado en vivo, "
                    "asegure la configuración de Tavily/Gemini."
                ),
            ),
        )


def apply_refinement_to_strategy(
    strategy: StrategyPayload,
    item: RefinementItem,
) -> StrategyPayload:
    """Incorpora el argumento validado del refinamiento dentro de la sección correspondiente de la estrategia."""
    raw_text = item.elemento_defensa_incorporado.strip()
    if not raw_text:
        return strategy

    text, _ = sanitize_or_annotate_misattributions(raw_text)
    updated = strategy.model_copy(deep=True)
    target = item.seccion_destino

    if updated.bloque_accionado is not None:
        bd = updated.bloque_accionado
        if target == "defensa_de_fondo":
            if text not in bd.defensa_de_fondo:
                bd.defensa_de_fondo = f"{bd.defensa_de_fondo}\n\n[Elemento Afinado]: {text}"
        elif target == "ataque_prueba_motivacion":
            if text not in bd.ataque_prueba_motivacion:
                bd.ataque_prueba_motivacion.append(text)
        elif target == "nulidades_procesales":
            if text not in bd.nulidades_procesales:
                bd.nulidades_procesales.append(text)
        elif target == "excepciones_previas":
            if text not in bd.excepciones_previas:
                bd.excepciones_previas.append(text)
        elif target == "reconvencion_o_salidas_alternativas":
            if text not in bd.reconvencion_o_salidas_alternativas:
                bd.reconvencion_o_salidas_alternativas = (
                    f"{bd.reconvencion_o_salidas_alternativas}\n\n[Elemento Afinado]: {text}"
                )
        else:
            if text not in bd.ataque_prueba_motivacion:
                bd.ataque_prueba_motivacion.append(text)

    elif updated.bloque_accionante is not None:
        ba = updated.bloque_accionante
        if target == "pretension_tecnica":
            if text not in ba.pretension_tecnica:
                ba.pretension_tecnica = f"{ba.pretension_tecnica}\n\n[Elemento Afinado]: {text}"
        elif target == "medidas_cautelares_o_preventivas":
            if text not in ba.medidas_cautelares_o_preventivas:
                ba.medidas_cautelares_o_preventivas.append(text)
        else:
            if text not in ba.mapa_riesgos_excepciones:
                ba.mapa_riesgos_excepciones.append(text)

    # Propaga alerta de realismo si el refinamiento determinó que no existe solución total ideal
    if not item.alcance_y_realismo.solucion_total_disponible_en_ley_o_jurisprudencia and item.alcance_y_realismo.diagnostico_realista:
        updated.evaluacion_realismo_y_alternativas.solucion_total_disponible_en_ley_o_jurisprudencia = False
        if item.alcance_y_realismo.nivel_expectativa_real == "LIMITADO_O_INVIABLE_DIRECTO":
            updated.evaluacion_realismo_y_alternativas.nivel_expectativa_real = "LIMITADO_O_INVIABLE_DIRECTO"
        elif updated.evaluacion_realismo_y_alternativas.nivel_expectativa_real == "COMPLETO":
            updated.evaluacion_realismo_y_alternativas.nivel_expectativa_real = "PARCIAL"
        if not updated.evaluacion_realismo_y_alternativas.diagnostico_realista:
            updated.evaluacion_realismo_y_alternativas.diagnostico_realista = item.alcance_y_realismo.diagnostico_realista
        existing_titles = {a.titulo for a in updated.evaluacion_realismo_y_alternativas.soluciones_alternativas}
        for alt in item.alcance_y_realismo.soluciones_alternativas:
            if alt.titulo not in existing_titles:
                updated.evaluacion_realismo_y_alternativas.soluciones_alternativas.append(alt)

    return updated
