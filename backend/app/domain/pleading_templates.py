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
            "VI. ANUNCIO DE LOS MEDIOS DE PRUEBA CON OBJETO, PERTINENCIA Y CONDUCENCIA (ARTS. 142.7, 142.8 Y 160 COGEP)",
            "VII. PRETENSIÓN CLARA Y PRECISA Y PROVIDENCIAS PREVENTIVAS (ART. 142.9 COGEP)",
            "VIII. CUANTÍA DEL PROCESO (ART. 142.10 COGEP)",
            "IX. ESPECIFICACIÓN DEL PROCEDIMIENTO (ART. 142.11 COGEP)",
        ),
        reglas_especificas=(
            "Cumplir punto por punto los 12 numerales del Art. 142 COGEP (las notificaciones/firmas van en el bloque final `bloque_notificaciones` y la síntesis de peticiones en `peticiones_concretas`).",
            "Vincular los hechos numerados con fechas, montos y documentos reales de la Bóveda Documental (Capa 8).",
            "En prueba documental enumerar cada anexo precisando Objeto y Pertinencia (Art. 160 COGEP); en testimonial indicar nombres y hechos sobre los que declararán; incluir acceso judicial o pericia si procede.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="CONTESTACION_DEMANDA_COGEP",
        nombre="Contestación a la Demanda (COGEP)",
        descripcion="Contestación técnica integral conforme a los Arts. 151, 152, 153, 159, 160 y 333 COGEP con pronunciamiento pormenorizado por hecho, saneamiento procesal y prueba motivada.",
        fundamento_procesal="Arts. 151, 152, 153, 154, 159, 160, 294 y 332/333 COGEP",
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
            "I. COMPARECENCIA, TÉRMINO LEGAL Y GENERALES DE LEY DEL DEMANDADO (ART. 151 COGEP)",
            "II. PRONUNCIAMIENTO EXPRESO Y PORMENORIZADO SOBRE PRETENSIONES, CADA HECHO Y AUTENTICIDAD DOCUMENTAL (ART. 151 INC. 2 COGEP)",
            "III. EXCEPCIONES PREVIAS MOTIVADAS Y SANEAMIENTO PROCESAL EN AUDIENCIA (ARTS. 153 Y 294 COGEP)",
            "IV. FUNDAMENTOS DE DERECHO, DEFENSA DE FONDO Y JURISPRUDENCIA VERIFICADA",
            "V. ANUNCIO Y ACOMPAÑAMIENTO DE MEDIOS PROBATORIOS CON OBJETO, PERTINENCIA Y CONDUCENCIA (ARTS. 152, 159 Y 160 COGEP)",
            "VI. RECONVENCIÓN CONEXA O RESERVA DE DERECHOS (ART. 154 COGEP)",
        ),
        reglas_especificas=(
            "Consignar el número de proceso SATJE, la Unidad Judicial exacta (incluyendo parroquia/sede y Juez si constan en autos) y el término aplicable (ej. 10 días Art. 333.3 COGEP en niñez/alimentos).",
            "En la Sección II desglosar cada hecho controvertido en sub-acápites técnicos (1.1, 1.2, 1.3...), diferenciando allanamientos tácticos/aceptaciones expresas de oposiciones fundadas con fechas, fojas, montos y documentos del expediente, e impugnando autenticidad de documentos no acreditados.",
            "En la Sección III evaluar con rigor si se deducen excepciones previas del Art. 153 COGEP o si no se deducen dilatorias, pidiendo saneamiento en Audiencia (Art. 294/333.4 COGEP) si hay errores materiales en el acta de sorteo o nomenclatura.",
            "En la Sección IV estructurar los fundamentos jurídicos por jerarquía normativa (CRE -> Ley Especial/Orgánica -> Código Sustantivo -> COGEP -> Jurisprudencia CCE/CNJ verificada) y aplicarlos al caso.",
            "En la Sección V desglosar Prueba Documental, Pericial/Oficios y Testimonial/Declaración de Parte precisando en CADA prueba su Objeto, Pertinencia, Conducencia y Utilidad (Art. 160 COGEP).",
            "NO duplicar secciones de `PETICIÓN CONCRETA`, `ANEXOS` ni `NOTIFICACIONES Y FIRMAS` dentro de `secciones`; colóquelas en `peticiones_concretas` (con escenario principal Plan A y subsidiario Plan B), `anexos` y `bloque_notificaciones`.",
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
        ),
        reglas_especificas=(
            "PROHIBIDO usar normas o requisitos del COGEP (como cuantía o Art. 142 COGEP).",
            "Incluir en `peticiones_concretas` las diligencias investigativas concretas y numeradas (reconocimiento de firma Art. 430 COIP, versiones, oficios, pericias técnicas, preservación de evidencias y reconocimiento del lugar).",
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
        ),
        reglas_especificas=(
            "Consignar Número de Noticia del Delito (NDD) y Fiscal a cargo si consta.",
            "Adaptar peticiones en `peticiones_concretas` según postura: víctima (impulso, diligencias de cargo) o sospechoso/procesado (diligencias de descargo, archivo Art. 586 COIP, exclusión probatoria Art. 454.6 COIP).",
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
            "V. ANUNCIO PROBATORIO DETALLADO PARA AUDIENCIA ÚNICA",
        ),
        reglas_especificas=(
            "PROHIBIDO ABSOLUTAMENTE citar Art. 153 COGEP, Art. 154 COGEP, Art. 142 COGEP o mediación civil.",
            "Destacar contradicciones detectadas en la Capa 8 respecto a la boleta/parte y analizar atipicidad (Art. 25 COIP + Art. 57 LOTTTSV cuando corresponda) y Sentencia CCE 106-20-IN/24 si hay retención vehicular.",
            "Colocar la revocatoria de boleta/multa/puntos y devolución inmediata del vehículo en `peticiones_concretas`.",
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
        ),
        reglas_especificas=(
            "Incluir obligatoriamente la declaración expresa bajo juramento de no haber planteado otra garantía constitucional por los mismos hechos y pretensiones (Art. 10 num. 6 LOGJCC).",
            "PROHIBIDO fijar cuantía civil o excepciones previas del Art. 153 COGEP.",
            "Incluir notificación obligatoria a la Procuraduría General del Estado (Art. 6 LOPGE) en `bloque_notificaciones` cuando el accionado sea entidad pública.",
        ),
    ),
    PleadingTemplate(
        tipo_escrito="ESCRITO_UNIDAD_JUDICIAL_TRAMITE",
        nombre="Escrito de Trámite / Impulso / Solicitud de Audiencia / Recurso",
        descripcion="Escrito procesal puntual ante Unidad Judicial: solicitud de día y hora para audiencia, impulso procesal, declaratoria de preclusión, razón actuarial, desglose, copias, alegato, aclaración/ampliación o apelación.",
        fundamento_procesal="Arts. 76 CRE; normativa procesal puntual aplicable al régimen de la causa (COGEP / COIP / LOGJCC)",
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
            "I. ANTECEDENTES PROCESALES",
            "II. FUNDAMENTACIÓN JURÍDICA",
        ),
        reglas_especificas=(
            "Obedecer estrictamente la instrucción puntual del abogado (ej. solicitud de señalamiento de día y hora para audiencia, impulso, razón actuarial, declaratoria de preclusión, desglose, recurso). PROHIBIDO redactar una Contestación a la Demanda, Excepciones Previas ni Demanda inicial completa.",
            "Citar literalmente los hitos procesales con fecha, hora exacta, naturaleza real de la providencia (auto de sustanciación vs. auto interlocutorio, Art. 88 COGEP) y cada numeral dispositivo (PRIMERO, SEGUNDO...) sin tergiversarlo.",
            "NO repetir generales de ley ni volver a listar como anexos documentos que ya obran en autos (dejar `anexos: []` salvo prueba nueva). Incluir `OTRO SÍ.-` en `bloque_notificaciones` si se detecta error tipográfico en correo/casillero previo.",
            "Respetar estrictamente el régimen procesal de la materia (sin citar COGEP en causas penales/contravencionales del COIP) y formular `peticiones_concretas` en secuencia procesal lógica y ejecutable.",
        ),
    ),
)

TEMPLATES_BY_ID: Dict[str, PleadingTemplate] = {t.tipo_escrito: t for t in PLEADING_TEMPLATES}


def resolve_effective_pleading_type(
    requested_tipo: str,
    instrucciones: str = "",
    materia_id: str = "",
) -> str:
    """
    Si el abogado dejó el selector en Demanda / Contestación / Impugnación / Acción de Protección,
    pero escribió en `instrucciones_adicionales` una orden inequívoca para un escrito puntual de trámite,
    impulso, solicitud de día y hora para audiencia o recurso, redirige automáticamente al formato exacto
    (`ESCRITO_UNIDAD_JUDICIAL_TRAMITE` o `ESCRITO_FISCALIA_IMPULSO_O_DEFENSA`) para obedecer al abogado.
    """
    inst_low = (instrucciones or "").strip().lower()
    if not inst_low:
        return requested_tipo

    if requested_tipo in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA"):
        return requested_tipo

    # Si el abogado explícitamente menciona redactar una contestación, demanda, denuncia o acción de protección, respetar su tipo
    explicit_main_markers = (
        "contestacion a la demanda",
        "contestación a la demanda",
        "contestar la demanda",
        "demanda inicial",
        "presentar demanda",
        "accion de proteccion",
        "acción de protección",
        "denuncia penal",
        "impugnacion de boleta",
        "impugnación de boleta",
    )
    if any(m in inst_low for m in explicit_main_markers):
        return requested_tipo

    # Señales inequívocas de escrito de trámite / impulso / solicitud de audiencia / recurso
    tramite_markers = (
        "dia y hora",
        "día y hora",
        "senale audiencia",
        "señale audiencia",
        "señalamiento de audiencia",
        "senalamiento de audiencia",
        "fije audiencia",
        "fijar audiencia",
        "convocatoria a audiencia",
        "convoque a audiencia",
        "solicito audiencia",
        "solicitar audiencia",
        "solicitando audiencia",
        "para la audiencia",
        "para la audeincia",
        "para audiencia",
        "audeincia",
        "impulso procesal",
        "escrito de impulso",
        "escrito de tramite",
        "escrito de trámite",
        "escrito solicitando",
        "escrito pidiendo",
        "escrito requiriendo",
        "razon actuarial",
        "razón actuarial",
        "siente razon",
        "siente razón",
        "declaratoria de preclusion",
        "declaratoria de preclusión",
        "declare la preclusion",
        "declare la preclusión",
        "desglose",
        "copias certificadas",
        "recurso de apelacion",
        "recurso de apelación",
        "recurso de aclaracion",
        "recurso de aclaración",
        "aclaracion y ampliacion",
        "aclaración y ampliación",
        "recurso de revocatoria",
        "revocatoria de",
        "mandamiento de ejecucion",
        "mandamiento de ejecución",
        "liquidacion de pensiones",
        "liquidación de pensiones",
        "liquidacion de intereses",
        "liquidación de intereses",
        "liquidacion de costas",
        "liquidación de costas",
        "escrito de devolucion",
        "escrito de devolución",
        "levantamiento de medida",
    )
    if any(m in inst_low for m in tramite_markers):
        if materia_id in ("penal_vif", "transito") and any(
            k in inst_low for k in ("fiscal", "fiscalia", "fiscalía", "ndd", "investigacion previa", "investigación previa")
        ):
            return "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA"
        return "ESCRITO_UNIDAD_JUDICIAL_TRAMITE"

    return requested_tipo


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
