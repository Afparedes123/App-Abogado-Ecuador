from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from app.domain.ruling_guards import is_blacklisted_ruling

logger = logging.getLogger(__name__)

_STORAGE_PDF_DIR = Path(__file__).resolve().parents[2] / "storage" / "normativa_pdfs"

_CONCRETE_RULING_ID_RE = re.compile(
    r"(?:"
    r"\b\d{1,4}-\d{2}-[A-Z]{2,4}/\d{2,4}\b"
    r"|\b\d{1,4}-\d{2}-S[A-Z]{2,3}-CC\b"
    r"|\b\d{1,4}-\d{2}-SEP-CC\b"
    r"|\bNo\.\s*\d{1,4}-\d{2,4}(?:-[A-Z0-9]+)?\b"
    r"|\bAbsoluci[oó]n\s+de\s+Consulta[^\n.;]{0,60}20\d{2}\b"
    r"|\bResoluci[oó]n\s+(?:No\.?\s*)?\d{1,3}-\d{4}\b"
    r")",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class StatuteAnchor:
    key: str
    codigo: str
    slug_biblioteca: str
    articulo: str
    titulo: str
    contenido_esencial: str
    trampa_frecuente: str
    keywords: Tuple[str, ...]
    matters: Tuple[str, ...] = ("all",)


STATUTE_CANONICAL_ANCHORS: Tuple[StatuteAnchor, ...] = (
    StatuteAnchor(
        key="COGEP_332",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 332",
        titulo="Procedencia del Procedimiento Sumario",
        contenido_esencial=(
            "Enumera las causas que se tramitan por procedimiento sumario: num. 1 las ordenadas "
            "por la ley; num. 2 posesión efectiva/obra nueva/acciones posesorias; num. 3 pretensión "
            "relacionada con determinación de prestación de alimentos, tenencia, visitas y patria potestad; "
            "num. 4 divorcio contencioso; num. 5 controversias laborales por despido intempestivo/vistas buenas; "
            "num. 6 honorarios profesionales. NO regula medidas cautelares ni providencias preventivas."
        ),
        trampa_frecuente=(
            "NUNCA citar el Art. 332 COGEP como 'regla general de medidas cautelares' ni como fundamento de "
            "'prohibición de salida del país autónoma'. Es exclusivamente norma de vía procedimental sumaria."
        ),
        keywords=(
            "332", "sumario", "alimentos", "tenencia", "visitas", "prohibicion de salida",
            "prohibición de salida", "arraigo", "medida cautelar", "cautelar", "divorcio", "despido",
        ),
        matters=("familia_ninez", "civil_inquilinato", "laboral", "all"),
    ),
    StatuteAnchor(
        key="COGEP_333",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 333",
        titulo="Reglas del Procedimiento Sumario",
        contenido_esencial=(
            "Regula los términos del sumario: no cabe reforma de demanda salvo hecho nuevo; contestación "
            "en 15 días (10 días en materia de niñez y adolescencia o despido ineficaz); audiencia única "
            "en dos fases dentro de 30 días desde la contestación (máximo 20 días en niñez y adolescencia)."
        ),
        trampa_frecuente="No confundir el término de 15 días general del sumario con los 10 días en niñez/alimentos.",
        keywords=("333", "sumario", "audiencia unica", "audiencia única", "alimentos", "ninez", "niñez", "termino"),
        matters=("familia_ninez", "civil_inquilinato", "laboral"),
    ),
    StatuteAnchor(
        key="COGEP_124",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 124",
        titulo="Procedencia de Providencias Preventivas",
        contenido_esencial=(
            "Todo acreedor puede solicitar providencias preventivas (secuestro, retención, prohibición de "
            "enajenar bienes y arraigo) antes de presentar su demanda o en cualquier estado del juicio "
            "en primera instancia, justificando la existencia del crédito y el peligro en la demora / riesgo de elusión."
        ),
        trampa_frecuente=(
            "Las providencias preventivas del Art. 124 COGEP exigen crédito/obligación exigible y carga "
            "procesal estricta de presentar demanda principal dentro de 15 días (Art. 133 COGEP)."
        ),
        keywords=("124", "providencia preventiva", "providencias preventivas", "cautelar", "medida", "arraigo", "retencion", "secuestro"),
        matters=("familia_ninez", "civil_inquilinato", "all"),
    ),
    StatuteAnchor(
        key="COGEP_131",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 131",
        titulo="Arraigo (Providencia Preventiva Civil)",
        contenido_esencial=(
            "La o el acreedor que tema que la o el deudor se ausente del país para eludir el cumplimiento de "
            "una obligación puede solicitar al juzgador competente que prohíba ausentarse al deudor mientras "
            "no constituya garantía suficiente o cumpla los requisitos legales."
        ),
        trampa_frecuente=(
            "En obligados alimentarios no existe previamente deuda líquida exigible sin sentencia/resolución previa; "
            "los jueces de familia suelen rechazar arraigo previo autónomo sin demanda principal o título de ejecución."
        ),
        keywords=("131", "arraigo", "prohibicion de salida", "prohibición de salida", "ausentarse", "deudor", "preventiva"),
        matters=("familia_ninez", "civil_inquilinato", "all"),
    ),
    StatuteAnchor(
        key="COGEP_133",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 133",
        titulo="Caducidad de Providencias Preventivas",
        contenido_esencial=(
            "Las providencias preventivas, si no se propone la demanda en lo principal, caducarán en el "
            "término fatal de quince días de ordenadas o de que se hizo exigible la obligación."
        ),
        trampa_frecuente="Omitir el plazo fatal de 15 días para demandar lo principal convierte la preventiva en caduca.",
        keywords=("133", "caducidad", "quince dias", "15 dias", "15 días", "preventiva", "arraigo", "demanda principal"),
        matters=("familia_ninez", "civil_inquilinato", "all"),
    ),
    StatuteAnchor(
        key="CONA_INN_25",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Art. Innumerado 25",
        titulo="Prohibición de salida del país en Alimentos",
        contenido_esencial=(
            "A petición de parte, en la primera providencia, la jueza o juez decretará sin notificación previa "
            "la prohibición de ausentarse del territorio nacional del obligado principal, comunicándola de inmediato "
            "a Migración. Conforme a la Absolución de Consulta de Presidencia CNJ (24-04-2018), constituye una "
            "medida cautelar específica de alimentos ordenable desde la calificación de la demanda hasta antes "
            "de la audiencia única."
        ),
        trampa_frecuente=(
            "Requiere demanda judicial de alimentos (o proceso judicial de ejecución en curso) con primera "
            "providencia judicial; NO puede decretarla un mediador ni existe automáticamente sin juicio iniciado."
        ),
        keywords=("alimentos", "prohibicion de salida", "prohibición de salida", "salida del pais", "salida del país", "migracion", "migración", "primera providencia", "25", "cona", "apremio"),
        matters=("familia_ninez", "all"),
    ),
    StatuteAnchor(
        key="CONA_INN_2",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Art. Innumerado 2",
        titulo="Derecho a Alimentos y Obligados Subsidiarios",
        contenido_esencial=(
            "El derecho a alimentos es intransferible, intransmisible, irrenunciable, imprescriptible e inembargable. "
            "Los padres son titulares principales de la obligación; los obligados subsidiarios (abuelos, hermanos, tíos) "
            "solo responden ante ausencia, impedimento, insuficiencia o discapacidad probada de los principales."
        ),
        trampa_frecuente="No debe solicitarse prohibición de salida o apremio indistinto contra subsidiarios sin orden legal.",
        keywords=("alimentos", "obligado", "subsidiario", "padres", "abuelos", "cona"),
        matters=("familia_ninez",),
    ),
    StatuteAnchor(
        key="CONA_INN_26",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Art. Innumerado 26",
        titulo="Medidas Cautelares Reales y Personales en Alimentos",
        contenido_esencial=(
            "Faculta a la jueza o juez a ordenar desde la primera providencia prohibición de enajenar, retención "
            "de rentas o remuneraciones y prohibición de salida del país hasta garantizar las pensiones alimenticias."
        ),
        trampa_frecuente="Siempre presupone competencia judicial en causa de alimentos o incidente de ejecución.",
        keywords=("alimentos", "medida cautelar", "retencion", "enajenar", "cona", "26"),
        matters=("familia_ninez",),
    ),
    StatuteAnchor(
        key="CONA_INN_27",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Art. Innumerado 27",
        titulo="Solvencia, Garantía y Apremio en Alimentos",
        contenido_esencial=(
            "Para levantar la prohibición de salida del país el obligado debe rendir garantía suficiente que cubra "
            "al menos seis meses o el plazo del viaje según corresponda. La Sentencia CCE 012-17-SIN-CC moduló la "
            "proporcionalidad de los apremios personales por pensiones impagas."
        ),
        trampa_frecuente="El levantamiento exige caución/garantía suficiente verificada judicialmente.",
        keywords=("alimentos", "garantia", "garantía", "caucion", "caución", "apremio", "levantar", "salida"),
        matters=("familia_ninez",),
    ),
    StatuteAnchor(
        key="LAM_47",
        codigo="LAM",
        slug_biblioteca="ley_arbitraje_mediacion",
        articulo="Art. 47",
        titulo="Efectos del Acta de Mediación",
        contenido_esencial=(
            "El acta de mediación en que conste el acuerdo total o parcial tiene efecto de sentencia ejecutoriada "
            "y cosa juzgada y se ejecutará del mismo modo que las sentencias de última instancia siguiendo la vía "
            "de apremio/ejecución (Art. 363 num. 3 COGEP). El mediador CARECE de potestad coercitiva (imperium) "
            "para dictar prohibiciones de salida del país, oficiar a Migración o ordenar apremios."
        ),
        trampa_frecuente=(
            "JAMÁS afirmar que un acta o centro de mediación decreta prohibición de salida del país por sí mismo; "
            "solo el juez en fase de ejecución (si hay incumplimiento) o en juicio judicial de alimentos puede ordenarla."
        ),
        keywords=("mediacion", "mediación", "acta de mediacion", "acta de mediación", "mediador", "acuerdo", "alimentos", "salida"),
        matters=("familia_ninez", "civil_inquilinato", "laboral", "all"),
    ),
    StatuteAnchor(
        key="COGEP_363",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 363",
        titulo="Títulos de Ejecución (incluye Acta de Mediación num. 3)",
        contenido_esencial=(
            "Son títulos de ejecución: 1. Sentencia ejecutoriada; 2. Laudo arbitral; 3. Acta de mediación; "
            "4. Contrato de prenda y reserva de dominio; etc. Si el obligado incumple un acta de mediación de "
            "alimentos, se inicia ejecución ante el juez competente para requerir mandamiento de ejecución y medidas."
        ),
        trampa_frecuente="Distinguir Art. 363 COGEP (Títulos de Ejecución) de Art. 347 COGEP (Títulos Ejecutivos).",
        keywords=("363", "titulo de ejecucion", "título de ejecución", "acta de mediacion", "mediacion", "ejecucion", "mandamiento"),
        matters=("familia_ninez", "civil_inquilinato", "laboral", "all"),
    ),
    StatuteAnchor(
        key="COGEP_347",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 347",
        titulo="Títulos Ejecutivos",
        contenido_esencial=(
            "Son títulos ejecutivos: declaración de parte ante juzgador, copia y compulsa de escritura pública, "
            "documentos privados reconocidos judicialmente, letras de cambio, pagarés a la orden, testamentos, "
            "transacción extrajudicial, entre otros."
        ),
        trampa_frecuente="El acta de mediación NO es título ejecutivo del Art. 347; es título de ejecución del Art. 363 num. 3.",
        keywords=("347", "titulo ejecutivo", "título ejecutivo", "pagare", "pagaré", "letra", "escritura"),
        matters=("civil_inquilinato",),
    ),
    StatuteAnchor(
        key="COGEP_142",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 142",
        titulo="Contenido de la Demanda (COGEP)",
        contenido_esencial=(
            "Fija los 13 requisitos formales de la demanda en materias no penales (designación del juzgador, "
            "identificación de partes, narración de hechos, fundamentos de derecho, anuncio de pruebas, pretensión, cuantía)."
        ),
        trampa_frecuente="Prohibido invocar Art. 142 COGEP en escritos penales o de tránsito regulados por el COIP.",
        keywords=("142", "demanda", "requisitos", "cuantia", "cuantía", "pretension"),
        matters=("civil_inquilinato", "familia_ninez", "laboral", "administrativo"),
    ),
    StatuteAnchor(
        key="COGEP_146",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 146",
        titulo="Calificación de la Demanda",
        contenido_esencial=(
            "Presentada la demanda, el juzgador la calificará en el término máximo de cinco días verificando "
            "requisitos legales; si no los cumple, dispondrá completarla o aclararla en cinco días bajo archivo."
        ),
        trampa_frecuente="En niñez/alimentos, la prohibición de salida Art. Innumerado 25 CONA se solicita para que conste desde el auto de calificación.",
        keywords=("146", "calificacion", "calificación", "primera providencia", "demanda", "cinco dias"),
        matters=("familia_ninez", "civil_inquilinato", "laboral", "administrativo"),
    ),
    StatuteAnchor(
        key="COGEP_151",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 151",
        titulo="Forma y Contenido de la Contestación a la Demanda",
        contenido_esencial=(
            "La contestación a la demanda deberá presentarse por escrito cumpliendo requisitos de la demanda "
            "y pronunciándose expresamente sobre cada hecho, documentos y excepciones."
        ),
        trampa_frecuente="No aplica a materia penal ni contravenciones de tránsito (COIP).",
        keywords=("151", "contestacion", "contestación", "excepciones"),
        matters=("civil_inquilinato", "familia_ninez", "laboral", "administrativo"),
    ),
    StatuteAnchor(
        key="COGEP_153",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 153",
        titulo="Excepciones Previas Taxativas",
        contenido_esencial=(
            "Lista cerrada de excepciones previas: incompetencia, incapacidad, falta de legitimación, "
            "error en forma de proponer demanda, litispendencia, prescripción, caducidad, cosa juzgada, "
            "transacción y existencia de convenio o compromiso arbitral."
        ),
        trampa_frecuente="Prohibido invocar excepciones previas del Art. 153 COGEP en procesos penales o tránsito COIP.",
        keywords=("153", "excepciones previas", "incompetencia", "caducidad", "prescripcion", "litispendencia"),
        matters=("civil_inquilinato", "familia_ninez", "laboral", "administrativo"),
    ),
    StatuteAnchor(
        key="COGEP_154",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 154",
        titulo="Procedencia de Excepciones Previas Subsanables e Insubsanables",
        contenido_esencial="Regula los efectos procesales en audiencia según si la excepción previa es subsanable o insubsanable.",
        trampa_frecuente="No confundir con defensas penales ni usar en procesos COIP.",
        keywords=("154", "excepcion previa", "subsanable", "archivo"),
        matters=("civil_inquilinato", "civil_sucesiones", "laboral", "administrativo"),
    ),
    StatuteAnchor(
        key="COGEP_152_159_160",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Arts. 152, 159, 160, 162 y 164",
        titulo="Anuncio Probatorio en Contestación, Oportunidad, Admisibilidad y Sana Crítica",
        contenido_esencial=(
            "La contestación debe anunciar todos los medios probatorios de descargo especificando objeto, "
            "pertinencia, conducencia y utilidad (Arts. 152, 159 y 160 COGEP); la carga de probar los hechos "
            "alegados recae sobre quien los afirma (Art. 162) y la prueba se valora en conjunto bajo la sana crítica (Art. 164)."
        ),
        trampa_frecuente="No anunciar prueba genérica sin precisar objeto y pertinencia; la falta de anuncio precluye la prueba en audiencia.",
        keywords=("152", "159", "160", "162", "164", "prueba", "pertinencia", "conducencia", "utilidad", "sana critica", "contestacion"),
        matters=("familia_ninez", "civil_inquilinato", "civil_sucesiones", "laboral", "administrativo", "mercantil_inquilinato", "all"),
    ),
    StatuteAnchor(
        key="COGEP_294_SANEAMIENTO",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 294",
        titulo="Saneamiento Procesal en Audiencia Preliminar / Única",
        contenido_esencial=(
            "En la fase inicial de la audiencia (o primera fase de audiencia única, Art. 333.4 COGEP), la o el juzgador "
            "resolverá sobre excepciones previas, validez del proceso y saneamiento de errores formales o de digitación (ej. acta de sorteo)."
        ),
        trampa_frecuente="Los errores materiales de digitación o acta de sorteo se corrigen en saneamiento sin nulidad cuando no causan indefensión.",
        keywords=("294", "saneamiento", "acta de sorteo", "error de digitacion", "audiencia unica", "audiencia preliminar"),
        matters=("familia_ninez", "civil_inquilinato", "civil_sucesiones", "laboral", "administrativo", "mercantil_inquilinato"),
    ),
    StatuteAnchor(
        key="CONA_INN_9_10",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Arts. Innumerados 9 y 10 (R.O.S. 643)",
        titulo="Alimentos con Presunción de Paternidad y Gratuidad de Examen ADN",
        contenido_esencial=(
            "El Art. Innumerado 9 regula la demanda de alimentos con presunción de paternidad/maternidad y examen "
            "comparativo de ADN (fijación definitiva supeditada al vínculo filial). El Art. Innumerado 10 dispone "
            "que el examen de ADN se practicará de forma GRATUITA en laboratorios o entidades públicas acreditadas "
            "cuando el obligado carezca de recursos económicos o justifique insuficiencia económica."
        ),
        trampa_frecuente="Nunca afirmar que el demandado debe costear obligatoriamente ADN privado si acredita falta de ingresos; corresponde invocar gratuidad Art. Innumerado 10 CONA.",
        keywords=("adn", "paternidad", "filiacion", "filiación", "presuncion", "presunción", "gratuidad", "gratuito", "alimentos", "innumerado 9", "innumerado 10"),
        matters=("familia_ninez",),
    ),
    StatuteAnchor(
        key="CONA_INN_15_43",
        codigo="CONA",
        slug_biblioteca="cona",
        articulo="Arts. Innumerados 15 y 43 (R.O.S. 643)",
        titulo="Parámetros y Tabla de Pensiones Alimenticias Mínimas (SBU / Nivel 1)",
        contenido_esencial=(
            "El juzgador debe aplicar la Tabla de Pensiones Alimenticias Mínimas ponderando los ingresos reales "
            "efectivamente acreditados del obligado; cuando no conste relación de dependencia ni ingresos superiores "
            "(trabajo informal/eventual), el cálculo corresponde estrictamente al Nivel 1 sobre la base de 1 Salario Básico Unificado (SBU)."
        ),
        trampa_frecuente="Exigir prueba objetiva de ingresos antes de fijar montos superiores al Nivel 1 SBU; el IESS/SRI en cero desvirtúa suposiciones sin respaldo.",
        keywords=("alimentos", "tabla", "pension", "pensión", "sbu", "salario basico", "informal", "iess", "sri", "innumerado 15", "innumerado 43"),
        matters=("familia_ninez",),
    ),
    StatuteAnchor(
        key="CC_139_157_189",
        codigo="Código Civil",
        slug_biblioteca="codigo_civil",
        articulo="Arts. 139, 157 y 189 y ss.",
        titulo="Sociedad Conyugal, Bienes Gananciales y Comunidad Indivisa Post-Divorcio",
        contenido_esencial=(
            "Los bienes adquiridos a título oneroso durante la vigencia del matrimonio integran el haber de la sociedad "
            "conyugal (Art. 157 CC); disuelta la sociedad por divorcio y mientras no se practique su liquidación, "
            "surge una comunidad indivisa de gananciales, por lo que la mera titularidad registral no equivale a dominio exclusivo ni renta personal."
        ),
        trampa_frecuente="En juicios de alimentos o ejecutivos, un bien adquirido dentro de un matrimonio anterior disuelto no constituye renta líquida disponible del demandado si pende de liquidación conyugal o lo posee el ex cónyuge.",
        keywords=("sociedad conyugal", "divorcio", "matrimonio", "ganancial", "liquidacion", "vehiculo", "volqueta", "terreno", "inmueble", "bienes"),
        matters=("familia_ninez", "civil_inquilinato", "civil_sucesiones", "mercantil_inquilinato"),
    ),
    StatuteAnchor(
        key="LOTTTSV_51_57_72",
        codigo="LOTTTSV",
        slug_biblioteca="lotttsv",
        articulo="Arts. 51, 57 y 72",
        titulo="Clasificación del Transporte Terrestre: Particular vs. Comercial",
        contenido_esencial=(
            "Distingue entre servicio de transporte particular (uso propio sin remuneración) y transporte comercial "
            "(Art. 57 LOTTTSV), el cual requiere obligatoriamente constitución en cooperativa o compañía y permiso "
            "de operación habilitante (Art. 72). Un vehículo matriculado como particular está legalmente impedido de operar comercialmente."
        ),
        trampa_frecuente="Un automotor particular (incluso pesado/volqueta) sin cooperativa ni permiso de operación no puede presumirse generador de ingresos comerciales remunerados.",
        keywords=("particular", "comercial", "volqueta", "vehiculo", "vehículo", "matricula", "matrícula", "permiso de operacion", "cooperativa", "transporte", "ant"),
        matters=("transito", "familia_ninez", "civil_inquilinato", "mercantil_inquilinato"),
    ),
    StatuteAnchor(
        key="COGEP_289",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 289",
        titulo="Procedencia del Procedimiento Ordinario",
        contenido_esencial=(
            "Se tramitarán por procedimiento ordinario todas aquellas pretensiones que no tengan previsto "
            "un trámite especial para su sustanciación (ej. nulidad de escritura, prescripción adquisitiva, daños)."
        ),
        trampa_frecuente="No usar sumario Art. 332 para nulidades o reivindicaciones ordinarias.",
        keywords=("289", "ordinario", "nulidad", "prescripcion adquisitiva", "reivindicacion"),
        matters=("civil_inquilinato",),
    ),
    StatuteAnchor(
        key="COGEP_306",
        codigo="COGEP",
        slug_biblioteca="cogep",
        articulo="Art. 306",
        titulo="Oportunidad de la Demanda Contencioso Administrativa y Tributaria",
        contenido_esencial=(
            "Establece los plazos de caducidad para accionar en vía contencioso-administrativa: 90 días en "
            "acción de plena jurisdicción o subjetiva, 3 años en lesividad, 5 años en materia contractual/objetiva."
        ),
        trampa_frecuente="Transcurridos 90 días, la vía subjetiva contenciosa suele haber caducado.",
        keywords=("306", "90 dias", "90 días", "caducidad", "contencioso", "administrativo", "destitucion", "sumario administrativo"),
        matters=("administrativo", "constitucional"),
    ),
    StatuteAnchor(
        key="LOGJCC_26",
        codigo="LOGJCC",
        slug_biblioteca="logjcc",
        articulo="Art. 26",
        titulo="Finalidad de las Medidas Cautelares Constitucionales",
        contenido_esencial=(
            "Las medidas cautelares constitucionales tienen por objeto evitar o cesar la amenaza o violación "
            "de los derechos reconocidos en la Constitución e instrumentos internacionales de derechos humanos."
        ),
        trampa_frecuente=(
            "No deben presentarse como atajo para obtener medidas preventivas patrimoniales o de alimentos "
            "ordinarias cuando existe juez y procedimiento legal específico (Art. 27 inc. 2 LOGJCC)."
        ),
        keywords=("26", "logjcc", "medidas cautelares constitucionales", "cautelar constitucional", "amenaza", "derechos"),
        matters=("constitucional", "familia_ninez", "all"),
    ),
    StatuteAnchor(
        key="LOGJCC_27",
        codigo="LOGJCC",
        slug_biblioteca="logjcc",
        articulo="Art. 27",
        titulo="Requisitos de las Medidas Cautelares Constitucionales",
        contenido_esencial=(
            "Proceden ante hechos que amenacen de modo inminente y grave con violar un derecho. "
            "NO proceden cuando existan medidas cautelares en las vías administrativas u ordinarias, "
            "ni para ejecutar órdenes judiciales ni contra providencias judiciales."
        ),
        trampa_frecuente="Prohibido proponer cautelar constitucional Art. 87 CRE cuando existe vía ordinaria idónea (como Arts. 124/131 COGEP o Art. Inn. 25 CONA).",
        keywords=("27", "logjcc", "medida cautelar", "inminente", "grave", "via ordinaria"),
        matters=("constitucional", "familia_ninez", "all"),
    ),
    StatuteAnchor(
        key="LOGJCC_40",
        codigo="LOGJCC",
        slug_biblioteca="logjcc",
        articulo="Art. 40",
        titulo="Requisitos de la Acción de Protección",
        contenido_esencial=(
            "Exige tres requisitos concurrentes: 1. Violación de un derecho constitucional; 2. Acción u omisión "
            "de autoridad pública o particular; 3. Inexistencia de otro mecanismo de defensa judicial adecuado y eficaz."
        ),
        trampa_frecuente="No basta alegar ilegalidad normativa; requiere real vulneración constitucional directa.",
        keywords=("40", "accion de proteccion", "acción de protección", "logjcc", "via adecuada"),
        matters=("constitucional", "administrativo"),
    ),
    StatuteAnchor(
        key="LOGJCC_42",
        codigo="LOGJCC",
        slug_biblioteca="logjcc",
        articulo="Art. 42",
        titulo="Causales de Improcedencia de la Acción de Protección",
        contenido_esencial=(
            "Es improcedente la acción de protección cuando de los hechos no se desprende violación de derechos "
            "constitucionales (num. 1) o cuando el acto administrativo pueda ser impugnado en la vía judicial, "
            "salvo que se demuestre que la vía no fuere adecuada ni eficaz (num. 4)."
        ),
        trampa_frecuente="Ignorar Art. 42 num. 1 y 4 lleva a inadmisión o rechazo directo en audiencia.",
        keywords=("42", "improcedencia", "accion de proteccion", "mera legalidad", "logjcc"),
        matters=("constitucional", "administrativo"),
    ),
    StatuteAnchor(
        key="CRE_66_14",
        codigo="CRE",
        slug_biblioteca="cre",
        articulo="Art. 66 num. 14",
        titulo="Libertad de Tránsito y Salida del País",
        contenido_esencial=(
            "Reconoce el derecho a transitar libremente y escoger residencia, así como entrar y salir libremente "
            "del país, cuyo ejercicio y restricción solo puede ordenarse por autoridad judicial competente en "
            "los casos expresamente establecidos en la Constitución y la ley."
        ),
        trampa_frecuente=(
            "Por reserva legal y reserva judicial del Art. 66 num. 14 CRE, la prohibición de salida del país "
            "exige orden de jueza o juez competente fundada en norma expresa (ej. Art. Inn. 25 CONA o Art. 131 COGEP)."
        ),
        keywords=("66", "transito", "tránsito", "prohibicion de salida", "prohibición de salida", "salida del pais", "libre circulacion"),
        matters=("familia_ninez", "constitucional", "all"),
    ),
    StatuteAnchor(
        key="CRE_44",
        codigo="CRE",
        slug_biblioteca="cre",
        articulo="Art. 44",
        titulo="Interés Superior de Niñas, Niños y Adolescentes",
        contenido_esencial=(
            "El Estado, la sociedad y la familia promoverán de forma prioritaria el desarrollo integral de niñas, "
            "niños y adolescentes y el principio de su interés superior; sus derechos prevalecerán sobre los de "
            "las demás personas dentro del marco constitucional."
        ),
        trampa_frecuente=(
            "Aunque fundamenta celeridad y tutela prioritaria en alimentos, no autoriza a crear competencias "
            "inexistentes ni faculta a un mediador a dictar prohibiciones de salida sin orden judicial."
        ),
        keywords=("44", "interes superior", "interés superior", "ninez", "niñez", "alimentos", "ninos"),
        matters=("familia_ninez", "constitucional"),
    ),
    StatuteAnchor(
        key="CRE_87",
        codigo="CRE",
        slug_biblioteca="cre",
        articulo="Art. 87",
        titulo="Medidas Cautelares Constitucionales",
        contenido_esencial=(
            "Se podrán ordenar medidas cautelares conjunta o independientemente de las acciones constitucionales "
            "de protección de derechos, con el objeto de evitar o hacer cesar la violación o amenaza de violación de un derecho."
        ),
        trampa_frecuente="Exige verificar subsidiariedad de Art. 27 LOGJCC.",
        keywords=("87", "cautelares constitucionales", "cre", "amenaza", "violacion"),
        matters=("constitucional", "all"),
    ),
    StatuteAnchor(
        key="COIP_385",
        codigo="COIP",
        slug_biblioteca="coip",
        articulo="Art. 385",
        titulo="Conducción de Vehículo en Estado de Embriaguez",
        contenido_esencial=(
            "Establece tres escalas según gramos de alcohol por litro de sangre: 0.3 a 0.8 g/l; >0.8 a 1.2 g/l; "
            "y >1.2 g/l (multa en SBU, reducción de puntos, privación de libertad de 5 a 30 días y retención de 24h), "
            "con pena agravada para transporte público/comercial/de carga."
        ),
        trampa_frecuente="Verificar cadena de custodia y calibración de alcoholímetro (Art. 454 COIP).",
        keywords=("385", "embriaguez", "alcohol", "transito", "tránsito", "sbu", "coip"),
        matters=("transito", "penal"),
    ),
    StatuteAnchor(
        key="COIP_386",
        codigo="COIP",
        slug_biblioteca="coip",
        articulo="Art. 386",
        titulo="Contravenciones de Tránsito de Primera Clase",
        contenido_esencial=(
            "Sanciona conducción sin licencia, exceso extremo de velocidad y transporte comercial/público sin "
            "título habilitante (num. 1, 2, 3 y parágrafos siguientes), considerando la Sentencia CCE 106-20-IN/24."
        ),
        trampa_frecuente="Aplicar criterios de tipicidad estricta (Art. 25 COIP) y Sentencia CCE 106-20-IN/24 sobre retención.",
        keywords=("386", "primera clase", "transporte", "titulo habilitante", "106-20-in", "transito", "tránsito"),
        matters=("transito",),
    ),
    StatuteAnchor(
        key="COIP_644",
        codigo="COIP",
        slug_biblioteca="coip",
        articulo="Art. 644",
        titulo="Inicio del Procedimiento Expedito de Contravenciones de Tránsito",
        contenido_esencial=(
            "Otorga el término fatal de tres días hábiles contados desde la citación con la boleta de tránsito "
            "para impugnarla ante el juzgador de contravenciones de tránsito competente."
        ),
        trampa_frecuente="Son 3 días HÁBILES (término), no días calendario; si vence, la citación queda en firme.",
        keywords=("644", "tres dias", "3 dias", "3 días", "impugnar", "boleta", "citacion", "transito", "tránsito"),
        matters=("transito",),
    ),
    StatuteAnchor(
        key="COIP_454",
        codigo="COIP",
        slug_biblioteca="coip",
        articulo="Art. 454",
        titulo="Principios de la Prueba Penal",
        contenido_esencial=(
            "Toda prueba debe obtenerse con respeto a derechos constitucionales y debido proceso; carecen de "
            "eficacia probatoria los actos que vulneren garantías o rompan cadena de custodia."
        ),
        trampa_frecuente="No invocar reglas probatorias civiles del COGEP en litigio penal/tránsito COIP.",
        keywords=("454", "prueba", "cadena de custodia", "ilicita", "ilícita", "exclusión", "exclusion", "coip"),
        matters=("penal", "transito"),
    ),
    StatuteAnchor(
        key="COIP_430",
        codigo="COIP",
        slug_biblioteca="coip",
        articulo="Art. 430",
        titulo="Contenido de la Denuncia Penal",
        contenido_esencial="Regula los requisitos de la denuncia ante Fiscalía (identificación, relato claro, presuntos responsables).",
        trampa_frecuente="No usar Art. 142 COGEP para denuncias penales.",
        keywords=("430", "denuncia", "fiscalia", "fiscalía", "coip"),
        matters=("penal",),
    ),
)

_HIGH_SIGNAL_ANCHOR_KEYS_BY_MATTER: Dict[str, Tuple[str, ...]] = {
    "familia_ninez": ("COGEP_332", "CONA_INN_25", "LAM_47", "COGEP_124", "COGEP_131", "COGEP_133", "COGEP_363", "CRE_66_14"),
    "civil_inquilinato": ("COGEP_124", "COGEP_131", "COGEP_133", "COGEP_289", "COGEP_332", "COGEP_347", "COGEP_363", "LAM_47"),
    "administrativo": ("COGEP_306", "LOGJCC_40", "LOGJCC_42", "COGEP_142", "COGEP_153"),
    "constitucional": ("LOGJCC_26", "LOGJCC_27", "LOGJCC_40", "LOGJCC_42", "CRE_87", "COGEP_306"),
    "transito": ("COIP_385", "COIP_386", "COIP_644", "COIP_454"),
    "penal": ("COIP_430", "COIP_454", "COIP_385", "COIP_644"),
    "laboral": ("COGEP_332", "COGEP_333", "COGEP_142", "COGEP_153", "LAM_47", "COGEP_363"),
}


def _try_extract_real_pdf_article(slug: str, article_label: str) -> str:
    """
    Lee extracto literal solo si existe en disco un PDF codificado REAL (>= 10 páginas).
    Evita usar PDFs stub de prueba (~2 KB) como fuente autoritativa.
    """
    pdf_path = _STORAGE_PDF_DIR / f"{slug}.pdf"
    if not pdf_path.exists():
        return ""
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(str(pdf_path))
        try:
            if doc.page_count < 10:
                return ""
            m_num = re.search(r"(?:Innumerado\s+)?(\d+)", article_label, re.IGNORECASE)
            if not m_num:
                return ""
            num = m_num.group(1)
            art_re = re.compile(rf"Art\.?\s*{re.escape(num)}\b", re.IGNORECASE)
            for page_idx in range(doc.page_count):
                text = doc.load_page(page_idx).get_text("text") or ""
                m = art_re.search(text)
                if m:
                    start = max(0, m.start())
                    snippet = re.sub(r"\s+", " ", text[start : start + 480]).strip()
                    return f"(PDF local pág. {page_idx + 1}): {snippet}"
        finally:
            doc.close()
    except Exception:
        return ""
    return ""


def get_relevant_statute_anchors(
    query_or_context: str,
    matter_id: str = "",
    *,
    max_anchors: int = 8,
    include_pdf_snippets: bool = True,
) -> List[Dict[str, str]]:
    """
    Selecciona anclas normativas canónicas relevantes al contexto para evitar
    errores de atribución de artículos (ej. confundir Art. 332 COGEP con medida cautelar).
    """
    q_low = (query_or_context or "").lower()
    matter_clean = (matter_id or "").strip().lower()

    scored: List[Tuple[int, StatuteAnchor]] = []
    priority_keys = set(_HIGH_SIGNAL_ANCHOR_KEYS_BY_MATTER.get(matter_clean, ()))

    # Detección directa de menciones a números de artículos en la consulta/contexto
    mentioned_nums = set(re.findall(r"\b(\d{1,3})\b", q_low))

    for anchor in STATUTE_CANONICAL_ANCHORS:
        score = 0
        if anchor.key in priority_keys:
            score += 4
        if matter_clean and matter_clean in anchor.matters:
            score += 3
        elif "all" in anchor.matters:
            score += 1

        for kw in anchor.keywords:
            if kw in q_low:
                score += 4 if len(kw) >= 5 else 2

        num_match = re.search(r"(\d+)", anchor.articulo)
        if num_match and num_match.group(1) in mentioned_nums:
            score += 8

        # Empuje específico para consultas de medidas previas / prohibición de salida / mediación
        if any(
            term in q_low
            for term in (
                "prohibicion de salida",
                "prohibición de salida",
                "salida del pais",
                "salida del país",
                "arraigo",
                "mediacion",
                "mediación",
                "cautelar",
                "preventiva",
            )
        ) and anchor.key in {"COGEP_332", "CONA_INN_25", "LAM_47", "COGEP_124", "COGEP_131", "COGEP_133", "COGEP_363", "CRE_66_14"}:
            score += 9

        # Empuje específico para contestación de alimentos / presunción paternidad / ADN / SBU / bienes gananciales
        if any(
            term in q_low
            for term in ("alimentos", "paternidad", "adn", "sbu", "tabla", "contestacion", "contestación")
        ) and anchor.key in {
            "COGEP_332",
            "COGEP_333",
            "COGEP_151",
            "COGEP_152_159_160",
            "COGEP_294_SANEAMIENTO",
            "CONA_INN_9_10",
            "CONA_INN_15_43",
        }:
            score += 8

        if score > 2:
            scored.append((score, anchor))

    scored.sort(key=lambda item: (-item[0], item[1].key))
    selected = [anchor for _, anchor in scored[:max_anchors]]

    out: List[Dict[str, str]] = []
    for anchor in selected:
        pdf_snippet = (
            _try_extract_real_pdf_article(anchor.slug_biblioteca, anchor.articulo)
            if include_pdf_snippets
            else ""
        )
        out.append(
            {
                "key": anchor.key,
                "codigo": anchor.codigo,
                "articulo": anchor.articulo,
                "titulo": anchor.titulo,
                "contenido_esencial": anchor.contenido_esencial,
                "trampa_frecuente": anchor.trampa_frecuente,
                "pdf_extracto": pdf_snippet,
            }
        )
    return out


def format_statute_anchors_for_prompt(
    query_or_context: str,
    matter_id: str = "",
    *,
    max_anchors: int = 12,
) -> str:
    anchors = get_relevant_statute_anchors(query_or_context, matter_id, max_anchors=max_anchors)
    if not anchors:
        return ""
    lines = [
        "ANCLAS NORMATIVAS VERIFICADAS (PROHIBIDO CONTRADECIR SU CONTENIDO O INVERTIR SU NATURALEZA PROCESAL):"
    ]
    for a in anchors:
        block = (
            f"- [{a['codigo']} {a['articulo']} — {a['titulo']}]: {a['contenido_esencial']} "
            f"TRAMPA A EVITAR: {a['trampa_frecuente']}"
        )
        if a["pdf_extracto"]:
            block += f" {a['pdf_extracto']}"
        lines.append(block)
    return "\n".join(lines)


def _split_sentences(text: str) -> List[str]:
    return [s for s in re.split(r"(?<=[.!?;:\n])\s+", text or "") if s.strip()]


def _has_verified_ruling_nearby(sentence: str, full_text: str, allowed_ruling_codes: Optional[Set[str]]) -> bool:
    idx = full_text.find(sentence)
    if idx < 0:
        window = sentence
    else:
        window = full_text[max(0, idx - 220) : min(len(full_text), idx + len(sentence) + 220)]
    found_ids = {m.strip() for m in _CONCRETE_RULING_ID_RE.findall(window) if m.strip()}
    if not found_ids:
        return False
    if not allowed_ruling_codes:
        return True
    allowed_low = {c.lower() for c in allowed_ruling_codes if c}
    for fid in found_ids:
        fid_low = fid.lower()
        if fid_low in allowed_low or any(fid_low in a or a in fid_low for a in allowed_low):
            return True
    return False


def detect_statute_misattributions_and_vague_rulings(
    text: str,
    allowed_ruling_codes: Optional[Set[str]] = None,
) -> List[Dict[str, str]]:
    """
    Detecta de forma determinista errores jurídicos graves de atribución normativa
    y apelaciones vagas a jurisprudencia inexistente/no verificada.
    """
    if not text or not text.strip():
        return []

    findings: List[Dict[str, str]] = []
    seen_codes: Set[str] = set()
    sentences = _split_sentences(text)

    for sent in sentences:
        s_low = sent.lower()

        # 1. Art. 332 COGEP usado falsamente como medida cautelar / providencia preventiva / prohibición de salida autónoma
        mentions_332_cogep = bool(
            re.search(r"\b(?:art(?:[ií]culo|\.)?\s*(?:no\.?\s*)?332\b.{0,70}\bcogep|\bcogep\b.{0,70}\b(?:art(?:[ií]culo|\.)?\s*)?332\b)", s_low)
        )
        if mentions_332_cogep:
            misuse_cautelar = bool(
                re.search(
                    r"(?:medidas?\s+cautelar|providencias?\s+preventiva|cautelar(?:es)?\s+(?:aut[oó]noma|urgente|bajo)|"
                    r"regla\s+general\s+(?:del\s+art|cautelar)|protecci[oó]n\s+aut[oó]noma|"
                    r"bajo\s+(?:la\s+regla\s+general\s+del\s+|el\s+)?art(?:[ií]culo|\.)?\s*332|"
                    r"amparo\s+del\s+art(?:[ií]culo|\.)?\s*332.{0,45}(?:cautelar|prohibici[oó]n|arraigo|preventiva))",
                    s_low,
                )
            )
            clarifying_context = bool(
                re.search(
                    r"(?:no\s+(?:es|regula|constituye)\s+(?:una\s+)?(?:medida\s+cautelar|providencia\s+preventiva|regla\s+cautelar)|"
                    r"no\s+trata\s+sobre\s+medidas\s+cautelares|"
                    r"excluye\s+que\s+el\s+art\.?\s*332\s+sea\s+cautelar|"
                    r"procedimiento\s+sumario\s*(?:\(|—|-|y\s+no))",
                    s_low,
                )
            )
            if misuse_cautelar and not clarifying_context and "ART_332_COGEP_AS_CAUTELAR" not in seen_codes:
                seen_codes.add("ART_332_COGEP_AS_CAUTELAR")
                findings.append(
                    {
                        "code": "ART_332_COGEP_AS_CAUTELAR",
                        "severity": "ALTA",
                        "summary": (
                            "Se atribuyó erróneamente al Art. 332 del COGEP el carácter de norma cautelar o de "
                            "prohibición autónoma; en realidad el Art. 332 COGEP regula la procedencia del Procedimiento Sumario."
                        ),
                        "correction": (
                            "El Art. 332 del COGEP regula el Procedimiento Sumario (ej. num. 3 pretensión de alimentos). "
                            "Las providencias preventivas/arraigo civil están en los Arts. 124, 131 y 133 del COGEP "
                            "(con caducidad de 15 días si no se demanda lo principal), y en alimentos rige el Art. Innumerado 25 del CONA "
                            "(prohibición de salida desde la primera providencia judicial)."
                        ),
                    }
                )

        # 2. Mediador / centro de mediación puede dictar directamente prohibición de salida / arraigo
        mentions_mediator = bool(re.search(r"\b(?:mediador(?:a)?|centro\s+de\s+mediaci[oó]n|acta\s+de\s+mediaci[oó]n)\b", s_low))
        if mentions_mediator:
            claims_direct_ban = bool(
                re.search(
                    r"\b(?:(?:puede|podr[aá])\s+(?:dictar|decretar|ordenar|emitir|disponer|imponer|oficiar)|"
                    r"(?:dicta|decreta|ordena|emite|dispone|impone))\b.{0,70}"
                    r"\b(?:prohibici[oó]n\s+de\s+salida|arraigo|impedimento\s+de\s+salida|oficiar\s+a\s+migraci[oó]n)",
                    s_low,
                )
            )
            negated = bool(
                re.search(
                    r"\b(?:no\s+puede|carece\s+de|no\s+tiene\s+(?:facultad|imperium|competencia)|sin\s+potestad|"
                    r"no\s+decreta|no\s+ordena|imposible\s+que|acudir\s+ante\s+(?:un|una|el|la)\s+juez|"
                    r"solo\s+(?:habilita|permite).{0,30}ante\s+(?:un|el)\s+juez|solo\s+si\s+incumple|no\s+sirve\s+para\s+decretar)\b",
                    s_low,
                )
            )
            if claims_direct_ban and not negated and "MEDIATOR_CAN_ORDER_TRAVEL_BAN" not in seen_codes:
                seen_codes.add("MEDIATOR_CAN_ORDER_TRAVEL_BAN")
                findings.append(
                    {
                        "code": "MEDIATOR_CAN_ORDER_TRAVEL_BAN",
                        "severity": "ALTA",
                        "summary": "Se sugirió erróneamente que un mediador o acta de mediación puede dictar prohibición de salida del país.",
                        "correction": (
                            "El acta de mediación es título de ejecución (Art. 47 LAM y Art. 363 num. 3 COGEP), pero el "
                            "mediador carece de potestad coercitiva migratoria; solo una jueza o juez puede ordenar el arraigo "
                            "o prohibición de salida."
                        ),
                    }
                )

        # 3. Inversión de Art. 347 vs Art. 363 COGEP o Art. 142 vs Art. 153 COGEP
        if re.search(r"art(?:[ií]culo|\.)?\s*347\b.{0,50}\bt[ií]tulo(?:s)?\s+de\s+ejecuci[oó]n\b", s_low):
            if "ART_347_VS_363_COGEP" not in seen_codes:
                seen_codes.add("ART_347_VS_363_COGEP")
                findings.append(
                    {
                        "code": "ART_347_VS_363_COGEP",
                        "severity": "MEDIA",
                        "summary": "Se confundió el Art. 347 COGEP (títulos ejecutivos) con los títulos de ejecución (Art. 363 COGEP).",
                        "correction": "El Art. 347 COGEP enumera títulos ejecutivos; los títulos de ejecución (como el acta de mediación) están en el Art. 363 COGEP.",
                    }
                )

        if re.search(r"art(?:[ií]culo|\.)?\s*142\b.{0,45}\bexcepciones?\s+previas?\b", s_low):
            if "ART_142_VS_153_COGEP" not in seen_codes:
                seen_codes.add("ART_142_VS_153_COGEP")
                findings.append(
                    {
                        "code": "ART_142_VS_153_COGEP",
                        "severity": "MEDIA",
                        "summary": "Se confundió Art. 142 COGEP (contenido de demanda) con Art. 153 COGEP (excepciones previas).",
                        "correction": "El Art. 142 COGEP regula el contenido de la demanda y el Art. 153 COGEP las excepciones previas.",
                    }
                )

        # 4. Apelación vaga a jurisprudencia constitucional/nacional sin sentencia verificada
        vague_ruling_claim = bool(
            re.search(
                r"\b(?:la\s+jurisprudencia\s+(?:constitucional|nacional|ecuatoriana|moderna|reciente)|"
                r"la\s+corte\s+constitucional\s+(?:ha\s+(?:establecido|admitido|dicho|sostenido|señalado)|admite|permite)|"
                r"la\s+corte\s+nacional\s+(?:ha\s+(?:establecido|admitido|dicho|resuelto)|admite)|"
                r"la\s+doctrina\s+procesal\s+moderna\s+admite(?:n)?)\b",
                s_low,
            )
        )
        is_meta_disclaimer = bool(
            re.search(
                r"(?:no\s+(?:existe|se\s+cuenta\s+con)\s+jurisprudencia|advertencia\s+de\s+verificaci[oó]n|"
                r"ni\s+la\s+norma\s+ni\s+la\s+jurisprudencia|sin\s+sentencia\s+concreta\s+verificada)",
                s_low,
            )
        )
        if vague_ruling_claim and not is_meta_disclaimer:
            if not _has_verified_ruling_nearby(sent, text, allowed_ruling_codes):
                if "UNVERIFIED_ABSTRACT_JURISPRUDENCE" not in seen_codes:
                    seen_codes.add("UNVERIFIED_ABSTRACT_JURISPRUDENCE")
                    findings.append(
                        {
                            "code": "UNVERIFIED_ABSTRACT_JURISPRUDENCE",
                            "severity": "ALTA",
                            "summary": (
                                "Se invocó jurisprudencia constitucional o nacional en abstracto sin citar una "
                                "sentencia o resolución concreta verificada."
                            ),
                            "correction": (
                                "Solo pueden invocarse sentencias con número de causa/resolución verificado "
                                "(ej. Sentencia CCE o Absolución de Consulta CNJ); de lo contrario debe reconocerse "
                                "expresamente la ausencia de precedente vinculante directo."
                            ),
                        }
                    )

        # 5. Bloqueo de sentencias erróneas/inexistentes o citadas con materia equivocada (ej. 2120-19-EP/21)
        is_ruling_rectification = bool(
            re.search(r"(?:cita\s+corregida|rectificaci[oó]n\s+jurisprudencial|movilidad\s+humana|es\s+err[oó]nea/inexistente)", s_low)
        )
        if not is_ruling_rectification:
            for m_bad in re.finditer(r"(2120-19-(?:ep|jp)(?:/\d{2})?|1617-16-ep(?:/\d{2})?|2006-18-ep(?:/\d{2})?)", sent, re.IGNORECASE):
                ruling_tok = m_bad.group(1)
                blocked, reason = is_blacklisted_ruling(ruling_tok, sent)
                if blocked:
                    code_key = "MISATTRIBUTED_RULING_2120_19" if "2120-19" in ruling_tok.lower() else "MISATTRIBUTED_TOPIC_RULING"
                    if code_key not in seen_codes:
                        seen_codes.add(code_key)
                        findings.append(
                            {
                                "code": code_key,
                                "severity": "ALTA",
                                "summary": reason,
                                "correction": (
                                    "Sustituya cualquier mención errónea a 2120-19-EP/21 o 2120-19-JP/21 en alimentos por "
                                    "precedentes auténticos de CCE/CNJ en niñez (Sentencia No. 1357-23-EP/26 Párrs. 52-54, "
                                    "Resolución CNJ No. 12-2025 y Sentencia No. 012-17-SIN-CC)."
                                ),
                            }
                        )

    return findings


def sanitize_or_annotate_misattributions(
    text: str,
    allowed_ruling_codes: Optional[Set[str]] = None,
) -> Tuple[str, List[str]]:
    """
    Corrige determinísticamente errores de atribución de artículos y elimina
    afirmaciones vagas de jurisprudencia no verificada antes de devolver al usuario.
    """
    if not text or not text.strip():
        return text, []

    findings = detect_statute_misattributions_and_vague_rulings(text, allowed_ruling_codes)
    if not findings:
        return text, []

    cleaned = text
    warnings: List[str] = []

    for f in findings:
        warnings.append(f"{f['code']}: {f['summary']}")

    codes = {f["code"] for f in findings}

    if "ART_332_COGEP_AS_CAUTELAR" in codes:
        cleaned = re.sub(
            r"(?:bajo|conforme\s+a|al\s+amparo\s+de)\s+(?:la\s+regla\s+general\s+del\s+)?art(?:[ií]culo|\.)?\s*332\s+del\s+cogep\b",
            "mediante el Procedimiento Sumario del Art. 332 del COGEP (junto con el Art. Innumerado 25 del CONA para alimentos, "
            "ya que el Art. 332 COGEP regula el Procedimiento Sumario y NO medidas cautelares; las providencias preventivas civiles "
            "constan en los Arts. 124, 131 y 133 del COGEP)",
            cleaned,
            flags=re.IGNORECASE,
        )
        # Si todavía persiste el error en la redacción, adjunta nota rectificadora explícita
        still = detect_statute_misattributions_and_vague_rulings(cleaned, allowed_ruling_codes)
        if any(item["code"] == "ART_332_COGEP_AS_CAUTELAR" for item in still):
            cleaned = (
                cleaned.rstrip()
                + "\n\n[Rectificación normativa automática: El Art. 332 del COGEP regula exclusivamente la procedencia "
                "del Procedimiento Sumario —incluidas las pretensiones de alimentos en su num. 3— y NO constituye una regla "
                "general de medidas cautelares ni prohibición de salida autónoma. Las providencias preventivas (arraigo) se "
                "rigen por los Arts. 124, 131 y 133 del COGEP, y la prohibición de salida en alimentos por el Art. Innumerado 25 del CONA.]"
            )

    if "MEDIATOR_CAN_ORDER_TRAVEL_BAN" in codes:
        cleaned = (
            cleaned.rstrip()
            + "\n\n[Rectificación normativa automática: Un centro de mediación carece de potestad coercitiva migratoria. "
            "El acta de mediación es título de ejecución (Art. 47 LAM y Art. 363 num. 3 COGEP) ejecutable ante jueza o juez competente.]"
        )

    if "ART_347_VS_363_COGEP" in codes:
        cleaned = re.sub(
            r"(art(?:[ií]culo|\.)?\s*347\b.{0,40})\bt[ií]tulo(?:s)?\s+de\s+ejecuci[oó]n\b",
            r"Art. 363 del COGEP (Títulos de Ejecución; nota: el Art. 347 regula Títulos Ejecutivos)",
            cleaned,
            flags=re.IGNORECASE,
        )

    if "ART_142_VS_153_COGEP" in codes:
        cleaned = re.sub(
            r"(art(?:[ií]culo|\.)?\s*142\b.{0,35})\bexcepciones?\s+previas?\b",
            r"Art. 153 del COGEP (Excepciones Previas; nota: el Art. 142 regula el Contenido de la Demanda)",
            cleaned,
            flags=re.IGNORECASE,
        )

    if "UNVERIFIED_ABSTRACT_JURISPRUDENCE" in codes:
        cleaned = re.sub(
            r"(?:la\s+jurisprudencia\s+(?:constitucional|nacional|ecuatoriana|moderna|reciente)"
            r"(?:\s+y\s+la\s+doctrina\s+procesal\s+moderna)?\s+admite(?:n)?|"
            r"la\s+corte\s+(?:constitucional|nacional)\s+(?:ha\s+(?:establecido|admitido|dicho|sostenido|señalado|resuelto)|admite))",
            "[Afirmación genérica sin sentencia verificada removida — solo invoques criterios con número de sentencia real verificado]",
            cleaned,
            flags=re.IGNORECASE,
        )

    if "MISATTRIBUTED_RULING_2120_19" in codes:
        cleaned = re.sub(
            r"(?:la\s+)?[Ss]entencia\s+(?:[Nn](?:[úu]mero|ro\.?|o\.?)\s*)?2120-19-(?:EP|JP)(?:/\d{2})?",
            "[Cita corregida — NO usar 2120-19-EP/21: la Sentencia No. 2120-19-JP/21 de la Corte Constitucional del Ecuador "
            "trata sobre NNA en situación de movilidad humana; en alimentos rige la Sentencia No. 1357-23-EP/26 (Párrs. 52-54), "
            "la Resolución CNJ No. 12-2025 y la Sentencia No. 012-17-SIN-CC]",
            cleaned,
            flags=re.IGNORECASE,
        )
        if re.search(r"2120-19-(?:ep|jp)", cleaned, re.IGNORECASE) and "[Cita corregida" not in cleaned:
            cleaned = re.sub(
                r"\b2120-19-(?:EP|JP)(?:/\d{2})?\b",
                "[Cita corregida — 2120-19-JP/21 trata sobre movilidad humana, no alimentos]",
                cleaned,
                flags=re.IGNORECASE,
            )

    if "MISATTRIBUTED_TOPIC_RULING" in codes:
        cleaned = (
            cleaned.rstrip()
            + "\n\n[Rectificación jurisprudencial automática: Verifique la correspondencia temática exacta del precedente CCE "
            "(1617-16-EP/21 versa sobre desvinculación laboral/finiquito en EP Petroecuador; 2006-18-EP/24 versa sobre servidora "
            "pública embarazada con nombramiento provisional en el IEPS).]"
        )

    return cleaned, warnings
