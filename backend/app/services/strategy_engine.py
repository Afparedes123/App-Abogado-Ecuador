import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    COIP_FORBIDDEN_COGEP_PATTERNS,
    DEROGATED_LAWS_BLACKLIST,
    FOREIGN_LAW_PATTERNS,
    NON_EXISTENT_ECUADOR_PROCEDURAL_TERMS,
    LegalMatter,
    get_matter_or_default,
)
from app.domain.ruling_guards import is_blacklisted_ruling
from app.schemas.strategy import (
    AlcanceYRealismoJuridico,
    AntinomiaYColisionAnalisis,
    BloqueAccionado,
    BloqueAccionante,
    ComplianceReport,
    GuionTacticoAudiencia,
    JurisprudenciaCitable,
    NormaCitable,
    PlanEstrategicoAlternativo,
    PosturaLitigio,
    SolucionAlternativaRealista,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
    VulnerabilidadYBlindaje,
)
from app.services.article_verifier import (
    audit_and_clean_ecuador_procedural_text,
    verify_and_audit_articles,
)
from app.services.gemini_client import generate_structured_with_gemini
from app.services.statute_guard import (
    format_statute_anchors_for_prompt,
    sanitize_or_annotate_misattributions,
)

_CCE_ID_RE = re.compile(
    r"\b\d{1,4}-\d{2}-(?:EP|IN|CN|JP|JH|IS|AN|EI|PJO-CC|SEP-CC)(?:/\d{2,4}|-CC)?\b"
    r"|\b\d{3}-\d{2}-(?:PJO|SEP)-CC\b",
    re.IGNORECASE,
)
_PREFIXED_RULING_RE = re.compile(
    r"\b(?:Sentencia|Resoluci[oó]n(?:\s+CNJ)?(?:\s+de\s+Triple\s+Reiteraci[oó]n)?)\s+"
    r"(?:(?:CCE|CNJ|N[o°.]*)\s+)*"
    r"(?:\d{1,4}-\d{2,4}(?:-[A-Z]{2,6})+(?:/\d{2,4})?|\d{1,4}-\d{2,4}(?:/\d{2,4})?)\b",
    re.IGNORECASE,
)
_CORE_RULING_CODE_RE = re.compile(
    r"\d{1,4}-\d{2,4}(?:-[A-Za-z-]+)*(?:/\d{2,4})?"
)

_COIP_STRICT_REGEX = re.compile(
    r"\bArts?\.?\s*(?:107|142|143|144|151|152|153|154|160|202|289|292|332|347)\b[^.\n]{0,40}\bCOGEP\b",
    re.IGNORECASE,
)
_COGEP_FORBIDDEN_COIP_REGEX = re.compile(
    r"\bArts?\.?\s*(?:430|644)\b[^.\n]{0,35}\bCOIP\b|procedimiento\s+expedito\s+del\s+Art\.?\s*644",
    re.IGNORECASE,
)
_LOGJCC_FORBIDDEN_COGEP_REGEX = re.compile(
    r"(?:excepciones\s+previas\s+(?:del\s+)?Art\.?\s*153\s+COGEP|reconvenci[oó]n\s+Art\.?\s*154|cuant[ií]a\s+del\s+proceso\s*\(?Art\.?\s*142)",
    re.IGNORECASE,
)


def _extract_core_ruling_codes(text: str) -> List[str]:
    """Extrae códigos de sentencias CCE / resoluciones CNJ citados en texto libre."""
    matches: List[str] = []
    seen = set()
    for rx in (_CCE_ID_RE, _PREFIXED_RULING_RE):
        for m in rx.finditer(text or ""):
            raw = m.group(0).strip()
            core_m = _CORE_RULING_CODE_RE.search(raw)
            if not core_m:
                continue
            key = core_m.group(0).lower()
            if key not in seen:
                seen.add(key)
                matches.append(raw)
    return matches


def _allowed_ruling_code_set(bundle: VerifiedLegalResearchBundle) -> Set[str]:
    allowed: Set[str] = set()
    sources: List[str] = []
    for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas):
        sources.append(r.numero_sentencia)
    for prec in getattr(bundle, "precedentes_verificados", []) or []:
        sources.append(prec.identificador)
    for norm in getattr(bundle, "normativa_verificada", []) or []:
        if norm.reforma_detectada:
            sources.append(norm.reforma_detectada)

    for src in sources:
        low = (src or "").strip().lower()
        if low:
            allowed.add(low)
        for m in _CORE_RULING_CODE_RE.finditer(src or ""):
            allowed.add(m.group(0).lower())
    return allowed


def _bundle_has_ruling(bundle: VerifiedLegalResearchBundle, code_fragment: str) -> bool:
    frag = code_fragment.strip().lower()
    return any(frag in k for k in _allowed_ruling_code_set(bundle))


def _extract_bundle_reforms_2025_2026(bundle: VerifiedLegalResearchBundle) -> List[Dict[str, str]]:
    reforms: List[Dict[str, str]] = []
    for norm in getattr(bundle, "normativa_verificada", []) or []:
        estado = (norm.estado_vigencia or "").upper()
        ref = (norm.reforma_detectada or "").strip()
        if "sustituyó al derogado ERJAFE" in ref:
            ref = "Cuerpo orgánico administrativo unificado vigente desde 2018 para procedimientos administrativos."
            norm.reforma_detectada = ref
        joined = f"{estado} {ref}".upper()
        if any(
            k in joined
            for k in ("REFORM", "MODUL", "INCONSTITUCIONAL", "2025", "2026", "106-20-IN", "SENTENCIA CCE", "DEROG")
        ):
            sig = f"{norm.cuerpo_normativo} ({norm.articulo}) [{norm.estado_vigencia}]"
            detail = ref or norm.contenido_verificado[:180]
            reforms.append({"firma": sig, "detalle": detail, "keywords": f"{norm.articulo} {ref}"})
    return reforms


def audit_and_redact_text_block(
    text: str,
    *,
    allowed_codes: Set[str],
    regimen_procesal: str,
    blocked_derogated: List[str],
    blocked_foreign: List[str],
    blocked_rulings: List[str],
    verified_rulings_used: List[str],
    regime_violations: List[str],
    redact_unverified_rulings: bool = True,
) -> str:
    """Audita un bloque textual por leyes derogadas/extranjeras, mezcla de régimen y sentencias no verificadas."""
    if not text:
        return text
    updated = text
    low = updated.lower()

    for d in DEROGATED_LAWS_BLACKLIST:
        if d.lower() in low and d not in blocked_derogated:
            blocked_derogated.append(d)
    for f in FOREIGN_LAW_PATTERNS:
        if f.lower() in low and f not in blocked_foreign:
            blocked_foreign.append(f)

    if regimen_procesal == "COIP":
        for p in COIP_FORBIDDEN_COGEP_PATTERNS:
            if p.lower() in low and p not in regime_violations:
                regime_violations.append(p)
        for m in _COIP_STRICT_REGEX.finditer(updated):
            hit = m.group(0).strip()
            if hit not in regime_violations:
                regime_violations.append(hit)
    elif regimen_procesal in ("COGEP", "LOGJCC_CRE"):
        for m in _COGEP_FORBIDDEN_COIP_REGEX.finditer(updated):
            hit = m.group(0).strip()
            if hit not in regime_violations:
                regime_violations.append(hit)
        if regimen_procesal == "LOGJCC_CRE":
            for m in _LOGJCC_FORBIDDEN_COGEP_REGEX.finditer(updated):
                hit = m.group(0).strip()
                if hit not in regime_violations:
                    regime_violations.append(hit)

    for raw_cite in _extract_core_ruling_codes(updated):
        core_m = _CORE_RULING_CODE_RE.search(raw_cite)
        code_low = core_m.group(0).lower() if core_m else raw_cite.lower()
        is_verified = code_low in allowed_codes or any(code_low in ak for ak in allowed_codes)
        if is_verified:
            if raw_cite not in verified_rulings_used:
                verified_rulings_used.append(raw_cite)
        else:
            if raw_cite not in blocked_rulings:
                blocked_rulings.append(raw_cite)
            if redact_unverified_rulings:
                updated = updated.replace(
                    raw_cite,
                    "[CITA JURISPRUDENCIAL REMOVIDA POR NO CONSTAR EN VERIFIED_LEGAL_RESEARCH_BUNDLE]",
                )
    for bad_term, replacement in NON_EXISTENT_ECUADOR_PROCEDURAL_TERMS:
        if bad_term.lower() in updated.lower():
            if not re.search(rf"(?:no\s+existe|inexistente|prohibido).{{0,30}}{re.escape(bad_term)}", updated, re.IGNORECASE):
                updated = re.sub(re.escape(bad_term), replacement, updated, flags=re.IGNORECASE)
                tag = f"Término procesal inexistente en Ecuador bloqueado: '{bad_term}'"
                if tag not in regime_violations:
                    regime_violations.append(tag)

    return updated


class _DevilsAdvocateOutput(BaseModel):
    vulnerabilidades_y_blindaje: List[VulnerabilidadYBlindaje] = Field(default_factory=list, min_length=1)


class ComplianceGuard:
    """Filtro determinista anti-alucinaciones, vigencia normativa 2025/2026 y separación estricta de regímenes."""

    @staticmethod
    def validate_and_sanitize(
        strategy: StrategyPayload,
        bundle: VerifiedLegalResearchBundle,
        regimen_procesal: str = "COGEP",
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        ruling_index = {
            r.numero_sentencia.strip().lower(): r
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        }
        prec_index = {
            p.identificador.strip().lower(): p
            for p in (getattr(bundle, "precedentes_verificados", []) or [])
        }
        allowed_ruling_numbers = set(ruling_index.keys()) | set(prec_index.keys())
        allowed_codes = _allowed_ruling_code_set(bundle)

        blocked_derogated: List[str] = []
        blocked_foreign: List[str] = []
        blocked_rulings: List[str] = []
        verified_rulings_used: List[str] = []
        regime_violations: List[str] = []
        reformas_aplicadas: List[str] = []
        alertas_coherencia: List[str] = []

        # 1. Filtrar normativa citable contra blacklist y leyes extranjeras
        clean_norms: List[NormaCitable] = []
        for norma in strategy.normativa_citable:
            combined = f"{norma.cuerpo_normativo} {norma.articulo} {norma.aplicacion_al_caso}".lower()
            derogated_hit = next((d for d in DEROGATED_LAWS_BLACKLIST if d.lower() in combined), None)
            foreign_hit = next((f for f in FOREIGN_LAW_PATTERNS if f.lower() in combined), None)
            if derogated_hit:
                if derogated_hit not in blocked_derogated:
                    blocked_derogated.append(derogated_hit)
                continue
            if foreign_hit:
                if foreign_hit not in blocked_foreign:
                    blocked_foreign.append(foreign_hit)
                continue
            clean_norms.append(norma)

        # 2. Bloquear cualquier sentencia en `jurisprudencia_citable` que no provenga del bundle o esté en lista negra temática
        clean_rulings: List[JurisprudenciaCitable] = []
        for jur in strategy.jurisprudencia_citable:
            blocked_item, block_reason = is_blacklisted_ruling(
                jur.numero_sentencia,
                f"{jur.ratio_decidendi} {jur.aplicacion_estrategica} {jur.extracto_literal_verificado}",
                jur.url_oficial,
            )
            if blocked_item:
                if jur.numero_sentencia not in blocked_rulings:
                    blocked_rulings.append(jur.numero_sentencia)
                if block_reason not in alertas_coherencia:
                    alertas_coherencia.append(block_reason)
                continue
            key = jur.numero_sentencia.strip().lower()
            core_m = _CORE_RULING_CODE_RE.search(key)
            core_key = core_m.group(0) if core_m else key
            if key not in allowed_ruling_numbers and core_key not in allowed_codes:
                if jur.numero_sentencia not in blocked_rulings:
                    blocked_rulings.append(jur.numero_sentencia)
                continue
            if jur.numero_sentencia not in verified_rulings_used:
                verified_rulings_used.append(jur.numero_sentencia)
            matched = ruling_index.get(key) or next(
                (v for k, v in ruling_index.items() if core_key and core_key in k), None
            )
            matched_prec = prec_index.get(key) or next(
                (v for k, v in prec_index.items() if core_key and core_key in k), None
            )
            src = matched or matched_prec
            if src is not None:
                if not jur.url_oficial:
                    jur.url_oficial = getattr(src, "url_oficial", "") or getattr(src, "url_fuente", "") or ""
                if not jur.extracto_literal_verificado and getattr(src, "extracto_literal_verificado", ""):
                    jur.extracto_literal_verificado = src.extracto_literal_verificado
                if not jur.ubicacion_extracto and getattr(src, "ubicacion_extracto", ""):
                    jur.ubicacion_extracto = src.ubicacion_extracto
                if not jur.nivel_busqueda_origen and getattr(src, "nivel_busqueda_origen", None):
                    jur.nivel_busqueda_origen = src.nivel_busqueda_origen or ""
                if not jur.nivel_vinculacion and getattr(src, "nivel_vinculacion", None):
                    jur.nivel_vinculacion = src.nivel_vinculacion or ""
                if not jur.como_citar_en_escrito and getattr(src, "como_citar_en_escrito", ""):
                    jur.como_citar_en_escrito = src.como_citar_en_escrito
            clean_rulings.append(jur)

        # 3. Escanear y depurar TODOS los campos narrativos de StrategyPayload por sentencias no verificadas, errores de atribución normativa y mezcla de régimen
        def _clean_txt(val: str) -> str:
            step1 = audit_and_redact_text_block(
                val,
                allowed_codes=allowed_codes,
                regimen_procesal=regimen_procesal,
                blocked_derogated=blocked_derogated,
                blocked_foreign=blocked_foreign,
                blocked_rulings=blocked_rulings,
                verified_rulings_used=verified_rulings_used,
                regime_violations=regime_violations,
                redact_unverified_rulings=True,
            )
            step2, statute_warnings = sanitize_or_annotate_misattributions(
                step1, allowed_ruling_codes=allowed_codes
            )
            for sw in statute_warnings:
                if sw not in alertas_coherencia:
                    alertas_coherencia.append(sw)
            return step2

        def _clean_list(items: Iterable[str]) -> List[str]:
            return [_clean_txt(it) for it in items]

        strategy.resumen_estrategico = _clean_txt(strategy.resumen_estrategico)
        strategy.teoria_del_caso.factico = _clean_txt(strategy.teoria_del_caso.factico)
        strategy.teoria_del_caso.juridico = _clean_txt(strategy.teoria_del_caso.juridico)
        strategy.teoria_del_caso.probatorio = _clean_txt(strategy.teoria_del_caso.probatorio)

        if strategy.bloque_accionante:
            strategy.bloque_accionante.pretension_tecnica = _clean_txt(strategy.bloque_accionante.pretension_tecnica)
            strategy.bloque_accionante.medidas_cautelares_o_preventivas = _clean_list(
                strategy.bloque_accionante.medidas_cautelares_o_preventivas
            )
            strategy.bloque_accionante.mapa_riesgos_excepciones = _clean_list(
                strategy.bloque_accionante.mapa_riesgos_excepciones
            )
        if strategy.bloque_accionado:
            strategy.bloque_accionado.excepciones_previas = _clean_list(strategy.bloque_accionado.excepciones_previas)
            strategy.bloque_accionado.nulidades_procesales = _clean_list(strategy.bloque_accionado.nulidades_procesales)
            strategy.bloque_accionado.defensa_de_fondo = _clean_txt(strategy.bloque_accionado.defensa_de_fondo)
            strategy.bloque_accionado.ataque_prueba_motivacion = _clean_list(strategy.bloque_accionado.ataque_prueba_motivacion)
            strategy.bloque_accionado.neutralizacion_precedentes_adversos = _clean_list(
                strategy.bloque_accionado.neutralizacion_precedentes_adversos
            )
            strategy.bloque_accionado.reconvencion_o_salidas_alternativas = _clean_txt(
                strategy.bloque_accionado.reconvencion_o_salidas_alternativas
            )

        strategy.resolucion_antinomias.normas_o_derechos_en_colision = _clean_txt(
            strategy.resolucion_antinomias.normas_o_derechos_en_colision
        )
        strategy.resolucion_antinomias.criterio_art_425_cre = _clean_txt(
            strategy.resolucion_antinomias.criterio_art_425_cre
        )
        strategy.resolucion_antinomias.conclusion_aplicativa = _clean_txt(
            strategy.resolucion_antinomias.conclusion_aplicativa
        )
        strategy.estrategia_dual_planes.plan_a_estrategia_principal = _clean_txt(
            strategy.estrategia_dual_planes.plan_a_estrategia_principal
        )
        strategy.estrategia_dual_planes.plan_b_estrategia_subsidiaria = _clean_txt(
            strategy.estrategia_dual_planes.plan_b_estrategia_subsidiaria
        )
        strategy.estrategia_audiencia.puntos_alegato_apertura = _clean_list(
            strategy.estrategia_audiencia.puntos_alegato_apertura
        )
        strategy.estrategia_audiencia.preguntas_clave_contrainterrogatorio = _clean_list(
            strategy.estrategia_audiencia.preguntas_clave_contrainterrogatorio
        )
        strategy.estrategia_audiencia.puntos_alegato_cierre = _clean_list(
            strategy.estrategia_audiencia.puntos_alegato_cierre
        )
        for v in strategy.vulnerabilidades_y_blindaje:
            v.ataque_probable_contraparte_o_juez = _clean_txt(v.ataque_probable_contraparte_o_juez)
            v.como_blindarse_desde_ahora = _clean_txt(v.como_blindarse_desde_ahora)

        if strategy.evaluacion_realismo_y_alternativas:
            strategy.evaluacion_realismo_y_alternativas.diagnostico_realista = _clean_txt(
                strategy.evaluacion_realismo_y_alternativas.diagnostico_realista
            )
            for alt in strategy.evaluacion_realismo_y_alternativas.soluciones_alternativas:
                alt.titulo = _clean_txt(alt.titulo)
                alt.via_y_base_legal = _clean_txt(alt.via_y_base_legal)
                alt.resultado_esperado = _clean_txt(alt.resultado_esperado)
                alt.riesgos_o_condiciones = _clean_txt(alt.riesgos_o_condiciones)

        # 4. Exigir reflejo obligatorio de reformas 2025/2026 o modulaciones CCE detectadas en Capa 4A / Capa 13
        reforms = _extract_bundle_reforms_2025_2026(bundle)
        full_strategy_text = " ".join(
            [
                strategy.resumen_estrategico,
                strategy.teoria_del_caso.juridico,
                strategy.bloque_accionado.defensa_de_fondo if strategy.bloque_accionado else "",
                strategy.bloque_accionante.pretension_tecnica if strategy.bloque_accionante else "",
                " ".join(f"{n.cuerpo_normativo} {n.articulo} {n.aplicacion_al_caso}" for n in clean_norms),
            ]
        ).lower()
        _stop_kw = {"reforma", "vigente", "modulado", "modulada", "sentencia", "registro", "oficial", "ecuador", "sobre"}
        for ref_item in reforms:
            firma = ref_item["firma"]
            detalle = ref_item["detalle"]
            reformas_aplicadas.append(f"{firma}: {detalle}")
            tokens = [
                w.lower()
                for w in re.findall(r"[A-Za-z0-9/-]{4,}", ref_item["keywords"])
                if w.lower() not in _stop_kw
            ]
            has_year_req = [t for t in tokens if t in ("2025", "2026")]
            meaningful_hits = sum(1 for tok in tokens[:6] if tok in full_strategy_text)
            is_reflected = (
                meaningful_hits >= min(2, max(1, len(tokens)))
                and (not has_year_req or any(y in full_strategy_text for y in has_year_req))
            )
            if detalle and not is_reflected:
                strategy.teoria_del_caso.juridico = (
                    f"{strategy.teoria_del_caso.juridico}\n"
                    f"[ACTUALIZACIÓN NORMATIVA Y MODULACIÓN CCE VIGENTE - {firma}]: {detalle}"
                ).strip()
                alertas_coherencia.append(
                    f"Se inyectó actualización normativa/modulación vigente omitida: {firma}."
                )

        if blocked_rulings:
            alertas_coherencia.append(
                f"Bloqueadas {len(blocked_rulings)} cita(s) jurisprudencial(es) no verificadas en VerifiedLegalResearchBundle."
            )

        strategy.normativa_citable = clean_norms
        strategy.jurisprudencia_citable = clean_rulings

        report = ComplianceReport(
            cumple_ecuador_exclusivo=(
                len(blocked_derogated) == 0
                and len(blocked_foreign) == 0
                and len(regime_violations) == 0
                and len(blocked_rulings) == 0
            ),
            regimen_procesal=regimen_procesal,
            normas_derogadas_bloqueadas=blocked_derogated,
            normas_extranjeras_bloqueadas=blocked_foreign,
            sentencias_no_verificadas_bloqueadas=blocked_rulings,
            violaciones_regimen_procesal=regime_violations,
            sentencias_citadas_verificadas=verified_rulings_used,
            reformas_y_modulaciones_vigentes_aplicadas=reformas_aplicadas,
            alertas_coherencia=alertas_coherencia,
        )
        return strategy, report


class GeminiStrategicOpinionGenerator:
    """Motor de Capa 5: estrategia para casos difíciles, antinomias, Plan A/B, guion audiencia y Abogado del Diablo."""

    @property
    def settings(self):
        return get_settings()

    async def generate_strategy(
        self,
        materia_id: str,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        matter = get_matter_or_default(materia_id)

        if self.settings.use_live_llm:
            raw_strategy, model_used = await self._call_gemini_strategy(
                matter=matter,
                canton=canton,
                relato_hechos=relato_hechos,
                problema_juridico=problema_juridico,
                postura=postura,
                bundle=bundle,
                telemetry=telemetry,
                dossier_summary=dossier_summary,
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
        else:
            raw_strategy = self._deterministic_strategy(
                matter=matter,
                canton=canton,
                relato_hechos=relato_hechos,
                problema_juridico=problema_juridico,
                postura=postura,
                bundle=bundle,
                dossier_summary=dossier_summary,
            )
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = "deterministic_fallback"

        # Aduana de verificación determinista + LLM de artículos citados en normativa_citable
        if raw_strategy.normativa_citable:
            claims = [
                {
                    "cuerpo_legal": n.cuerpo_normativo,
                    "numero_articulo": n.articulo,
                    "afirmacion": n.aplicacion_al_caso,
                }
                for n in raw_strategy.normativa_citable
            ]
            audits, _ = await verify_and_audit_articles(
                None,
                claims,
                context_text=f"{problema_juridico}\n{relato_hechos[:600]}",
                telemetry=telemetry,
                use_live_llm=self.settings.use_live_llm,
                allow_live_tavily=False,
            )
            verified_norms: List[NormaCitable] = []
            for norm_item, aud in zip(raw_strategy.normativa_citable, audits):
                if aud.accion == "EXPULSAR":
                    continue
                if aud.accion == "REEMPLAZAR":
                    norm_item.cuerpo_normativo = aud.cuerpo_legal_corregido or norm_item.cuerpo_normativo
                    norm_item.articulo = aud.articulo_corregido or norm_item.articulo
                    norm_item.aplicacion_al_caso = aud.aplicacion_corregida or norm_item.aplicacion_al_caso
                verified_norms.append(norm_item)
            raw_strategy.normativa_citable = verified_norms

        # Pase crítico obligatorio del módulo "Abogado del Diablo"
        vulns = await self.devils_advocate_audit(
            strategy=raw_strategy,
            matter=matter,
            canton=canton,
            relato_hechos=relato_hechos,
            problema_juridico=problema_juridico,
            postura=postura,
            bundle=bundle,
            telemetry=telemetry,
            dossier_summary=dossier_summary,
        )
        if vulns:
            raw_strategy.vulnerabilidades_y_blindaje = vulns[:5]

        return ComplianceGuard.validate_and_sanitize(
            raw_strategy, bundle, regimen_procesal=matter.regimen_procesal
        )

    async def devils_advocate_audit(
        self,
        *,
        strategy: StrategyPayload,
        matter: LegalMatter,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> List[VulnerabilidadYBlindaje]:
        """Contra-auditoría adversarial adoptando rol del mejor abogado rival y el juez más estricto."""
        if self.settings.use_live_llm:
            sys_prompt = (
                "Eres simultáneamente el abogado litigante más agresivo de la contraparte y el juez más estricto del Ecuador. "
                "Tu misión es encontrar las 3 vulnerabilidades más peligrosas por las que podrían inadmitir, declarar caducado, "
                "archivar o hacer perder esta estrategia, indicando cómo blindarse desde hoy conforme al derecho ecuatoriano vigente. "
                "PROHIBIDO inventar sentencias fuera del paquete verificado ni mezclar COGEP en causas COIP."
            )
            allowed_sent = [
                r.numero_sentencia for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
            ]
            usr_prompt = f"""
AUDITA ESTA ESTRATEGIA Y BUSCA SUS 3 GRIEGAS MÁS PELIGROSAS:
- Materia: {matter.nombre} ({matter.regimen_procesal}) | Postura: {postura} | Cantón: {canton}
- Problema jurídico: {problema_juridico}
- Relato: {relato_hechos[:2000]}
- Expediente / documentos: {dossier_summary[:2500] or "Sin adjuntos"}
- Sentencias verificadas citables (NO inventes otras): {json.dumps(allowed_sent, ensure_ascii=False)}
- Resumen estrategia: {strategy.resumen_estrategico}
- Teoría del caso: {json.dumps(strategy.teoria_del_caso.model_dump(), ensure_ascii=False)}
- Plan A / B: {json.dumps(strategy.estrategia_dual_planes.model_dump(), ensure_ascii=False)}

Revisa en especial:
1) Inadmisibilidad por vía errónea / Art. 42 num. 1 y 4 LOGJCC si es constitucional-administrativo;
2) Caducidad/prescripción fatal (3 días Art. 644 COIP, 90 días Art. 306 COGEP, etc.);
3) Omisión de litisconsorcio necesario (comprador tercero, coherederos, cónyuge, o Procuraduría General del Estado Art. 6 LOPGE);
4) Pruebas ilícitas, sin orden judicial (celular/datos), o sin cadena de custodia (Arts. 76.4 CRE, 454.6 COIP, 193-202 COGEP).

Devuelve JSON con `vulnerabilidades_y_blindaje` (3 ítems con `ataque_probable_contraparte_o_juez`, `gravedad`: 'ALTA' o 'MEDIA', `como_blindarse_desde_ahora`).
"""
            parsed, _ = await generate_structured_with_gemini(
                stage="capa_5_devils_advocate",
                system_instruction=sys_prompt,
                prompt=usr_prompt,
                schema_cls=_DevilsAdvocateOutput,
                preferred_model=self.settings.GEMINI_FAST_HIGH_MODEL,
                telemetry=telemetry,
                thinking_level="high",
                use_flash_semaphore=True,
                max_output_tokens=16384,
            )
            return parsed.vulnerabilidades_y_blindaje

        return self._deterministic_devils_advocate(
            matter=matter,
            relato_hechos=relato_hechos,
            postura=postura,
            bundle=bundle,
            dossier_summary=dossier_summary,
        )

    def _deterministic_devils_advocate(
        self,
        *,
        matter: LegalMatter,
        relato_hechos: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        dossier_summary: str,
    ) -> List[VulnerabilidadYBlindaje]:
        low = f"{relato_hechos} {dossier_summary}".lower()
        items: List[VulnerabilidadYBlindaje] = []

        if matter.id in ("administrativo", "constitucional") or (
            "destitu" in low or "sumario" in low or "servidor" in low
        ):
            pjo_note = (
                " apoyándose en la Sentencia CCE No. 001-16-PJO-CC"
                if _bundle_has_ruling(bundle, "001-16-PJO-CC")
                else " conforme a la jurisprudencia vinculante de la Corte Constitucional sobre real vulneración de derechos"
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Improcedencia de la Acción de Protección (Art. 42 num. 1 y 4 LOGJCC): la entidad accionada y el juez alegarán que "
                        "se impugna un acto administrativo de mera legalidad (sumario/destitución) y que se pretende suplir la caducidad "
                        "de los 90 días contencioso-administrativos (Art. 306 num. 1 COGEP)."
                    ),
                    gravedad="ALTA",
                    como_blindarse_desde_ahora=(
                        f"Enfocar la litis exclusivamente en la violación directa al núcleo del derecho a la defensa y debido proceso "
                        f"(Art. 76.7 lit. a, b, c, h, l CRE) por ocultamiento o falta de notificación de pruebas de cargo{pjo_note}, "
                        "demostrando por qué el recurso contencioso caducado o lento es ineficaz para tutelar la dignidad y estabilidad actual."
                    ),
                )
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Nulidad procesal por omisión de notificación/citación a la Procuraduría General del Estado (Art. 6 LOPGE) o defecto "
                        "en la declaración juramentada del Art. 10 num. 6 LOGJCC."
                    ),
                    gravedad="ALTA",
                    como_blindarse_desde_ahora=(
                        "Incluir expresamente en el escrito inicial el casillero/correo institucional de la Procuraduría General del Estado (Art. 6 LOPGE), "
                        "el representante legal de la entidad pública y la declaración expresa bajo juramento exigida por el Art. 10.6 LOGJCC."
                    ),
                )
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Insuficiencia probatoria en Audiencia Pública si la entidad exhibe un acta parcial de notificación o alega que el sumariado no revisó el expediente físico."
                    ),
                    gravedad="MEDIA",
                    como_blindarse_desde_ahora=(
                        "Exigir inversión de carga de la prueba (Art. 16 LOGJCC) obligando a la entidad a remitir todo el expediente sumarial foliado "
                        "con razones de notificación y actas de entrega de pruebas de cargo; exhibir capturas/oficios de negativa de acceso."
                    ),
                )
            )
            return items

        if matter.id == "civil_sucesiones" and (
            "hereder" in low or "sucesi" in low or "poder" in low or "falsific" in low or "comprador" in low
        ):
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Excepción previa fatal de falta de litisconsorcio necesario pasivo (Art. 153 num. 3 y Art. 51 COGEP): si se demanda únicamente al "
                        "hermano vendedor omitiendo al tercero comprador y demás coherederos, el juez rechazará la nulidad de escritura por faltar legítimo contradictor."
                    ),
                    gravedad="ALTA",
                    como_blindarse_desde_ahora=(
                        "Integrar obligatoriamente en la demanda ordinaria (Art. 289 COGEP) al hermano vendedor, al tercero comprador adquirente cuyo título se "
                        "impugna y a los demás coherederos, citando además al Notario Público y solicitando inscripción de la demanda (Art. 146 COGEP)."
                    ),
                )
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Presunción de validez de escritura pública (fe pública notarial) y alegación de tercero adquirente de buena fe registral, "
                        "o dilación civil por prejudicialidad penal frente a la denuncia en Fiscalía."
                    ),
                    gravedad="ALTA",
                    como_blindarse_desde_ahora=(
                        "Solicitar desde la demanda civil acceso judicial / pericia grafotécnica y documentológica sobre el poder supuestamente falsificado "
                        "(Arts. 221-225 COGEP) sin depender únicamente del impulso fiscal, y probar ausencia de consentimiento del titular (inexistencia/nulidad absoluta Art. 1698 CC)."
                    ),
                )
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Posible excepción de prescripción extintiva o adquisitiva (Arts. 1292, 2411, 2415 CC) o defecto de legitimación activa si falta posesión efectiva o partidas."
                    ),
                    gravedad="MEDIA",
                    como_blindarse_desde_ahora=(
                        "Adjuntar como documentos habilitantes (Art. 143 COGEP) partidas íntegras de defunción/nacimiento, acta de posesión efectiva, certificado de gravámenes "
                        "del Registro de la Propiedad y escritura íntegra matriz."
                    ),
                )
            )
            return items

        if matter.regimen_procesal == "COIP":
            s106_ref = (
                " (reforzado con Sentencia CCE No. 106-20-IN/24)"
                if _bundle_has_ruling(bundle, "106-20-IN/24")
                else ""
            )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Inadmisibilidad automática por extemporaneidad si el escrito supera el término perentorio de 3 días hábiles del Art. 644 COIP "
                        "desde la entrega física/electrónica de la boleta."
                    ),
                    gravedad="ALTA",
                    como_blindarse_desde_ahora=(
                        "Radicar la impugnación de inmediato en SATJE adjuntando copia de la boleta con fecha/hora exacta de notificación y dejar asentada "
                        "cualquier discrepancia horaria en el parte policial."
                    ),
                )
            )
            if "celular" in low or "foto" in low or "orden judicial" in low:
                items.append(
                    VulnerabilidadYBlindaje(
                        ataque_probable_contraparte_o_juez=(
                            "Pretensión del agente de introducir fotografías del celular tomadas en el operativo para presumir transporte remunerado o pago en aplicación móvil."
                        ),
                        gravedad="ALTA",
                        como_blindarse_desde_ahora=(
                            "Exigir en audiencia única exclusión probatoria constitucional obligatoria (Art. 76 num. 4 CRE, Art. 66 num. 20-21 CRE y Arts. 454 num. 6 y 476 COIP) "
                            "porque toda extracción o revisión de contenido de un teléfono celular sin orden judicial previa es prueba ilícita carente de eficacia jurídica."
                        ),
                    )
                )
            else:
                items.append(
                    VulnerabilidadYBlindaje(
                        ataque_probable_contraparte_o_juez=(
                            "Presunción práctica del agente en audiencia única alegando traslado oneroso bajo Art. 386 COIP apoyado solo en su parte informativo."
                        ),
                        gravedad="ALTA",
                        como_blindarse_desde_ahora=(
                            "Invocar principio de carga estatal y duda razonable (Arts. 5.3, 5.4 y 453 COIP), interrogar al agente sobre ausencia de cobro de pasaje "
                            "y presentar al testigo/pasajero entrevistado junto con facturas directas de combustible/peajes (Art. 57 LOTTTSV)."
                        ),
                    )
                )
            items.append(
                VulnerabilidadYBlindaje(
                    ataque_probable_contraparte_o_juez=(
                        "Retención prolongada del vehículo en patio CRV con cobro de tasas de garaje pese a atipicidad de la infracción."
                    ),
                    gravedad="MEDIA",
                    como_blindarse_desde_ahora=(
                        f"Peticionar expresamente en el escrito inicial y en audiencia única el levantamiento inmediato de la retención vehicular y exoneración de "
                        f"tasas administrativas si se ratifica el estado de inocencia{s106_ref}."
                    ),
                )
            )
            return items

        # Default COGEP / general civil-laboral-familia
        items.append(
            VulnerabilidadYBlindaje(
                ataque_probable_contraparte_o_juez=(
                    "Excepciones previas dilatorias o insubsanables (Art. 153 COGEP: incompetencia, defecto formal del Art. 142/151, falta de legitimación o caducidad)."
                ),
                gravedad="ALTA",
                como_blindarse_desde_ahora=(
                    "Auditar domicilio para competencia territorial, cuantía exacta (Art. 144 COGEP) y documentos habilitantes completos (Art. 143 COGEP) antes del sorteo."
                ),
            )
        )
        items.append(
            VulnerabilidadYBlindaje(
                ataque_probable_contraparte_o_juez=(
                    "Inadmisibilidad probatoria en audiencia preliminar (Art. 160 COGEP) por falta de anuncio oportuno o copias simples sin certificación ni materialización (Art. 202 COGEP)."
                ),
                gravedad="ALTA",
                como_blindarse_desde_ahora=(
                    "Acompañar materialización notarial de mensajes/correos electrónicos, desglosar cada hecho que prueba cada anexo y solicitar acceso judicial oportuno."
                ),
            )
        )
        items.append(
            VulnerabilidadYBlindaje(
                ataque_probable_contraparte_o_juez=(
                    "Desestimación de pretensión o defensa principal por falta de prueba pericial o testimonial idónea que respalde el relato."
                ),
                gravedad="MEDIA",
                como_blindarse_desde_ahora=(
                    "Activar Plan B subsidiario debidamente fundamentado en la demanda/contestación para asegurar tutela judicial y evitar condena en costas."
                ),
            )
        )
        return items

    async def _call_gemini_strategy(
        self,
        matter: LegalMatter,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[StrategyPayload, str]:
        norms_json = [n.model_dump() for n in bundle.normativa_verificada]
        fav_json = [r.model_dump() for r in bundle.sentencias_favorables]
        adv_json = [r.model_dump() for r in bundle.sentencias_adversas_criticas]

        enfoque_postura = (
            matter.enfoque_accionante if postura == "ACCIONANTE" else matter.enfoque_accionado
        )

        if matter.regimen_procesal == "COIP":
            regimen_block = """
REGLAS PROCESALES ESTRICTAS DEL RÉGIMEN COIP (PENAL / TRÁNSITO):
- PROHIBIDO ABSOLUTAMENTE citar Art. 153 COGEP (excepciones previas), Art. 154 COGEP (reconvención), Art. 107 COGEP, Art. 142 COGEP, Art. 160 COGEP, Art. 202 COGEP o mediación civil.
- Si postura == "ACCIONADO", el cliente actúa como IMPUGNANTE / PRESUNTO CONTRAVENTOR / PROCESADO bajo principios penales-sancionatorios (Art. 76.2 y 76.3 CRE; Arts. 5.3, 5.4 y 25 COIP).
"""
        elif matter.regimen_procesal == "LOGJCC_CRE":
            regimen_block = """
REGLAS PROCESALES ESTRICTAS DEL RÉGIMEN CONSTITUCIONAL (LOGJCC / CRE):
- NO aplicar excepciones previas del Art. 153 COGEP ni reconvención del Art. 154 COGEP.
- Usar causales de procedencia (Art. 40 LOGJCC) e improcedencia (Art. 42 LOGJCC), carga probatoria del Art. 16 LOGJCC y reparación integral (Art. 18 LOGJCC).
"""
        else:
            regimen_block = f"""
REGLAS DEL RÉGIMEN PROCESAL ({matter.regimen_procesal}):
- {" | ".join(matter.prohibiciones_regimen)}
"""

        system_instruction = (
            "Eres un Abogado Litigante de Casación y Experto en Derecho Constitucional de la República del Ecuador. "
            "Construyes estrategias procesales profundas para casos difíciles y de alta complejidad, resolviendo antinomias bajo el Art. 425 CRE, "
            "diseñando Plan A (principal) y Plan B (subsidiario), y un guion táctico concreto de audiencia basado en documentos."
        )

        dossier_block = (
            "\nBÓVEDA DOCUMENTAL, FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE (CAPAS 8 Y 11):\n"
            f"{dossier_summary}\n"
            if dossier_summary.strip()
            else ""
        )

        anchors_block = format_statute_anchors_for_prompt(
            f"{problema_juridico} {relato_hechos[:1200]}", matter.id
        )

        prompt = f"""
Construye el dictamen estratégico completo para casos difíciles en postura: {postura}.
Materia: {matter.nombre} | Régimen Procesal: {matter.regimen_procesal} | Cantón: {canton}
Enfoque obligatorio para {postura}: {enfoque_postura}
Problema jurídico: {problema_juridico}
Relato fáctico íntegro:
{relato_hechos}
{dossier_block}
{regimen_block}

{anchors_block}

PAQUETE VERIFICADO (ÚNICAS SENTENCIAS CITABLES):
Normativa verificada: {json.dumps(norms_json, ensure_ascii=False)}
Sentencias favorables: {json.dumps(fav_json, ensure_ascii=False)}
Sentencias adversas críticas: {json.dumps(adv_json, ensure_ascii=False)}

REQUISITOS ADICIONALES PARA CASOS DIFÍCILES (OBLIGATORIO LLENAR):
1. `resolucion_antinomias`: analiza si hay colisión de derechos, laguna o antinomia normativa; aplica explícitamente criterios del **Art. 425 CRE** (jerarquía, competencia, especialidad, norma posterior) y el principio interpretativo correspondiente (*pro homine* Art. 417/426 CRE, *in dubio pro reo* Art. 5.3 COIP, *in dubio pro operario* Art. 326.3 CRE, interés superior del niño Art. 44 CRE, o proporcionalidad/ponderación Art. 3.2 LOGJCC).
2. `estrategia_dual_planes`: define `plan_a_estrategia_principal` (ataque o defensa primaria), `plan_b_estrategia_subsidiaria` (salida de respaldo si el juez rechaza el Plan A, ej. exclusión probatoria, prescripción, indemnización subsidiaria o atenuantes), y `supuesto_de_activacion_plan_b`.
3. `estrategia_audiencia`: define `tipo_audiencia`, `puntos_alegato_apertura`, al menos **3 `preguntas_clave_contrainterrogatorio`** quirúrgicas basadas en los documentos adjuntos/hechos, y `puntos_alegato_cierre`.
4. `evaluacion_realismo_y_alternativas`: evalúa con honestidad anti-complacencia si la ley o la jurisprudencia verificada garantizan el resultado total (`solucion_total_disponible_en_ley_o_jurisprudencia`: true/false, `nivel_expectativa_real`: `"COMPLETO"` | `"PARCIAL"` | `"LIMITADO_O_INVIABLE_DIRECTO"`). Si la norma no brinda la solución ideal, susténtala en sentencias reales del paquete; si ni la norma ni la jurisprudencia la otorgan, dilo con franqueza y propón `soluciones_alternativas` concretas aunque logren un resultado parcial o por etapas.
5. EXACTITUD ESTRICTA DE ARTÍCULOS Y PRECEDENTES: JAMÁS cambies la naturaleza de un artículo (ej. Art. 14 COGEP es Conflicto de Competencia y NO preclusión; términos/preclusión son Arts. 73, 75, 76, 77, 99, 151 inc. 4, 160, 164, 166, 169, 353 y 354 COGEP; celeridad es Art. 20 COFJ y NO Arts. 18-19 COFJ; Art. 332 COGEP regula el Procedimiento Sumario y NO medidas cautelares). PROHIBIDO emplear figuras inexistentes en Ecuador ('junta previa', 'juicio de amparo', 'acción de tutela', 'recurso de súplica' inaplicable). PROHIBIDO apelar en abstracto a "la jurisprudencia constitucional admite..." sin citar un número de sentencia incluido en el paquete verificado. PROHIBIDO citar 'Sentencia No. 2120-19-EP/21' (no existe) o atribuir la Sentencia No. 2120-19-JP/21 a pensiones alimenticias. En cada elemento de `jurisprudencia_citable`, indica el órgano exacto (CCE o CNJ), número exacto de sentencia, `ubicacion_extracto` exacta (párrafo/artículo/considerando) y copia `extracto_literal_verificado` intacto del paquete verificado.
6. RIGOR PROCESAL DE ALTO NIVEL (OBLIGATORIO):
   - Precisa SIEMPRE **incisos y numerales exactos** de cada artículo citado y su consecuencia procesal operativa (prohibido frases vacías sin regla concreta).
   - Distingue expresamente en `resumen_estrategico` y `teoria_del_caso`: (i) **qué efectos SÍ se ganan o consolidan** vs. (ii) **qué NO concede automáticamente la norma y qué riesgos/confusiones frecuentes en juzgados ecuatorianos** deben evitarse en audiencia.
   - Delimita la **viabilidad exacta de recursos** según la vía procesal (apelación con efecto suspensivo o no suspensivo, recurso de hecho, y si procede o NO procede recurso de casación conforme al Art. 266 COGEP o COIP).
7. Si postura == "ACCIONANTE", llena `bloque_accionante` y deja `bloque_accionado`: null (y viceversa).

Devuelve ÚNICAMENTE JSON válido conforme al esquema `StrategyPayload`.
"""
        return await generate_structured_with_gemini(
            stage="capa_5_estrategia",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=StrategyPayload,
            preferred_model=self.settings.GEMINI_PRIMARY_MODEL,
            telemetry=telemetry,
            thinking_level=self.settings.GEMINI_THINKING_LEVEL,
            deep_reasoning=True,
            max_output_tokens=self.settings.GEMINI_MAX_OUTPUT_TOKENS,
        )

    def _deterministic_strategy(
        self,
        matter: LegalMatter,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        dossier_summary: str = "",
    ) -> StrategyPayload:
        low_all = f"{relato_hechos} {problema_juridico} {dossier_summary}".lower()

        normativa_citable = [
            NormaCitable(
                cuerpo_normativo=n.cuerpo_normativo,
                articulo=n.articulo,
                aplicacion_al_caso=(
                    f"Sustento normativo vigente en {matter.nombre}: {n.contenido_verificado}"
                    + (f" [{n.reforma_detectada}]" if n.reforma_detectada else "")
                ),
                estado_vigencia=n.estado_vigencia,
                fuente_url=n.fuente_url,
            )
            for n in bundle.normativa_verificada
        ]

        jurisprudencia_citable = [
            JurisprudenciaCitable(
                organo=r.organo,
                numero_sentencia=r.numero_sentencia,
                clasificacion=r.clasificacion,
                ratio_decidendi=r.ratio_decidendi,
                aplicacion_estrategica=(
                    r.por_que_sirve_en_este_caso
                    or (
                        "Precedente de sustento directo para respaldar la postura procesal."
                        if r.clasificacion == "FAVORABLE"
                        else "Precedente que exige distinción fáctica (distinguishing) o refuerzo de estándar motivacional."
                    )
                ),
                url_oficial=r.url_oficial,
                nivel_busqueda_origen=r.nivel_busqueda_origen or "",
                nivel_vinculacion=r.nivel_vinculacion or "",
                extracto_literal_verificado=r.extracto_literal_verificado or "",
                ubicacion_extracto=r.ubicacion_extracto or "",
                como_citar_en_escrito=r.como_citar_en_escrito or "",
            )
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        ]

        doc_filenames = list(
            dict.fromkeys(
                re.findall(r"[\w.-]+\.(?:pdf|docx|jpg|jpeg|png|webp)", dossier_summary, re.IGNORECASE)
            )
        )
        doc_ref = ", ".join(doc_filenames[:3]) if doc_filenames else "los documentos e indicios del expediente"

        if matter.regimen_procesal == "COIP":
            probatorio_text = (
                "En el procedimiento expedito / penal del COIP (Arts. 453-455 y 644 COIP), la carga probatoria recae en el Estado/agente "
                "bajo presunción de inocencia (Art. 76.2 CRE y Art. 5.4 COIP). Se incorpora la prueba documental y testimonial admitida, "
                "impugnando cualquier prueba ilícita obtenida sin orden judicial (Art. 76.4 CRE y Art. 454.6 COIP)."
            )
        elif matter.regimen_procesal == "LOGJCC_CRE":
            probatorio_text = (
                "Carga probatoria constitucional conforme al Art. 16 de la LOGJCC: se presumen ciertos los hechos alegados por la persona accionante "
                "cuando la entidad pública accionada no demuestra lo contrario o no exhibe el expediente completo solicitado."
            )
        else:
            probatorio_text = (
                "Anuncio integral de prueba documental pública/privada, materialización de comunicaciones electrónicas (Art. 202 COGEP), "
                "prueba testimonial y pericial pertinente, útil y conducente conforme al Art. 160 del COGEP."
            )

        timeline_note = ""
        ataque_capa11: List[str] = []
        fortalezas_capa11: List[str] = []
        if "FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE" in dossier_summary:
            try:
                raw_json_part = dossier_summary.split("FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE DEL EXPEDIENTE (CAPA 11):\n", 1)[1].strip()
                parsed_c11 = json.loads(raw_json_part)
                eventos_c11 = parsed_c11.get("linea_tiempo_eventos") or []
                if eventos_c11:
                    timeline_note = " | Cronología verificada: " + "; ".join(
                        f"{ev.get('fecha_exacta', '')}: {ev.get('hecho_verificado', '')} ({ev.get('documento_respaldo', '')})"
                        for ev in eventos_c11[:6]
                    )
                analisis_c11 = parsed_c11.get("analisis_tecnico_documental") or {}
                fortalezas_capa11 = list(analisis_c11.get("fortalezas_probatorias") or [])
                ataque_capa11 = list(analisis_c11.get("vicios_y_contradicciones_contraparte") or []) + list(
                    analisis_c11.get("hoja_de_ataque_o_defensa_documental") or []
                )
            except Exception:
                pass

        if dossier_summary.strip():
            probatorio_text = f"{probatorio_text}\n\n[Bóveda Documental y Ficha Técnica]: {dossier_summary[:3500]}"

        teoria = TeoriaDelCaso(
            factico=f"Hechos íntegros suscitados en el cantón {canton}: {relato_hechos.strip()}{timeline_note}",
            juridico=(
                f"Análisis bajo el régimen procesal {matter.regimen_procesal} ({matter.nombre}) y {matter.normativa_principal[0]}, "
                f"resolviendo el problema jurídico: {problema_juridico}"
            ),
            probatorio=probatorio_text,
        )

        # --- Razonamiento de Antinomias (Art. 425 CRE), Plan A / Plan B y Guion de Audiencia ---
        if matter.id in ("administrativo", "constitucional") or (
            "destitu" in low_all or "sumario" in low_all or "servidor" in low_all
        ):
            antinomias = AntinomiaYColisionAnalisis(
                aplica_resolucion_antinomias=True,
                normas_o_derechos_en_colision=(
                    "Potestad disciplinaria sancionadora y caducidad procesal ordinaria (Art. 306 COGEP / LOSEP / COA) frente a "
                    "derecho constitucional a la defensa, debido proceso y seguridad jurídica (Arts. 76.7 y 82 CRE)."
                ),
                criterio_art_425_cre=(
                    "Jerarquía constitucional directa (Art. 425 y 426 CRE) y especialidad de las garantías jurisdiccionales (Art. 88 CRE): "
                    "las reglas procesales infraconstitucionales sobre plazos de caducidad ordinaria no restringen la tutela cuando existe "
                    "vulneración directa e inmediata de derechos fundamentales."
                ),
                principio_interpretativo_aplicable="Principio pro homine y aplicación directa de derechos fundamentales (Arts. 11.3, 11.5, 426 CRE y Art. 3.2 LOGJCC).",
                conclusion_aplicativa=(
                    "Prevalece la tutela constitucional de Acción de Protección si se acredita indefensión objetiva (omisión de notificación de pruebas de cargo), "
                    "superando el filtro de mera legalidad del Art. 42 num. 1 y 4 LOGJCC."
                ),
            )
            planes = PlanEstrategicoAlternativo(
                plan_a_estrategia_principal=(
                    "Acción de Protección (Art. 88 CRE) centrada en nulidad del acto de destitución por violación directa al derecho a la defensa "
                    "(Art. 76.7 lit. a, b, c, h, l CRE) al ocultar pruebas de cargo en sumario, solicitando restitución y pago de remuneraciones dejadas de percibir (Art. 18 LOGJCC)."
                ),
                plan_b_estrategia_subsidiaria=(
                    "Si el juez estima que existe controversia de legalidad o el acto queda firme, activar revisión de nulidad administrativa de pleno derecho "
                    "en sede administrativa (Art. 105 COA — imprescriptible/ampliada cuando existe indefensión) y reclamo de reparación o liquidación de haberes pendientes."
                ),
                supuesto_de_activacion_plan_b="Inadmisión o rechazo en primera instancia bajo causal del Art. 42 num. 1 o 4 LOGJCC (sin perjuicio de apelación Art. 24 LOGJCC).",
            )
            audiencia = GuionTacticoAudiencia(
                tipo_audiencia="Audiencia Pública de Acción de Protección (Art. 14 LOGJCC)",
                puntos_alegato_apertura=[
                    "Demostrar que no se discute la conveniencia del sumario sino la violación material al derecho a defenderse frente a pruebas de cargo no notificadas (Art. 76.7 CRE).",
                    "Justificar por qué el Art. 306 COGEP (90 días) no cubre ni torna adecuada la vía ordinaria ante una indefensión constitucional subsistente.",
                ],
                preguntas_clave_contrainterrogatorio=[
                    f"1. ¿Puede señalar la defensa institucional en qué folio exacto y fecha de {doc_ref} consta la razón de notificación al sumariado con las pruebas de cargo?",
                    "2. ¿Concedió la autoridad nominadora término probatorio efectivo tras incorporar dichas pruebas de cargo o resolvió directamente la destitución?",
                    "3. ¿Cómo justifica la resolución administrativa que el servidor haya podido contradecir evidencia documental cuyo contenido desconocía antes de la sanción (Art. 76.7.h CRE)?",
                ],
                puntos_alegato_cierre=[
                    "Solicitar aplicación de inversión de carga probatoria (Art. 16 LOGJCC) por falta de demostración de notificación válida y disponer reparación integral (Art. 18 LOGJCC).",
                ],
            )
        elif matter.id == "civil_sucesiones" and (
            "hereder" in low_all or "sucesi" in low_all or "poder" in low_all or "falsific" in low_all
        ):
            antinomias = AntinomiaYColisionAnalisis(
                aplica_resolucion_antinomias=True,
                normas_o_derechos_en_colision=(
                    "Principio de fe pública notarial y seguridad del tráfico registral del tercero adquirente frente a derecho constitucional a la propiedad "
                    "hereditaria (Art. 66.26 CRE), consentimiento inexistente por poder falso (Arts. 1461 y 1698 CC) y petición de herencia (Art. 1287 CC)."
                ),
                criterio_art_425_cre=(
                    "Jerarquía constitucional de protección a la propiedad legítima y tutela judicial efectiva (Arts. 66.26 y 75 CRE) concordada con "
                    "especialidad sustantiva del Código Civil sobre nulidad absoluta (Art. 1698 CC: falta absoluta de consentimiento no se sanea por inscripción)."
                ),
                principio_interpretativo_aplicable="Principio de verdad material, tutela de buena fe objetiva (Art. 1562 CC) y nulidad absoluta insanable ante falsificación.",
                conclusion_aplicativa=(
                    "Un poder falsificado jamás transfiere representación ni consentimiento del causante/heredero omitido; el contrato es absolutamente nulo (Art. 1698 CC) "
                    "siempre que se integre litisconsorcio necesario pasivo con el tercero comprador (Art. 51 COGEP)."
                ),
            )
            planes = PlanEstrategicoAlternativo(
                plan_a_estrategia_principal=(
                    "Demanda civil ordinaria acumulando Petición de Herencia (Art. 1287 CC) y Nulidad Absoluta de Escritura de Compraventa y Poder (Arts. 1698-1704 CC) "
                    "contra hermano vendedor y tercero comprador en litisconsorcio necesario (Art. 51 COGEP), junto con denuncia penal ante Fiscalía (Arts. 327-328 COIP)."
                ),
                plan_b_estrategia_subsidiaria=(
                    "Si el juez protege al tercero adquirente de buena fe registral onerosa, reclamar subsidiariamente restitución íntegra de la cuota hereditaria, "
                    "rendición de cuentas, frutos civiles e indemnización de daños y perjuicios contra el hermano enajenante (Art. 1291 CC) más reparación integral penal."
                ),
                supuesto_de_activacion_plan_b="El tercero comprador acredita buena fe exenta de culpa y título inscrito oneroso o se dificulta anular la transferencia registral.",
            )
            audiencia = GuionTacticoAudiencia(
                tipo_audiencia="Audiencia Preliminar y de Juicio Ordinario (Arts. 292-297 COGEP)",
                puntos_alegato_apertura=[
                    "Acreditar vocación hereditaria omitida del actor y falsedad material/ideológica del poder utilizado para enajenar el bien de la masa sucesoria.",
                    "Confirmar litisconsorcio necesario completo (coherederos y comprador tercero) y validez de inscripción preventiva de demanda (Art. 146 COGEP).",
                ],
                preguntas_clave_contrainterrogatorio=[
                    f"1. ¿En qué notaría, fecha y protocolo consta la supuesta comparecencia física del poderdante indicada en {doc_ref}, y qué registros biométricos respaldan la firma?",
                    "2. Al comprador tercero: ¿Verificó usted personalmente la vigencia e identidad del mandante o el certificado histórico de herederos antes de suscribir la escritura?",
                    "3. Al hermano vendedor: ¿A qué cuenta bancaria ingresó el precio pactado en la escritura y por qué no entregó ni reportó cuota alguna al coheredero actor?",
                ],
                puntos_alegato_cierre=[
                    "Declarar la nulidad absoluta por falta de consentimiento (Art. 1698 CC), restituir el bien a la masa hereditaria (Art. 1287 CC) o condenar restitución subsidiaria.",
                ],
            )
        elif matter.regimen_procesal == "COIP":
            antinomias = AntinomiaYColisionAnalisis(
                aplica_resolucion_antinomias=True,
                normas_o_derechos_en_colision=(
                    "Potestad administrativa-contravencional de control vial (Art. 386 COIP / LOTTTSV) frente a garantías penales constitucionales de tipicidad estricta "
                    "(Art. 76.3 CRE / Art. 25 COIP), presunción de inocencia (Art. 76.2 CRE / Art. 5.4 COIP) e inviolabilidad de datos/celular (Art. 66.20-21 y Art. 76.4 CRE)."
                ),
                criterio_art_425_cre=(
                    "Supremacía constitucional directa (Arts. 424-425 CRE) y principio de especialidad y estricta legalidad penal (Art. 25 COIP + Art. 57 LOTTTSV): "
                    "la infracción penal/contravencional jamás puede extenderse por analogía ni sustentarse en evidencia obtenida sin orden judicial."
                ),
                principio_interpretativo_aplicable="Principio constitucional in dubio pro reo / duda razonable a favor del procesado (Art. 76.5 CRE y Art. 5.3 COIP) y regla de exclusión (Art. 76.4 CRE).",
                conclusion_aplicativa=(
                    "Toda prueba extraída del teléfono celular sin orden judicial carece de eficacia jurídica (Art. 454.6 COIP), y sin contraprestación económica acreditada "
                    "la conducta sancionada bajo Art. 386 COIP deviene absolutamente atípica."
                ),
            )
            planes = PlanEstrategicoAlternativo(
                plan_a_estrategia_principal=(
                    "Ratificación inmediata del estado de inocencia por ATIPICIDAD estricta (Art. 25 COIP + Art. 57 LOTTTSV: ausencia de contraprestación económica/lucro) "
                    "y revocatoria íntegra de boleta, multa, reducción de puntos y retención vehicular."
                ),
                plan_b_estrategia_subsidiaria=(
                    "Subsidiariamente, solicitar exclusión constitucional de toda captura o fotografía tomada al celular sin orden judicial (Art. 76.4 CRE, Arts. 454.6 y 476 COIP) "
                    "y absolución por insuficiencia probatoria estatal e insalvable duda razonable (Arts. 5.3 y 5.4 COIP), más devolución vehicular sin recargos."
                ),
                supuesto_de_activacion_plan_b="El juzgador considera discutible el encuadre fáctico inicial y pasa a valorar los medios probatorios aportados por el agente.",
            )
            audiencia = GuionTacticoAudiencia(
                tipo_audiencia="Audiencia Única Oral en Procedimiento Contravencional Expedito (Art. 644 COIP)",
                puntos_alegato_apertura=[
                    "Presentación oportuna dentro del término fatal de 3 días (Art. 644 COIP) y atipicidad objetiva de transporte comercial (Art. 57 LOTTTSV).",
                    "Objeción previa de exclusión probatoria por violación al derecho a la intimidad y falta de orden judicial para revisar el teléfono móvil (Art. 76.4 CRE).",
                ],
                preguntas_clave_contrainterrogatorio=[
                    f"1. Señor agente: ¿Contaba usted con orden escrita de juez competente para fotografiar o revisar la pantalla del teléfono celular reflejado en {doc_ref}?",
                    "2. ¿Presenció usted de forma directa la entrega de dinero por concepto de tarifa de transporte, o la entrevista del pasajero señaló que no existió lucro ni pago?",
                    "3. ¿Por qué omitió consignar en el parte informativo las respuestas exculpatorias y comprobantes directos aportados en el sitio del operativo?",
                ],
                puntos_alegato_cierre=[
                    "Solicitar exclusión de prueba ilícita (Art. 454.6 COIP), ratificación de inocencia por atipicidad o duda razonable (Arts. 5.3 y 25 COIP) y devolución inmediata del vehículo.",
                ],
            )
        else:
            antinomias = AntinomiaYColisionAnalisis(
                aplica_resolucion_antinomias=False,
                normas_o_derechos_en_colision="Armonización ordinaria entre derechos contractuales/legales y garantías del debido proceso.",
                criterio_art_425_cre="Aplicación jerárquica CRE -> Tratados DD.HH. -> Leyes Orgánicas/Ordinarias (Art. 425 CRE).",
                principio_interpretativo_aplicable="Principio pro homine y tutela judicial efectiva (Art. 75 CRE); en laboral in dubio pro operario (Art. 326.3 CRE).",
                conclusion_aplicativa=f"Resolver conforme a la norma especial vigente en {matter.nombre} ({matter.regimen_procesal}).",
            )
            planes = PlanEstrategicoAlternativo(
                plan_a_estrategia_principal=f"Estrategia principal en calidad de {postura} respaldada por {matter.normativa_principal[0]}.",
                plan_b_estrategia_subsidiaria="Pretensión o defensa subsidiaria de liquidación justa / exclusión probatoria / acuerdo reparatorio.",
                supuesto_de_activacion_plan_b="Rechazo parcial o insuficiencia probatoria de un extremo de la pretensión o defensa principal.",
            )
            audiencia = GuionTacticoAudiencia(
                tipo_audiencia=f"Audiencia Única o Preliminar/Juicio ({matter.regimen_procesal})",
                puntos_alegato_apertura=[
                    f"Fijar objeto de la controversia conforme a los hechos verificados en {doc_ref}.",
                    "Destacar puntos no controvertidos y anunciar prueba conducente y útil (Art. 160 COGEP).",
                ],
                preguntas_clave_contrainterrogatorio=[
                    f"1. Con respecto a {doc_ref}: ¿Reconoce la autoría, fecha cierta y contenido integral del documento exhibido?",
                    "2. ¿Qué hecho concreto contradice las fechas y montos acreditados en los anexos adjuntos?",
                    "3. ¿Existió notificación o requerimiento previo válido conforme exige la ley vigente?",
                ],
                puntos_alegato_cierre=[
                    "Consolidar subsunción fáctica y normativa solicitando sentencia favorable y condena en costas si procede.",
                ],
            )

        bloque_accionante = None
        bloque_accionado = None

        cce_1158_clause = (
            "Sentencia CCE No. 1158-17-EP/21"
            if _bundle_has_ruling(bundle, "1158-17-EP/21")
            else "estándar constitucional de motivación suficiente"
        )
        pjo_clause = (
            "Sentencia CCE No. 001-16-PJO-CC"
            if _bundle_has_ruling(bundle, "001-16-PJO-CC")
            else "precedente constitucional vinculante sobre eficacia de vía"
        )

        if postura == "ACCIONANTE":
            resumen = (
                f"Estrategia ofensiva integral en calidad de ACCIONANTE bajo régimen {matter.regimen_procesal} en {matter.nombre} ({canton}). "
                f"Sustentada en {len(normativa_citable)} normas vigentes y {len(bundle.sentencias_favorables)} precedentes favorables verificados."
            )
            if matter.regimen_procesal == "COIP":
                medidas = [
                    "Solicitar medidas de protección o cautelares previstas en el COIP (Arts. 522, 558 COIP) según la naturaleza de la infracción.",
                    "Asegurar cadena de custodia y pericias de sustento (Arts. 456-459 COIP).",
                ]
                riesgos = [
                    "Riesgo de atipicidad objetiva o normativa si no se acreditan todos los elementos del tipo penal/contravencional (Art. 25 COIP).",
                    "Riesgo de ratificación de inocencia por insuficiencia probatoria más allá de duda razonable (Arts. 5.3 y 453 COIP).",
                ]
            elif matter.regimen_procesal == "LOGJCC_CRE":
                medidas = [
                    "Solicitar medidas cautelares constitucionales conjuntas (Art. 87 CRE / Art. 26 LOGJCC) para suspender de inmediato la vulneración.",
                ]
                riesgos = [
                    "Riesgo de alegación de improcedencia por asunto de mera legalidad (Art. 42 num. 1 y 4 LOGJCC): enfatizar la dimensión constitucional vulnerada.",
                ]
            else:
                medidas = [
                    "Evaluar inscripción de demanda (Art. 146 COGEP) y providencias preventivas (secuestro, retención o prohibición de enajenar) conforme a los Arts. 124-133 del COGEP.",
                ]
                riesgos = [
                    "Riesgo de excepción previa de incompetencia territorial, litisconsorcio incompleto o falta de legitimación (Art. 153 COGEP).",
                    "Riesgo de prescripción extintiva o caducidad: adjuntar constancia de fecha cierta.",
                ]
            bloque_accionante = BloqueAccionante(
                pretension_tecnica=(
                    f"Solicitar ante {matter.organos_competentes[0]} ({canton}) que se declare la procedencia de la pretensión "
                    f"conforme a {matter.normativa_principal[0]}, disponiendo la reparación o restitución integral correspondiente."
                    + (" Fortalezas probatorias: " + "; ".join(fortalezas_capa11[:3]) if fortalezas_capa11 else "")
                ),
                medidas_cautelares_o_preventivas=medidas,
                mapa_riesgos_excepciones=[*riesgos, *ataque_capa11[:3]],
            )
        else:
            if matter.regimen_procesal == "COIP":
                resumen = (
                    f"Estrategia de defensa técnica como IMPUGNANTE / PRESUNTO CONTRAVENTOR bajo régimen estricto del COIP en {matter.nombre} ({canton}). "
                    "Se articula sobre la ruptura de la tipicidad (Art. 25 COIP + Art. 57 LOTTTSV en Art. 386 COIP), exclusión de prueba ilícita (Art. 76.4 CRE), "
                    "presunción de inocencia y levantamiento de retención vehicular en procedimiento expedito del Art. 644 COIP."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Control de competencia del Juez de Contravenciones de Tránsito / Unidad Judicial Penal (Art. 402 y 644 COIP) y presentación oportuna dentro del término perentorio de 3 días.",
                        "Control de legalidad del operativo, boleta de citación y retención vehicular por ausencia de infracción flagrante típica.",
                    ],
                    nulidades_procesales=[
                        "Vulneración al principio de legalidad y tipicidad estricta (Art. 76.3 CRE y Art. 25 COIP) al subsumir un traslado sin contraprestación en contravención de transporte comercial.",
                        f"Falta de motivación fáctica y normativa de la boleta/parte policial (Art. 76.7.l CRE y {cce_1158_clause}) y eventual obtención de fotografías del celular sin orden judicial (Art. 76.4 CRE / Art. 454.6 COIP).",
                    ],
                    defensa_de_fondo=(
                        "ATIPICIDAD ABSOLUTA DE LA CONDUCTA (Art. 25 COIP): El tipo contravencional del Art. 386 inciso tercero num. 1 COIP exige la prestación de un servicio de transporte comercial "
                        "sin título habilitante, concepto cuya definición legal remite obligatoriamente al Art. 57 de la LOTTTSV: 'el que se presta a terceras personas a cambio de una contraprestación económica'. "
                        "Sin prueba lícita y suficiente de ánimo de lucro o tarifa cobrada al usuario, la conducta deviene atípica."
                    ),
                    ataque_prueba_motivacion=[
                        "Bajo presunción de inocencia (Art. 76.2 CRE, Art. 5.4 COIP) y duda a favor del procesado (Art. 5.3 COIP), corresponde al Estado/agente probar la actividad comercial onerosa.",
                        "Exigir exclusión de toda fotografía o captura extraída del celular del conductor sin orden judicial previa (Arts. 66.20-21, 76.4 CRE y Art. 454.6 COIP).",
                        "Contradecir el parte informativo utilizando entrevista al testigo/pasajero y comprobantes directos (Arts. 453-455 COIP).",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        "Distinguir (distinguishing) precedentes sobre fotorradares o transporte remunerado informal demostrando inexistencia de contraprestación económica (Art. 57 LOTTTSV).",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "En el procedimiento expedito contravencional del Art. 644 COIP NO caben reconvención ni mediación civil. "
                        "La pretensión procesal del impugnante es la ratificación del estado de inocencia, revocatoria de la boleta, "
                        "exoneración de multa y reducción de puntos, y la devolución inmediata del vehículo retenido."
                    ),
                )
            elif matter.regimen_procesal == "LOGJCC_CRE":
                resumen = (
                    f"Estrategia de defensa constitucional en calidad de ACCIONADO bajo régimen LOGJCC / CRE ({canton}). "
                    "Enfocada en demostrar inexistencia de vulneración de derechos constitucionales y causales de improcedencia del Art. 42 LOGJCC."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Causales de improcedencia de la acción de protección (Art. 42 num. 1, 3, 4 y 5 LOGJCC): asunto de mera legalidad y existencia de vía judicial ordinaria adecuada y eficaz.",
                    ],
                    nulidades_procesales=[
                        "Control de competencia territorial (Art. 7 LOGJCC) y citación válida a la entidad pública y Procuraduría General del Estado.",
                    ],
                    defensa_de_fondo=(
                        f"Demostrar que el acto impugnado cumple con la garantía de motivación (Art. 76.7.l CRE, {cce_1158_clause}) y no vulnera derechos constitucionales."
                        + (" Respaldo propio: " + "; ".join(fortalezas_capa11[:2]) if fortalezas_capa11 else "")
                    ),
                    ataque_prueba_motivacion=[
                        "Aportar expediente administrativo íntegro dentro del término probatorio del Art. 16 LOGJCC para desvirtuar la presunción de veracidad de los alegatos del accionante.",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        f"Distinguir la ratio decidendi de {pjo_clause} acreditando que el análisis fáctico confirma una cuestión estrictamente infraconstitucional.",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "En garantías jurisdiccionales de la LOGJCC no cabe reconvención; procede solicitar se declare sin lugar / improcedente la acción conforme al Art. 42 LOGJCC."
                    ),
                )
            else:
                resumen = (
                    f"Estrategia defensiva integral en calidad de ACCIONADO bajo régimen {matter.regimen_procesal} en {matter.nombre} ({canton}). "
                    "Prioriza excepciones previas aplicables, control de validez procesal, defensa de fondo y ataque probatorio."
                )
                bloque_accionado = BloqueAccionado(
                    excepciones_previas=[
                        "Incompetencia de la o del juzgador (Art. 153 num. 1 COGEP) o error en la vía procedimental.",
                        "Incapacidad o falta de legitimación en la causa / litisconsorcio incompleto (Art. 153 num. 3 COGEP).",
                        "Caducidad o prescripción de la acción si se superaron los términos legales aplicables.",
                    ],
                    nulidades_procesales=[
                        "Verificar solemnidades sustanciales comunes a todos los procesos (Art. 107 COGEP), en especial la citación legal.",
                        f"Controlar la garantía de motivación conforme al {cce_1158_clause}.",
                    ],
                    defensa_de_fondo=(
                        f"Negativa pura y simple de los fundamentos de hecho y derecho; el actor no acredita los presupuestos exigidos por {matter.normativa_principal[0]}."
                        + (" Respaldo propio: " + "; ".join(fortalezas_capa11[:2]) if fortalezas_capa11 else "")
                    ),
                    ataque_prueba_motivacion=[
                        "Impugnar documentos simples sin certificación ni materialización válida (Arts. 193-202 COGEP).",
                        "Objetar prueba impertinente, inútil o inconducente en audiencia (Art. 160 COGEP).",
                        *ataque_capa11[:4],
                    ],
                    neutralizacion_precedentes_adversos=[
                        "Aplicar distinción fáctica (distinguishing) demostrando que los hechos del caso difieren de la ratio decidendi invocada.",
                    ],
                    reconvencion_o_salidas_alternativas=(
                        "Evaluar reconvención conexa en la contestación (Art. 154 COGEP) o derivación a mediación (Art. 190 CRE) si la materia es transigible."
                    ),
                )

        if matter.id == "administrativo" or (
            any(k in low_all for k in ("destitucion", "destitución", "sumario administrativo", "95 dias", "95 días"))
            and matter.regimen_procesal in ("COA_COGEP", "LOGJCC_CRE")
        ):
            realismo = AlcanceYRealismoJuridico(
                solucion_total_disponible_en_ley_o_jurisprudencia=False,
                nivel_expectativa_real="PARCIAL",
                diagnostico_realista=(
                    "Riesgo real por caducidad de la vía ordinaria (90 días término del Art. 306 COGEP): si el acto administrativo "
                    "superó ese término, el Tribunal Contencioso Administrativo inadmitirá o declarará caducada la acción subjetiva. "
                    "La recuperación del cargo o reparación depende de acreditar vulneración constitucional directa al debido proceso "
                    "(Art. 76.7 CRE) dentro de Acción de Protección (Art. 40 LOGJCC) o vicios de nulidad absoluta en sede administrativa."
                ),
                soluciones_alternativas=[
                    SolucionAlternativaRealista(
                        titulo="Acción de Protección por indefensión grave en sumario administrativo",
                        via_y_base_legal="Art. 88 CRE + Arts. 40 y 42 num. 4 LOGJCC + citación PGE (Art. 6 LOPGE)",
                        resultado_esperado="Deja sin efecto el acto desde la vulneración de la defensa si se supera el filtro de mera legalidad.",
                        riesgos_o_condiciones="Si el juez constitucional califica el reclamo como mera legalidad (Art. 42.1/4 LOGJCC), rechazará la acción.",
                    ),
                    SolucionAlternativaRealista(
                        titulo="Recurso Extraordinario de Revisión en vía administrativa (COA)",
                        via_y_base_legal="Art. 232 Código Orgánico Administrativo (COA)",
                        resultado_esperado="Anulación administrativa ante causal taxativa superviniente aunque haya precluido el plazo ordinario.",
                    ),
                ],
            )
        elif matter.id == "civil_sucesiones" and any(k in low_all for k in ("heredero", "poder falsificado", "escritura")):
            realismo = AlcanceYRealismoJuridico(
                solucion_total_disponible_en_ley_o_jurisprudencia=False,
                nivel_expectativa_real="PARCIAL",
                diagnostico_realista=(
                    "Si el tercero comprador registró la transferencia de buena fe y a título oneroso, la recuperación material directa "
                    "del inmueble puede encontrar resistencia judicial aun probando la falsedad del poder."
                ),
                soluciones_alternativas=[
                    SolucionAlternativaRealista(
                        titulo="Plan A: Petición de herencia + Nulidad absoluta integrando litisconsorcio necesario",
                        via_y_base_legal="Arts. 1287 y 1698 CC + Art. 51 y Art. 289 COGEP",
                        resultado_esperado="Restitución jurídica del bien a la masa hereditaria si se desvirtúa la buena fe registral.",
                    ),
                    SolucionAlternativaRealista(
                        titulo="Plan B: Restitución económica equivalente + daños + reparación penal",
                        via_y_base_legal="Art. 1291 CC + Arts. 327-328 y 77-78 COIP",
                        resultado_esperado="Recuperación pecuniaria íntegra de la cuota hereditaria aunque no se recupere el bien en especie.",
                    ),
                ],
            )
        else:
            realismo = AlcanceYRealismoJuridico(
                solucion_total_disponible_en_ley_o_jurisprudencia=True,
                nivel_expectativa_real="COMPLETO",
                diagnostico_realista=(
                    f"La vía procesal seleccionada ({matter.regimen_procesal}) ofrece cobertura normativa directa sujeta "
                    "al cumplimiento estricto de los términos legales y respaldo probatorio."
                ),
            )

        return StrategyPayload(
            resumen_estrategico=resumen,
            teoria_del_caso=teoria,
            normativa_citable=normativa_citable,
            jurisprudencia_citable=jurisprudencia_citable,
            bloque_accionante=bloque_accionante,
            bloque_accionado=bloque_accionado,
            resolucion_antinomias=antinomias,
            estrategia_dual_planes=planes,
            estrategia_audiencia=audiencia,
            evaluacion_realismo_y_alternativas=realismo,
        )
