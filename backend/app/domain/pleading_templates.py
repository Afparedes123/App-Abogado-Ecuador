from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class PleadingTemplate:
    tipo_escrito: str
    nombre: str
    descripcion: str
    fundamento_procesal: str
    materias_compatibles: Tuple[str, ...]
    posturas_compatibles: Tuple[str, ...]
    encabezado_tipo: str
    secciones_obligatorias: Tuple[str, ...]
    reglas_especificas: Tuple[str, ...]


PLEADING_TEMPLATES: Tuple[PleadingTemplate, ...] = (
    PleadingTemplate(
        tipo_escrito="DEMANDA_COGEP",
        nombre="Demanda (Procedimiento COGEP)",
        descripcion="Demanda inicial completa conforme a los 12 requisitos obligatorios del Art. 142 del COGEP.",
        fundamento_procesal="Art. 142 COGEP (y Art. 143 documentos habilitantes; Art. 289/332/347/356/326 COGEP según vía)",
        materias_compatibles=(
            "civil_sucesiones",
            "familia_ninez",
            "laboral",
            "mercantil_inquilinato",
            "administrativo",
        ),
        posturas_compatibles=("ACCIONANTE",),
        encabezado_tipo="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {CANTON} (O TRIBUNAL DISTRITAL DE LO CONTENCIOSO ADMINISTRATIVO SI APLICA)",
        secciones_obligatorias=(
            "I. DESIGNACIÓN DE LA O DEL JUZGADOR",
            "II. GENERALES DE LEY DEL ACTOR Y DOMICILIO JUDICIAL / ELECTRÓNICO (ART. 142.2 Y 142.3 COGEP)",
            "III. IDENTIFICACIÓN Y LUGAR DE CITACIÓN DE LA PARTE DEMANDADA (ART. 142.4 COGEP)",
            "IV. NARRACIÓN DE LOS HECHOS DETALLADOS, PORMENORIZADOS, CLASIFICADOS Y NUMERADOS (ART. 142.5 COGEP)",
            "V. FUNDAMENTOS DE DERECHO Y JURISPRUDENCIA VERIFICADA (ART. 142.6 COGEP)",
            "VI. ANUNCIO DE LOS MEDIOS DE PRUEBA (ART. 142.7 Y 142.8 COGEP)",
            "VII. PRETENSIÓN CLARA Y PRECISA Y PROVIDENCIAS PREVENTIVAS (ART. 142.9 COGEP)",
            "VIII. CUANTÍA DEL PROCESO (ART. 142.10 COGEP)",
            "IX. ESPECIFICACIÓN DEL PROCEDIMIENTO (ART. 142.11 COGEP)",
            "X. NOTIFICACIONES, AUTORIZACIÓN DE PATROCINIO Y FIRMAS (ART. 142.12 COGEP)",
        ),
        reglas_especificas=(
            "Cumplir punto por punto los 12 numerales del Art. 142 COGEP.",
            "Vincular los hechos numerados con los documentos reales subidos en la Bóveda Documental (Capa 8).",
            "En prueba documental enumerar los anexos reales; en testimonial indicar nombres y hechos sobre los que declararán; incluir acceso judicial a prueba si procede.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="CONTESTACION_DEMANDA_COGEP",
        nombre="Contestación a la Demanda (COGEP)",
        descripcion="Contestación técnica conforme a los Arts. 151, 152 y 153 del COGEP con pronunciamiento expreso sobre hechos, pretensiones y prueba.",
        fundamento_procesal="Arts. 151, 152, 153 y 154 COGEP",
        materias_compatibles=(
            "civil_sucesiones",
            "familia_ninez",
            "laboral",
            "mercantil_inquilinato",
            "administrativo",
        ),
        posturas_compatibles=("ACCIONADO",),
        encabezado_tipo="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {CANTON} — CAUSA N.° {SATJE}",
        secciones_obligatorias=(
            "I. COMPARECENCIA Y GENERALES DE LEY DEL DEMANDADO (ART. 151 COGEP)",
            "II. PRONUNCIAMIENTO EXPRESO SOBRE LAS PRETENSIONES Y VERACIDAD DE CADA HECHO DE LA DEMANDA (ART. 151 INC. 2 COGEP)",
            "III. PRONUNCIAMIENTO SOBRE AUTENTICIDAD DE LA PRUEBA DOCUMENTAL DEL ACTOR (ART. 151 COGEP)",
            "IV. EXCEPCIONES PREVIAS MOTIVADAS (ART. 153 COGEP)",
            "V. DEFENSA DE FONDO Y CONTRADICCIONES DEL EXPEDIENTE",
            "VI. ANUNCIO DE PRUEBA DE DESCARGO (ART. 152 COGEP)",
            "VII. RECONVENCIÓN CONEXA (SI APLICA - ART. 154 COGEP)",
            "VIII. PRETENSIÓN DE LA CONTESTACIÓN, NOTIFICACIONES Y FIRMAS",
        ),
        reglas_especificas=(
            "Exigir número de proceso SATJE en el encabezado (usar [COMPLETAR: NÚMERO DE PROCESO SATJE] si no consta).",
            "Pronunciarse de forma expresa y numerada sobre cada hecho y sobre los documentos de contraparte de Capa 8.",
            "Motivar las excepciones previas exclusivamente con base en los numerales taxativos del Art. 153 COGEP.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="DENUNCIA_FISCALIA_COIP",
        nombre="Denuncia Penal ante Fiscalía (COIP)",
        descripcion="Notitia criminis formal ante la Fiscalía General del Estado conforme a los Arts. 421 y 430 del COIP.",
        fundamento_procesal="Arts. 421, 430, 444 y 580 COIP; Art. 195 CRE",
        materias_compatibles=("penal_vif", "transito"),
        posturas_compatibles=("ACCIONANTE",),
        encabezado_tipo="SEÑOR/A FISCAL PROVINCIAL / FISCAL DE TURNO DE LA FISCALÍA GENERAL DEL ESTADO DEL CANTÓN {CANTON}",
        secciones_obligatorias=(
            "I. DESIGNACIÓN DE LA AUTORIDAD FISCAL Y GENERALES DE LEY DEL DENUNCIANTE (ART. 430 COIP)",
            "II. RELACIÓN CIRCUNSTANCIADA, CLARA Y PRECISA DE LA PRESUNTA INFRACCIÓN (LUGAR, FECHA, HORA Y MODO)",
            "III. IDENTIFICACIÓN DE PRESUNTOS AUTORES, CÓMPLICES O PERSONAS INDETERMINADAS",
            "IV. ADECUACIÓN TÍPICA PRELIMINAR EN EL COIP Y DERECHOS VULNERADOS",
            "V. ELEMENTOS DE CONVICCIÓN E INDICIOS DOCUMENTALES ADJUNTOS",
            "VI. PETICIÓN CONCRETA DE DILIGENCIAS INVESTIGATIVAS",
            "VII. NOTIFICACIONES, AUTORIZACIÓN DE PATROCINIO Y FIRMA",
        ),
        reglas_especificas=(
            "PROHIBIDO usar normas o requisitos del COGEP (como cuantía o Art. 142 COGEP).",
            "Incluir petición concreta y numerada de diligencias investigativas (versiones, oficios, pericias de criminalística/informática forense/médico legal, preservación de evidencias y reconocimiento del lugar).",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
        nombre="Escrito en Fiscalía (Impulso o Defensa - COIP)",
        descripcion="Escrito dentro de Investigación Previa o Instrucción Fiscal ante la Fiscalía General del Estado.",
        fundamento_procesal="Arts. 76 CRE; Arts. 5, 444, 580-595 COIP",
        materias_compatibles=("penal_vif", "transito"),
        posturas_compatibles=("ACCIONANTE", "ACCIONADO"),
        encabezado_tipo="SEÑOR/A FISCAL DE LA FISCALÍA GENERAL DEL ESTADO ({CANTON}) — NOTICIA DEL DELITO N.° {NDD}",
        secciones_obligatorias=(
            "I. IDENTIFICACIÓN DEL EXPEDIENTE FISCAL (NDD) Y COMPARECIENTE",
            "II. ANTECEDENTES DEL EXPEDIENTE Y ELEMENTOS INCORPORADOS",
            "III. FUNDAMENTACIÓN JURÍDICA (ARTS. 76 CRE, 5, 444 Y 580-595 COIP)",
            "IV. PETICIONES CONCRETAS DE IMPULSO, DILIGENCIAS, ARCHIVO O EXCLUSIÓN PROBATORIA",
            "V. NOTIFICACIONES, AUTORIZACIÓN Y FIRMAS",
        ),
        reglas_especificas=(
            "Incluir espacio para Número de Noticia del Delito (NDD) y Fiscal a cargo.",
            "Adaptar peticiones según postura: víctima (impulso, diligencias de cargo) o sospechoso/procesado (diligencias de descargo, archivo Art. 586 COIP, exclusión probatoria Art. 454.6 COIP).",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
        nombre="Impugnación de Contravención de Tránsito (Art. 644 COIP)",
        descripcion="Escrito de impugnación de boleta/citación de tránsito en procedimiento expedito dentro del término de 3 días.",
        fundamento_procesal="Arts. 5, 25, 386/389-392 y 644 COIP; Arts. 76.2, 76.3 y 76.7.l CRE; LOTTTSV",
        materias_compatibles=("transito",),
        posturas_compatibles=("ACCIONADO",),
        encabezado_tipo="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL DE CONTRAVENCIONES DE TRÁNSITO / MULTICOMPETENTE DEL CANTÓN {CANTON}",
        secciones_obligatorias=(
            "I. COMPARECENCIA DEL PRESUNTO CONTRAVENTOR IMPUGNANTE Y GENERALES DE LEY",
            "II. IDENTIFICACIÓN DE LA BOLETA DE CITACIÓN, FECHA Y OPORTUNIDAD DENTRO DEL TÉRMINO DE 3 DÍAS (ART. 644 COIP)",
            "III. RELATO FÁCTICO Y CONTRADICCIONES DEL PARTE POLICIAL / BOLETA",
            "IV. FUNDAMENTACIÓN JURÍDICA: ATIPICIDAD, LEGALIDAD ESTRICTA, PRESUNCIÓN DE INOCENCIA Y JURISPRUDENCIA CCE",
            "V. ANUNCIO PROBATORIO PARA AUDIENCIA ÚNICA",
            "VI. PETICIÓN CONCRETA (REVOCATORIA DE BOLETA/MULTA/PUNTOS Y DEVOLUCIÓN INMEDIATA DEL VEHÍCULO)",
            "VII. NOTIFICACIONES, AUTORIZACIÓN DE PATROCINIO Y FIRMAS",
        ),
        reglas_especificas=(
            "PROHIBIDO ABSOLUTAMENTE citar Art. 153 COGEP, Art. 154 COGEP, Art. 142 COGEP o mediación civil.",
            "Destacar contradicciones detectadas en la Capa 8 respecto a la boleta/parte y analizar atipicidad (Art. 25 COIP + Art. 57 LOTTTSV cuando corresponda) y Sentencia CCE 106-20-IN/24 si hay retención vehicular.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="ACCION_DE_PROTECCION_LOGJCC",
        nombre="Demanda de Acción de Protección (LOGJCC)",
        descripcion="Garantía jurisdiccional de Acción de Protección cumpliendo todos los requisitos del Art. 10 y Art. 40 LOGJCC.",
        fundamento_procesal="Art. 88 CRE; Arts. 10, 18, 26, 39, 40, 41 y 42 LOGJCC",
        materias_compatibles=("constitucional",),
        posturas_compatibles=("ACCIONANTE",),
        encabezado_tipo="SEÑOR/A JUEZ/A DE PRIMER NIVEL CON COMPETENCIA CONSTITUCIONAL DEL CANTÓN {CANTON}",
        secciones_obligatorias=(
            "I. DESIGNACIÓN DE LA AUTORIDAD CONSTITUCIONAL Y GENERALES DEL ACCIONANTE (ART. 10.1 LOGJCC)",
            "II. IDENTIFICACIÓN DE LA AUTORIDAD PÚBLICA O PARTICULAR ACCIONADO Y LUGAR DE NOTIFICACIÓN (ART. 10.2 LOGJCC)",
            "III. DESCRIPCIÓN DEL ACTO U OMISIÓN VIOLATORIO DE DERECHOS CONSTITUCIONALES (ART. 10.3 LOGJCC)",
            "IV. DERECHOS CONSTITUCIONALES VULNERADOS Y FUNDAMENTACIÓN JURISPRUDENCIAL (CCE)",
            "V. INEXISTENCIA DE OTRO MECANISMO JUDICIAL ADECUADO Y EFICAZ (ART. 40.3 LOGJCC / SENTENCIA 001-16-PJO-CC)",
            "VI. DECLARACIÓN EXPRESA BAJO JURAMENTO DE NO HABER PLANTEADO OTRA GARANTÍA CONSTITUCIONAL (ART. 10.6 LOGJCC)",
            "VII. MEDIDAS CAUTELARES CONJUNTAS (SI APLICA - ART. 87 CRE / ART. 26 LOGJCC) Y PRUEBA DOCUMENTAL (ART. 10.8 LOGJCC)",
            "VIII. PRETENSIÓN Y REPARACIÓN INTEGRAL MATERIAL E INMATERIAL (ART. 18 LOGJCC)",
            "IX. NOTIFICACIONES, PROCURADURÍA GENERAL DEL ESTADO, AUTORIZACIÓN Y FIRMAS",
        ),
        reglas_especificas=(
            "Incluir obligatoriamente la declaración expresa bajo juramento de no haber planteado otra garantía constitucional por los mismos hechos y pretensiones (Art. 10 num. 6 LOGJCC).",
            "PROHIBIDO fijar cuantía civil o excepciones previas del Art. 153 COGEP.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="ESCRITO_UNIDAD_JUDICIAL_TRAMITE",
        nombre="Escrito de Trámite / Impulso / Recurso ante Unidad Judicial",
        descripcion="Escrito procesal general de impulso, prueba nueva, alegato, aclaración/ampliación o apelación ante Unidad Judicial.",
        fundamento_procesal="Arts. 76 CRE; normativa procesal aplicable al régimen de la causa (COGEP / COIP / LOGJCC)",
        materias_compatibles=(
            "constitucional",
            "civil_sucesiones",
            "familia_ninez",
            "penal_vif",
            "administrativo",
            "laboral",
            "transito",
            "mercantil_inquilinato",
        ),
        posturas_compatibles=("ACCIONANTE", "ACCIONADO"),
        encabezado_tipo="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {CANTON} — CAUSA N.° {SATJE}",
        secciones_obligatorias=(
            "I. ENCABEZADO DEL PROCESO (SATJE) Y COMPARECENCIA",
            "II. OBJETO CONCRETO DEL ESCRITO",
            "III. ANTECEDENTES PROCESALES Y DEL EXPEDIENTE",
            "IV. FUNDAMENTACIÓN NORMATIVA Y JURISPRUDENCIAL",
            "V. PETICIÓN PRECISA",
            "VI. NOTIFICACIONES, AUTORIZACIÓN Y FIRMAS",
        ),
        reglas_especificas=(
            "Respetar estrictamente el régimen procesal de la materia (sin citar COGEP en causas penales/contravencionales del COIP).",
        ),
    ),
)

TEMPLATES_BY_ID: Dict[str, PleadingTemplate] = {t.tipo_escrito: t for t in PLEADING_TEMPLATES}


def suggest_pleading_types(
    materia_id: str, postura: Optional[str] = None
) -> List[Tuple[PleadingTemplate, bool]]:
    """Devuelve lista de (template, recomendado) filtrada/ordenada según compatibilidad procesal."""
    compatible: List[Tuple[PleadingTemplate, bool]] = []
    for tpl in PLEADING_TEMPLATES:
        if materia_id not in tpl.materias_compatibles:
            continue
        if postura and postura not in tpl.posturas_compatibles:
            continue
        is_primary = tpl.tipo_escrito != "ESCRITO_UNIDAD_JUDICIAL_TRAMITE"
        compatible.append((tpl, is_primary))

    # Asegurar al menos ESCRITO_UNIDAD_JUDICIAL_TRAMITE si algo quedara vacío
    if not compatible:
        compatible.append((TEMPLATES_BY_ID["ESCRITO_UNIDAD_JUDICIAL_TRAMITE"], True))
    return compatible
