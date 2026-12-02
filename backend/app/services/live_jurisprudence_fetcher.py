import asyncio
import hashlib
import logging
import re
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlparse

import httpx
import pymupdf
from tavily import TavilyClient

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import SentenciaVerificada
from app.services.auto_cache_service import AutoCacheService
from app.services.live_norm_researcher import BLOCKED_DOMAINS, BLOCKED_URL_SEGMENTS, clean_legal_text

logger = logging.getLogger("app.live_jurisprudence_fetcher")

JURISPRUDENCE_OFFICIAL_DOMAINS = [
    "corteconstitucional.gob.ec",
    "esacc.corteconstitucional.gob.ec",
    "cortenacional.gob.ec",
    "funcionjudicial.gob.ec",
]


def _is_official_jurisprudence_url(url: str) -> bool:
    if not url:
        return False
    low = url.lower()
    if any(seg in low for seg in BLOCKED_URL_SEGMENTS):
        return False
    host = urlparse(low).netloc
    if any(bad in host for bad in BLOCKED_DOMAINS):
        return False
    return any(dom in host for dom in JURISPRUDENCE_OFFICIAL_DOMAINS)


@dataclass
class RawRulingCandidate:
    organo: str
    numero_sentencia: str
    fecha_sentencia: str
    url_oficial: str
    texto_completo: str
    fuente_tipo: str = "PDF_OFICIAL"
    clasificacion_sugerida: str = "FAVORABLE"


FALLBACK_RULINGS_BY_MATTER: Dict[str, List[RawRulingCandidate]] = {
    "constitucional": [
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 001-16-PJO-CC",
            fecha_sentencia="2016-03-22",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="Jurisprudencia vinculante: Las juezas y jueces constitucionales que conozcan de una acción de protección deberán realizar un profundo análisis acerca de la real existencia de la vulneración de derechos constitucionales en sentencia, sobre la real ocurrencia de los hechos del caso concreto, antes de determinar que existe otra vía judicial ordinaria.",
            fuente_tipo="JURISPRUDENCIA_VINCULANTE",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 1158-17-EP/21 (Garantía de la Motivación)",
            fecha_sentencia="2021-10-20",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="Estándar de motivación suficiente: Toda argumentación jurídica debe contar con una estructura mínimamente completa integrada por una fundamentación normativa suficiente y una fundamentación fáctica suficiente; se descartan los vicios de inexistencia, insuficiencia o apariencia motivacional.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
    "laboral": [
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Especializada de lo Laboral",
            numero_sentencia="Resolución No. 07-2019 (Precedente Triple Reiteración - Despido Intempestivo)",
            fecha_sentencia="2019-09-18",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Criterio vinculante: Corresponde al trabajador acreditar el hecho del despido intempestivo mediante prueba directa o indiciaria concordante; demostrada la terminación unilateral sin visto bueno, proceden las indemnizaciones del Art. 188 del Código del Trabajo y el desahucio del Art. 185.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Especializada de lo Laboral",
            numero_sentencia="Sentencia Casación Laboral No. 17731-2016-2145",
            fecha_sentencia="2018-05-14",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Precedente adverso si falta prueba del hecho: La mera afirmación del trabajador sobre un despido verbal sin corroboración testimonial o documental idónea no basta para configurar el despido intempestivo.",
            fuente_tipo="SENTENCIA_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
    "familia_ninez": [
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 202-19-JH/21 (Interés Superior y Alimentos)",
            fecha_sentencia="2021-07-28",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="El principio del interés superior de niñas, niños y adolescentes exige a los operadores de justicia priorizar la satisfacción integral de sus derechos alimentarios, debiendo evaluarse la capacidad económica real del alimentante y las necesidades del alimentado.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala de Familia, Niñez y Adolescencia",
            numero_sentencia="Resolución No. 03-2018 (Apremio Personal y Proporcionalidad)",
            fecha_sentencia="2018-04-11",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="En materia de apremio personal por pensiones alimenticias adeudadas debe observarse el procedimiento de audiencia previa para verificar si la falta de pago obedece a incapacidad económica demostrada o a incumplimiento injustificado.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
    "penal_vif": [
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Especializada de lo Penal",
            numero_sentencia="Resolución No. 10-2015 (Valoración Probatoria y Nexo Causal COIP)",
            fecha_sentencia="2015-07-15",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Para dictar sentencia condenatoria conforme al Art. 453 y 455 del COIP debe existir nexo causal comprobado más allá de toda duda razonable entre la infracción y la responsabilidad de la persona procesada.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 1965-18-EP/21 (Doble Conforme y Debido Proceso Penal)",
            fecha_sentencia="2021-11-17",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="Toda persona condenada por primera vez en segunda instancia o casación tiene derecho al recurso amplio e integral que garantice el doble conforme conforme al Art. 76 num. 7 literal m de la CRE.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
    "administrativo": [
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Contencioso Administrativa",
            numero_sentencia="Resolución No. 13-2015 (Caducidad vs. Prescripción en Contencioso)",
            fecha_sentencia="2015-09-30",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="La caducidad del término de 90 días para interponer la acción subjetiva (Art. 306 COGEP) opera ipso jure y debe ser declarada incluso de oficio por el Tribunal Distrital de lo Contencioso Administrativo.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 1679-12-EP/20 (Motivación de Actos Administrativos)",
            fecha_sentencia="2020-01-15",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="Todo acto administrativo sancionador o de desvinculación debe explicar la pertinencia de la aplicación de las normas jurídicas a los antecedentes de hecho; su omisión acarrea nulidad por falta de motivación.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="FAVORABLE",
        ),
    ],
    "transito": [
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 106-20-IN/24 (Art. 386 COIP, Legalidad y Mínima Intervención Penal en Tránsito)",
            fecha_sentencia="2024-05-02",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="La Corte Constitucional analiza la constitucionalidad y alcance sancionatorio del Art. 386 del COIP en materia de contravenciones de tránsito, reiterando la sujeción estricta al principio de legalidad, tipicidad, proporcionalidad y mínima intervención penal, exigiendo que los elementos objetivos y normativos del tipo contravencional estén plenamente acreditados.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="ADVERSO_CRITICO",  # En postura ACCIONADO se invierte o evalúa por contenido
        ),
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 1158-17-EP/21 (Garantía de la Motivación Fáctica y Normativa)",
            fecha_sentencia="2021-10-20",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="Estándar de motivación suficiente: toda decisión o resolución sancionatoria debe explicar la pertinencia de las normas jurídicas aplicables (tipicidad Art. 386 COIP / Art. 57 LOTTTSV) a los antecedentes de hecho acreditados en el expediente; la omisión o contradicción con la prueba recabada acarrea vulneración a la garantía de motivación del Art. 76.7.l CRE.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
        RawRulingCandidate(
            organo="Corte Constitucional del Ecuador (CCE)",
            numero_sentencia="Sentencia No. 71-14-CN/19 (Notificación de Citaciones y Fotorradares)",
            fecha_sentencia="2019-06-04",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="La falta de notificación efectiva y oportuna de una citación de tránsito por fotorradar impide el ejercicio del derecho a la defensa e impugnación dentro del término de 3 días previsto en el Art. 644 del COIP.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="FAVORABLE",
        ),
    ],
    "civil_sucesiones": [
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Civil y Mercantil",
            numero_sentencia="Resolución No. 12-2017 (Carga de la Prueba y Buena Fe Contractual)",
            fecha_sentencia="2017-08-23",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Conforme al Art. 169 del COGEP y Art. 1562 del Código Civil, quien alega el incumplimiento contractual o la existencia de una obligación debe probar los hechos constitutivos de su pretensión.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Civil y Mercantil",
            numero_sentencia="Sentencia Casación Civil No. 17711-2015-0842",
            fecha_sentencia="2017-11-09",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="La falta de solemnidad sustancial en contratos que la ley exige por escritura pública (Art. 1698 Código Civil) produce nulidad absoluta que puede ser declarada incluso de oficio cuando aparece de manifiesto.",
            fuente_tipo="SENTENCIA_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
    "mercantil_inquilinato": [
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Civil y Mercantil",
            numero_sentencia="Resolución No. 08-2017 (Desahucio y Mora en Inquilinato)",
            fecha_sentencia="2017-06-21",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="En las controversias de inquilinato tramitadas por procedimiento sumario (Art. 332 num. 2 COGEP), la falta de pago de dos pensiones locativas mensuales consecutivas habilita la terminación del contrato y el desalojo.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Civil y Mercantil",
            numero_sentencia="Sentencia Casación Mercantil No. 09332-2018-04112",
            fecha_sentencia="2020-03-05",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Para que un título valor o factura comercial negociable tenga mérito ejecutivo en el Art. 347 del COGEP debe reunir todos los requisitos formales de emisión, aceptación y exigibilidad.",
            fuente_tipo="SENTENCIA_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
        ),
    ],
}


class LiveJurisprudenceFetcher:
    """Motor de Capa 4B: busca sentencias CCE/CNJ por artículo y núcleo jurídico y lee PDFs con PyMuPDF."""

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
        if terminos_busqueda:
            cleaned = [q.strip() for q in terminos_busqueda if q.strip()]
            if cleaned:
                return cleaned[:3]

        matter = get_matter_or_default(materia_id)
        if articulos_clave:
            return [f'sentencia "{art}" Ecuador' for art in articulos_clave[:2]]

        found_arts = re.findall(r"Art\.?\s*\d+(?:\s*(?:COIP|COGEP|LOTTTSV|CRE|LOGJCC|COA|CT|CC|CONA))?", problema_juridico, re.IGNORECASE)
        if found_arts:
            return [f'sentencia "{art.strip()}" {matter.normativa_principal[0]}' for art in found_arts[:2]]

        return [f"sentencia {matter.normativa_principal[0]} {problema_juridico[:100]}"]

    def _cache_scope(self, materia_id: str, queries: List[str]) -> str:
        sig = hashlib.sha1("||".join(queries).lower().encode("utf-8")).hexdigest()[:12]
        return f"{materia_id}::{sig}"

    async def fetch_candidates(
        self,
        materia_id: str,
        problema_juridico: str,
        cache_service: AutoCacheService,
        telemetry: CaseTelemetry,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
    ) -> tuple[List[SentenciaVerificada], List[RawRulingCandidate], str]:
        queries = self._build_queries(materia_id, problema_juridico, articulos_clave, terminos_busqueda)
        cache_scope = self._cache_scope(materia_id, queries)

        cached = cache_service.get_jurisprudencia_by_materia(cache_scope)
        if cached:
            telemetry.cache_hits += len(cached)
            return cached, [], cache_scope

        telemetry.cache_misses += 1

        if self.settings.use_live_search:
            try:
                candidates = await self._search_and_download(queries)
                if candidates:
                    return [], candidates, cache_scope
            except Exception as exc:
                logger.warning("Tavily Capa 4B falló (%s); usando precedentes base.", exc)

        fallback = FALLBACK_RULINGS_BY_MATTER.get(materia_id, FALLBACK_RULINGS_BY_MATTER["civil_sucesiones"])
        return [], fallback, cache_scope

    async def _search_and_download(self, queries: List[str]) -> List[RawRulingCandidate]:
        client = TavilyClient(api_key=self.settings.TAVILY_API_KEY)
        candidates: List[RawRulingCandidate] = []
        seen_urls = set()

        def _one_search(q: str):
            return client.search(
                query=q,
                search_depth="basic",
                include_domains=JURISPRUDENCE_OFFICIAL_DOMAINS,
                exclude_domains=BLOCKED_DOMAINS,
                max_results=4,
            )

        responses = await asyncio.gather(
            *[asyncio.to_thread(_one_search, q) for q in queries[:3]],
            return_exceptions=True,
        )

        preliminary = []
        for response in responses:
            if isinstance(response, Exception) or not isinstance(response, dict):
                continue
            for item in response.get("results", []):
                url = item.get("url", "")
                if url in seen_urls or not _is_official_jurisprudence_url(url):
                    continue
                seen_urls.add(url)
                preliminary.append((url, item))

        # Descargar hasta 4 PDFs oficiales en paralelo con timeout corto (7s), si falla usar extracto oficial
        pdf_urls = [url for url, _ in preliminary if url.lower().endswith(".pdf")][:4]
        pdf_texts: Dict[str, str] = {}
        if pdf_urls:
            async with httpx.AsyncClient(timeout=7.0, follow_redirects=True) as http:
                fetched = await asyncio.gather(
                    *[self._extract_pdf_text(http, u) for u in pdf_urls],
                    return_exceptions=True,
                )
                for u, res in zip(pdf_urls, fetched):
                    if isinstance(res, str) and res:
                        pdf_texts[u] = res

        for url, item in preliminary:
            title = clean_legal_text(item.get("title", "Sentencia Oficial Ecuador"))
            snippet = clean_legal_text(item.get("content", ""))
            organo = (
                "Corte Constitucional del Ecuador (CCE)"
                if "corteconstitucional" in url.lower()
                else "Corte Nacional de Justicia (CNJ)"
            )
            full_text = pdf_texts.get(url) or snippet
            fuente_tipo = "PDF_OFICIAL" if url in pdf_texts else "FICHA_OFICIAL"
            if len(full_text.strip()) >= 50:
                candidates.append(
                    RawRulingCandidate(
                        organo=organo,
                        numero_sentencia=title[:140],
                        fecha_sentencia="",
                        url_oficial=url,
                        texto_completo=full_text[:6500],
                        fuente_tipo=fuente_tipo,
                    )
                )
        return candidates

    async def _extract_pdf_text(self, http: httpx.AsyncClient, url: str) -> str:
        try:
            resp = await http.get(url)
            resp.raise_for_status()
            if len(resp.content) > 12_000_000:
                return ""

            def _parse_pdf(data: bytes) -> str:
                doc = pymupdf.open(stream=data, filetype="pdf")
                try:
                    pages_text = [page.get_text("text") for page in doc[:10]]
                    return "\n".join(pages_text).strip()
                finally:
                    doc.close()

            return await asyncio.to_thread(_parse_pdf, resp.content)
        except Exception:
            return ""
