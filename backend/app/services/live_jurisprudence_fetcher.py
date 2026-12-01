from dataclasses import dataclass
from typing import Dict, List
import fitz  # PyMuPDF
import httpx
from tavily import TavilyClient

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import SentenciaVerificada
from app.services.auto_cache_service import AutoCacheService


JURISPRUDENCE_OFFICIAL_DOMAINS = [
    "corteconstitucional.gob.ec",
    "esacc.corteconstitucional.gob.ec",
    "cortenacional.gob.ec",
    "funcionjudicial.gob.ec",
]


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
            numero_sentencia="Sentencia No. 71-14-CN/19 (Notificación de Citaciones y Fotorradares)",
            fecha_sentencia="2019-06-04",
            url_oficial="https://www.corteconstitucional.gob.ec/",
            texto_completo="La falta de notificación efectiva y oportuna de una citación de tránsito impide el ejercicio del derecho a la defensa e impugnación dentro del término de 3 días previsto en el Art. 644 del COIP.",
            fuente_tipo="PRECEDENTE_CCE",
            clasificacion_sugerida="FAVORABLE",
        ),
        RawRulingCandidate(
            organo="Corte Nacional de Justicia - Sala Penal y Tránsito",
            numero_sentencia="Resolución No. 02-2016 (Inimpugnabilidad Extemporánea)",
            fecha_sentencia="2016-02-10",
            url_oficial="https://www.cortenacional.gob.ec/",
            texto_completo="Si el presunto contraventor fue legalmente notificado y deja transcurrir el término perentorio de 3 días sin impugnar la boleta, la sanción queda en firme sin que quepa revisión ordinaria posterior.",
            fuente_tipo="PRECEDENTE_CNJ",
            clasificacion_sugerida="ADVERSO_CRITICO",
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
    """Motor de Capa 4B: busca sentencias en portales CCE y CNJ y lee PDFs con PyMuPDF."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def fetch_candidates(
        self,
        materia_id: str,
        problema_juridico: str,
        cache_service: AutoCacheService,
        telemetry: CaseTelemetry,
    ) -> tuple[List[SentenciaVerificada], List[RawRulingCandidate]]:
        # 1. Revisar caché vigente (TTL 15 días)
        cached = cache_service.get_jurisprudencia_by_materia(materia_id)
        if cached:
            telemetry.cache_hits += len(cached)
            return cached, []

        telemetry.cache_misses += 1
        matter = get_matter_or_default(materia_id)

        # 2. Si hay TAVILY_API_KEY, buscar en vivo en portales CCE/CNJ y extraer PDFs con PyMuPDF
        if self.settings.use_live_search:
            try:
                candidates = await self._search_and_download(matter.nombre, problema_juridico)
                if candidates:
                    return [], candidates
            except Exception:
                pass

        # 3. Respaldo determinista ecuatoriano
        fallback = FALLBACK_RULINGS_BY_MATTER.get(materia_id, FALLBACK_RULINGS_BY_MATTER["civil_sucesiones"])
        return [], fallback

    async def _search_and_download(
        self, materia_nombre: str, problema_juridico: str
    ) -> List[RawRulingCandidate]:
        client = TavilyClient(api_key=self.settings.TAVILY_API_KEY)
        query = (
            f"sentencia Corte Constitucional Corte Nacional Justicia Ecuador "
            f"{materia_nombre} {problema_juridico[:100]}"
        )
        response = client.search(
            query=query,
            search_depth="advanced",
            include_domains=JURISPRUDENCE_OFFICIAL_DOMAINS,
            max_results=5,
        )
        candidates: List[RawRulingCandidate] = []
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as http:
            for item in response.get("results", []):
                url = item.get("url", "")
                title = item.get("title", "Sentencia Oficial Ecuador")
                snippet = item.get("content", "")
                organo = (
                    "Corte Constitucional del Ecuador (CCE)"
                    if "corteconstitucional" in url.lower()
                    else "Corte Nacional de Justicia (CNJ)"
                )
                full_text = snippet
                fuente_tipo = "FICHA_OFICIAL"
                if url.lower().endswith(".pdf"):
                    pdf_text = await self._extract_pdf_text(http, url)
                    if pdf_text:
                        full_text = pdf_text
                        fuente_tipo = "PDF_OFICIAL"
                if full_text.strip():
                    candidates.append(
                        RawRulingCandidate(
                            organo=organo,
                            numero_sentencia=title[:120],
                            fecha_sentencia="",
                            url_oficial=url,
                            texto_completo=full_text[:6000],
                            fuente_tipo=fuente_tipo,
                        )
                    )
        return candidates

    async def _extract_pdf_text(self, http: httpx.AsyncClient, url: str) -> str:
        try:
            resp = await http.get(url)
            resp.raise_for_status()
            if len(resp.content) > 15_000_000:
                return ""
            doc = fitz.open(stream=resp.content, filetype="pdf")
            pages_text = [page.get_text("text") for page in doc[:12]]
            doc.close()
            return "\n".join(pages_text).strip()
        except Exception:
            return ""
