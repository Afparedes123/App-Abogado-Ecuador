import asyncio
from datetime import datetime
import hashlib
import logging
import re
from typing import Dict, List, Optional
from urllib.parse import urlparse

from app.core.config import get_settings
from app.core.security import is_safe_public_http_url
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import NormativaVerificada
from app.services.auto_cache_service import AutoCacheService
from app.services.search_client import ExternalSearchError, tavily_search_with_retry

logger = logging.getLogger("app.live_norm_researcher")

# Exclusivamente dominios oficiales del Estado ecuatoriano (.gob.ec)
ECUADOR_OFFICIAL_DOMAINS = [
    "asambleanacional.gob.ec",
    "registroficial.gob.ec",
    "corteconstitucional.gob.ec",
    "funcionjudicial.gob.ec",
    "cortenacional.gob.ec",
    "trabajo.gob.ec",
    "ant.gob.ec",
    "obraspublicas.gob.ec",
]

BLOCKED_DOMAINS = [
    "derechoecuador.com",
    "wikipedia.org",
    "scribd.com",
    "studocu.com",
    "monografias.com",
    "facebook.com",
    "youtube.com",
]

BLOCKED_URL_SEGMENTS = (
    "/category/",
    "/categories/",
    "/tag/",
    "/tags/",
    "/blog/",
    "/author/",
    "/page/",
    "derechoecuador.com",
)

NOISE_PATTERNS = (
    r"Escuchar\s*(?:art[ií]culo|audio)?",
    r"Reproducir\s*(?:audio)?",
    r"Compartir\s*(?:en)?\s*(?:Facebook|Twitter|WhatsApp|LinkedIn)*",
    r"Ir al contenido",
    r"Men[úu]\s+principal",
    r"Inicio\s*>\s*Categor[ií]a",
)


def is_clean_official_url(url: str) -> bool:
    if not is_safe_public_http_url(url):
        return False
    low = url.lower()
    if any(seg in low for seg in BLOCKED_URL_SEGMENTS):
        return False
    host = urlparse(low).netloc
    if any(bad in host for bad in BLOCKED_DOMAINS):
        return False
    return host.endswith(".gob.ec")


def clean_legal_text(raw: str) -> str:
    text = re.sub(r"<[^>]+>", " ", raw)
    for pattern in NOISE_PATTERNS:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip()
    return text


FALLBACK_NORMS_BY_MATTER: Dict[str, List[NormativaVerificada]] = {
    "constitucional": [
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Art. 88",
            contenido_verificado="La acción de protección tendrá por objeto el amparo directo y eficaz de los derechos reconocidos en la Constitución, y podrá interponerse cuando exista una vulneración de derechos constitucionales por actos u omisiones de cualquier autoridad pública no judicial.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Sin reformas derogatorias; interpretada por jurisprudencia vinculante de la CCE (Sentencia 001-16-PJO-CC).",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional (LOGJCC)",
            articulo="Arts. 39, 40 y 42",
            contenido_verificado="Regulan el objeto, requisitos de procedencia (violación de derecho constitucional, acción u omisión, inexistencia de otro mecanismo adecuado y eficaz) y causales de improcedencia de la acción de protección.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Modulada por Corte Constitucional del Ecuador.",
            fuente_url="https://www.corteconstitucional.gob.ec/",
        ),
    ],
    "civil_sucesiones": [
        NormativaVerificada(
            cuerpo_normativo="Código Civil del Ecuador (CC)",
            articulo="Arts. 1453, 1561 y 1562",
            contenido_verificado="Todo contrato legalmente celebrado es una ley para los contratantes, y no puede ser invalidado sino por su consentimiento mutuo o por causas legales; los contratos deben ejecutarse de buena fe.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Codificación vigente.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Arts. 142, 289 y 294",
            contenido_verificado="Establece los requisitos de la demanda, la procedencia del procedimiento ordinario y el desarrollo de la audiencia preliminar.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformado mediante Ley Orgánica Reformatoria del COGEP.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "familia_ninez": [
        NormativaVerificada(
            cuerpo_normativo="Código de la Niñez y Adolescencia (CONA)",
            articulo="Arts. 11, Innumerados 2, 4 y 15 (Derecho a Alimentos)",
            contenido_verificado="El interés superior del niño es un principio orientado a satisfacer el ejercicio efectivo del conjunto de derechos de los niños, niñas y adolescentes. El derecho a alimentos es intransferible, intransmisible, irrenunciable e imprescriptible.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Artículos innumerados vigentes con tabla de pensiones alimenticias mínimas MIES.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Art. 332 num. 3 y 4; Art. 333",
            contenido_verificado="Se tramitan por procedimiento sumario las pretensiones relacionadas con alimentos, tenencia, patria potestad, visitas y divorcio contencioso.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "penal_vif": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Integral Penal (COIP)",
            articulo="Arts. 5, 25, 155-159 y 453-455",
            contenido_verificado="Consagra los principios procesales penales (duda a favor del reo, presunción de inocencia, motivación, contradicción), la tipicidad estricta (Art. 25), los tipos de violencia intrafamiliar y la finalidad/nexo causal de la prueba.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformas al COIP vigentes en Registro Oficial.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Arts. 76 y 77",
            contenido_verificado="Garantías básicas del debido proceso penal, principio de legalidad y tipicidad (Art. 76.3), presunción de inocencia (Art. 76.2) y motivación (Art. 76.7.l).",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "administrativo": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Administrativo (COA)",
            articulo="Arts. 98, 100, 105 y 207",
            contenido_verificado="Define el acto administrativo, los requisitos de motivación, las causales de nulidad de pleno derecho y la regulación del silencio administrativo positivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Cuerpo orgánico administrativo unificado vigente desde 2018 para procedimientos administrativos.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico General de Procesos (COGEP)",
            articulo="Arts. 306, 326 y 370A",
            contenido_verificado="Fija los términos de caducidad (90 días para acción subjetiva), las acciones contencioso administrativas y el procedimiento de ejecución del silencio administrativo positivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
    ],
    "laboral": [
        NormativaVerificada(
            cuerpo_normativo="Código del Trabajo del Ecuador (CT)",
            articulo="Arts. 172, 183, 185 y 188",
            contenido_verificado="Regula las causales de visto bueno, la calificación por el Inspector del Trabajo, la bonificación por desahucio y la indemnización por despido intempestivo.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.trabajo.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Constitución de la República del Ecuador (CRE)",
            articulo="Arts. 33 y 326",
            contenido_verificado="El trabajo es un derecho y un deber social; los derechos laborales son irrenunciables e intangibles y en caso de duda se aplicará el sentido más favorable al trabajador.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "transito": [
        NormativaVerificada(
            cuerpo_normativo="Código Orgánico Integral Penal (COIP)",
            articulo="Art. 386 inciso tercero num. 1; Arts. 5, 25 y 644",
            contenido_verificado="El Art. 386 inciso tercero num. 1 sanciona con multa de 2 SBU, reducción de 10 puntos y retención vehicular mínima de 7 días a la persona que conduzca un vehículo de transporte público o comercial sin el título habilitante correspondiente. El Art. 25 exige tipicidad estricta; el Art. 5.3-5.4 consagra duda a favor del reo y presunción de inocencia; el Art. 644 regula el procedimiento expedito de impugnación dentro del término de 3 días.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente; requiere remisión normativa al Art. 57 LOTTTSV para definir transporte comercial.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial (LOTTTSV)",
            articulo="Art. 57 (Transporte Comercial) y Art. 179",
            contenido_verificado="Art. 57 LOTTTSV: 'Se denomina servicio de transporte comercial el que se presta a terceras personas a cambio de una contraprestación económica, siempre que no sea servicio de transporte colectivo o masivo'. Sin contraprestación económica o lucro no se configura transporte comercial.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Reformada por Ley Orgánica Reformatoria a la LOTTTSV (R.O. Quinto Suplemento 512).",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
    "mercantil_inquilinato": [
        NormativaVerificada(
            cuerpo_normativo="Ley de Inquilinato",
            articulo="Arts. 30, 33 y 42",
            contenido_verificado="Establece las causales taxativas de terminación del contrato de arrendamiento de locales urbanos y el trámite judicial en procedimiento sumario (Art. 332 num. 2 COGEP).",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.funcionjudicial.gob.ec/",
        ),
        NormativaVerificada(
            cuerpo_normativo="Código de Comercio del Ecuador (CCo)",
            articulo="Arts. 113-118 y 201",
            contenido_verificado="Regula la factura comercial negociable, los títulos valores y las obligaciones mercantiles vigentes en Ecuador.",
            estado_vigencia="VIGENTE",
            reforma_detectada="Vigente.",
            fuente_url="https://www.asambleanacional.gob.ec/",
        ),
    ],
}


class LiveNormResearcher:
    """Motor de Capa 4A: localiza artículos vigentes en portales .gob.ec y limpia basura HTML."""

    @property
    def settings(self):
        return get_settings()

    def _build_queries(
        self,
        materia_id: str,
        problema_juridico: str,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
    ) -> List[str]:
        current_year = datetime.now().year
        prev_year = current_year - 1
        if terminos_busqueda:
            cleaned = [
                f"{q.strip()} {current_year} {prev_year}" if str(current_year) not in q else q.strip()
                for q in terminos_busqueda
                if q.strip()
            ]
            if cleaned:
                return cleaned[:3]

        matter = get_matter_or_default(materia_id)
        if articulos_clave:
            queries = [
                f"{art} Ecuador reforma vigente Registro Oficial {current_year} OR {prev_year}"
                for art in articulos_clave[:3]
            ]
            return queries

        # Detectar artículos mencionados en el problema jurídico
        found_arts = re.findall(r"Art\.?\s*\d+(?:\s*(?:COIP|COGEP|LOTTTSV|CRE|LOGJCC|COA|CT|CC|CONA))?", problema_juridico, re.IGNORECASE)
        if found_arts:
            return [
                f'"{art.strip()}" {matter.normativa_principal[0]} Ecuador vigente {current_year} OR {prev_year}'
                for art in found_arts[:3]
            ]

        return [f"{matter.normativa_principal[0]} Ecuador reforma vigente {current_year} {problema_juridico[:90]}"]

    def _cache_scope(self, materia_id: str, queries: List[str]) -> str:
        sig = hashlib.sha1("||".join(queries).lower().encode("utf-8")).hexdigest()[:12]
        return f"{materia_id}::{sig}"

    async def research_norms(
        self,
        materia_id: str,
        problema_juridico: str,
        cache_service: AutoCacheService,
        telemetry: CaseTelemetry,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
    ) -> List[NormativaVerificada]:
        queries = self._build_queries(materia_id, problema_juridico, articulos_clave, terminos_busqueda)
        cache_scope = self._cache_scope(materia_id, queries)

        cached = cache_service.get_normativa_by_materia(cache_scope)
        if cached:
            telemetry.cache_hits += len(cached)
            return cached

        telemetry.cache_misses += 1

        if self.settings.use_live_search:
            # Prohibido fallback silencioso a plantillas cuando TAVILY_API_KEY está activa y el proveedor falla
            live_items = await self._search_tavily(queries)
            if live_items:
                cache_service.upsert_normativa(cache_scope, live_items)
                return live_items
            # Si Tavily respondió 200 sin resultados tras filtrar, devolver lista vacía honesta (sin inventar respaldo estático)
            return []

        fallback_items = FALLBACK_NORMS_BY_MATTER.get(materia_id, FALLBACK_NORMS_BY_MATTER["civil_sucesiones"])
        cache_service.upsert_normativa(cache_scope, fallback_items)
        return fallback_items

    async def _search_tavily(self, queries: List[str]) -> List[NormativaVerificada]:
        results: List[NormativaVerificada] = []
        seen_urls = set()

        bounded_queries = queries[:3]
        try:
            responses = await asyncio.wait_for(
                asyncio.gather(
                    *[
                        tavily_search_with_retry(
                            stage="capa_4a_normativa_tavily",
                            query=q,
                            include_domains=ECUADOR_OFFICIAL_DOMAINS,
                            exclude_domains=BLOCKED_DOMAINS,
                            max_results=4,
                        )
                        for q in bounded_queries
                    ],
                    return_exceptions=True,
                ),
                timeout=max(5.0, self.settings.SEARCH_TIMEOUT_SECONDS * 2),
            )
        except asyncio.TimeoutError as exc:
            raise ExternalSearchError(
                "Tiempo de espera agotado consultando normativa vigente en Tavily.",
                stage="capa_4a_normativa_tavily",
                http_status=504,
            ) from exc

        errors: List[ExternalSearchError] = []
        for idx, response in enumerate(responses):
            if isinstance(response, Exception):
                err = (
                    response
                    if isinstance(response, ExternalSearchError)
                    else ExternalSearchError(str(response), stage="capa_4a_normativa_tavily")
                )
                errors.append(err)
                continue
            if not isinstance(response, list):
                continue
            query = bounded_queries[idx]
            for item in response:
                url = item.get("url", "")
                if url in seen_urls or not is_clean_official_url(url):
                    continue
                seen_urls.add(url)

                title = clean_legal_text(item.get("title", "Normativa Ecuatoriana"))
                content = clean_legal_text(item.get("content", ""))
                if len(content) < 40:
                    continue
                if any(draft in title.lower() for draft in ("proyecto de ley", "proyecto ref", "2d informe")):
                    continue

                art_match = re.search(r"(Art(?:ículo|\.)\s*\d+[\w\s,.-]{0,40})", f"{title} {content}", re.IGNORECASE)
                articulo_label = art_match.group(1).strip() if art_match else query[:80]

                reforma_note = (
                    "Referencias a reforma/Registro Oficial detectadas en portal oficial."
                    if "reforma" in content.lower() or "registro oficial" in content.lower()
                    else "Texto extraído exclusivamente de portal oficial .gob.ec."
                )
                results.append(
                    NormativaVerificada(
                        cuerpo_normativo=title[:180],
                        articulo=articulo_label[:120],
                        contenido_verificado=content[:900],
                        estado_vigencia="VIGENTE",
                        reforma_detectada=reforma_note,
                        fuente_url=url,
                        desde_cache=False,
                    )
                )

        if not results and errors and len(errors) == len(bounded_queries):
            raise errors[0]
        return results
