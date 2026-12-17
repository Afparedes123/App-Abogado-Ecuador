from __future__ import annotations

import asyncio
from datetime import datetime
import json
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import uuid

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.db.models import ConsultaRapida, NormativaCache, utc_now
from app.domain.legal_catalog import DEROGATED_LAWS_BLACKLIST, FOREIGN_LAW_PATTERNS
from app.domain.legal_codes_catalog import resolve_code_query
from app.domain.ruling_guards import format_court_full_name, is_blacklisted_ruling
from app.schemas.quick_consult import (
    AlcanceYLimitesReales,
    BaseLegalExacta,
    HojaRutaEstrategicaItem,
    MapaNormativoItem,
    PasoProcedimiento,
    QuickConsultRequest,
    QuickConsultResponse,
    TablaEscalasComparativa,
    TipoConsultaRapida,
)
from app.schemas.strategy import (
    AlcanceYRealismoJuridico,
    JurisprudenciaRefinamiento,
    SolucionAlternativaRealista,
)
from app.services.article_verifier import (
    audit_and_clean_ecuador_procedural_text,
    lookup_article_literal_text,
    verify_and_audit_articles,
)
from app.services.gemini_client import generate_structured_with_gemini
from app.services.search_client import ExternalSearchError, tavily_search_with_retry
from app.services.statute_guard import format_statute_anchors_for_prompt

logger = logging.getLogger(__name__)

QUICK_OFFICIAL_DOMAINS: Tuple[str, ...] = (
    "registroficial.gob.ec",
    "asambleanacional.gob.ec",
    "corteconstitucional.gob.ec",
    "funcionjudicial.gob.ec",
    "gob.ec",
)


class _CandidateArticleRef(BaseModel):
    cuerpo_legal: str = Field(description="Nombre o sigla del cuerpo legal ecuatoriano, ej. 'COGEP', 'COFJ', 'COIP'")
    numero_articulo: str = Field(description="Número exacto, ej. 'Art. 73', 'Art. 151 inc. 4', 'Art. 354 inc. 1'")


class _NormDetectionSchema(BaseModel):
    materia_detectada: str
    procedimiento_aplicable: str = Field(default="")
    figura_juridica_exacta: str = Field(default="")
    tipo_consulta: TipoConsultaRapida = "OTRO"
    regimenes_paralelos: List[str] = Field(default_factory=list)
    articulos_y_leyes: List[str] = Field(default_factory=list)
    articulos_candidatos: List[_CandidateArticleRef] = Field(
        default_factory=list,
        description="Hasta 10 artículos específicos (cuerpo_legal + numero_articulo) a verificar en texto literal antes de responder",
    )
    queries_tavily: List[str] = Field(
        default_factory=list,
        description="Máximo 2 consultas cortas para verificar reformas o sentencias oficiales en Ecuador",
    )


class _StructuredQuickAnswerSchema(BaseModel):
    materia_detectada: str
    tipo_consulta: TipoConsultaRapida
    nota_factica_preliminar: str = Field(default="")
    respuesta_directa: str
    mapa_normativo_exacto: List[MapaNormativoItem] = Field(default_factory=list)
    diagnostico_tecnico_procesal: str = Field(default="")
    alcance_y_limites_reales: Optional[AlcanceYLimitesReales] = None
    hoja_de_ruta_estrategica: List[HojaRutaEstrategicaItem] = Field(default_factory=list)
    regimenes_o_supuestos: List[str] = Field(default_factory=list)
    tabla_escalas_o_comparativa: Optional[TablaEscalasComparativa] = None
    procedimiento_paso_a_paso: List[PasoProcedimiento] = Field(default_factory=list)
    base_legal_exacta: List[BaseLegalExacta] = Field(default_factory=list)
    requisitos_y_plazos_clave: List[str] = Field(default_factory=list)
    alertas_practicas: List[str] = Field(default_factory=list)
    jurisprudencia_citada: List[JurisprudenciaRefinamiento] = Field(default_factory=list)
    evaluacion_realismo_y_alternativas: Optional[AlcanceYRealismoJuridico] = None
    alertas_exactitud_normativa: List[str] = Field(default_factory=list)


def _sanitize_ecuador_compliance(ans: _StructuredQuickAnswerSchema) -> _StructuredQuickAnswerSchema:
    """Filtro estricto anti-ley-extranjera, anti-leyes-derogadas, anti-términos-inexistentes, anti-sentencias-erróneas y StatuteGuard."""
    statute_warnings: List[str] = []

    clean_juris: List[JurisprudenciaRefinamiento] = []
    for j in ans.jurisprudencia_citada:
        blocked_j, block_msg = is_blacklisted_ruling(
            j.numero_sentencia,
            f"{j.criterio_aplicable} {j.extracto_literal_verificado} {ans.respuesta_directa[:300]}",
            j.url_fuente or "",
        )
        if blocked_j:
            if block_msg not in statute_warnings:
                statute_warnings.append(f"JURISPRUDENCIA_BLOQUEADA: {block_msg}")
            continue
        clean_juris.append(
            JurisprudenciaRefinamiento(
                organo=format_court_full_name(j.organo),
                numero_sentencia=j.numero_sentencia.strip(),
                fecha_sentencia=(j.fecha_sentencia or "").strip(),
                criterio_aplicable=j.criterio_aplicable,
                ubicacion_extracto=(j.ubicacion_extracto or "").strip() or "Cuerpo del fallo verificado",
                extracto_literal_verificado=(j.extracto_literal_verificado or "").strip(),
                como_citar_en_escrito=(j.como_citar_en_escrito or "").strip(),
                url_fuente=j.url_fuente,
            )
        )
    ans.jurisprudencia_citada = clean_juris

    allowed_ruling_codes = {j.numero_sentencia.strip() for j in ans.jurisprudencia_citada if j.numero_sentencia.strip()}

    def _clean_text(t: str) -> str:
        out = t or ""
        for bad in FOREIGN_LAW_PATTERNS:
            if bad.lower() in out.lower():
                out = out.replace(bad, "[referencia extranjera removida]")
        out, warns = audit_and_clean_ecuador_procedural_text(
            out, allowed_ruling_codes=allowed_ruling_codes or None
        )
        for w in warns:
            if w not in statute_warnings:
                statute_warnings.append(w)
        return out

    ans.nota_factica_preliminar = _clean_text(ans.nota_factica_preliminar)
    ans.respuesta_directa = _clean_text(ans.respuesta_directa)
    ans.diagnostico_tecnico_procesal = _clean_text(ans.diagnostico_tecnico_procesal)
    ans.regimenes_o_supuestos = [_clean_text(x) for x in ans.regimenes_o_supuestos]
    ans.requisitos_y_plazos_clave = [_clean_text(x) for x in ans.requisitos_y_plazos_clave]
    ans.alertas_practicas = [_clean_text(x) for x in ans.alertas_practicas]

    if ans.alcance_y_limites_reales:
        ans.alcance_y_limites_reales.que_si_produce_o_gana = [
            _clean_text(x) for x in ans.alcance_y_limites_reales.que_si_produce_o_gana
        ]
        ans.alcance_y_limites_reales.que_no_produce_y_riesgos = [
            _clean_text(x) for x in ans.alcance_y_limites_reales.que_no_produce_y_riesgos
        ]

    for step in ans.hoja_de_ruta_estrategica:
        step.fase = _clean_text(step.fase)
        step.titulo = _clean_text(step.titulo)
        step.actuaciones_concretas = [_clean_text(x) for x in step.actuaciones_concretas]
        step.fundamento_legal = _clean_text(step.fundamento_legal)
        step.limites_recursivos = _clean_text(step.limites_recursivos)

    for j in ans.jurisprudencia_citada:
        j.criterio_aplicable = _clean_text(j.criterio_aplicable)

    if ans.evaluacion_realismo_y_alternativas:
        ans.evaluacion_realismo_y_alternativas.diagnostico_realista = _clean_text(
            ans.evaluacion_realismo_y_alternativas.diagnostico_realista
        )
        for alt in ans.evaluacion_realismo_y_alternativas.soluciones_alternativas:
            alt.titulo = _clean_text(alt.titulo)
            alt.via_y_base_legal = _clean_text(alt.via_y_base_legal)
            alt.resultado_esperado = _clean_text(alt.resultado_esperado)
            alt.riesgos_o_condiciones = _clean_text(alt.riesgos_o_condiciones)

    clean_mapa: List[MapaNormativoItem] = []
    for m in ans.mapa_normativo_exacto:
        low_law = f"{m.cuerpo_legal} {m.articulos_exactos}".lower()
        if any(d.lower() in low_law for d in DEROGATED_LAWS_BLACKLIST):
            continue
        if any(f.lower() in low_law for f in FOREIGN_LAW_PATTERNS):
            continue
        m.eje_normativo = _clean_text(m.eje_normativo)
        m.aplicacion_exacta_al_caso = _clean_text(m.aplicacion_exacta_al_caso)
        resolved = resolve_code_query(m.slug_biblioteca or m.cuerpo_legal)
        m.slug_biblioteca = resolved.slug
        clean_mapa.append(m)
    ans.mapa_normativo_exacto = clean_mapa

    clean_base: List[BaseLegalExacta] = []
    for item in ans.base_legal_exacta:
        low_law = f"{item.cuerpo_legal} {item.numero_articulo}".lower()
        if any(d.lower() in low_law for d in DEROGATED_LAWS_BLACKLIST):
            continue
        if any(f.lower() in low_law for f in FOREIGN_LAW_PATTERNS):
            continue
        item.resumen_norma = _clean_text(item.resumen_norma)
        resolved = resolve_code_query(item.slug_biblioteca or item.cuerpo_legal)
        item.slug_biblioteca = resolved.slug
        clean_base.append(item)
    ans.base_legal_exacta = clean_base

    for w in statute_warnings:
        if w not in ans.alertas_exactitud_normativa:
            ans.alertas_exactitud_normativa.append(w)
    return ans


class QuickConsultService:
    """Motor de Consultas Jurídicas Rápidas (Capa 15) con verificación normativa en Ecuador."""

    def __init__(
        self,
        tavily_search_fn: Optional[Callable[[str, List[str], int], List[Dict[str, Any]]]] = None,
    ) -> None:
        self.settings = get_settings()
        self._custom_tavily_fn = tavily_search_fn

    def _query_local_norm_cache(
        self, db: Session, hints: Sequence[str]
    ) -> List[Dict[str, str]]:
        now = utc_now()
        rows = db.query(NormativaCache).filter(NormativaCache.expira_en > now).all()
        if not rows:
            return []
        hint_tokens = {
            tok.lower()
            for h in hints
            for tok in h.split()
            if len(tok) >= 3
        }
        matched: List[Dict[str, str]] = []
        for r in rows:
            blob = f"{r.cuerpo_normativo} {r.articulo} {r.materia_id}".lower()
            if not hint_tokens or any(t in blob for t in hint_tokens):
                matched.append(
                    {
                        "cuerpo_normativo": r.cuerpo_normativo,
                        "articulo": r.articulo,
                        "contenido": r.contenido_verificado[:500],
                        "estado_vigencia": r.estado_vigencia,
                        "fuente_url": r.fuente_url,
                    }
                )
            if len(matched) >= 4:
                break
        return matched

    def _tavily_quick_search(self, query: str) -> List[Dict[str, Any]]:
        if self._custom_tavily_fn is not None:
            return self._custom_tavily_fn(query, list(QUICK_OFFICIAL_DOMAINS), 3)
        if not self.settings.use_live_search:
            return []
        from app.services.search_client import tavily_search_sync_with_retry
        return tavily_search_sync_with_retry(
            stage="capa_15_consulta_rapida_tavily",
            query=query,
            include_domains=QUICK_OFFICIAL_DOMAINS,
            max_results=3,
        )

    async def _run_live_verification(
        self, queries: List[str]
    ) -> Tuple[List[Dict[str, str]], bool]:
        if not queries or (not self.settings.use_live_search and self._custom_tavily_fn is None):
            return [], False

        use_live_tavily = self._custom_tavily_fn is None and self.settings.use_live_search
        bounded_queries = queries[:2]

        async def _call_one(q: str) -> List[Dict[str, Any]]:
            if use_live_tavily:
                return await tavily_search_with_retry(
                    stage="capa_15_consulta_rapida_tavily",
                    query=q,
                    include_domains=QUICK_OFFICIAL_DOMAINS,
                    max_results=3,
                    timeout_seconds=min(10.0, self.settings.SEARCH_TIMEOUT_SECONDS),
                )
            return await asyncio.to_thread(self._tavily_quick_search, q)

        try:
            results = await asyncio.wait_for(
                asyncio.gather(*[_call_one(q) for q in bounded_queries], return_exceptions=True),
                timeout=max(10.0, self.settings.SEARCH_TIMEOUT_SECONDS),
            )
        except asyncio.TimeoutError as exc:
            if use_live_tavily:
                raise ExternalSearchError(
                    "Tiempo de espera agotado verificando normativa en el Registro Oficial (Tavily).",
                    stage="capa_15_consulta_rapida_tavily",
                    http_status=504,
                ) from exc
            return [], False

        evidence: List[Dict[str, str]] = []
        errors: List[ExternalSearchError] = []
        seen_urls = set()
        for res in results:
            if isinstance(res, Exception):
                err = (
                    res
                    if isinstance(res, ExternalSearchError)
                    else ExternalSearchError(str(res), stage="capa_15_consulta_rapida_tavily")
                )
                errors.append(err)
                continue
            if not isinstance(res, list):
                continue
            for item in res:
                u = str(item.get("url") or "").strip()
                if not u or u in seen_urls:
                    continue
                seen_urls.add(u)
                evidence.append(
                    {
                        "titulo": str(item.get("title") or "")[:140],
                        "url": u,
                        "extracto": str(item.get("content") or "")[:450],
                    }
                )

        if use_live_tavily and not evidence and errors and len(errors) == len(bounded_queries):
            raise errors[0]

        return evidence[:5], len(evidence) > 0

    def _deterministic_answer(
        self,
        pregunta: str,
        materia_opcional: Optional[str],
        parent_context: str,
        live_evidence: List[Dict[str, str]],
    ) -> _StructuredQuickAnswerSchema:
        """Motor determinístico para suite offline (LLM_PROVIDER=fallback) basado en derecho ecuatoriano vigente."""
        q_low = f"{pregunta} {parent_context}".lower()
        first_url = live_evidence[0]["url"] if live_evidence else None

        # Escenario 1: Conducir en estado de embriaguez (Art. 385 COIP)
        if any(k in q_low for k in ("embriaguez", "alcohol", "ebrio", "alcoholemia", "385 coip")):
            return _StructuredQuickAnswerSchema(
                materia_detectada="Tránsito y Penal (COIP)",
                tipo_consulta="SANCION_O_ESCALA",
                respuesta_directa=(
                    "Conducir en estado de embriaguez en el Ecuador constituye una contravención de tránsito sancionada "
                    "por el Art. 385 del COIP de forma progresiva según el nivel de alcohol por litro de sangre: multa en SBU, "
                    "reducción de puntos en la licencia, privación de libertad y retención del vehículo por 24 horas."
                ),
                regimenes_o_supuestos=[
                    "Vehículo particular: la escala inicia desde 0,3 gramos de alcohol por litro de sangre en tres tramos progresivos (Art. 385 num. 1, 2 y 3 COIP).",
                    "Transporte público, comercial o de carga: tolerancia casi cero; desde más de 0,1 gramos por litro de sangre se aplica multa de 2 SBU, pérdida de 30 puntos y 90 días de privación de libertad.",
                    "Si además existen personas lesionadas o fallecidas, deja de ser contravención y se juzga como delito culposo agravado (Arts. 376 o 379 COIP).",
                ],
                tabla_escalas_o_comparativa=TablaEscalasComparativa(
                    titulo="Escala de sanciones por conducción bajo efectos del alcohol (Art. 385 COIP)",
                    columnas=[
                        "Nivel de alcohol en sangre",
                        "Tipo de vehículo",
                        "Multa (SBU)",
                        "Puntos / Licencia",
                        "Privación de libertad",
                    ],
                    filas=[
                        ["0,3 a 0,8 g/L", "Particular", "1 SBU", "-5 puntos", "5 días"],
                        ["> 0,8 hasta 1,2 g/L", "Particular", "2 SBU", "-10 puntos", "15 días"],
                        ["> 1,2 g/L", "Particular", "3 SBU", "Suspensión 60 días", "30 días"],
                        ["> 0,1 g/L", "Transporte público, comercial o carga", "2 SBU", "-30 puntos", "90 días"],
                    ],
                ),
                procedimiento_paso_a_paso=[],
                base_legal_exacta=[
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico Integral Penal (COIP)",
                        slug_biblioteca="coip",
                        numero_articulo="Art. 385",
                        resumen_norma="Tipifica las escalas progresivas de contravención por conducir en estado de embriaguez y la regla agravada para transporte público/comercial (> 0,1 g/L).",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico Integral Penal (COIP)",
                        slug_biblioteca="coip",
                        numero_articulo="Art. 464",
                        resumen_norma="Regula la ingesta de alcohol, negativa a practicarse pruebas psicosomáticas/alcohotest (se aplica la sanción máxima de 3 SBU, 30 días y suspensión) y valoración probatoria.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                ],
                requisitos_y_plazos_clave=[
                    "Término de 3 días hábiles desde la citación para impugnar la boleta si existen vicios (Art. 644 COIP).",
                    "Retención vehicular por 24 horas como medida preventiva; el vehículo se devuelve al propietario tras cumplir el plazo y cancelar valores de patio/grúa si procede.",
                ],
                alertas_practicas=[
                    "Negarse a realizar la prueba de alcohotest o examen de sangre habilita presunción legal y conlleva la pena máxima de la escala (3 SBU, 30 días de prisión y suspensión de licencia por 60 días).",
                    "En transporte público/comercial o pesado el umbral punible baja drásticamente a > 0,1 g/L y acarrea pérdida directa de 30 puntos (licencia revocada por saldo 0).",
                ],
            )

        # Escenario 2: Docente falta más de 5 días sin justificativo (Público LOEI/LOSEP vs Privado Código del Trabajo)
        if any(k in q_low for k in ("docente", "profesor", "maestro")) and any(
            k in q_low for k in ("falta", "inasistencia", "abandono", "dias", "días", "justificativo")
        ):
            return _StructuredQuickAnswerSchema(
                materia_detectada="Laboral / Administrativo Disciplinario (LOEI, LOSEP y Código del Trabajo)",
                tipo_consulta="REGIMEN_DERECHOS",
                respuesta_directa=(
                    "Las consecuencias legales dependen estrictamente de si el docente pertenece al magisterio público o a "
                    "una institución educativa particular: en el sector público configura causal de destitución previo sumario "
                    "administrativo (LOEI / Art. 48 lit. b LOSEP por abandono injustificado > 3 días consecutivos), mientras "
                    "que en el sector privado faculta al empleador a solicitar visto bueno ante el Inspector del Trabajo (Art. 172 num. 1 Código del Trabajo)."
                ),
                regimenes_o_supuestos=[
                    "Docente del sector público / magisterio fiscal (LOEI y su Reglamento + Art. 48 lit. b LOSEP supletorio): el abandono injustificado del trabajo por tres (3) días laborables consecutivos o más en un mismo mes constituye falta grave sancionable con destitución, siempre previo sumario administrativo.",
                    "Docente de institución educativa particular / privada (Art. 172 num. 1 Código del Trabajo): las faltas repetidas e injustificadas de asistencia por más de tres (3) días consecutivos dentro de un período mensual de labor son causal de terminación del contrato laboral mediante visto bueno ante el Inspector del Trabajo.",
                ],
                tabla_escalas_o_comparativa=TablaEscalasComparativa(
                    titulo="Comparativa según régimen jurídico del docente por inasistencia injustificada > 5 días",
                    columnas=[
                        "Régimen aplicable",
                        "Umbral legal de abandono",
                        "Norma exacta",
                        "Sanción / Consecuencia",
                        "Procedimiento obligatorio",
                    ],
                    filas=[
                        [
                            "Docente público (Magisterio Fiscal)",
                            "Más de 3 días consecutivos",
                            "LOEI Arts. 132-133 y Art. 48 lit. b LOSEP",
                            "Destitución del cargo e inhabilidad temporal según LOSEP",
                            "Sumario administrativo ante Junta Distrital / Autoridad nominadora con derecho a la defensa",
                        ],
                        [
                            "Docente privado (Colegio / Escuela particular)",
                            "Más de 3 días consecutivos en el mes",
                            "Art. 172 num. 1 Código del Trabajo",
                            "Terminación unilateral sin indemnización por despido",
                            "Trámite de Visto Bueno ante el Inspector del Trabajo (Art. 621 CT)",
                        ],
                    ],
                ),
                procedimiento_paso_a_paso=[
                    PasoProcedimiento(
                        paso=1,
                        accion="Verificar registro de asistencia y notificar al docente para descargo o justificación médica/fuerza mayor (ej. certificado IESS validado).",
                        ante_quien="Rectorado / Talento Humano (público o privado)",
                        plazo_o_requisito="Documentar inasistencias exactas de los días consecutivos.",
                    ),
                    PasoProcedimiento(
                        paso=2,
                        accion="En sector público iniciar sumario administrativo conforme LOEI y LOSEP; en sector privado presentar petición de visto bueno.",
                        ante_quien="Junta Distrital de Resolución de Conflictos (LOEI) / Inspector del Trabajo (MDT)",
                        plazo_o_requisito="Art. 172 num. 1 CT exige actuar dentro del mes calendario (prescripción del Art. 636 lit. b CT en 1 mes).",
                    ),
                ],
                base_legal_exacta=[
                    BaseLegalExacta(
                        cuerpo_legal="Ley Orgánica de Educación Intercultural (LOEI)",
                        slug_biblioteca="loei",
                        numero_articulo="Arts. 132 y 133",
                        resumen_norma="Regula las prohibiciones, faltas disciplinarias docentes y el procedimiento sancionador de sumario administrativo en el magisterio público.",
                        estado_vigencia="REFORMADO",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Ley Orgánica del Servicio Público (LOSEP)",
                        slug_biblioteca="losep",
                        numero_articulo="Art. 48 lit. b",
                        resumen_norma="Establece como causal de destitución el abandono injustificado del trabajo por tres o más días laborables consecutivos.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Código del Trabajo",
                        slug_biblioteca="codigo-trabajo",
                        numero_articulo="Art. 172 num. 1",
                        resumen_norma="Faculta al empleador privado a dar por terminado el contrato previo visto bueno por faltas injustificadas de más de tres días consecutivos dentro de un período mensual.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                ],
                requisitos_y_plazos_clave=[
                    "Sector privado: el empleador tiene 1 mes desde ocurrida la falta para solicitar el visto bueno (Art. 636 lit. b Código del Trabajo), de lo contrario prescribe la causal.",
                    "Sector público: la acción disciplinaria exige respetar estrictamente el debido proceso y el sumario administrativo (Art. 76 CRE); nunca procede separación de facto sin resolución motivada.",
                ],
                alertas_practicas=[
                    "Tanto en el régimen público como en el privado, si el empleador despide directamente de palabra sin visto bueno ni sumario previo, el docente puede demandar despido intempestivo (Art. 188 CT) o acción de protección / contencioso administrativo.",
                ],
            )

        # Escenario 3: Devolución de vehículo retenido por accidente de tránsito
        if any(k in q_low for k in ("vehiculo", "vehículo", "carro", "moto", "auto")) and any(
            k in q_low for k in ("devolucion", "devolución", "liberacion", "liberación", "retenido", "accidente")
        ):
            return _StructuredQuickAnswerSchema(
                materia_detectada="Tránsito y Procesal Penal (COIP)",
                tipo_consulta="PROCEDIMIENTO_TRAMITE",
                respuesta_directa=(
                    "La devolución de un vehículo retenido por accidente de tránsito se tramita conforme al COIP ante el Fiscal de Tránsito "
                    "(si existen lesionados o fallecidos en etapa de investigación) o ante el Juez de Garantías Penales/Tránsito (si ya "
                    "se formuló imputación o es contravención solo daños materiales). Es indispensable que primero se practiquen las "
                    "pericias de reconocimiento técnico-mecánico y avalúo de daños y acreditar la propiedad."
                ),
                regimenes_o_supuestos=[
                    "Accidente con lesionados > 15 días de incapacidad o fallecidos (Delito de tránsito): conoce la Fiscalía de Tránsito en Investigación Previa o Instrucción Fiscal; el fiscal ordena las pericias y autoriza la entrega o se solicita al Juez de Tránsito.",
                    "Accidente solo daños materiales o contravención (ej. daños < 2 SBU o retención preventiva): conoce directamente el Juez de Unidades Judiciales de Tránsito / Contravenciones.",
                    "Si el propietario no coincide con quien consta en el parte policial (ej. compraventa pendiente o leasing), debe justificar legítimo dominio o poder especial.",
                ],
                tabla_escalas_o_comparativa=None,
                procedimiento_paso_a_paso=[
                    PasoProcedimiento(
                        paso=1,
                        accion="Comparecer formalmente en el expediente (NDD Fiscalía o causa SATJE) acreditando propiedad del automotor con matrícula original y certificado único vehicular (ANT) vigente.",
                        ante_quien="Fiscalía de Tránsito competente o Unidad Judicial de Tránsito",
                        plazo_o_requisito="Adjuntar cédula del propietario, matrícula, contrato de compraventa notariado si aún no se traspasa, y casillero judicial.",
                    ),
                    PasoProcedimiento(
                        paso=2,
                        accion="Solicitar e impulsar la práctica inmediata de las pericias obligatorias: reconocimiento del lugar, inspección ocular técnica, técnico-mecánica y avalúo de daños materiales.",
                        ante_quien="Fiscal de Tránsito / Peritos acreditados SIAT - OIAT - ANT",
                        plazo_o_requisito="Sin el informe pericial evacuado, el vehículo funge como evidencia y no procede su entrega (Arts. 444 y 471/511 COIP).",
                    ),
                    PasoProcedimiento(
                        paso=3,
                        accion="Una vez incorporados los informes periciales y verificado que no requiere permanecer retenido con fines probatorios o indemnizatorios, solicitar expresamente la orden de entrega / devolución del vehículo.",
                        ante_quien="Fiscalía de Tránsito (investigación previa) o Juez de Tránsito (si hay causa judicializada)",
                        plazo_o_requisito="Escrito patrocinado por abogado fundamentado en el derecho a la propiedad (Art. 66.26 CRE) y Arts. 471 y 474 COIP.",
                    ),
                    PasoProcedimiento(
                        paso=4,
                        accion="Retirar el oficio judicial o fiscal de devolución, liquidar tasas administrativas si aplican según responsabilidad y retirar el vehículo del patio de retención (CRV / patio autorizado).",
                        ante_quien="Centro de Retención Vehicular (AMT / CTE / Policía Nacional)",
                        plazo_o_requisito="Presentar oficio original firmado electrónicamente o con sello, cédula, matrícula y acta de entrega-recepción.",
                    ),
                ],
                base_legal_exacta=[
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico Integral Penal (COIP)",
                        slug_biblioteca="coip",
                        numero_articulo="Arts. 444, 471 y 474",
                        resumen_norma="Faculta al fiscal a disponer pericias e inspecciones sobre vehículos vinculados a presuntas infracciones y regula la devolución al legítimo propietario una vez practicadas las diligencias probatorias.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial (LOTTTSV)",
                        slug_biblioteca="lottstv",
                        numero_articulo="Art. 163 y normativa reglamentaria CRV",
                        resumen_norma="Regula el parte de tránsito como acto informativo sujeto a verificación judicial y la custodia en centros de retención vehicular.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Constitución de la República del Ecuador",
                        slug_biblioteca="cre",
                        numero_articulo="Art. 66 num. 26 y Art. 76",
                        resumen_norma="Garantiza el derecho a la propiedad y la proporcionalidad de medidas restrictivas sobre bienes particulares.",
                        estado_vigencia="MODULADO_CCE",
                        url_fuente=first_url,
                    ),
                ],
                requisitos_y_plazos_clave=[
                    "Matrícula original vigente y Certificado Único Vehicular (CUV) emitido por la ANT.",
                    "Informes periciales técnico-mecánico y de avalúo de daños debidamente agregados al expediente fiscal o judicial.",
                    "Si hubo sobreseimiento o ratificación de inocencia, exoneración de valores de garaje según normativa aplicable.",
                ],
                alertas_practicas=[
                    "Si el vehículo permanece en el patio sin impulso del propietario mientras las pericias demoran, se acumulan costos diarios de garaje/custodia; conviene impulsar el peritaje desde las primeras 48 horas.",
                    "En accidentes con daños graves donde no existe acuerdo reparatorio, el juez o fiscal puede mantener medidas cautelares reales si no se rinde caución suficiente.",
                ],
            )

        # Escenario 5: Alimentos / Prohibición de salida del país / Mediación (Art. Inn. 25 CONA vs Art. 332 & Arts. 124/131/133 COGEP)
        if any(
            k in q_low
            for k in (
                "prohibicion de salida",
                "prohibición de salida",
                "salida del pais",
                "salida del país",
                "arraigo",
            )
        ) and any(k in q_low for k in ("alimentos", "mediacion", "mediación", "cona", "pension", "pensión")):
            return _StructuredQuickAnswerSchema(
                materia_detectada="Familia, Mujer, Niñez y Adolescencia (CONA / COGEP)",
                tipo_consulta="PROCEDIMIENTO_TRAMITE",
                respuesta_directa=(
                    "SÍ es necesario iniciar un juicio judicial de alimentos para obtener la prohibición de salida del país "
                    "de forma eficaz (Art. Innumerado 25 del CONA); mediante MEDIACIÓN NO se puede decretar impedimento de salida. "
                    "El Art. 332 del COGEP regula el Procedimiento Sumario (alimentos en su num. 3), NO es norma cautelar; las providencias "
                    "preventivas civiles constan en los Arts. 124, 131 y 133 del COGEP con caducidad de 15 días si no se demanda lo principal."
                ),
                regimenes_o_supuestos=[
                    "Vía principal específica (Juicio Sumario de Alimentos + Primera Providencia): El Art. 332 num. 3 COGEP determina el procedimiento sumario y el Art. Innumerado 25 del CONA ordena decretar prohibición de salida sin notificación previa desde la primera providencia judicial.",
                    "Mediación (Art. 47 LAM y Art. 363 num. 3 COGEP): Genera un acta con calidad de título de ejecución, pero el mediador CARECE de potestad coercitiva migratoria; solo habilita ejecución ante juez si después hay incumplimiento.",
                    "Providencia preventiva civil de arraigo previo (Arts. 124, 131 y 133 COGEP): Figura general exigente de obligación exigible y sujeta a caducidad fatal de 15 días si no se propone la demanda principal; en alimentos suele rechazarse sin demanda de pensión previa.",
                ],
                tabla_escalas_o_comparativa=TablaEscalasComparativa(
                    titulo="Comparativa real para obtener Prohibición de Salida del País en Alimentos",
                    columnas=["Vía", "Base Legal Exacta", "¿Bloquea salida hoy?", "Limitación / Condición"],
                    filas=[
                        [
                            "Demanda Sumaria de Alimentos + Otrosí",
                            "Art. 332 num. 3 y Art. 146 COGEP + Art. Inn. 25 CONA",
                            "Sí, en primera providencia",
                            "Requiere calificar demanda (~3 a 5 días) y oficiar a Migración",
                        ],
                        [
                            "Centro de Mediación",
                            "Art. 47 LAM + Art. 363 num. 3 COGEP",
                            "No directamente",
                            "Mediador carece de imperium; solo ejecutable si luego incumple",
                        ],
                        [
                            "Providencia preventiva de Arraigo previo",
                            "Arts. 124, 131 y 133 COGEP",
                            "Excepcional / Alto riesgo de rechazo",
                            "Caduca en 15 días si no se demanda lo principal (Art. 133 COGEP)",
                        ],
                    ],
                ),
                procedimiento_paso_a_paso=[
                    PasoProcedimiento(
                        paso=1,
                        accion=(
                            "Presentar Demanda / Formulario Único de Alimentos (Art. 332 num. 3 COGEP) solicitando expresamente "
                            "en el otrosí la prohibición de salida del país sin notificación previa al amparo del Art. Innumerado 25 CONA."
                        ),
                        ante_quien="Unidad Judicial de Familia, Mujer, Niñez y Adolescencia",
                        plazo_o_requisito="Partida de nacimiento y datos de ubicación del demandado",
                    ),
                    PasoProcedimiento(
                        paso=2,
                        accion=(
                            "Impulsar la calificación (término referencial de hasta 5 días, Art. 146 COGEP) para que el juzgador "
                            "dicte la primera providencia ordenando el impedimento de salida y oficie a la Dirección Nacional de Migración."
                        ),
                        ante_quien="Juez de Familia / Subsecretaría de Migración",
                        plazo_o_requisito="Calificación de la demanda y envío del oficio judicial",
                    ),
                ],
                base_legal_exacta=[
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico de la Niñez y Adolescencia (CONA)",
                        slug_biblioteca="cona",
                        numero_articulo="Art. Innumerado 25",
                        resumen_norma="Ordena que en la primera providencia, a petición de parte y sin notificación previa, el juez decrete prohibición de ausentarse del país en juicios de alimentos.",
                        estado_vigencia="MODULADO_CCE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico General de Procesos (COGEP)",
                        slug_biblioteca="cogep",
                        numero_articulo="Art. 332 num. 3",
                        resumen_norma="Fija la vía del Procedimiento Sumario para las pretensiones de alimentos (NO regula medidas cautelares).",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Código Orgánico General de Procesos (COGEP)",
                        slug_biblioteca="cogep",
                        numero_articulo="Arts. 124, 131 y 133",
                        resumen_norma="Regula providencias preventivas, el arraigo del deudor y su caducidad fatal en 15 días si no se demanda lo principal.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                    BaseLegalExacta(
                        cuerpo_legal="Ley de Arbitraje y Mediación / COGEP",
                        slug_biblioteca="ley_arbitraje_mediacion",
                        numero_articulo="Art. 47 LAM / Art. 363 num. 3 COGEP",
                        resumen_norma="Atribuye al acta de mediación calidad de título de ejecución ante juez competente; el mediador carece de potestad coercitiva migratoria.",
                        estado_vigencia="VIGENTE",
                        url_fuente=first_url,
                    ),
                ],
                requisitos_y_plazos_clave=[
                    "El Art. 332 COGEP regula el Procedimiento Sumario; la medida de prohibición de salida nace del Art. Innumerado 25 CONA.",
                    "Las providencias preventivas (Arts. 124 y 131 COGEP) caducan en 15 días si no se presenta la demanda principal (Art. 133 COGEP).",
                    "Calificación de demanda sumaria: hasta 5 días referenciales (Art. 146 COGEP).",
                ],
                alertas_practicas=[
                    "No acudas a mediación esperando que el centro oficie a Migración: legalmente el mediador carece de imperium coercitivo (Art. 66.14 CRE y Art. 47 LAM).",
                    "Si el demandado planea viajar de inmediato, presenta la demanda de alimentos hoy mismo y no confíes en una cautelar autónoma sin demanda.",
                ],
                jurisprudencia_citada=[
                    JurisprudenciaRefinamiento(
                        organo="Corte Nacional de Justicia del Ecuador",
                        numero_sentencia="Absolución de Consulta Presidencia CNJ — Oficio Circular No. 00603-SP-CNJ-2018 (24-04-2018)",
                        fecha_sentencia="2018-04-24",
                        criterio_aplicable="La prohibición de salida del país del Art. Innumerado 25 CONA puede decretarse desde la calificación de la demanda hasta antes de la audiencia única.",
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
                        criterio_aplicable="Modulación constitucional sobre proporcionalidad y alcances de las medidas coercitivas en alimentos (solo obligados principales).",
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
                evaluacion_realismo_y_alternativas=AlcanceYRealismoJuridico(
                    solucion_total_disponible_en_ley_o_jurisprudencia=False,
                    nivel_expectativa_real="PARCIAL",
                    diagnostico_realista=(
                        "Ni la ley ni la jurisprudencia permiten impedir la salida del país dentro de una mediación ni mantener un "
                        "bloqueo migratorio indefinido sin demanda judicial de alimentos."
                    ),
                    soluciones_alternativas=[
                        SolucionAlternativaRealista(
                            titulo="Demanda sumaria de alimentos inmediata + Art. Inn. 25 CONA",
                            via_y_base_legal="Art. 332 num. 3 COGEP + Art. Inn. 25 CONA",
                            resultado_esperado="Bloqueo migratorio en la primera providencia judicial al calificar la demanda.",
                            riesgos_o_condiciones="Requiere judicializar (no es vía meramente consensual).",
                        ),
                        SolucionAlternativaRealista(
                            titulo="Mediación rápida para título + Ejecución posterior ante incumplimiento",
                            via_y_base_legal="Art. 47 LAM + Art. 363 num. 3 COGEP",
                            resultado_esperado="Fija pensión ágilmente, aunque NO genera prohibición de salida inmediata.",
                            riesgos_o_condiciones="Resultado parcial: solo habilita arraigo/apremio judicial si incumple pagos.",
                        ),
                    ],
                ),
            )

        # Escenario general determinista para otras consultas en modo offline
        resolved_mat = resolve_code_query(materia_opcional or "Constitución de la República del Ecuador")
        return _StructuredQuickAnswerSchema(
            materia_detectada=materia_opcional or "Derecho Ecuatoriano Vigente",
            tipo_consulta="OTRO",
            respuesta_directa=(
                f"Conforme al ordenamiento jurídico ecuatoriano vigente, la consulta sobre '{pregunta[:120]}' "
                "debe analizarse verificando la norma sustantiva aplicable al régimen específico, los plazos de caducidad "
                "o prescripción y las garantías del debido proceso del Art. 76 de la Constitución."
            ),
            regimenes_o_supuestos=[
                "Verificar previamente si la relación jurídica pertenece al ámbito civil/mercantil (COGEP), administrativo (COA), laboral (Código del Trabajo / LOSEP) o penal/tránsito (COIP)."
            ],
            base_legal_exacta=[
                BaseLegalExacta(
                    cuerpo_legal=resolved_mat.nombre_oficial,
                    slug_biblioteca=resolved_mat.slug,
                    numero_articulo="Art. 76 CRE / Norma aplicable",
                    resumen_norma="Consagra las garantías básicas del debido proceso, legalidad y tutela judicial efectiva en el Ecuador.",
                    estado_vigencia="VIGENTE",
                    url_fuente=first_url,
                )
            ],
            requisitos_y_plazos_clave=[
                "Revisar cómputo exacto de términos en días hábiles o plazos en días calendario según el código procesal aplicable.",
            ],
            alertas_practicas=[
                "No confundir regímenes procesales ni invocar normativa derogada.",
            ],
        )

    async def _audit_and_sync_articles(
        self,
        db: Session,
        structured: _StructuredQuickAnswerSchema,
        context_text: str,
        telemetry: CaseTelemetry,
        *,
        use_live_llm: bool,
        allow_live_tavily: bool,
    ) -> int:
        """
        Pasa todos los artículos citados en `mapa_normativo_exacto` y `base_legal_exacta` por
        `article_verifier.verify_and_audit_articles`, expulsa/reemplaza errores y sincroniza ambos bloques.
        """
        claims: List[Dict[str, str]] = []
        source_refs: List[Tuple[str, int]] = []

        for idx, item in enumerate(structured.mapa_normativo_exacto):
            claims.append(
                {
                    "cuerpo_legal": item.cuerpo_legal,
                    "slug_biblioteca": item.slug_biblioteca,
                    "numero_articulo": item.articulos_exactos,
                    "afirmacion": f"{item.eje_normativo}: {item.aplicacion_exacta_al_caso}",
                }
            )
            source_refs.append(("mapa", idx))

        for idx, item in enumerate(structured.base_legal_exacta):
            claims.append(
                {
                    "cuerpo_legal": item.cuerpo_legal,
                    "slug_biblioteca": item.slug_biblioteca,
                    "numero_articulo": item.numero_articulo,
                    "afirmacion": item.resumen_norma,
                }
            )
            source_refs.append(("base", idx))

        if not claims:
            return 0

        audits, audit_warnings = await verify_and_audit_articles(
            db,
            claims,
            context_text=context_text,
            telemetry=telemetry,
            use_live_llm=use_live_llm,
            allow_live_tavily=allow_live_tavily,
            tavily_fn=self._custom_tavily_fn,
            max_tavily_lookups=3,
        )

        new_mapa: List[MapaNormativoItem] = []
        new_base: List[BaseLegalExacta] = []
        verified_count = 0

        for (kind, idx), audit in zip(source_refs, audits):
            if audit.accion == "EXPULSAR":
                continue

            is_verified = audit.verificacion_literal != "NO_VERIFICADO_EN_PDF"
            if is_verified:
                verified_count += 1

            if kind == "mapa":
                orig = structured.mapa_normativo_exacto[idx]
                if audit.accion == "REEMPLAZAR":
                    orig.cuerpo_legal = audit.cuerpo_legal_corregido or orig.cuerpo_legal
                    orig.slug_biblioteca = audit.slug_corregido or orig.slug_biblioteca
                    orig.articulos_exactos = audit.articulo_corregido or orig.articulos_exactos
                    orig.aplicacion_exacta_al_caso = audit.aplicacion_corregida or orig.aplicacion_exacta_al_caso
                orig.verificacion_literal = audit.verificacion_literal
                if audit.texto_literal_real and not orig.extracto_verificado:
                    orig.extracto_verificado = audit.texto_literal_real[:420]
                if audit.url_fuente and not orig.url_fuente:
                    orig.url_fuente = audit.url_fuente
                new_mapa.append(orig)
            else:
                orig_b = structured.base_legal_exacta[idx]
                if audit.accion == "REEMPLAZAR":
                    orig_b.cuerpo_legal = audit.cuerpo_legal_corregido or orig_b.cuerpo_legal
                    orig_b.slug_biblioteca = audit.slug_corregido or orig_b.slug_biblioteca
                    orig_b.numero_articulo = audit.articulo_corregido or orig_b.numero_articulo
                    orig_b.resumen_norma = audit.aplicacion_corregida or orig_b.resumen_norma
                orig_b.verificacion_literal = audit.verificacion_literal
                if audit.texto_literal_real and not orig_b.extracto_verificado:
                    orig_b.extracto_verificado = audit.texto_literal_real[:420]
                if audit.url_fuente and not orig_b.url_fuente:
                    orig_b.url_fuente = audit.url_fuente
                new_base.append(orig_b)

        # Sincronizar `base_legal_exacta` con los ejes verificados de `mapa_normativo_exacto` sin duplicados
        seen_base_keys = {
            f"{b.slug_biblioteca.lower()}::{b.numero_articulo.lower().strip()}" for b in new_base
        }
        for m in new_mapa:
            key = f"{m.slug_biblioteca.lower()}::{m.articulos_exactos.lower().strip()}"
            if key not in seen_base_keys:
                seen_base_keys.add(key)
                new_base.append(
                    BaseLegalExacta(
                        cuerpo_legal=m.cuerpo_legal,
                        slug_biblioteca=m.slug_biblioteca,
                        numero_articulo=m.articulos_exactos,
                        resumen_norma=f"{m.eje_normativo}: {m.aplicacion_exacta_al_caso}",
                        estado_vigencia=m.estado_vigencia,
                        verificacion_literal=m.verificacion_literal,
                        extracto_verificado=m.extracto_verificado,
                        url_fuente=m.url_fuente,
                    )
                )

        # Y si `mapa_normativo_exacto` vino vacío (ej. modo offline determinista), poblarlo desde `base_legal_exacta`
        if not new_mapa and new_base:
            for b in new_base:
                new_mapa.append(
                    MapaNormativoItem(
                        eje_normativo=b.cuerpo_legal,
                        cuerpo_legal=b.cuerpo_legal,
                        slug_biblioteca=b.slug_biblioteca,
                        articulos_exactos=b.numero_articulo,
                        aplicacion_exacta_al_caso=b.resumen_norma,
                        extracto_verificado=b.extracto_verificado,
                        estado_vigencia=b.estado_vigencia,
                        verificacion_literal=b.verificacion_literal,
                        url_fuente=b.url_fuente,
                    )
                )

        structured.mapa_normativo_exacto = new_mapa
        structured.base_legal_exacta = new_base
        for w in audit_warnings:
            if w not in structured.alertas_exactitud_normativa:
                structured.alertas_exactitud_normativa.append(w)

        return verified_count

    async def ask(
        self,
        db: Session,
        payload: QuickConsultRequest,
    ) -> QuickConsultResponse:
        t0 = time.perf_counter()
        self.settings = get_settings()
        telemetry = CaseTelemetry()

        parent_context = ""
        if payload.parent_id:
            parent_row = (
                db.query(ConsultaRapida)
                .filter(ConsultaRapida.id == payload.parent_id)
                .first()
            )
            if parent_row:
                try:
                    prev_ans = json.loads(parent_row.respuesta_json)
                    parent_context = (
                        f"CONSULTA ANTERIOR EN EL HILO: {parent_row.pregunta}\n"
                        f"RESPUESTA ANTERIOR: {prev_ans.get('respuesta_directa', '')}\n"
                        f"BASE LEGAL PREVIA: {json.dumps(prev_ans.get('base_legal_exacta', []), ensure_ascii=False)[:1000]}"
                    )
                except Exception:
                    parent_context = f"CONSULTA ANTERIOR EN EL HILO: {parent_row.pregunta}"

        current_year = datetime.now().year
        prev_year = current_year - 1
        today_str = datetime.now().strftime("%Y-%m-%d")
        use_live_llm = self.settings.use_live_llm
        primary_model_used = ""
        primary_thinking_used = ""

        if not use_live_llm:
            # Modo determinístico offline (tests) con soporte opcional de Tavily si se inyectó
            live_evidence, verificado_vivo = await self._run_live_verification(
                [f"{payload.pregunta[:90]} Ecuador ley vigente {current_year} {prev_year}"]
            )
            structured = self._deterministic_answer(
                pregunta=payload.pregunta,
                materia_opcional=payload.materia_opcional,
                parent_context=parent_context,
                live_evidence=live_evidence,
            )
            primary_model_used = "deterministic-fallback"
            primary_thinking_used = "none"
        else:
            # --- FASE 1: Planificación determinista rápida + Recuperación Literal Real (ahorra cuota diaria Gemini 4) ---
            from app.services.statute_guard import get_relevant_statute_anchors

            matched_anchors = get_relevant_statute_anchors(
                f"{payload.pregunta} {parent_context[:600]}",
                payload.materia_opcional or "",
                max_anchors=10,
                include_pdf_snippets=False,
            )
            detected_candidates: List[_CandidateArticleRef] = [
                _CandidateArticleRef(
                    cuerpo_legal=a["codigo"],
                    numero_articulo=a["articulo"],
                )
                for a in matched_anchors
            ]
            # Extraer menciones explícitas a artículos de la pregunta (ej. "Art. 354", "Art. 151")
            import re as _re_plan

            q_low_plan = payload.pregunta.lower()
            default_code = (
                "COGEP"
                if any(k in q_low_plan for k in ("cogep", "ejecutivo", "sumario", "ordinario", "preclusi", "traslado", "monitorio"))
                else ("COIP" if any(k in q_low_plan for k in ("coip", "penal", "transito", "tránsito", "contravenci", "fiscal")) else "CRE")
            )
            for m_art in _re_plan.finditer(r"\bart(?:[ií]culos?|\.)?\s*(\d{1,4})\b", payload.pregunta, _re_plan.IGNORECASE):
                detected_candidates.append(
                    _CandidateArticleRef(cuerpo_legal=default_code, numero_articulo=f"Art. {m_art.group(1)}")
                )

            detected = _NormDetectionSchema(
                materia_detectada=payload.materia_opcional or "Derecho Ecuatoriano Vigente",
                procedimiento_aplicable=default_code,
                figura_juridica_exacta=payload.pregunta[:140],
                tipo_consulta="PROCEDIMIENTO_TRAMITE",
                regimenes_paralelos=[],
                articulos_y_leyes=[f"{c.cuerpo_legal} {c.numero_articulo}" for c in detected_candidates[:6]] or [default_code],
                articulos_candidatos=detected_candidates[:10],
                queries_tavily=[
                    f"{default_code} {payload.pregunta[:85]} Ecuador Registro Oficial {current_year} OR {prev_year}",
                ],
            )

            cached_norms = self._query_local_norm_cache(
                db, [*detected.articulos_y_leyes, payload.pregunta]
            )

            queries_to_run: List[str] = []
            for q in (detected.queries_tavily or [])[:2]:
                q_clean = q.strip()
                if not q_clean:
                    continue
                if str(current_year) not in q_clean and str(prev_year) not in q_clean:
                    q_clean = f"{q_clean} {current_year} OR {prev_year}"
                queries_to_run.append(q_clean)
            if not queries_to_run and detected.articulos_y_leyes:
                queries_to_run = [
                    f"{detected.articulos_y_leyes[0]} Ecuador reforma vigente Registro Oficial {current_year} OR {prev_year}"
                ]

            # Ejecutar en paralelo: Tavily radar 2025/2026 + recuperación literal de artículos candidatos (PDF/Cache/Anclas)
            async def _fetch_candidate_literals() -> List[Dict[str, str]]:
                cands = (detected.articulos_candidatos or [])[:10]
                if not cands:
                    return []
                lookups = await asyncio.gather(
                    *[
                        lookup_article_literal_text(
                            db,
                            c.cuerpo_legal,
                            c.numero_articulo,
                            allow_live_tavily=False,
                        )
                        for c in cands
                    ],
                    return_exceptions=True,
                )
                out: List[Dict[str, str]] = []
                for lkp in lookups:
                    if isinstance(lkp, Exception):
                        continue
                    if lkp.texto_literal:
                        out.append(
                            {
                                "cuerpo_legal": lkp.cuerpo_legal,
                                "slug_biblioteca": lkp.slug_biblioteca,
                                "articulo": lkp.numero_articulo,
                                "verificacion": lkp.verificacion_literal,
                                "texto_literal": lkp.texto_literal[:750],
                                "url_fuente": lkp.url_fuente,
                            }
                        )
                return out

            (live_evidence, verificado_vivo), literal_articles = await asyncio.gather(
                self._run_live_verification(queries_to_run),
                _fetch_candidate_literals(),
            )

            # --- FASE 2: Razonamiento Jurídico Profundo (Estándar Litigante de 4 Páginas en Gemini 4 HIGH/XHIGH) ---
            anchors_block = format_statute_anchors_for_prompt(
                f"{payload.pregunta} {detected.procedimiento_aplicable} {detected.figura_juridica_exacta} {parent_context[:600]}",
                payload.materia_opcional or "",
                max_anchors=14,
            )
            answer_sys = (
                f"FECHA ACTUAL DEL SISTEMA: {today_str} (Año {current_year}). "
                "Eres un Abogado Litigante Senior de Casación y Procesalista Ecuatoriano de élite. "
                "NO entregues resúmenes genéricos ni respuestas superficiales de 2 líneas: entrega un dictamen procesal "
                "exhaustivo, quirúrgico, estructurado y accionable (estándar informe litigante de alto nivel).\n\n"
                "REGLAS INQUEBRANTABLES DE EXACTITUD NORMATIVA Y CALIDAD:\n"
                "1. PROHIBIDO INVENTAR O EQUIVOCAR ARTÍCULOS: Cita únicamente artículos con inciso y numeral exactos cuyo contenido "
                "real coincida con el texto vigente del Ecuador. Errores terminantemente PROHIBIDOS:\n"
                "   - JAMÁS citar Art. 14 COGEP para preclusión (Art. 14 COGEP es Conflicto de Competencia; preclusión y términos "
                "perentorios/improrrogables son Arts. 73, 75, 76 y 77 COGEP; cosa juzgada/firmeza Art. 99 COGEP; traslado y nueva prueba "
                "Art. 151 inc. 4 y Art. 354 inc. 1 COGEP; oportunidad/preclusión probatoria Arts. 160, 164 y 166 COGEP; carga de la prueba "
                "Art. 169 COGEP; excepciones taxativas del ejecutivo Art. 353 COGEP).\n"
                "   - JAMÁS atribuir celeridad o preclusión a Arts. 18 o 19 COFJ (Art. 18 = Sistema-medio; Art. 19 = Principio dispositivo, "
                "inmediación y concentración; Celeridad es Art. 20 COFJ).\n"
                "   - JAMÁS citar Art. 332 COGEP como norma de medidas cautelares (regula Procedimiento Sumario).\n"
                "   - JAMÁS usar figuras procesales inexistentes o extranjeras: PROHIBIDO 'junta previa', 'juicio de amparo', "
                "'acción de tutela', 'Ley de Enjuiciamiento Civil', 'Código de Procedimiento Civil' como vigente, 'recurso de súplica' "
                "(cuando no aplica). En COGEP rige 'audiencia preliminar' (ordinario) o 'audiencia única' en dos fases (sumario/ejecutivo/monitorio).\n"
                "2. CERO FRASES VACÍAS: Prohibido escribir relleno tipo 'garantiza la tutela judicial efectiva como pilar de la seguridad "
                "jurídica' sin explicar la REGLA OPERATIVA EXACTA (artículo, inciso, numeral, término en días hábiles/calendario y "
                "consecuencia procesal concreta).\n"
                "3. SECCIONES OBLIGATORIAS DE ALTA PROFUNDIDAD:\n"
                "   a) `nota_factica_preliminar`: delimita los supuestos procesales exactos (ej. quién dejó vencer el término, vía procesal, "
                "      escenarios alternativos si un dato podría cambiar la conclusión).\n"
                "   b) `respuesta_directa`: tesis jurídica categórica, matizada y completa que responde el fondo y anticipa los límites reales.\n"
                "   c) `mapa_normativo_exacto`: lista estructurada por eje normativo (`eje_normativo`, `cuerpo_legal`, `slug_biblioteca`, "
                "      `articulos_exactos` con inciso/numeral, `aplicacion_exacta_al_caso`, `extracto_verificado`, `estado_vigencia`, `url_fuente`).\n"
                "   d) `diagnostico_tecnico_procesal`: análisis dogmático y práctico extenso de puntos críticos, confusiones frecuentes en "
                "      unidades judiciales del Ecuador, cómputo exacto de términos/plazos (Arts. 73-77 COGEP, Art. 644 COIP, etc.) y relación "
                "      entre norma especial y supletoria.\n"
                "   e) `alcance_y_limites_reales`: OBLIGATORIO contrastar `que_si_produce_o_gana` (ventajas consolidadas concretas) frente a "
                "      `que_no_produce_y_riesgos` (qué NO concede la norma automáticamente y qué errores fatales evitar en audiencia, ej. que "
                "      la preclusión del traslado NO implica allanamiento ni releva de la carga de la prueba del Art. 169 COGEP ni elimina "
                "      la contradicción oral en audiencia).\n"
                "   f) `hoja_de_ruta_estrategica`: pasos tácticos divididos por fase (`Actuación Escrita Previa`, `Audiencia — Primera Fase`, "
                "      `Audiencia — Segunda Fase`, `Límites Recursivos`), indicando expresamente si procede apelación (y su efecto) y si procede "
                "      o NO procede casación (ej. Art. 266 COGEP en ejecutivo).\n"
                "   g) `tabla_escalas_o_comparativa` y `procedimiento_paso_a_paso` cuando la consulta involucre sanciones, escalas o trámites.\n"
                "   h) `base_legal_exacta` con `slug_biblioteca` estándar en minúsculas (`cogep`, `coip`, `cofj`, `codigo-trabajo`, `losep`, "
                "      `loei`, `lottstv`, `cre`, `codigo-civil`, `cona`, `coa`, `logjcc`).\n"
                "4. JURISPRUDENCIA VERIFICADA: PROHIBIDO invocar jurisprudencia en abstracto o inventar números de fallo (PROHIBIDO 2120-19-EP/21). "
                "Solo incluye en `jurisprudencia_citada` sentencias concretas con número real, órgano completo, ubicación exacta y extracto verificado."
            )
            answer_prompt = (
                f"PREGUNTA DEL ABOGADO:\n{payload.pregunta}\n\n"
                f"DIAGNÓSTICO DE FASE 1:\n"
                f"- Materia detectada: {detected.materia_detectada}\n"
                f"- Procedimiento aplicable: {detected.procedimiento_aplicable}\n"
                f"- Figura jurídica exacta: {detected.figura_juridica_exacta}\n"
                f"- Tipo de consulta: {detected.tipo_consulta}\n"
                f"- Regímenes paralelos: {json.dumps(detected.regimenes_paralelos, ensure_ascii=False)}\n\n"
                f"{anchors_block}\n\n"
                f"TEXTOS LITERALES RECUPERADOS DE NORMATIVA OFICIAL:\n"
                f"{json.dumps(literal_articles, ensure_ascii=False)}\n\n"
                f"NORMAS EN CACHÉ LOCAL:\n{json.dumps(cached_norms, ensure_ascii=False)}\n\n"
                f"EVIDENCIA OFICIAL EN VIVO ({prev_year}-{current_year}):\n"
                f"{json.dumps(live_evidence, ensure_ascii=False)}\n\n"
                f"{parent_context}"
            )
            structured, primary_model_used = await generate_structured_with_gemini(
                stage="capa_15_phase2_deep_answer",
                system_instruction=answer_sys,
                prompt=answer_prompt,
                schema_cls=_StructuredQuickAnswerSchema,
                preferred_model=self.settings.GEMINI_PRIMARY_MODEL,
                telemetry=telemetry,
                thinking_level=self.settings.GEMINI_THINKING_LEVEL,
                deep_reasoning=True,
                use_flash_semaphore=False,
                timeout_seconds=max(90.0, self.settings.GEMINI_TIMEOUT_SECONDS),
                max_output_tokens=self.settings.GEMINI_MAX_OUTPUT_TOKENS,
            )
            primary_thinking_used = telemetry.thinking_level_used or self.settings.GEMINI_THINKING_LEVEL

        # Aduana obligatoria: Verificador determinista + LLM de correspondencia real de artículos antes de responder
        verified_articles_count = await self._audit_and_sync_articles(
            db,
            structured,
            context_text=f"{payload.pregunta}\n{structured.respuesta_directa[:600]}",
            telemetry=telemetry,
            use_live_llm=use_live_llm,
            allow_live_tavily=use_live_llm and self.settings.use_live_search,
        )

        structured = _sanitize_ecuador_compliance(structured)
        latencia_ms = int((time.perf_counter() - t0) * 1000)
        consult_id = str(uuid.uuid4())
        now = utc_now()

        response_obj = QuickConsultResponse(
            id=consult_id,
            parent_id=payload.parent_id,
            pregunta=payload.pregunta.strip(),
            materia_detectada=structured.materia_detectada,
            tipo_consulta=structured.tipo_consulta,
            nota_factica_preliminar=structured.nota_factica_preliminar,
            respuesta_directa=structured.respuesta_directa,
            mapa_normativo_exacto=structured.mapa_normativo_exacto,
            diagnostico_tecnico_procesal=structured.diagnostico_tecnico_procesal,
            alcance_y_limites_reales=structured.alcance_y_limites_reales,
            hoja_de_ruta_estrategica=structured.hoja_de_ruta_estrategica,
            regimenes_o_supuestos=structured.regimenes_o_supuestos,
            tabla_escalas_o_comparativa=structured.tabla_escalas_o_comparativa,
            procedimiento_paso_a_paso=structured.procedimiento_paso_a_paso,
            base_legal_exacta=structured.base_legal_exacta,
            requisitos_y_plazos_clave=structured.requisitos_y_plazos_clave,
            alertas_practicas=structured.alertas_practicas,
            jurisprudencia_citada=structured.jurisprudencia_citada,
            evaluacion_realismo_y_alternativas=structured.evaluacion_realismo_y_alternativas,
            alertas_exactitud_normativa=structured.alertas_exactitud_normativa,
            verificado_en_vivo=verificado_vivo,
            modelo_usado=primary_model_used or telemetry.model_used,
            thinking_level_usado=primary_thinking_used or telemetry.thinking_level_used,
            articulos_verificados_count=verified_articles_count,
            latencia_ms=latencia_ms,
            created_at=now.isoformat(),
        )

        row = ConsultaRapida(
            id=consult_id,
            parent_id=payload.parent_id,
            pregunta=payload.pregunta.strip(),
            materia_detectada=structured.materia_detectada,
            tipo_consulta=structured.tipo_consulta,
            respuesta_json=response_obj.model_dump_json(),
            verificado_en_vivo=verificado_vivo,
            latencia_ms=latencia_ms,
            created_at=now,
        )
        db.add(row)
        db.commit()

        return response_obj
