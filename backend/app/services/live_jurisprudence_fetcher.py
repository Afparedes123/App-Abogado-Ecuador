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
from app.domain.ruling_guards import is_blacklisted_ruling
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
# Cada entrada contiene un extracto literal oficial extenso (>= 250 chars) obtenido de fuentes .gob.ec
# con órgano exacto, número de sentencia/resolución, fecha real, URL oficial y ubicación estructural exacta.
FALLBACK_RULINGS_BY_MATTER: Dict[str, List[Dict[str, str]]] = {
    "transito": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 106-20-IN/24",
            "fecha_sentencia": "2024-08-22",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOicxOThiNjMxMy0yYzZkLTQ3OTctOTM0My1mYTg0OGQxNGRkYzcucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Resumen (Pág. 1) y Párrs. 42-43 (Pág. 13)",
            "texto_fuente": (
                "Resumen (Pág. 1): La Corte Constitucional acepta parcialmente la acción pública de inconstitucionalidad "
                "presentada en contra del artículo 386 párrafo tercero numeral 1 del COIP. En su análisis, determina que: "
                "(i) el extracto de la norma impugnada que prescribe “que realice un servicio diferente para el que fue "
                "autorizado”, podría ser contrario al principio de mínima intervención penal, derecho al trabajo y derecho "
                "a la libertad de empresa y libertad de contratación, por lo tanto, será constitucional siempre que se "
                "entienda que el servicio de transporte de pasajeros o bienes que realice el conductor cuente con una "
                "regulación que prevea la posibilidad de obtener la respectiva autorización; y, (ii) el extracto que reza "
                "“y retención del vehículo por el plazo mínimo de siete días”, es inconstitucional por ser contrario al "
                "principio de legalidad sancionatoria en la dimensión de taxatividad, debido a que no determina un plazo "
                "máximo para la sanción, por lo tanto, se lo sustituye por el siguiente texto “y retención del vehículo "
                "por el plazo máximo de siete días”. Párrs. 42-43 (Pág. 13): Respecto a los distintos supuestos de la "
                "norma impugnada, para entender su alcance es preciso remitirse a lo dispuesto en el artículo 17 del COIP "
                "y tomar en consideración lo dispuesto en la Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad "
                "Vial (LOTTTSV) a efectos de delimitar la conducta punible."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 03-2015",
            "fecha_sentencia": "2015-05-06",
            "url_oficial": "https://www.cortenacional.gob.ec/precedentes-jurisprudenciales-obligatorios/",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Precedente Jurisprudencial Obligatorio (Resolución No. 03-2015)",
            "texto_fuente": (
                "La resolución mediante la cual se declare la existencia de un precedente jurisprudencial contendrá únicamente "
                "el punto de derecho respecto del cual se ha producido la triple reiteración, el señalamiento de la fecha de "
                "los fallos y los datos de identificación del proceso; se publicará en el Registro Oficial a fin de que tenga "
                "efecto generalmente obligatorio. Resolución No. 03-2015: Declara como PRECEDENTE JURISPRUDENCIAL OBLIGATORIO "
                "el siguiente punto de derecho: No cabe recurso de casación contra las sentencias dictadas en los procedimientos "
                "por contravenciones comunes, de tránsito, de violencia contra la mujer o miembros del núcleo familiar, ni "
                "cometidas por adolescentes."
            ),
        },
    ],
    "laboral": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 02-2025",
            "fecha_sentencia": "2025-01-22",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2025/02-2025-Calculo-indemnizacion-por-despido-intempestivo.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Artículo 1 y Artículo 2 (Pág. 6)",
            "texto_fuente": (
                "Artículo 1.- Declarar como precedente jurisprudencial obligatorio, el siguiente punto de derecho: “La remuneración "
                "que deberá aplicarse para el cálculo de las indemnizaciones que correspondan por despido intempestivo será la "
                "última percibida, siempre que esta sea más favorable para la o el trabajador. De esta forma, se preferirá siempre "
                "la última mejor remuneración, la misma que podría corresponder a la del mes previo, o la del mismo mes en que se "
                "produjo el despido”. Artículo 2.- Esta resolución tendrá efectos generales y obligatorios, inclusive para la propia "
                "Corte Nacional de Justicia, sin perjuicio del cambio de criterio jurisprudencial en la forma y modo determinados "
                "por el segundo inciso del artículo 185 de la Constitución de la República del Ecuador."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 07-2026",
            "fecha_sentencia": "2026-06-24",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2026/07-2026-Cuantia-estimativa-respecto-a-obligaciones-economicas-reales-del-empleador.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Precedente Jurisprudencial Obligatorio (Resolución No. 07-2026)",
            "texto_fuente": (
                "Resolución No. 07-2026: Declara como PRECEDENTE JURISPRUDENCIAL OBLIGATORIO el siguiente punto de derecho: “En "
                "materia laboral, la cuantía establecida en la demanda es estimativa respecto a las obligaciones económicas reales "
                "del empleador. Por consiguiente, el juez laboral tiene la obligación ineludible de ordenar el pago de los valores "
                "que resulten por derechos laborales reconocidos en sentencia aun cuando dichos valores superen la cuantía reclamada "
                "en la demanda». Dado en la ciudad de San Francisco de Quito, Distrito Metropolitano, en el Salón de Sesiones del "
                "Pleno de la Corte Nacional de Justicia, a los veinticuatro días del mes de junio del año dos mil veintiséis."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1617-16-EP/21",
            "fecha_sentencia": "2021-03-03",
            "url_oficial": "https://www.corteconstitucional.gob.ec/sentencia-1617-16-ep-21/",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Puntos P2 y P3 (Acta de finiquito y justicia ordinaria)",
            "texto_fuente": (
                "P2. La Corte advirtió que los jueces de apelación no analizaron si la desvinculación por despido intempestivo "
                "del accionante de Petroecuador EP, vulneró los derechos constitucionales alegados en la AP, y prescindiendo de "
                "aquello declararon su improcedencia, bajo el criterio de que, al tratarse de un asunto de mera legalidad, existían "
                "otros mecanismos legales ordinarios. P3. En sentencia de mérito, la Corte descartó que el cese de funciones del "
                "accionante haya vulnerado alguno de los derechos alegados en el proceso de origen. Además, puntualizó que el hecho "
                "de que el accionante haya aceptado los valores liquidados, a través del acta de finiquito, no limitaba su accionar "
                "ante la justicia ordinaria, conforme las disposiciones infraconstitucionales que rigen la materia laboral."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
    ],
    "civil_sucesiones": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 07-2025",
            "fecha_sentencia": "2025-03-26",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2025/07-2025-Singularizacion-de-inmueble-en-prescripcion-y-reivindicacion.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Artículo 1 y Artículo 2 (Precedente Jurisprudencial Obligatorio)",
            "texto_fuente": (
                "La Corte Nacional de Justicia declaró como precedente jurisprudencial obligatorio el siguiente punto de derecho: "
                "“El requisito de la singularización del inmueble, tiene diferentes connotaciones en la acción de reivindicación "
                "y en la de prescripción extraordinaria adquisitiva de dominio. En la reivindicación no es necesaria una determinación "
                "exacta de los linderos y superficie del bien inmueble objeto de litigio; en tanto que, en la acción de prescripción "
                "extraordinaria adquisitiva de dominio, se debe exigir, precisión y claridad en tales determinaciones, no solo respecto "
                "de su ubicación geográfica sino también su cabida y linderos, con la finalidad de que no se afecten derechos de terceros. "
                "En los casos de usucapión, únicamente serán tolerables las diferencias en cuanto a las dimensiones o linderos, cuando "
                "las mismas sean mínimas o respondan a un error en medidas pequeñas o situaciones singulares; situación que deberá ser "
                "valorada por el juez en el marco de la sana crítica.” Artículo 2.- Esta resolución tendrá efectos generales y obligatorios."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 462-22-EP/25",
            "fecha_sentencia": "2025-05-15",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/eyJjYXJwZXRhIjoidHJhbWl0ZSIsInV1aWQiOiJiYzUyODExMy1iOTg2LTRjZTctODRhMS1lY2NmNTVkNWRjZmMucGRmIn0=",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párrs. 28 y 34 (Págs. 7-9)",
            "texto_fuente": (
                "28. Concretamente respecto al acto de citación, esta Corte ha resaltado que “[…] cumple un rol fundamental dentro "
                "de todo proceso judicial, ya que permite al demandado conocer el contenido de la demanda. Lo contrario, vulnera "
                "directamente el ejercicio del derecho de defensa y la garantía de contradicción establecidos en la Constitución”. "
                "Así, se ha sentado el precedente de que la citación, que garantiza a la parte demandada la posibilidad de ejercer "
                "su derecho a la defensa, es una actividad procesal reglada que, si no se realiza, o no se observan las normas del caso, "
                "vulnera el derecho a la defensa. 34. Por lo señalado, para la resolución del presente caso es necesario identificar si el "
                "domicilio provisto por la demandante en el proceso de origen es ajeno al del accionante; así, a fin de determinar que "
                "la citación se realizó en un domicilio que no correspondía al accionante, éste necesariamente deberá demostrar lo "
                "contrario, proveyendo de elementos probatorios a su disposición que conduzcan a concluir, por ejemplo, (a) que su "
                "domicilio es diferente, o en su defecto; (b) que la acción de la entrega de las boletas no se hizo conforme la ley."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
    ],
    "penal_vif": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 22-20-CN/24",
            "fecha_sentencia": "2024-12-19",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/fichaSentencia?numero=22-20-CN%2F24",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 52, 84 y Decisión numeral 5",
            "texto_fuente": (
                "52. Así, este derecho cumple un rol que consiste en tratar al investigado o imputado, respectivamente, como si fuera "
                "inocente hasta que exista una sentencia en firme que declare su responsabilidad penal. 84. Como ya lo ha recalcado "
                "esta Corte en reiteradas ocasiones, cualquier otra medida alternativa aplicable y eficaz deberá primar ante la medida "
                "privativa de libertad, pues esta responde a un criterio de ultima ratio. Decisión numeral 5: Principalmente, las "
                "autoridades judiciales que conozcan y resuelvan acciones de hábeas corpus y las encargadas de resolver solicitudes "
                "de revisión de medidas cautelares en materia penal, deberán: i) analizar y motivar con una alta carga argumentativa "
                "si venció o no el plazo razonable, para lo cual tendrán que observar el tipo de procedimiento, la gravedad del caso, "
                "su complejidad, la actividad procesal del interesado, la conducta de las autoridades judiciales y la afectación generada "
                "en la situación jurídica de la persona involucrada en el proceso."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1965-18-EP/21",
            "fecha_sentencia": "2021-11-17",
            "url_oficial": "https://www.corteconstitucional.gob.ec/sentencia-1965-18-ep-21/",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Puntos P1 y P2 (Garantía del doble conforme penal)",
            "texto_fuente": (
                "P1: En voto de mayoría, la Corte Constitucional determinó que los jueces de la Corte Nacional de justicia (CNJ), "
                "al inadmitir un recurso de casación planteado dentro de un proceso penal, vulneraron la garantía del doble conforme. "
                "En ejercicio del control incidental de constitucionalidad, la Corte encontró que la vulneración se originó en la "
                "ausencia en la legislación procesal penal, de un recurso apto para garantizarlo cuando una persona es declarada "
                "culpable por primera vez en segunda instancia. P2: La CCE dispuso que, desde la ejecutoria de la sentencia, la CNJ "
                "cuente con un plazo de dos meses para regular provisionalmente, a través de una resolución, un recurso que garantice "
                "el derecho al doble conforme de las personas que son condenadas por primera ocasión en segunda instancia, de conformidad "
                "con los parámetros establecidos en la sentencia."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 14-2021",
            "fecha_sentencia": "2021-12-15",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Fuerza-de-Ley/2021/14-2021-Aclara-el-Art-534-COIP.pdf",
            "nivel_vinculacion": "CRITERIO_ORIENTADOR_CNJ",
            "ubicacion_sugerida": "Artículo 3 numerales 1, 2 y 3 (Art. 534 COIP)",
            "texto_fuente": (
                "Art. 3. - La resolución de prisión preventiva debe estar motivada considerando los requisitos establecidos en el artículo "
                "534 del Código Orgánico Integral Penal y contendrá al menos: 1. Una relación de cómo los hechos delictivos que se imputan "
                "a la persona procesada, se ajustan a un delito de acción penal pública sancionado con una pena privativa de libertad superior "
                "a un año. 2. Que los elementos aportados por Fiscalía, permiten razonadamente concluir que es probable que la persona procesada "
                "sea autor o cómplice del hecho imputado. La sola existencia de indicios de responsabilidad no constituye razón suficiente para "
                "ordenar la prisión preventiva. 3. La justificación de que las medidas cautelares alternativas son insuficientes para evitar el "
                "riesgo procesal, y que la prisión preventiva se dicta cumpliendo los principios de idoneidad, necesidad y proporcionalidad."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
    ],
    "constitucional": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 001-16-PJO-CC",
            "fecha_sentencia": "2016-03-22",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/eyJjYXJwZXRhIjoiYWxmcmVzY28iLCJ1dWlkIjoiZjc2NzRlNWEtODkzMy00NjkzLWFkODMtMWY3YTcxMGMwZjRiLnBkZiJ9",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 30 y 63 (Jurisprudencia vinculante)",
            "texto_fuente": (
                "30. La acción de protección de los derechos, como garantía jurisdiccional, es un mecanismo procesal judicial al "
                "alcance de todos los ciudadanos, reconocido en la Constitución para que en caso de que sus derechos hayan sido "
                "vulnerados por una autoridad pública o personas privadas, estos puedan obtener su restablecimiento y una posterior "
                "reparación por el daño causado, con lo cual la acción de protección es la realización de un derecho constitucional/humano "
                "en sí mismo. 63. Es así que el requerimiento de la \"inexistencia de otro mecanismo de defensa judicial adecuado y eficaz "
                "para proteger el derecho violado\" no va orientado a impedir la activación de la justicia constitucional, sino que precautela "
                "que esta sea invocada cuando la materia que la motiva requiera verdaderamente de un pronunciamiento de esta índole y no "
                "ordinario; cuando el ámbito constitucional del derecho de las personas sea vulnerado."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1852-21-EP/25",
            "fecha_sentencia": "2025-02-14",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/eyJjYXJwZXRhIjoidHJhbWl0ZSIsInV1aWQiOiIwYzQxNTFhNC0xNzMzLTRiNTUtYTFlOS05N2ZmYTU3OGU0MWEucGRmIn0=",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párrs. 18, 20.1 y 20.2 (Garantía de motivación)",
            "texto_fuente": (
                "18. De manera que, la Corte reitera que el artículo 76.7.l contiene la siguiente regla sobre la garantía de la "
                "motivación: Si la motivación de un acto de autoridad pública contiene una argumentación jurídica carente de "
                "fundamentación normativa o de fundamentación fáctica suficientes (supuesto de hecho), entonces, esa decisión es "
                "nula (consecuencia jurídica). 20.1. Cuando el supuesto de hecho de esa regla se incumple de manera total, es decir, "
                "si la fundamentación normativa o la fáctica son absolutamente insuficientes porque efectivamente no se da ninguna "
                "razón para fundamentar el juicio de derecho o el juicio de hecho, hay inexistencia de motivación. 20.2. Cuando el "
                "supuesto de hecho de esa regla se incumple de manera parcial, es decir, si la fundamentación fáctica o jurídica –si "
                "bien ambas existen– son relativamente insuficientes porque no llegan a satisfacer el estándar de suficiencia "
                "motivacional, hay insuficiencia de motivación en sentido estricto."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 2539-18-EP/24",
            "fecha_sentencia": "2024-06-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/fichaSentencia?numero=2539-18-EP%2F24",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párrs. 24 y 29 (Vía ordinaria vs. Acción de Protección)",
            "texto_fuente": (
                "Párr. 24. En los casos que requieran el establecimiento de situaciones complejas, la vía ordinaria o inclusive la "
                "sede arbitral –si fuera aplicable– resulta la opción más adecuada porque posibilita un mayor debate, contradicción "
                "y práctica de pruebas. Párr. 29. En otras causas en las que la Corte ha evidenciado un claro caso de manifiesta "
                "improcedencia de la acción de protección ha señalado que un reenvío sería inoficioso, esto ya que no existe otra "
                "decisión posible (i.e. distinta al archivo de la causa)."
            ),
        },
    ],
    "administrativo": [
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 11-2025",
            "fecha_sentencia": "2025-05-21",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2025/11-2025-Control-de-legalidad-de-actuaciones-administrativas.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Artículo 1 y Artículo 2 (Págs. 6-7)",
            "texto_fuente": (
                "Artículo 1.- Declarar como precedente jurisprudencial obligatorio el siguiente punto de derecho: “El control "
                "jurisdiccional de legalidad de las actuaciones administrativas, cuya competencia está asignada a los tribunales "
                "distritales de lo Contencioso Administrativo, se refiere no solo a los puntos de derecho formulados por las partes, "
                "sino que alcanza al control relativo a todos los aspectos relacionados a la controversia judicial y a aquellos que "
                "tienen relación directa con ella, que comporten control de legalidad de los antecedentes o fundamentos de la controversia "
                "de que se trate; por tanto, de justificarse la existencia de afectaciones al ordenamiento jurídico pertinente al caso, "
                "debe adoptar las medidas encaminadas a restablecer el imperio de la norma jurídica y garantizar su efectiva vigencia”. "
                "Artículo 2.- Esta resolución tendrá efectos generales y obligatorios, inclusive para la propia Corte Nacional de Justicia."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 13-2015",
            "fecha_sentencia": "2015-10-07",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2015/13-2015-Caducidad-demandas-contencioso-administrativas.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Precedente Jurisprudencial Obligatorio, literales a, b y c",
            "texto_fuente": (
                "Resolución No. 13-2015: Declara como PRECEDENTE JURISPRUDENCIAL OBLIGATORIO el siguiente punto de derecho: "
                "a) Los jueces de los tribunales distritales de lo contencioso administrativo, mediante auto definitivo inadmitirán "
                "a trámite la demanda, cuando verifiquen que se produjo la caducidad del ejercicio del derecho para presentar la demanda "
                "en la vía contencioso administrativa. Este auto es susceptible de recurso de casación; b) Operada la caducidad a "
                "petición de parte o de oficio, al juzgador de instancia o casación le está vedado entrar a considerar otros aspectos "
                "procesales para pronunciar sentencia de fondo o mérito; y, c) La clase de recurso que se propone se determina únicamente "
                "por la pretensión que mueve al accionante para promover la acción y corresponde al Tribunal así señalarlo, sin "
                "considerar la calificación que al mismo haya dado el proponente."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 09-2024",
            "fecha_sentencia": "2024-06-19",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/Resoluciones/Precedentes/2024/09-2024-Prescripcion-sancionaes-disciplinarias-Art-92-LOSEP.pdf",
            "nivel_vinculacion": "JURISPRUDENCIA_TRIPLE_REITERACION",
            "ubicacion_sugerida": "Artículo 1 y Artículo 2 (Art. 92 LOSEP)",
            "texto_fuente": (
                "RESUELVE: Artículo 1. - Declarar como precedente jurisprudencial obligatorio, el siguiente punto de derecho: El término "
                "de noventa días para que opere la prescripción para imponer sanciones disciplinarias, previsto en el inciso segundo del "
                "artículo 92 de la LOSEP, debe contarse desde que cualquier autoridad de la entidad pública haya conocido el cometimiento "
                "de una presunta infracción disciplinaria. Artículo 2. - Esta Resolución tendrá efectos generales y obligatorios, inclusive "
                "para la propia Corte Nacional de Justicia, sin perjuicio del cambio de criterio jurisprudencial en la forma y modo "
                "determinados por el segundo inciso del artículo 185 de la Constitución de la República del Ecuador."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
    ],
    "familia_ninez": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1357-23-EP/26",
            "fecha_sentencia": "2026-02-05",
            "url_oficial": "https://www.funcionjudicial.gob.ec/resources/pdf/sentencia%20cc%201357-23-EP26.pdf",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 52, 53 y 54 (Págs. 12-13)",
            "texto_fuente": (
                "Párr. 52. En consecuencia, condicionar la eficacia temporal del derecho a alimentos al impulso procesal de la "
                "parte actora o a la citación del alimentante desnaturaliza la finalidad misma de esta prestación y resulta "
                "incompatible con el principio del interés superior del niño. Párr. 53. En cuanto al segundo elemento de la regla "
                "antes enunciada, esta transgresión a la norma legal impidió que la beneficiaria de la pensión alimenticia pueda "
                "acceder al derecho que le asistía desde el momento en que legalmente le correspondía, esto es, desde la "
                "presentación de la demanda en 2014. En consecuencia, se cumple el segundo elemento de la regla contenida en el "
                "párrafo 39 ut supra. Párr. 54. Verificado el supuesto de hecho, corresponde aplicar la consecuencia jurídica prevista "
                "y concluir que la actuación judicial vulneró el derecho a la seguridad jurídica, en tanto se apartó del contenido "
                "de una norma legal previa, clara y aplicable al caso concreto, lo cual tuvo como efecto la afectación del derecho "
                "a alimentos de la beneficiaria y, con ello, del principio del interés superior del niño."
            ),
        },
        {
            "organo": "CNJ",
            "numero_sentencia": "Resolución CNJ No. 12-2025",
            "fecha_sentencia": "2025-06-11",
            "url_oficial": "https://www.cortenacional.gob.ec/resoluciones-con-fuerza-de-ley/",
            "nivel_vinculacion": "CRITERIO_ORIENTADOR_CNJ",
            "ubicacion_sugerida": "Resolución con fuerza de ley No. 12-2025 (Art. Innumerado 5 CONA)",
            "texto_fuente": (
                "Resolución No. 12-2025: Aclara las dudas respecto de la aplicación del artículo innumerado 5 del Código de la "
                "Niñez y Adolescencia, agregado por el Artículo Único de la Ley s/n promulgada en el Suplemento del Registro "
                "Oficial No. 643 de 28 de julio de 2009, relativo a las personas obligadas a la prestación de alimentos cuando "
                "el obligado principal sea una persona con discapacidad, indicando que “En los procesos de alimentos de niñas, "
                "niños, adolescentes y personas discapacitadas, cuando la parte demandada alegue no poder cumplir esta obligación "
                "por tener una discapacidad, además de justificar tal condición, deberá demostrar que la misma no le permite "
                "ejercer una actividad económica productiva, correspondiéndole probar que carece de cualquier otra fuente de "
                "ingresos alternativa. Establecidas estas condiciones, la jueza o juez contará con los obligados subsidiarios para "
                "resolver lo que corresponda”."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 012-17-SIN-CC",
            "fecha_sentencia": "2017-05-10",
            "url_oficial": "https://www.cortenacional.gob.ec/resources/consultas_absueltas/No_Penales/Civil/14.pdf",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Constitucionalidad condicionada Art. 25 CONA y Art. 137-138 COGEP",
            "texto_fuente": (
                "La Corte Constitucional en Resolución No. 12-2017-CC (Sentencia No. 012-17-SIN-CC), de fecha 10 de mayo de 2017, "
                "declara la constitucionalidad condicionada de este artículo, por lo que se entenderá constitucional solo con la "
                "siguiente interpretación: “La prohibición de la salida del país, como medida de apremio personal se dispondrá "
                "únicamente respecto de los obligados principales a satisfacer el derecho a alimentos”. Asimismo, respecto del "
                "Art. 137 COGEP señaló: “No cabe apremio personal en contra de las o los obligados subsidiarios ni garantes; o, "
                "en contra de personas discapacitadas o que padezcan una enfermedad catastrófica o de alta complejidad que le "
                "impidan el ejercicio de actividades laborales.”"
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
            ),
        },
    ],
    "mercantil_inquilinato": [
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 369-20-EP/24",
            "fecha_sentencia": "2024-04-11",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOic1MGJjZmQzNC00ZDBjLTQ4M2ItYjBkNC0yNWI3NTIxZTI4ZDYucGRmJ30=",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Resumen y Párrs. 12-13 (Art. 42 Ley de Inquilinato)",
            "texto_fuente": (
                "Resumen: La Corte Constitucional, desestima la acción extraordinaria de protección presentada en contra de una "
                "sentencia de la Unidad Judicial con sede en el cantón Loja emitida en un juicio de inquilinato. Como cuestión "
                "previa, se encuentra que el accionante no agotó el recurso idóneo, pues el recurso de apelación presentado se "
                "entendió como no deducido por razones atribuibles al mismo accionante. 12. Antes de analizar el fondo de los "
                "cargos argumentados en la demanda, la Corte Constitucional verificará si el accionante, previo a presentar la "
                "acción extraordinaria de protección, agotó los recursos ordinarios y extraordinarios disponibles en el ordenamiento "
                "jurídico, o en su defecto, ha demostrado si tales recursos resultaban ineficaces o que su falta de interposición "
                "no fue producto de su negligencia."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 2539-18-EP/24",
            "fecha_sentencia": "2024-06-20",
            "url_oficial": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/fichaSentencia?numero=2539-18-EP%2F24",
            "nivel_vinculacion": "PRECEDENTE_CCE_APLICABLE",
            "ubicacion_sugerida": "Párrs. 24 y 29 (Vía ordinaria y arbitral en controversias complejas)",
            "texto_fuente": (
                "Párr. 24. En los casos que requieran el establecimiento de situaciones complejas, la vía ordinaria o inclusive la "
                "sede arbitral –si fuera aplicable– resulta la opción más adecuada porque posibilita un mayor debate, contradicción "
                "y práctica de pruebas. Párr. 29. En otras causas en las que la Corte ha evidenciado un claro caso de manifiesta "
                "improcedencia de la acción de protección ha señalado que un reenvío sería inoficioso, esto ya que no existe otra "
                "decisión posible (i.e. distinta al archivo de la causa)."
            ),
        },
        {
            "organo": "CCE",
            "numero_sentencia": "Sentencia No. 1158-17-EP/21",
            "fecha_sentencia": "2021-10-20",
            "url_oficial": "https://esacc.corteconstitucional.gob.ec/storage/api/v1/10_DWL_FL/e2NhcnBldGE6J3RyYW1pdGUnLCB1dWlkOidkYjI2NzM0NS05MjE2LTQ1ZDMtOGE5Ny03YTg2ZTAyMmYwYmYucGRmJ30=",
            "nivel_vinculacion": "VINCULANTE_ERGA_OMNES",
            "ubicacion_sugerida": "Párrs. 26 y 28 (Págs. 8-10)",
            "texto_fuente": (
                "26. Como se aprecia, esta disposición constitucional garantiza el derecho al debido proceso y, en particular, "
                "el derecho a la defensa de la siguiente manera: prescribe que una resolución del poder público “será nula” "
                "–es decir, la autoridad competente deberá invalidarla– “si en la resolución no se enuncian las normas o "
                "principios jurídicos en que se funda y no se explica la pertinencia de su aplicación a los antecedentes de "
                "hecho”. En consecuencia, como ha establecido esta Corte, la garantía de la motivación específicamente busca "
                "asegurar, so pena de nulidad de la resolución de autoridad pública, que la motivación reúna ciertos “elementos "
                "argumentativos mínimos” establecidos en esa misma disposición. 28. La garantía de la motivación, entonces, exige "
                "que la motivación sea suficiente, independientemente de si también es correcta, o sea, al margen de si es la "
                "mejor argumentación posible conforme al Derecho y conforme a los hechos. Es decir, la mencionada garantía exige "
                "que la motivación contenga: (i) una fundamentación normativa suficiente, sea o no correcta conforme al Derecho; "
                "y, (ii) una fundamentación fáctica suficiente, sea o no correcta conforme a los hechos."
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
            blocked, _ = is_blacklisted_ruling(identificador, f"{title} {fuente[:2000]}", hit["url"])
            if blocked:
                logger.info("Sentencia bloqueada por guardia temática/existencia: %s (%s)", identificador, hit["url"])
                continue
            m_fecha = re.search(
                r"(?:\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de(?:l\s+año)?\s+\d{4}\b|\b\d{4}-\d{2}-\d{2}\b)",
                fuente[:1800],
                re.IGNORECASE,
            )
            fecha_hint = m_fecha.group(0) if m_fecha else ""
            m_pag = re.search(r"\[(P[áa]g\.?\s*\d+)\]", fuente[:1500], re.IGNORECASE)
            ubicacion_init = m_pag.group(1) if m_pag else "Texto oficial verificado"
            nivel_vinc = (
                "VINCULANTE_ERGA_OMNES"
                if organo == "CCE" and re.search(r"-(?:IN|PJO|JP|CN)/", identificador)
                else ("PRECEDENTE_CCE_APLICABLE" if organo == "CCE" else "CRITERIO_ORIENTADOR_CNJ")
            )
            candidates.append(
                RawRulingCandidate(
                    organo=organo,
                    numero_sentencia=identificador,
                    fecha_sentencia=fecha_hint,
                    url_oficial=hit["url"],
                    texto_fuente=fuente,
                    fuente_tipo=ftipo,
                    nivel_busqueda_origen=nivel,
                    nivel_vinculacion=nivel_vinc,
                    ubicacion_sugerida=ubicacion_init,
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
        canonical_materia = get_matter_or_default(materia_id).id

        # 1. Revisar caché local por materia y transversal constitucional
        if db is not None:
            cache_svc = AutoCacheService(db)
            for scope_mat in dict.fromkeys([canonical_materia, materia_id, "constitucional"]):
                cached_rows = cache_svc.get_jurisprudencia_by_materia(scope_mat)[:4]
                for row in cached_rows:
                    key = (row.numero_sentencia or "").strip().lower()
                    if not key or key in seen_ids or not _is_official_jurisprudence_url(row.url_oficial):
                        continue
                    texto_cache = (row.extracto_literal_verificado or row.ratio_decidendi or "").strip()
                    if len(texto_cache) < 250:
                        continue
                    blocked, _ = is_blacklisted_ruling(row.numero_sentencia, texto_cache, row.url_oficial)
                    if blocked:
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
                            ubicacion_sugerida=row.ubicacion_extracto or "Cuerpo del fallo verificado",
                            desde_cache=True,
                        )
                    )

        # 2. Precedentes vinculantes verificados de respaldo oficial CCE / CNJ
        matter_rulings = FALLBACK_RULINGS_BY_MATTER.get(canonical_materia) or FALLBACK_RULINGS_BY_MATTER["constitucional"]
        for entry in matter_rulings:
            key = entry["numero_sentencia"].strip().lower()
            if key in seen_ids:
                continue
            blocked, _ = is_blacklisted_ruling(
                entry["numero_sentencia"],
                entry["texto_fuente"],
                entry["url_oficial"],
            )
            if blocked:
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
                    ubicacion_sugerida=entry.get("ubicacion_sugerida", "Cuerpo del fallo verificado"),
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
