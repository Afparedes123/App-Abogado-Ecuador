from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Dict, List, Optional, Tuple
import unicodedata


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def slugify_law_name(text: str) -> str:
    ascii_txt = _strip_accents(text).lower().strip()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_txt).strip("-")
    return slug[:90] or "norma-ecuador"


@dataclass(frozen=True)
class LegalCodeSpec:
    slug: str
    sigla: str
    nombre_oficial: str
    categoria: str
    aliases: Tuple[str, ...]
    terminos_validacion_titulo: Tuple[str, ...]
    descripcion_breve: str
    # Texto base de artículos clave para compendio estructurado cuando la suite corre en modo offline fallback
    articulos_destacados: Tuple[Tuple[str, str], ...] = ()


LEGAL_CODES_CATALOG: Tuple[LegalCodeSpec, ...] = (
    LegalCodeSpec(
        slug="cre",
        sigla="CRE",
        nombre_oficial="Constitución de la República del Ecuador",
        categoria="Constitucional",
        aliases=("cre", "constitucion", "constitución", "carta magna", "montecristi"),
        terminos_validacion_titulo=("constitucion", "republica", "ecuador"),
        descripcion_breve="Norma suprema del Estado ecuatoriano; garantías jurisdiccionales y debido proceso.",
        articulos_destacados=(
            ("Art. 76", "En todo proceso en el que se determinen derechos y obligaciones de cualquier orden, se asegurará el derecho al debido proceso, incluida la presunción de inocencia (num. 2), legalidad (num. 3), exclusión de prueba ilícita (num. 4) y motivación suficiente (num. 7 lit. l)."),
            ("Art. 82", "El derecho a la seguridad jurídica se fundamenta en el respeto a la Constitución y en la existencia de normas jurídicas previas, claras, públicas y aplicadas por las autoridades competentes."),
            ("Art. 88", "La acción de protección tendrá por objeto el amparo directo y eficaz de los derechos reconocidos en la Constitución."),
            ("Art. 226", "Las instituciones del Estado y sus servidores ejercerán solamente las competencias y facultades atribuidas en la Constitución y la ley."),
        ),
    ),
    LegalCodeSpec(
        slug="cogep",
        sigla="COGEP",
        nombre_oficial="Código Orgánico General de Procesos",
        categoria="Procesal No Penal",
        aliases=("cogep", "procesal civil", "general de procesos", "oral no penal"),
        terminos_validacion_titulo=("general", "procesos"),
        descripcion_breve="Regula la actividad procesal en materias civil, familia, trabajo, contencioso administrativo, tributario e inquilinato.",
        articulos_destacados=(
            ("Art. 142", "Contenido de la demanda. La demanda se presentará por escrito y contendrá: 1. La designación de la o del juzgador ante quien se la propone; 2. Los nombres y apellidos completos, número de cédula de identidad o ciudadanía, pasaporte, estado civil, edad, profesión u ocupación, dirección domiciliaria y electrónica de la o del actor; 3. El número del Registro Único de Contribuyentes en los casos que así se requiera; 4. Los nombres completos y la designación del lugar en que debe citarse a la o al demandado; 5. La narración de los hechos detallados y pormenorizados que sirven de fundamento a las pretensiones; 6. Los fundamentos de derecho; 7. El anuncio de los medios de prueba; 8. La solicitud de acceso judicial a la prueba; 9. La pretensión clara y precisa; 10. La cuantía del proceso; 11. La especificación del procedimiento; y, 12. Las firmas de la o del actor o procurador y de su defensora o defensor."),
            ("Art. 151", "Forma y contenido de la contestación a la demanda. En el término respectivo la parte demandada deberá pronunciarse en forma expresa sobre cada una de las pretensiones de la parte actora, sobre la veracidad de los hechos alegados y la autenticidad de la prueba documental, además de deducir sus excepciones previas y anunciar prueba."),
            ("Art. 153", "Excepciones previas. Solo se podrán plantear como excepciones previas las taxativamente previstas: incompetencia, incapacidad, falta de legitimación, error en la forma de proponer la demanda, litispendencia, prescripción, caducidad, cosa juzgada, transacción o existencia de convenio arbitral."),
            ("Art. 347", "Títulos ejecutivos. Son títulos ejecutivos siempre que contengan obligaciones de dar o hacer: declaración de parte, copia y compulsa auténticas de escrituras públicas, documentos privados reconocidos, letras de cambio, pagarés a la orden, testamentos y transacción extrajudicial."),
        ),
    ),
    LegalCodeSpec(
        slug="coip",
        sigla="COIP",
        nombre_oficial="Código Orgánico Integral Penal",
        categoria="Penal y Tránsito",
        aliases=("coip", "integral penal", "penal", "contravenciones", "procedimiento penal"),
        terminos_validacion_titulo=("integral", "penal"),
        descripcion_breve="Tipifica delitos y contravenciones (incluidas de tránsito), penas y procedimiento penal y expedito en Ecuador.",
        articulos_destacados=(
            ("Art. 25", "Tipicidad. Los tipos penales describen los elementos de las conductas penalmente relevantes. Rige el principio de estricta legalidad y prohibición de interpretación extensiva o analógica en materia sancionadora."),
            ("Art. 386", "Contravenciones de tránsito de primera clase. Será sancionado con pena privativa de libertad, multa y reducción de puntos quien conduzca sin haber obtenido licencia o realice transporte comercial de pasajeros o carga sin contar con el título habilitante correspondiente, exigiéndose contraprestación económica."),
            ("Art. 454", "Principios probatorios. El anuncio y práctica de la prueba se regirá por oportunidad, inmediación, contradicción, libertad probatoria, pertinencia y exclusión de toda prueba obtenida con violación de derechos constitucionales."),
            ("Art. 644", "Inicio del procedimiento expedito de contravenciones de tránsito. La persona citada podrá impugnar la boleta de tránsito dentro del término de tres días contados a partir de la citación ante la o el juzgador competente, quien resolverá en audiencia única oral."),
        ),
    ),
    LegalCodeSpec(
        slug="codigo-civil",
        sigla="CC",
        nombre_oficial="Código Civil del Ecuador",
        categoria="Civil y Sucesiones",
        aliases=("codigo civil", "código civil", "cc", "sucesiones", "obligaciones", "contratos"),
        terminos_validacion_titulo=("codigo", "civil"),
        descripcion_breve="Regula personas, familia patrimonial, bienes, sucesiones, obligaciones y contratos en Ecuador.",
        articulos_destacados=(
            ("Art. 1453", "Las obligaciones nacen, ya del concurso real de las voluntades de dos o más personas, como en los contratos o convenciones; ya de un hecho voluntario de la persona que se obliga."),
            ("Art. 1561", "Todo contrato legalmente celebrado es una ley para los contratantes, y no puede ser invalidado sino por su consentimiento mutuo o por causas legales."),
            ("Art. 2414", "La prescripción que extingue las acciones y derechos ajenos exige solamente cierto lapso, durante el cual no se hayan ejercido dichas acciones."),
        ),
    ),
    LegalCodeSpec(
        slug="cona",
        sigla="CONA",
        nombre_oficial="Código de la Niñez y Adolescencia",
        categoria="Familia, Niñez y Adolescencia",
        aliases=("cona", "ninez", "niñez", "adolescencia", "alimentos", "tenencia", "visitas"),
        terminos_validacion_titulo=("ninez", "adolescencia"),
        descripcion_breve="Derechos de niñas, niños y adolescentes, alimentos, tenencia, patria potestad y justicia especializada.",
        articulos_destacados=(
            ("Art. 11", "El interés superior del niño es un principio orientado a satisfacer el ejercicio efectivo del conjunto de los derechos de los niños, niñas y adolescentes."),
            ("Art. Innumerado 2", "Del derecho a alimentos. El derecho a alimentos es connatural a la relación parento-filial y está relacionado con el derecho a la vida, la supervivencia y una vida digna."),
        ),
    ),
    LegalCodeSpec(
        slug="codigo-trabajo",
        sigla="CT",
        nombre_oficial="Código del Trabajo",
        categoria="Laboral",
        aliases=("codigo del trabajo", "código del trabajo", "laboral", "despido", "visto bueno", "ct"),
        terminos_validacion_titulo=("codigo", "trabajo"),
        descripcion_breve="Regula las relaciones entre empleadores y trabajadores, visto bueno, desahucio e indemnizaciones.",
        articulos_destacados=(
            ("Art. 185", "Bonificación por desahucio. En los casos de terminación de la relación laboral por desahucio, el empleador bonificará al trabajador con el veinticinco por ciento del equivalente a la última remuneración mensual por cada uno de los años de servicio."),
            ("Art. 188", "Indemnización por despido intempestivo. El empleador que despidiere intempestivamente al trabajador será condenado a indemnizarlo según el tiempo de servicio."),
        ),
    ),
    LegalCodeSpec(
        slug="coa",
        sigla="COA",
        nombre_oficial="Código Orgánico Administrativo",
        categoria="Administrativo",
        aliases=("coa", "codigo organico administrativo", "administrativo", "procedimiento administrativo"),
        terminos_validacion_titulo=("organico", "administrativo"),
        descripcion_breve="Regula el ejercicio de la función administrativa, nulidad de actos, recursos administrativos y caducidad.",
        articulos_destacados=(
            ("Art. 100", "Motivación del acto administrativo. En la motivación se observará el señalamiento de la norma jurídica aplicable, la calificación de los hechos relevantes y la explicación de su pertinencia."),
            ("Art. 105", "Causales de nulidad del acto administrativo. Es nulo el acto administrativo dictado por órgano incompetente o con prescindencia total del procedimiento legal."),
        ),
    ),
    LegalCodeSpec(
        slug="lottstv",
        sigla="LOTTTSV",
        nombre_oficial="Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial",
        categoria="Tránsito y Transporte",
        aliases=("lottstv", "lotttsv", "transito", "tránsito", "ley de transito", "transporte terrestre"),
        terminos_validacion_titulo=("transporte", "terrestre", "transito"),
        descripcion_breve="Regula el transporte terrestre, licencias, títulos habilitantes y seguridad vial en el Ecuador.",
        articulos_destacados=(
            ("Art. 57", "El servicio de transporte comercial consiste en el traslado de terceras personas o bienes de un lugar a otro a cambio de una contraprestación económica."),
            ("Art. 163", "El parte policial y la boleta de citación constituyen documentos informativos y medios de prueba sujetos a valoración y contradicción judicial."),
        ),
    ),
    LegalCodeSpec(
        slug="logjcc",
        sigla="LOGJCC",
        nombre_oficial="Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional",
        categoria="Constitucional",
        aliases=("logjcc", "garantias jurisdiccionales", "accion de proteccion", "habeas corpus"),
        terminos_validacion_titulo=("garantias", "jurisdiccionales", "constitucional"),
        descripcion_breve="Norma procesal de la acción de protección, hábeas corpus, hábeas data, medidas cautelares y AEP.",
        articulos_destacados=(
            ("Art. 16", "Pruebas en garantías jurisdiccionales. Se presumirán ciertos los hechos de la demanda cuando la entidad pública accionada no demuestre lo contrario o no suministre la información solicitada."),
            ("Art. 40", "Requisitos de la acción de protección: 1. Violación de un derecho constitucional; 2. Acción u omisión de autoridad pública o de un particular; y, 3. Inexistencia de otro mecanismo de defensa judicial adecuado y eficaz."),
        ),
    ),
    LegalCodeSpec(
        slug="losep",
        sigla="LOSEP",
        nombre_oficial="Ley Orgánica del Servicio Público",
        categoria="Administrativo / Servicio Público",
        aliases=("losep", "servicio publico", "servidores publicos", "sumario administrativo"),
        terminos_validacion_titulo=("servicio", "publico"),
        descripcion_breve="Régimen de carrera administrativa, nombramientos provisionales, sumarios disciplinarios y cesación.",
        articulos_destacados=(
            ("Art. 23", "Derechos de las servidoras y los servidores públicos a la estabilidad, remuneración justa y debido proceso en sumarios administrativos."),
        ),
    ),
    LegalCodeSpec(
        slug="cootad",
        sigla="COOTAD",
        nombre_oficial="Código Orgánico de Organización Territorial, Autonomía y Descentralización",
        categoria="Administrativo / GADs",
        aliases=("cootad", "municipios", "gobiernos autonomos", "ordenanzas", "gad"),
        terminos_validacion_titulo=("organizacion", "territorial", "descentralizacion"),
        descripcion_breve="Competencias, tributos seccionales y procedimientos sancionadores de GADs municipales y provinciales.",
        articulos_destacados=(
            ("Art. 54", "Funciones del gobierno autónomo descentralizado municipal."),
        ),
    ),
    LegalCodeSpec(
        slug="codigo-comercio",
        sigla="CCOM",
        nombre_oficial="Código de Comercio",
        categoria="Mercantil",
        aliases=("codigo de comercio", "comercio", "mercantil", "pagare", "letra de cambio", "ccom"),
        terminos_validacion_titulo=("codigo", "comercio"),
        descripcion_breve="Regula actos de comercio, contratos mercantiles, títulos valores, letra de cambio y pagaré a la orden.",
        articulos_destacados=(
            ("Art. 186", "Requisitos esenciales del pagaré a la orden para su validez como título valor ejecutivo."),
        ),
    ),
    LegalCodeSpec(
        slug="ley-companias",
        sigla="LC",
        nombre_oficial="Ley de Compañías",
        categoria="Societario / Mercantil",
        aliases=("ley de companias", "ley de compañías", "companias", "compañías", "sas", "supercias"),
        terminos_validacion_titulo=("ley", "companias"),
        descripcion_breve="Constitución, gobierno corporativo, S.A.S., compañías limitadas, anónimas y liquidación.",
        articulos_destacados=(
            ("Art. 1", "Contrato de compañía es aquel por el cual dos o más personas unen sus capitales o industrias para emprender en operaciones mercantiles y participar de sus utilidades."),
        ),
    ),
    LegalCodeSpec(
        slug="ley-notarial",
        sigla="LN",
        nombre_oficial="Ley Notarial",
        categoria="Notarial / Civil",
        aliases=("ley notarial", "notaria", "notarial", "escritura publica"),
        terminos_validacion_titulo=("ley", "notarial"),
        descripcion_breve="Atribuciones notariales, escrituras públicas, divorcios por mutuo consentimiento y diligencias.",
        articulos_destacados=(
            ("Art. 18", "Atribuciones exclusivas de los notarios y trámites de jurisdicción voluntaria."),
        ),
    ),
    LegalCodeSpec(
        slug="ley-inquilinato",
        sigla="LI",
        nombre_oficial="Ley de Inquilinato",
        categoria="Inquilinato / Civil",
        aliases=("ley de inquilinato", "inquilinato", "arrendamiento", "desahucio local"),
        terminos_validacion_titulo=("ley", "inquilinato"),
        descripcion_breve="Arrendamiento de locales urbanos, fijación de cánones, terminación de contrato y desahucio.",
        articulos_destacados=(
            ("Art. 30", "Causales taxativas de terminación del contrato de arrendamiento de inmuebles urbanos."),
        ),
    ),
    LegalCodeSpec(
        slug="losncp",
        sigla="LOSNCP",
        nombre_oficial="Ley Orgánica del Sistema Nacional de Contratación Pública",
        categoria="Contratación Pública",
        aliases=("losncp", "contratacion publica", "sercop", "compras publicas"),
        terminos_validacion_titulo=("contratacion", "publica"),
        descripcion_breve="Principios, procedimientos de licitación, terminación unilateral, multas y controversias públicas.",
        articulos_destacados=(
            ("Art. 94", "Causales y procedimiento previo de terminación unilateral y anticipada de contratos públicos."),
        ),
    ),
    LegalCodeSpec(
        slug="cofj",
        sigla="COFJ",
        nombre_oficial="Código Orgánico de la Función Judicial",
        categoria="Orgánico Judicial",
        aliases=("cofj", "funcion judicial", "competencia judicial", "jueces"),
        terminos_validacion_titulo=("funcion", "judicial"),
        descripcion_breve="Principios de la administración de justicia, competencia jurisdiccional, quejas y régimen disciplinario.",
        articulos_destacados=(
            ("Art. 130", "Facultades jurisdiccionales de las juezas y jueces para velar por la pronta y debida administración de justicia."),
        ),
    ),
    LegalCodeSpec(
        slug="codigo-tributario",
        sigla="CTRIB",
        nombre_oficial="Código Tributario",
        categoria="Tributario",
        aliases=("codigo tributario", "tributario", "sri", "impuestos", "reclamo tributario"),
        terminos_validacion_titulo=("codigo", "tributario"),
        descripcion_breve="Obligación tributaria, determinación, reclamos administrativos y prescripción ante el SRI o GAD.",
        articulos_destacados=(
            ("Art. 55", "Plazo de prescripción de la acción de cobro de créditos tributarios."),
        ),
    ),
    LegalCodeSpec(
        slug="ley-defensa-consumidor",
        sigla="LODC",
        nombre_oficial="Ley Orgánica de Defensa del Consumidor",
        categoria="Consumidor",
        aliases=("defensa del consumidor", "consumidor", "lodc"),
        terminos_validacion_titulo=("defensa", "consumidor"),
        descripcion_breve="Derechos de las personas consumidoras y usuarias, cláusulas abusivas y responsabilidad de proveedores.",
        articulos_destacados=(
            ("Art. 4", "Derechos fundamentales de los consumidores a información veraz, trato equitativo y reparación."),
        ),
    ),
    LegalCodeSpec(
        slug="reglamento-lottstv",
        sigla="RLOTTTSV",
        nombre_oficial="Reglamento General para la Aplicación de la LOTTTSV",
        categoria="Tránsito y Transporte",
        aliases=("reglamento a la lottstv", "reglamento lottstv", "reglamento de transito"),
        terminos_validacion_titulo=("reglamento", "transporte", "terrestre"),
        descripcion_breve="Desarrolla los procedimientos operativos de citaciones, retención vehicular, licencias y tránsito.",
        articulos_destacados=(
            ("Art. 237", "Procedimiento de impugnación de boletas de citación de tránsito y notificación."),
        ),
    ),
    LegalCodeSpec(
        slug="loei",
        sigla="LOEI",
        nombre_oficial="Ley Orgánica de Educación Intercultural",
        categoria="Educación / Servicio Público",
        aliases=("loei", "educacion intercultural", "docente", "magisterio", "profesor fiscal"),
        terminos_validacion_titulo=("educacion", "intercultural"),
        descripcion_breve="Regula el sistema nacional de educación, carrera docente pública, sumarios administrativos y faltas.",
        articulos_destacados=(
            ("Art. 132", "Prohibiciones y faltas de las y los docentes y directivos del sistema educativo nacional."),
            ("Art. 133", "Sanciones disciplinarias, sumario administrativo y remisión al régimen de la LOSEP."),
        ),
    ),
)

CATALOG_BY_SLUG: Dict[str, LegalCodeSpec] = {c.slug: c for c in LEGAL_CODES_CATALOG}

# Redirecciones obligatorias cuando el usuario busca códigos ecuatorianos históricos derogados
DEROGATED_REDIRECTS: Dict[str, Tuple[str, str]] = {
    "codigo penal": (
        "coip",
        "El Código Penal de 1971 fue derogado; se redirige al Código Orgánico Integral Penal (COIP) vigente.",
    ),
    "codigo de procedimiento penal": (
        "coip",
        "El Código de Procedimiento Penal de 2000 fue derogado; su régimen procesal vigente consta en el COIP.",
    ),
    "cpp": (
        "coip",
        "El Código de Procedimiento Penal (CPP) fue derogado; se redirige al COIP vigente.",
    ),
    "codigo de procedimiento civil": (
        "cogep",
        "El Código de Procedimiento Civil (CPC) fue derogado por el Código Orgánico General de Procesos (COGEP).",
    ),
    "cpc": (
        "cogep",
        "El Código de Procedimiento Civil (CPC) fue derogado; se redirige al COGEP vigente.",
    ),
    "ley de casacion": (
        "cogep",
        "La Ley de Casación fue derogada por el COGEP (Arts. 266 y siguientes); se redirige al COGEP vigente.",
    ),
    "erjafe": (
        "coa",
        "El ERJAFE fue derogado por el Código Orgánico Administrativo (COA); se redirige al COA vigente.",
    ),
}


@dataclass(frozen=True)
class ResolvedCodeQuery:
    slug: str
    sigla: str
    nombre_oficial: str
    terminos_validacion_titulo: Tuple[str, ...]
    es_catalogo: bool
    aviso_redireccion: str = ""
    spec: Optional[LegalCodeSpec] = None


def resolve_code_query(raw_query: str) -> ResolvedCodeQuery:
    """Resuelve una consulta (sigla, alias, slug o ley libre) a un descriptor normalizado del Ecuador."""
    clean = (raw_query or "").strip()
    norm = _strip_accents(clean).lower()
    norm_spaces = re.sub(r"\s+", " ", norm).strip()

    # 1. Redirecciones por códigos derogados (ej. "codigo penal" -> COIP)
    for derogated_key, (target_slug, warning_msg) in DEROGATED_REDIRECTS.items():
        if derogated_key == norm_spaces or derogated_key in norm_spaces:
            target = CATALOG_BY_SLUG[target_slug]
            return ResolvedCodeQuery(
                slug=target.slug,
                sigla=target.sigla,
                nombre_oficial=target.nombre_oficial,
                terminos_validacion_titulo=target.terminos_validacion_titulo,
                es_catalogo=True,
                aviso_redireccion=warning_msg,
                spec=target,
            )

    # 2. Coincidencia exacta por slug o sigla
    slug_candidate = slugify_law_name(clean)
    if slug_candidate in CATALOG_BY_SLUG:
        spec = CATALOG_BY_SLUG[slug_candidate]
        return ResolvedCodeQuery(
            slug=spec.slug,
            sigla=spec.sigla,
            nombre_oficial=spec.nombre_oficial,
            terminos_validacion_titulo=spec.terminos_validacion_titulo,
            es_catalogo=True,
            spec=spec,
        )

    for spec in LEGAL_CODES_CATALOG:
        if _strip_accents(spec.sigla).lower() == norm_spaces:
            return ResolvedCodeQuery(
                slug=spec.slug,
                sigla=spec.sigla,
                nombre_oficial=spec.nombre_oficial,
                terminos_validacion_titulo=spec.terminos_validacion_titulo,
                es_catalogo=True,
                spec=spec,
            )
        if _strip_accents(spec.nombre_oficial).lower() == norm_spaces:
            return ResolvedCodeQuery(
                slug=spec.slug,
                sigla=spec.sigla,
                nombre_oficial=spec.nombre_oficial,
                terminos_validacion_titulo=spec.terminos_validacion_titulo,
                es_catalogo=True,
                spec=spec,
            )

    # 3. Coincidencia por alias del catálogo maestro
    for spec in LEGAL_CODES_CATALOG:
        for alias in spec.aliases:
            alias_norm = _strip_accents(alias).lower()
            if norm_spaces == alias_norm or (len(norm_spaces) >= 4 and alias_norm in norm_spaces):
                return ResolvedCodeQuery(
                    slug=spec.slug,
                    sigla=spec.sigla,
                    nombre_oficial=spec.nombre_oficial,
                    terminos_validacion_titulo=spec.terminos_validacion_titulo,
                    es_catalogo=True,
                    spec=spec,
                )

    # 4. Búsqueda libre de cualquier otra ley, código o reglamento ecuatoriano
    tokens = [
        t
        for t in re.split(r"\W+", norm_spaces)
        if len(t) >= 4 and t not in {"ecuador", "vigente", "ley", "codigo", "reglamento", "organica", "organico", "general"}
    ]
    validation_tokens = tuple(tokens[:3]) if tokens else tuple(
        t for t in re.split(r"\W+", norm_spaces) if len(t) >= 3
    )[:3]
    sigla_dinamica = "".join(w[0].upper() for w in clean.split() if len(w) >= 3)[:8] or "NORM"
    return ResolvedCodeQuery(
        slug=slug_candidate,
        sigla=sigla_dinamica,
        nombre_oficial=clean,
        terminos_validacion_titulo=validation_tokens or ("ecuador",),
        es_catalogo=False,
        spec=None,
    )


def search_catalog(query: str = "") -> List[LegalCodeSpec]:
    """Filtra el catálogo maestro por sigla, nombre oficial, alias o categoría."""
    q = _strip_accents((query or "").strip()).lower()
    if not q:
        return list(LEGAL_CODES_CATALOG)

    matches: List[LegalCodeSpec] = []
    for spec in LEGAL_CODES_CATALOG:
        haystack = " ".join([
            spec.slug,
            spec.sigla,
            spec.nombre_oficial,
            spec.categoria,
            spec.descripcion_breve,
            *spec.aliases,
        ])
        if q in _strip_accents(haystack).lower():
            matches.append(spec)
    return matches
