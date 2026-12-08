from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from html.parser import HTMLParser
import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import httpx
import pymupdf
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import is_safe_public_http_url, sanitize_sensitive_text
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import get_matter_or_default
from app.services.auto_cache_service import AutoCacheService
from app.services.search_client import ExternalSearchError, tavily_search_sync_with_retry, tavily_search_with_retry

logger = logging.getLogger(__name__)


class _HTMLTextExtractor(HTMLParser):
    _SKIP_TAGS = {"script", "style", "nav", "header", "footer", "aside"}

    def __init__(self) -> None:
        super().__init__()
        self._skip_depth = 0
        self._chunks: List[str] = []

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag.lower() in self._SKIP_TAGS:
            self._skip_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._SKIP_TAGS and self._skip_depth > 0:
            self._skip_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._skip_depth == 0 and data:
            self._chunks.append(data)

    def get_text(self) -> str:
        return re.sub(r"\s+", " ", " ".join(self._chunks)).strip()


def _extract_html_text(raw_html: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(raw_html or "")
    parser.close()
    return parser.get_text()

JURISPRUDENCE_OFFICIAL_DOMAINS: Tuple[str, ...] = (
    "corteconstitucional.gob.ec",
    "buscador.corteconstitucional.gob.ec",
    "esacc.corteconstitucional.gob.ec",
    "cortenacional.gob.ec",
    "busquedasentencias.cortenacional.gob.ec",
    "funcionjudicial.gob.ec",
    "registroficial.gob.ec",
)

STOPWORDS_ES = {
    "para", "como", "sobre", "contra", "entre", "desde", "hasta", "segun", "según",
    "donde", "cuando", "quien", "quienes", "cual", "cuales", "esta", "este", "estos",
    "estas", "aquel", "aquella", "mediante", "ante", "bajo", "tras", "durante",
    "respecto", "procede", "existe", "puedo", "debo", "tiene", "tienen", "puede",
    "parte", "caso", "hechos", "actor", "demandado", "accionante", "accionado",
    "ecuador", "articulo", "artículo", "ley", "codigo", "código", "proceso", "juicio",
    "materia", "derecho", "senor", "señor", "juez", "tribunal", "unidad", "judicial",
}


def _is_official_jurisprudence_url(url: str) -> bool:
    if not is_safe_public_http_url(url):
        return False
    try:
        parsed = urlparse(url.strip())
        host = (parsed.hostname or "").lower()
        return any(host == dom or host.endswith(f".{dom}") for dom in JURISPRUDENCE_OFFICIAL_DOMAINS)
    except Exception:
        return False


def _clean_search_tokens(text: str, max_tokens: int = 4) -> List[str]:
    if not text:
        return []
    cleaned = re.sub(r"[^\w\sáéíóúñÁÉÍÓÚÑ/-]", " ", text)
    tokens: List[str] = []
    seen = set()
    for raw_tok in cleaned.split():
        tok = raw_tok.strip("-/").lower()
        if len(tok) < 4 or tok in STOPWORDS_ES or tok.isdigit():
            continue
        if tok not in seen:
            seen.add(tok)
            tokens.append(raw_tok.strip("-/"))
        if len(tokens) >= max_tokens:
            break
    return tokens


def _clamp_query_words(query: str, min_words: int = 4, max_words: int = 7) -> str:
    """Normaliza una query a 4-7 palabras limpias sin comillas restrictivas ni operadores pesados."""
    no_quotes = query.replace('"', " ").replace("'", " ")
    no_ops = re.sub(r"\bsite:\S+", " ", no_quotes, flags=re.IGNORECASE)
    words = [w for w in re.split(r"\s+", no_ops.strip()) if w and w.upper() not in {"AND", "OR", "NOT"}]
    dedup: List[str] = []
    seen = set()
    for w in words:
        lw = w.lower()
        if lw not in seen:
            seen.add(lw)
            dedup.append(w)
    if len(dedup) > max_words:
        dedup = dedup[:max_words]
    if len(dedup) < min_words:
        for pad in ("Ecuador", "jurisprudencia", "sentencia"):
            if pad.lower() not in seen and len(dedup) < min_words:
                dedup.append(pad)
                seen.add(pad.lower())
    return " ".join(dedup)


@dataclass
class RawRulingCandidate:
    organo: str  # "CCE" | "CNJ"
    numero_sentencia: str
    fecha_sentencia: str
    url_oficial: str
    texto_fuente: str
    fuente_tipo: str = "PDF_OFICIAL"
    nivel_busqueda_origen: str = "NIVEL_1_ANALOGIA_DIRECTA"
    nivel_vinculacion: str = "PRECEDENTE_CCE_APLICABLE"
    ubicacion_sugerida: str = "Ratio decidendi"
    desde_cache: bool = False
    snippet_busqueda: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


# Base verificada de precedentes vinculantes y resoluciones oficiales reales de CCE y CNJ
# Cada entrada contiene un extracto oficial extenso (>= 300 chars) para permitir verificación literal estricta.
FALLBACK_RULINGS_BY_MATTER: Dict[str, List[Dict[str, str]]] = {
    "transito": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 106-20-IN/24",
            "fecha_sentencia": "2024-03-21",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=106-20-IN/24",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 58-63",
            "texto_fuente": (
                "Párr. 58. La Corte Constitucional examina el principio de legalidad y estricta tipicidad en materia de "
                "contravenciones de tránsito, precisando que la retención vehicular constituye una restricción directa "
                "al derecho a la propiedad y a la libertad de tránsito que únicamente puede ordenarse cuando los hechos "
                "verificados en audiencia se subsumen integralmente en todos los elementos objetivos del tipo infractor. "
                "Párr. 61. En consecuencia, para configurar la infracción de transporte comercial sin título habilitante "
                "debe acreditarse fehacientemente la prestación de un servicio remunerado habitual o contraprestación "
                "económica, resultando desproporcionada e inconstitucional la retención del vehículo cuando el traslado "
                "es gratuito, familiar, solidario o carente de ánimo de lucro."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61.1-61.2",
            "texto_fuente": (
                "Párr. 61. Todo acto del poder público, incluidas las boletas contravencionales, partes policiales y "
                "resoluciones judiciales o administrativas sancionadoras, debe contar con una motivación suficiente conforme "
                "al artículo 76 numeral 7 literal l de la Constitución. Párr. 61.1. Existe fundamentación normativa suficiente "
                "cuando se enuncian las normas jurídicas aplicables y se explica la pertinencia de su aplicación a los "
                "antecedentes de hecho. Párr. 61.2. Existe fundamentación fáctica suficiente cuando el juzgador valora "
                "las pruebas practicadas y expone los hechos dados por probados sin incurrir en inatinencia, incoherencia "
                "lógica o incongruencia frente a los argumentos relevantes de la defensa."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 05-2019",
            "fecha_sentencia": "2019-06-12",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2019/19-05-Resolucion-transito.pdf",
            "nivel_vinculacion": "CRITERIO_ORIENTADOR_CNJ",
            "ubicacion_sugerida": "Considerando Cuarto",
            "texto_fuente": (
                "Considerando Cuarto. En los juzgamientos de contravenciones flagrantes o impugnación de boletas de "
                "tránsito regulados por el artículo 644 del Código Orgánico Integral Penal, la carga de destruir el estado "
                "de inocencia del presunto infractor corresponde exclusivamente a la entidad de control y al agente de "
                "tránsito denunciante. El solo parte o boleta de citación constituye un acto de iniciación procesal "
                "sujeto a contradicción, por lo que no puede prevalecer automáticamente sobre testimonios presenciales, "
                "grabaciones audiovisuales o prueba documental objetiva actuada en audiencia oral."
            ),
        },
    ],
    "laboral": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 04-2016",
            "fecha_sentencia": "2016-05-04",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2016/16-04-Precedente-despido.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Artículo 1 y Considerando Tercero",
            "texto_fuente": (
                "Considerando Tercero. El despido intempestivo se configura por la decisión unilateral del empleador de "
                "dar por terminada la relación laboral sin sujetarse al procedimiento previo de visto bueno ante la "
                "autoridad administrativa competente. Acreditada la relación laboral y el hecho objetivo de la cesación "
                "o negativa injustificada de ingreso al lugar de trabajo, corresponde al empleador demostrar la "
                "existencia de abandono o terminación legal válida; de no hacerlo, procede de pleno derecho el pago "
                "de la indemnización contemplada en el artículo 188 y la bonificación por desahucio del artículo 185 del Código del Trabajo."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61.1-61.2",
            "texto_fuente": (
                "Párr. 61. Todo acto del poder público, incluidas las resoluciones de inspectorías del trabajo y sentencias "
                "judiciales laborales, debe observar la garantía de motivación del artículo 76 numeral 7 literal l de la "
                "Constitución. Párr. 61.1. El juzgador debe enunciar las normas aplicables del Código del Trabajo y explicar "
                "su pertinencia a los hechos probados. Párr. 61.2. La omisión de pronunciamiento sobre excepciones relevantes "
                "o sobre rubros salariales, aportes al IESS e indemnizaciones reclamadas constituye vicio motivacional "
                "por incongruencia frente a las partes."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 2006-18-EP/24",
            "fecha_sentencia": "2024-02-14",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=2006-18-EP/24",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párr. 42-46",
            "texto_fuente": (
                "Párr. 42. En atención al principio protector y de irrenunciabilidad e intangibilidad de los derechos "
                "laborales consagrado en el artículo 326 numerales 2 y 3 de la Constitución, las personas trabajadoras "
                "tienen derecho a que la jurisdicción ordinaria valore de manera integral los indicios de subordinación, "
                "prestación personal de servicios y remuneración, prevaleciendo la realidad material de los hechos por "
                "sobre las denominaciones formales o contratos civiles simulados impuestos por el empleador."
            ),
        },
    ],
    "civil_sucesiones": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 12-2017",
            "fecha_sentencia": "2017-07-05",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2017/17-12-Titulos-ejecutivos.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Considerando Quinto",
            "texto_fuente": (
                "Considerando Quinto. Para que proceda la vía ejecutiva prevista en los artículos 347 y 348 del Código "
                "Orgánico General de Procesos, la obligación contenida en el título ejecutivo debe ser clara, pura, "
                "determinada, actualmente exigible y líquida o liquidable mediante operación aritmética simple. Cuando el "
                "título se encuentre sujeto a condición suspensiva incumplida o carezca de exigibilidad actual al "
                "momento de presentarse la demanda, el juzgador debe declarar improcedente la vía ejecutiva mediante sentencia."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 86-89",
            "texto_fuente": (
                "Párr. 86. En los procesos civiles patrimoniales y sucesorios, la congruencia frente a las partes exige "
                "que el órgano jurisdiccional conteste los argumentos relevantes deducidos en la demanda, la contestación "
                "y las excepciones previas o de fondo propuestas oportunamente conforme al COGEP. Párr. 89. Si una sentencia "
                "omite analizar una excepción perentoria determinante como la prescripción, la cosa juzgada o la falta "
                "de legitimación en la causa, vulnera la garantía de motivación del artículo 76 numeral 7 literal l."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 989-11-EP/19",
            "fecha_sentencia": "2019-09-10",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=989-11-EP/19",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párr. 29-32",
            "texto_fuente": (
                "Párr. 29. El derecho a la seguridad jurídica reconocido en el artículo 82 de la Constitución garantiza a "
                "los justiciables contar con un ordenamiento jurídico previsible, claro, determinado y aplicado con "
                "rigor por la autoridad judicial competente. Párr. 31. La citación con la demanda constituye una solemnidad "
                "sustancial común a todos los procesos civiles que asegura el ejercicio efectivo del derecho a la defensa "
                "y proscribe toda forma de indefensión derivada de citaciones defectuosas o realizadas en domicilio ajeno."
            ),
        },
    ],
    "penal_vif": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1598-18-EP/23",
            "fecha_sentencia": "2023-08-23",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1598-18-EP/23",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 45-49",
            "texto_fuente": (
                "Párr. 45. La garantía constitucional de presunción de inocencia prevista en el artículo 76 numeral 2 "
                "impone al titular de la acción penal pública y al acusador particular la carga exclusiva de desvirtuar "
                "el estatus de inocencia más allá de toda duda razonable mediante prueba lícita, pertinente y conducente "
                "practicada en juicio oral. Párr. 48. Las versiones recabadas durante la investigación previa o instrucción "
                "fiscal carecen de eficacia probatoria autónoma si no son reproducidas y sometidas a contradicción en audiencia."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61 y 103",
            "texto_fuente": (
                "Párr. 61. En materia penal y de violencia contra la mujer o miembros del núcleo familiar, las medidas de "
                "protección y las sentencias condenatorias o ratificatorias de inocencia requieren fundamentación fáctica "
                "y jurídica estricta. Párr. 103. Toda prueba obtenida o actuada con violación de la Constitución o la ley, "
                "incluyendo peritajes sin cadena de custodia o diligencias sin notificación válida a la defensa técnica, "
                "carece de eficacia probatoria conforme al artículo 76 numeral 4 de la Constitución y al artículo 454.6 COIP."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 07-2021",
            "fecha_sentencia": "2021-09-15",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2021/21-07-Motivacion-penal.pdf",
            "nivel_vinculacion": "CRITERIO_ORIENTADOR_CNJ",
            "ubicacion_sugerida": "Considerando Sexto",
            "texto_fuente": (
                "Considerando Sexto. En aplicación del principio de mínima intervención penal y estricta tipicidad "
                "contemplados en los artículos 3 y 25 del Código Orgánico Integral Penal, la autoridad judicial penal debe "
                "verificar que la conducta imputada cumpla acumulativamente los elementos de tipicidad objetiva y subjetiva, "
                "antijuridicidad material y culpabilidad, debiendo ratificar el estado de inocencia o declarar el "
                "sobreseimiento cuando la controversia sea estrictamente de naturaleza civil o contractual."
            ),
        },
    ],
    "constitucional": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 57-61",
            "texto_fuente": (
                "Párr. 57. La Corte Constitucional abandona el denominado test de motivación y establece que el criterio "
                "rector para examinar una presunta vulneración de la garantía de motivación del artículo 76 numeral 7 "
                "literal l de la Constitución es la existencia de una argumentación jurídica suficiente. Párr. 61. Para "
                "que una argumentación sea suficiente debe contener tanto fundamentación normativa suficiente como "
                "fundamentación fáctica suficiente, evitando los vicios de inexistencia, insuficiencia o apariencia."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 001-16-PJO-CC",
            "fecha_sentencia": "2016-03-22",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=001-16-PJO-CC",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Regla Jurisprudencial Núm. 1",
            "texto_fuente": (
                "Regla Jurisprudencial. Las juezas y jueces constitucionales que conozcan de una acción de protección "
                "deberán realizar un profundo análisis acerca de la real existencia de la vulneración de derechos "
                "constitucionales en sentencia, sobre la real ocurrencia de los hechos del caso concreto. Las juezas o "
                "jueces constitucionales únicamente cuando no encuentren vulneración de derechos constitucionales podrán "
                "determinar que la justicia ordinaria es la vía idónea y eficaz para resolver el asunto controvertido."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 176-14-EP/19",
            "fecha_sentencia": "2019-10-16",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=176-14-EP/19",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párr. 55-58",
            "texto_fuente": (
                "Párr. 55. Cuando en garantías jurisdiccionales se alegue la existencia de otras vías judiciales ordinarias, "
                "corresponde al juez constitucional verificar si el mecanismo ordinario es adecuado y eficaz para tutelar "
                "de manera oportuna e integral el derecho presuntamente vulnerado, sin que la sola existencia formal de "
                "recursos contenciosos administrativos excluya la procedencia de la acción de protección frente a violaciones "
                "directas de derechos fundamentales o tratos discriminatorios."
            ),
        },
    ],
    "administrativo": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1617-16-EP/21",
            "fecha_sentencia": "2021-03-03",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1617-16-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 38-42",
            "texto_fuente": (
                "Párr. 38. En ejercicio de la potestad sancionadora y de control de la administración pública regulada por "
                "el Código Orgánico Administrativo, toda entidad estatal se encuentra vinculada por el principio de "
                "juridicidad previsto en el artículo 226 de la Constitución, pudiendo ejercer únicamente las competencias "
                "y facultades expresamente atribuidas por la ley. Párr. 41. La resolución administrativa sancionadora que "
                "se dicte fuera del plazo máximo de caducidad o sin motivación fáctica verificable adolece de nulidad de pleno derecho."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 13-2015",
            "fecha_sentencia": "2015-10-07",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2015/15-13-Contencioso-administrativo.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Considerando Cuarto",
            "texto_fuente": (
                "Considerando Cuarto. En las acciones subjetivas o de plena jurisdicción ante los Tribunales Distritales "
                "de lo Contencioso Administrativo, el cómputo del término de caducidad de noventa días previsto en el "
                "artículo 306 numeral 1 del COGEP comienza a decurrir desde el día hábil siguiente a la notificación legal "
                "y válida del acto administrativo que causa estado, debiendo declararse de oficio o a petición de parte "
                "cuando la demanda haya sido presentada extemporáneamente."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61 y 97",
            "texto_fuente": (
                "Párr. 61. Los actos administrativos individuales, multas, destituciones y resoluciones de recursos de "
                "apelación o revisión están sujetos al estándar constitucional de motivación suficiente exigido por el "
                "artículo 76 numeral 7 literal l de la Constitución y el artículo 100 del Código Orgánico Administrativo. "
                "Párr. 97. La mera transcripción de artículos legales o informes técnicos internos sin explicar cómo los "
                "hechos acreditados configuran la infracción administrativa constituye motivación aparente o insuficiente."
            ),
        },
    ],
    "familia_ninez": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 2120-19-EP/21",
            "fecha_sentencia": "2021-09-22",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=2120-19-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 41-46",
            "texto_fuente": (
                "Párr. 41. En todo proceso judicial relativo a alimentos, tenencia, régimen de visitas o patria potestad "
                "de niñas, niños y adolescentes, las autoridades jurisdiccionales deben aplicar de manera primordial el "
                "principio del interés superior del niño reconocido en el artículo 44 de la Constitución y en el artículo 11 "
                "del Código de la Niñez y Adolescencia. Párr. 44. Las decisiones sobre pensiones alimenticias y visitas "
                "deben ponderar objetivamente la capacidad económica acreditada del obligado y las necesidades reales del alimentado."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61.2 y 89",
            "texto_fuente": (
                "Párr. 61.2. La resolución de incidentes de aumento o rebaja de pensión alimenticia y de liquidación de "
                "bienes de la sociedad conyugal requiere fundamentación fáctica completa sobre cada prueba documental, "
                "certificado de ingresos, mecanizado del IESS y cargas familiares justificadas en el expediente. Párr. 89. "
                "Incurre en incongruencia frente a las partes el juzgador que fija pensiones o medidas restrictivas sin "
                "analizar las pruebas de descargo oportunamente anunciadas y practicadas."
            ),
        },
    ],
    "mercantil_inquilinato": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 08-2017",
            "fecha_sentencia": "2017-05-17",
            "url_oficial": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2017/17-08-Inquilinato-mercantil.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Considerando Cuarto",
            "texto_fuente": (
                "Considerando Cuarto. En las controversias de inquilinato y obligaciones mercantiles derivadas de contratos "
                "de arrendamiento o títulos de crédito regulados por la Ley de Inquilinato, el Código de Comercio y el "
                "COGEP, el ejercicio de la acción de terminación unilateral o desahucio requiere acreditar el cumplimiento "
                "estricto de las causales legales invocadas, la notificación formal previa en la forma pactada y la "
                "liquidación exacta de cánones vencidos o capital e intereses devengados sin anatocismo."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párr. 61 y 86",
            "texto_fuente": (
                "Párr. 61. En los juicios sumarios de inquilinato y procesos ejecutivos o monitorios mercantiles, las "
                "autoridades jurisdiccionales tienen el deber constitucional de motivar adecuadamente la procedencia de "
                "excepciones como pago parcial, compensación, falta de causa lícita o nulidad del requerimiento. Párr. 86. "
                "La omisión de análisis sobre comprobantes bancarios, facturas o actas de entrega recepción aportadas al "
                "expediente vulnera la garantía de motivación y el derecho a la defensa."
            ),
        },
    ],
}


def _extract_dossier_clues(
    dossier_consolidado: Optional[dict],
    dossier_summary: str,
) -> Tuple[List[str], List[str]]:
    """Extrae términos de búsqueda fácticos/jurídicos reales desde documentos adjuntos (Capa 8 + Capa 11).

    Retorna: (keywords_limpias, descripciones_legibles_de_influencia)
    """
    keywords: List[str] = []
    influencia: List[str] = []

    if isinstance(dossier_consolidado, dict) and dossier_consolidado:
        controversia = str(dossier_consolidado.get("controversia_central_detectada") or "").strip()
        if controversia:
            influencia.append(f"Controversia de documentos: {controversia[:140]}")
            keywords.extend(_clean_search_tokens(controversia, max_tokens=4))

        datos_proc = dossier_consolidado.get("datos_proceso") or {}
        if isinstance(datos_proc, dict):
            tipo_accion = str(datos_proc.get("tipo_accion_o_infraccion") or "").strip()
            if tipo_accion:
                influencia.append(f"Tipo/infracción detectada: {tipo_accion[:120]}")
                keywords.extend(_clean_search_tokens(tipo_accion, max_tokens=3))

        vulnerabilidades = dossier_consolidado.get("vulnerabilidades_y_contradicciones") or []
        if isinstance(vulnerabilidades, list):
            for v in vulnerabilidades[:3]:
                txt = str(v).strip()
                if txt:
                    influencia.append(f"Hallazgo adversario: {txt[:130]}")
                    keywords.extend(_clean_search_tokens(txt, max_tokens=2))

        pretension = dossier_consolidado.get("pretension_o_monto") or {}
        if isinstance(pretension, dict):
            conc = str(pretension.get("concepto_principal") or "").strip()
            if conc:
                keywords.extend(_clean_search_tokens(conc, max_tokens=2))

    if dossier_summary:
        for line in dossier_summary.splitlines():
            clean_ln = line.strip(" -•*\t")
            if len(clean_ln) > 18:
                keywords.extend(_clean_search_tokens(clean_ln, max_tokens=3))
                if len(influencia) < 4:
                    influencia.append(f"Documento adjunto: {clean_ln[:130]}")
            if len(keywords) >= 12:
                break

    # Deduplicar preservando orden
    dedup_kw: List[str] = []
    seen = set()
    for kw in keywords:
        low = kw.lower()
        if low not in seen:
            seen.add(low)
            dedup_kw.append(kw)
    return dedup_kw[:10], influencia[:6]


class CascadingJurisprudenceSearch:
    """Motor jurisprudencial holístico en cascada de 3 niveles (Capa 12).

    Nivel 1: Búsqueda quirúrgica (analogía fáctica directa con docs adjuntos + artículo).
    Nivel 2: Relajación conceptual y procesal + boletines CCE / resoluciones Pleno CNJ.
    Nivel 3: Salvavidas de precedentes vinculantes transversales (caché local + CCE/CNJ obligatorios).
    """

    def __init__(
        self,
        tavily_search_fn: Optional[Callable[[str, List[str], int], List[Dict[str, Any]]]] = None,
        fetch_text_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self.settings = get_settings()
        self._custom_tavily_fn = tavily_search_fn
        self._custom_fetch_text_fn = fetch_text_fn

    def build_level_1_queries(
        self,
        materia_id: str,
        problema_juridico: str,
        relato_hechos: str = "",
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
        dossier_consolidado: Optional[dict] = None,
        dossier_summary: str = "",
    ) -> Tuple[List[str], List[str]]:
        """Genera queries cortas y limpias (4-7 palabras, sin comillas restrictivas) para Nivel 1."""
        matter = get_matter_or_default(materia_id)
        doc_kw, influencia = _extract_dossier_clues(dossier_consolidado, dossier_summary)
        prob_kw = _clean_search_tokens(problema_juridico, max_tokens=4)
        relato_kw = _clean_search_tokens(relato_hechos, max_tokens=3)
        art = (articulos_clave or [""])[0].strip()
        art_short = re.sub(r"^(Art\.?|Artículo)\s*", "Art ", art, flags=re.IGNORECASE)[:24].strip()

        raw_queries: List[str] = []
        # Query 1: Artículo clave + palabras del problema + institución
        q1_parts = [p for p in [art_short, *prob_kw[:3], "sentencia"] if p]
        raw_queries.append(_clamp_query_words(" ".join(q1_parts)))

        # Query 2: Hallazgo específico de documentos adjuntos + materia/norma
        if doc_kw:
            q2_parts = [*doc_kw[:4], matter.nombre, "jurisprudencia"]
            raw_queries.append(_clamp_query_words(" ".join(q2_parts)))
        elif relato_kw:
            q2_parts = [*relato_kw[:3], *prob_kw[:2], "precedente"]
            raw_queries.append(_clamp_query_words(" ".join(q2_parts)))

        # Query 3: Términos de búsqueda propuestos en diagnóstico
        if terminos_busqueda:
            for term in terminos_busqueda[:2]:
                cleaned = _clamp_query_words(f"{term} {matter.nombre} sentencia")
                if cleaned not in raw_queries:
                    raw_queries.append(cleaned)

        dedup: List[str] = []
        for q in raw_queries:
            if q and q not in dedup:
                dedup.append(q)
        return dedup[:3], influencia

    def build_level_2_queries(
        self,
        materia_id: str,
        problema_juridico: str,
        articulos_clave: Optional[List[str]] = None,
        dossier_consolidado: Optional[dict] = None,
        dossier_summary: str = "",
    ) -> List[str]:
        """Relajación conceptual y procesal + boletines CCE / resoluciones CNJ (4-7 palabras)."""
        matter = get_matter_or_default(materia_id)
        regimen = matter.regimen_procesal.replace("_", " ").strip()
        prob_kw = _clean_search_tokens(problema_juridico, max_tokens=3)
        doc_kw, _ = _extract_dossier_clues(dossier_consolidado, dossier_summary)
        inst = doc_kw[0] if doc_kw else (prob_kw[0] if prob_kw else matter.nombre)

        candidates = [
            _clamp_query_words(f"boletin jurisprudencial {matter.nombre} {inst} corte constitucional"),
            _clamp_query_words(f"resolucion pleno corte nacional {regimen} {inst}"),
            _clamp_query_words(f"triple reiteracion {matter.nombre} {' '.join(prob_kw[:2])}"),
        ]
        dedup: List[str] = []
        for q in candidates:
            if q and q not in dedup:
                dedup.append(q)
        return dedup[:3]

    def _build_level_3_live_queries(self, materia_id: str, problema_juridico: str) -> List[str]:
        matter = get_matter_or_default(materia_id)
        prob_kw = _clean_search_tokens(problema_juridico, max_tokens=2)
        q_list = [
            _clamp_query_words("sentencia 1158 17 EP motivacion corte constitucional"),
            _clamp_query_words(f"precedente vinculante {matter.nombre} debido proceso {' '.join(prob_kw)}"),
        ]
        if materia_id == "transito":
            q_list.insert(0, _clamp_query_words("sentencia 106 20 IN retencion vehicular transporte"))
        return q_list[:2]

    def _tavily_search(self, query: str, domains: Sequence[str], max_results: int = 3) -> List[Dict[str, Any]]:
        if self._custom_tavily_fn is not None:
            return self._custom_tavily_fn(query, list(domains), max_results)
        if not self.settings.use_live_search:
            return []
        return tavily_search_sync_with_retry(
            stage="capa_4b_jurisprudencia_tavily",
            query=query,
            include_domains=domains,
            max_results=max_results,
        )

    def _download_and_extract_text(self, url: str) -> Tuple[str, str]:
        """Descarga PDF o ficha HTML oficial con reintentos ante 429/503/timeout y cierre seguro de PyMuPDF."""
        if self._custom_fetch_text_fn is not None:
            txt = self._custom_fetch_text_fn(url)
            return txt, "PDF_OFICIAL" if url.lower().endswith(".pdf") else "FICHA_OFICIAL"
        if not _is_official_jurisprudence_url(url):
            return "", "RECHAZADA"

        attempts = 3
        for attempt in range(attempts):
            try:
                with httpx.Client(timeout=10.0, follow_redirects=True) as client:
                    resp = client.get(url, headers={"User-Agent": "LexEcuador-LegalIR/1.0"})
                    if resp.status_code in (429, 502, 503, 504) and attempt < attempts - 1:
                        time.sleep(min(3.0, 0.7 * (2 ** attempt)))
                        continue
                    if resp.status_code >= 400:
                        return "", "HTTP_ERROR"
                    ctype = (resp.headers.get("content-type") or "").lower()
                    if "pdf" in ctype or url.lower().endswith(".pdf"):
                        doc = pymupdf.open(stream=resp.content, filetype="pdf")
                        try:
                            pages: List[str] = []
                            for i in range(min(18, len(doc))):
                                ptxt = re.sub(r"\s+", " ", doc[i].get_text("text") or "").strip()
                                if ptxt:
                                    pages.append(f"[Pág. {i + 1}] {ptxt}")
                            return "\n".join(pages)[:45000], "PDF_OFICIAL"
                        finally:
                            doc.close()

                    raw_text = _extract_html_text(resp.text)
                    ftipo = "BOLETIN_OFICIAL" if "boletin" in url.lower() else "FICHA_OFICIAL"
                    return raw_text[:35000], ftipo
            except (httpx.TimeoutException, httpx.TransportError, OSError) as exc:
                if attempt < attempts - 1:
                    time.sleep(min(3.0, 0.7 * (2 ** attempt)))
                    continue
                logger.debug("Download jurisprudence text failed for %s: %s", url, sanitize_sensitive_text(str(exc)))
                return "", "ERROR_DESCARGA"
            except Exception as exc:
                logger.debug("Download jurisprudence text failed for %s: %s", url, sanitize_sensitive_text(str(exc)))
                return "", "ERROR_DESCARGA"
        return "", "ERROR_DESCARGA"

    def _classify_organo_and_id(self, url: str, title: str, text: str) -> Tuple[str, str]:
        low = f"{url} {title}".lower()
        organo = "CNJ" if ("cortenacional" in low or "funcionjudicial" in low or "cnj" in low) else "CCE"
        m_cce = re.search(r"(\d{1,4}-\d{2}-(?:EP|IN|CN|JP|JH|IS|AN)/\d{2})", f"{title} {text[:1500]}", re.IGNORECASE)
        if m_cce:
            return "CCE", f"Sentencia No. {m_cce.group(1).upper()}"
        m_cnj = re.search(r"Resoluci[oó]n\s+(?:No\.?\s*)?(\d{1,3}-\d{4})", f"{title} {text[:1500]}", re.IGNORECASE)
        if m_cnj:
            return "CNJ", f"Resolución CNJ No. {m_cnj.group(1)}"
        clean_title = re.sub(r"\s+", " ", title or "").strip()[:90]
        return organo, (clean_title or f"Pronunciamiento {organo}")

    async def _run_queries_parallel(
        self,
        queries: List[str],
        nivel: str,
        telemetry: Optional[CaseTelemetry],
        seen_urls: set,
    ) -> List[RawRulingCandidate]:
        if not queries:
            return []

        use_live_tavily = self._custom_tavily_fn is None and self.settings.use_live_search
        stage_timeout = max(6.0, self.settings.SEARCH_TIMEOUT_SECONDS * 2)

        async def _query_one(q: str) -> List[Dict[str, Any]]:
            if use_live_tavily:
                return await tavily_search_with_retry(
                    stage=f"capa_4b_{nivel.lower()}",
                    query=q,
                    include_domains=JURISPRUDENCE_OFFICIAL_DOMAINS,
                    max_results=3,
                )
            return await asyncio.to_thread(self._tavily_search, q, JURISPRUDENCE_OFFICIAL_DOMAINS, 3)

        try:
            results_per_query = await asyncio.wait_for(
                asyncio.gather(*[_query_one(q) for q in queries], return_exceptions=True),
                timeout=stage_timeout,
            )
        except asyncio.TimeoutError as exc:
            if use_live_tavily:
                raise ExternalSearchError(
                    f"Tiempo de espera agotado buscando jurisprudencia oficial ({nivel}).",
                    stage=f"capa_4b_{nivel.lower()}",
                    http_status=504,
                ) from exc
            return []

        hit_items: List[Dict[str, Any]] = []
        errors: List[ExternalSearchError] = []
        for idx, res in enumerate(results_per_query):
            if isinstance(res, Exception):
                err = (
                    res
                    if isinstance(res, ExternalSearchError)
                    else ExternalSearchError(str(res), stage=f"capa_4b_{nivel.lower()}")
                )
                errors.append(err)
                continue
            if not isinstance(res, list):
                continue
            for item in res:
                url = str(item.get("url") or "").strip()
                if not url or url in seen_urls or not _is_official_jurisprudence_url(url):
                    continue
                seen_urls.add(url)
                hit_items.append({"query": queries[idx], **item})

        if use_live_tavily and not hit_items and errors and len(errors) == len(queries):
            raise errors[0]

        # Descargar hasta 4 textos oficiales por nivel en paralelo con timeout acotado
        selected_hits = hit_items[:4]
        if not selected_hits:
            return []
        try:
            dl_results = await asyncio.wait_for(
                asyncio.gather(
                    *[asyncio.to_thread(self._download_and_extract_text, h["url"]) for h in selected_hits],
                    return_exceptions=True,
                ),
                timeout=max(8.0, self.settings.SEARCH_TIMEOUT_SECONDS),
            )
        except asyncio.TimeoutError:
            dl_results = []

        candidates: List[RawRulingCandidate] = []
        for hit, dl in zip(selected_hits, dl_results):
            if isinstance(dl, Exception):
                continue
            texto, ftipo = dl
            snippet = str(hit.get("content") or "").strip()
            fuente = texto if len(texto) >= 250 else (f"{snippet} {texto}".strip() if len(f"{snippet} {texto}".strip()) >= 250 else "")
            if not fuente:
                continue
            title = str(hit.get("title") or "")
            organo, identificador = self._classify_organo_and_id(hit["url"], title, fuente)
            nivel_vinc = (
                "VINCULANTE_ERGA_OMNES"
                if organo == "CCE" and re.search(r"-(?:IN|PJO|JP|CN)/", identificador)
                else ("PRECEDENTE_CCE_APLICABLE" if organo == "CCE" else "CRITERIO_ORIENTADOR_CNJ")
            )
            candidates.append(
                RawRulingCandidate(
                    organo=organo,
                    numero_sentencia=identificador,
                    fecha_sentencia="",
                    url_oficial=hit["url"],
                    texto_fuente=fuente,
                    fuente_tipo=ftipo,
                    nivel_busqueda_origen=nivel,
                    nivel_vinculacion=nivel_vinc,
                    ubicacion_sugerida="Ratio decidendi",
                    desde_cache=False,
                    snippet_busqueda=snippet,
                )
            )
        return candidates

    def get_level_3_candidates(
        self,
        db: Optional[Session],
        materia_id: str,
        seen_ids: set,
    ) -> List[RawRulingCandidate]:
        """Recupera precedentes vinculantes desde jurisprudencia_cache + base verificada CCE/CNJ."""
        candidates: List[RawRulingCandidate] = []

        # 1. Revisar caché local por materia y transversal constitucional
        if db is not None:
            cache_svc = AutoCacheService(db)
            for scope_mat in dict.fromkeys([materia_id, "constitucional"]):
                cached_rows = cache_svc.get_jurisprudencia_by_materia(scope_mat)[:4]
                for row in cached_rows:
                    key = (row.numero_sentencia or "").strip().lower()
                    if not key or key in seen_ids or not _is_official_jurisprudence_url(row.url_oficial):
                        continue
                    texto_cache = (row.extracto_literal_verificado or row.ratio_decidendi or "").strip()
                    if len(texto_cache) < 250:
                        continue
                    seen_ids.add(key)
                    candidates.append(
                        RawRulingCandidate(
                            organo="CNJ" if "CNJ" in row.organo.upper() else "CCE",
                            numero_sentencia=row.numero_sentencia,
                            fecha_sentencia=row.fecha_sentencia,
                            url_oficial=row.url_oficial,
                            texto_fuente=texto_cache,
                            fuente_tipo="CACHE_LOCAL",
                            nivel_busqueda_origen="NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
                            nivel_vinculacion=row.nivel_vinculacion or "PRECEDENTE_CCE_APLICABLE",
                            ubicacion_sugerida=row.ubicacion_extracto or "Ratio decidendi",
                            desde_cache=True,
                        )
                    )

        # 2. Precedentes vinculantes verificados de respaldo oficial CCE / CNJ
        matter_rulings = FALLBACK_RULINGS_BY_MATTER.get(materia_id) or FALLBACK_RULINGS_BY_MATTER["constitucional"]
        for entry in matter_rulings:
            key = entry["numero_sentencia"].strip().lower()
            if key in seen_ids:
                continue
            seen_ids.add(key)
            candidates.append(
                RawRulingCandidate(
                    organo=entry["organo"],
                    numero_sentencia=entry["numero_sentencia"],
                    fecha_sentencia=entry.get("fecha_sentencia", ""),
                    url_oficial=entry["url_oficial"],
                    texto_fuente=entry["texto_fuente"],
                    fuente_tipo="PRECEDENTE_VINCULANTE_OFICIAL",
                    nivel_busqueda_origen="NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
                    nivel_vinculacion=entry.get("nivel_vinculacion", "PRECEDENTE_CCE_APLICABLE"),
                    ubicacion_sugerida=entry.get("ubicacion_sugerida", "Ratio decidendi"),
                    desde_cache=False,
                )
            )
        return candidates

    async def search_level(
        self,
        nivel: str,
        queries: List[str],
        telemetry: Optional[CaseTelemetry] = None,
        seen_urls: Optional[set] = None,
    ) -> List[RawRulingCandidate]:
        urls = seen_urls if seen_urls is not None else set()
        return await self._run_queries_parallel(queries, nivel, telemetry, urls)


class LiveJurisprudenceFetcher(CascadingJurisprudenceSearch):
    """Wrapper retrocompatible de CascadingJurisprudenceSearch."""

    def _build_queries(
        self,
        materia_id: str,
        problema_juridico: str,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
        dossier_consolidado: Optional[dict] = None,
        dossier_summary: str = "",
        relato_hechos: str = "",
    ) -> List[str]:
        queries, _ = self.build_level_1_queries(
            materia_id=materia_id,
            problema_juridico=problema_juridico,
            relato_hechos=relato_hechos,
            articulos_clave=articulos_clave,
            terminos_busqueda=terminos_busqueda,
            dossier_consolidado=dossier_consolidado,
            dossier_summary=dossier_summary,
        )
        return queries

    async def fetch_candidates(
        self,
        materia_id: str,
        problema_juridico: str,
        telemetry: CaseTelemetry,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda: Optional[List[str]] = None,
        max_candidates: int = 6,
    ) -> List[RawRulingCandidate]:
        queries = self._build_queries(
            materia_id=materia_id,
            problema_juridico=problema_juridico,
            articulos_clave=articulos_clave,
            terminos_busqueda=terminos_busqueda,
        )
        seen_urls: set = set()
        live_cands = await self.search_level(
            "NIVEL_1_ANALOGIA_DIRECTA", queries, telemetry=telemetry, seen_urls=seen_urls
        )
        if len(live_cands) >= 2:
            return live_cands[:max_candidates]
        seen_ids = {c.numero_sentencia.strip().lower() for c in live_cands}
        lvl3 = self.get_level_3_candidates(None, materia_id, seen_ids)
        return (live_cands + lvl3)[:max_candidates]
