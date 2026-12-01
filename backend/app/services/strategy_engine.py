import json
from typing import List, Tuple
import httpx

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    DEROGATED_LAWS_BLACKLIST,
    FOREIGN_LAW_PATTERNS,
    get_matter_or_default,
)
from app.schemas.strategy import (
    BloqueAccionado,
    BloqueAccionante,
    ComplianceReport,
    JurisprudenciaCitable,
    NormaCitable,
    PosturaLitigio,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)


class ComplianceGuard:
    """Filtro anti-alucinaciones: bloquea sentencias no verificadas y leyes derogadas/extranjeras."""

    @staticmethod
    def validate_and_sanitize(
        strategy: StrategyPayload,
        bundle: VerifiedLegalResearchBundle,
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        allowed_ruling_numbers = {
            r.numero_sentencia.strip().lower()
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        }

        blocked_derogated: List[str] = []
        blocked_foreign: List[str] = []
        blocked_rulings: List[str] = []

        # 1. Filtrar normativa citable contra blacklist y leyes extranjeras
        clean_norms: List[NormaCitable] = []
        for norma in strategy.normativa_citable:
            combined = f"{norma.cuerpo_normativo} {norma.articulo} {norma.aplicacion_al_caso}".lower()
            derogated_hit = next((d for d in DEROGATED_LAWS_BLACKLIST if d.lower() in combined), None)
            foreign_hit = next((f for f in FOREIGN_LAW_PATTERNS if f.lower() in combined), None)
            if derogated_hit:
                blocked_derogated.append(derogated_hit)
                continue
            if foreign_hit:
                blocked_foreign.append(foreign_hit)
                continue
            clean_norms.append(norma)

        # 2. Bloquear cualquier sentencia que no provenga del VerifiedLegalResearchBundle
        clean_rulings: List[JurisprudenciaCitable] = []
        for jur in strategy.jurisprudencia_citable:
            if jur.numero_sentencia.strip().lower() not in allowed_ruling_numbers:
                blocked_rulings.append(jur.numero_sentencia)
                continue
            clean_rulings.append(jur)

        # 3. Escanear textos narrativos por patrones prohibidos
        narrative_fields = [
            strategy.resumen_estrategico,
            strategy.teoria_del_caso.factico,
            strategy.teoria_del_caso.juridico,
            strategy.teoria_del_caso.probatorio,
        ]
        for text_block in narrative_fields:
            low = text_block.lower()
            for d in DEROGATED_LAWS_BLACKLIST:
                if d.lower() in low and d not in blocked_derogated:
                    blocked_derogated.append(d)
            for f in FOREIGN_LAW_PATTERNS:
                if f.lower() in low and f not in blocked_foreign:
                    blocked_foreign.append(f)

        strategy.normativa_citable = clean_norms
        strategy.jurisprudencia_citable = clean_rulings

        report = ComplianceReport(
            cumple_ecuador_exclusivo=(len(blocked_derogated) == 0 and len(blocked_foreign) == 0),
            normas_derogadas_bloqueadas=blocked_derogated,
            normas_extranjeras_bloqueadas=blocked_foreign,
            sentencias_no_verificadas_bloqueadas=blocked_rulings,
        )
        return strategy, report


class GeminiStrategicOpinionGenerator:
    """Motor de Capa 5: construye la estrategia dual (Accionante / Accionado) blindada."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def generate_strategy(
        self,
        materia_id: str,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
    ) -> Tuple[StrategyPayload, ComplianceReport]:
        matter = get_matter_or_default(materia_id)

        if self.settings.use_live_llm:
            try:
                raw_strategy = await self._call_gemini_strategy(
                    matter_nombre=matter.nombre,
                    canton=canton,
                    relato_hechos=relato_hechos,
                    problema_juridico=problema_juridico,
                    postura=postura,
                    bundle=bundle,
                    telemetry=telemetry,
                )
                return ComplianceGuard.validate_and_sanitize(raw_strategy, bundle)
            except Exception:
                pass

        raw_strategy = self._deterministic_strategy(
            matter_id=materia_id,
            matter_nombre=matter.nombre,
            canton=canton,
            relato_hechos=relato_hechos,
            problema_juridico=problema_juridico,
            postura=postura,
            bundle=bundle,
        )
        return ComplianceGuard.validate_and_sanitize(raw_strategy, bundle)

    async def _call_gemini_strategy(
        self,
        matter_nombre: str,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
        telemetry: CaseTelemetry,
    ) -> StrategyPayload:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.GEMINI_MODEL}:generateContent?key={self.settings.GEMINI_API_KEY}"
        )
        norms_json = [n.model_dump() for n in bundle.normativa_verificada]
        fav_json = [r.model_dump() for r in bundle.sentencias_favorables]
        adv_json = [r.model_dump() for r in bundle.sentencias_adversas_criticas]

        prompt = f"""
Eres un abogado litigante senior de la República del Ecuador.
Debes construir un dictamen estratégico para la postura: {postura}.
Materia: {matter_nombre} | Cantón: {canton}
Problema jurídico: {problema_juridico}
Relato: {relato_hechos}

PAQUETE VERIFICADO (ÚNICAS FUENTES JURÍDICAS PERMITIDAS):
Normativa verificada: {json.dumps(norms_json, ensure_ascii=False)}
Sentencias favorables: {json.dumps(fav_json, ensure_ascii=False)}
Sentencias adversas críticas: {json.dumps(adv_json, ensure_ascii=False)}

REGLAS ESTRICTAS:
1. PROHIBIDO inventar sentencias. Toda sentencia en "jurisprudencia_citable" DEBE tener exactamente el mismo "numero_sentencia" que aparece en el paquete verificado.
2. PROHIBIDO citar leyes derogadas (Código de Procedimiento Civil, Ley de Casación, ERJAFE, etc.) o legislación extranjera.
3. Si postura == "ACCIONANTE", incluye "bloque_accionante" y deja "bloque_accionado": null.
4. Si postura == "ACCIONADO", incluye "bloque_accionado" y deja "bloque_accionante": null.

Devuelve ÚNICAMENTE JSON válido con esta estructura:
{{
  "resumen_estrategico": "...",
  "teoria_del_caso": {{"factico": "...", "juridico": "...", "probatorio": "..."}},
  "normativa_citable": [{{"cuerpo_normativo": "...", "articulo": "...", "aplicacion_al_caso": "...", "estado_vigencia": "VIGENTE", "fuente_url": "..."}}],
  "jurisprudencia_citable": [{{"organo": "...", "numero_sentencia": "...", "clasificacion": "FAVORABLE", "ratio_decidendi": "...", "aplicacion_estrategica": "...", "url_oficial": "..."}}],
  "bloque_accionante": {{"pretension_tecnica": "...", "medidas_cautelares_o_preventivas": ["..."], "mapa_riesgos_excepciones": ["..."]}} o null,
  "bloque_accionado": {{"excepciones_previas": ["..."], "nulidades_procesales": ["..."], "defensa_de_fondo": "...", "ataque_prueba_motivacion": ["..."], "neutralizacion_precedentes_adversos": ["..."], "reconvencion_o_salidas_alternativas": "..."}} o null
}}
"""
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=50.0) as client:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()

        usage = data.get("usageMetadata", {})
        telemetry.add_tokens(
            prompt=usage.get("promptTokenCount", 0),
            completion=usage.get("candidatesTokenCount", 0),
        )
        parsed = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        return StrategyPayload.model_validate(parsed)

    def _deterministic_strategy(
        self,
        matter_id: str,
        matter_nombre: str,
        canton: str,
        relato_hechos: str,
        problema_juridico: str,
        postura: PosturaLitigio,
        bundle: VerifiedLegalResearchBundle,
    ) -> StrategyPayload:
        matter = get_matter_or_default(matter_id)

        normativa_citable = [
            NormaCitable(
                cuerpo_normativo=n.cuerpo_normativo,
                articulo=n.articulo,
                aplicacion_al_caso=f"Sustento normativo vigente en materia {matter_nombre}: {n.contenido_verificado[:220]}",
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
                    "Precedente de sustento directo para respaldar la tesis principal."
                    if r.clasificacion == "FAVORABLE"
                    else "Precedente adverso crítico que debe ser distinguido fácticamente (distinguishing) o neutralizado."
                ),
                url_oficial=r.url_oficial,
            )
            for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        ]

        teoria = TeoriaDelCaso(
            factico=f"Los hechos ocurridos en el cantón {canton} evidencian la controversia jurídica planteada respecto a: {relato_hechos[:240]}.",
            juridico=f"El análisis jurídico se resuelve bajo {matter.normativa_principal[0]} y el procedimiento {matter.vias_procedimentales[0]}, respondiendo al problema: {problema_juridico}",
            probatorio="Anuncio integral de prueba documental pública/privada, materialización de comunicaciones electrónicas (Art. 202 COGEP), prueba testimonial y pericial pertinente, útil y conducente (Art. 160 COGEP).",
        )

        bloque_accionante = None
        bloque_accionado = None

        if postura == "ACCIONANTE":
            resumen = (
                f"Estrategia ofensiva integral en calidad de ACCIONANTE en materia {matter_nombre} ({canton}). "
                f"Se estructura la pretensión principal sobre la base de {len(normativa_citable)} fuentes normativas vigentes "
                f"y {len(bundle.sentencias_favorables)} precedentes favorables verificados, anticipando posibles excepciones de la contraparte."
            )
            bloque_accionante = BloqueAccionante(
                pretension_tecnica=(
                    f"Solicitar ante {matter.organos_competentes[0]} ({canton}) que en sentencia se declare la procedencia de la acción "
                    f"conforme a {matter.normativa_principal[0]}, disponiendo la reparación integral, cumplimiento o restitución de derechos más costas procesales."
                ),
                medidas_cautelares_o_preventivas=[
                    "Evaluar providencias preventivas (secuestro, retención o prohibición de enajenar) conforme a los Arts. 124-133 del COGEP si existe riesgo de insolvencia o distracción de bienes.",
                    "En garantías constitucionales, solicitar medidas cautelares conjuntas (Art. 87 CRE / Art. 26 LOGJCC) para cesar de inmediato la vulneración.",
                ],
                mapa_riesgos_excepciones=[
                    "Riesgo de excepción previa de incompetencia territorial o falta de agotamiento de vía cuando corresponda (Art. 153 COGEP).",
                    "Riesgo de alegación de caducidad o prescripción extintiva: adjuntar constancia de fecha cierta de notificación o última actuación.",
                    "Riesgo probatorio: reforzar documentos simples mediante exhibición o compulsa notarial antes de la audiencia única/preliminar.",
                ],
            )
        else:
            resumen = (
                f"Estrategia defensiva integral en calidad de ACCIONADO en materia {matter_nombre} ({canton}). "
                f"Se prioriza el control de validez procesal mediante excepciones previas del Art. 153 COGEP, "
                f"ataque a la carga probatoria del actor y neutralización de precedentes adversos."
            )
            bloque_accionado = BloqueAccionado(
                excepciones_previas=[
                    "Incompetencia de la o del juzgador (Art. 153 num. 1 COGEP) o error en la vía procedimental.",
                    "Incapacidad o falta de legitimación en la causa (activa o pasiva) conforme al Art. 153 num. 3 COGEP.",
                    "Caducidad o prescripción de la acción si se superaron los términos legales aplicables.",
                ],
                nulidades_procesales=[
                    "Verificar solemnidades sustanciales comunes a todos los procesos (Art. 107 COGEP), en especial la citación legal y válida al demandado.",
                    "Controlar la debida motivación de actos previos o notificaciones conforme al estándar de la Sentencia CCE No. 1158-17-EP/21.",
                ],
                defensa_de_fondo=(
                    f"Negativa pura y simple de los fundamentos de hecho y de derecho de la demanda; "
                    f"el accionante no logra subsumir los hechos en la hipótesis normativa de {matter.normativa_principal[0]} ni acredita el nexo causal exigido."
                ),
                ataque_prueba_motivacion=[
                    "Impugnar la prueba documental anunciada sin certificación ni materialización válida (Arts. 193-202 COGEP).",
                    "Objetar prueba impertinente, inútil o inconducente en audiencia preliminar/única (Art. 160 COGEP).",
                ],
                neutralizacion_precedentes_adversos=[
                    "Aplicar técnica de distinción fáctica (distinguishing) demostrando que los hechos del caso concreto difieren de la ratio decidendi del precedente invocado por el actor.",
                ],
                reconvencion_o_salidas_alternativas=(
                    "Evaluar reconvención conexa dentro del término de contestación (Art. 154 COGEP) o derivación a mediación (Art. 190 CRE / Ley de Arbitraje y Mediación) si es materia transigible."
                ),
            )

        return StrategyPayload(
            resumen_estrategico=resumen,
            teoria_del_caso=teoria,
            normativa_citable=normativa_citable,
            jurisprudencia_citable=jurisprudencia_citable,
            bloque_accionante=bloque_accionante,
            bloque_accionado=bloque_accionado,
        )
