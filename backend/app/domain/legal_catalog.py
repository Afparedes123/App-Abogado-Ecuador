from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class LegalMatter:
    id: str
    nombre: str
    descripcion: str
    regimen_procesal: str
    normativa_principal: Tuple[str, ...]
    normativa_supletoria: Tuple[str, ...]
    vias_procedimentales: Tuple[str, ...]
    organos_competentes: Tuple[str, ...]
    palabras_clave: Tuple[str, ...]
    prohibiciones_regimen: Tuple[str, ...]
    enfoque_accionante: str
    enfoque_accionado: str


LEGAL_MATTERS: Tuple[LegalMatter, ...] = (
    LegalMatter(
        id="constitucional",
        nombre="Constitucional",
        descripcion="Garantías jurisdiccionales, control constitucional, acción de protección, hábeas corpus, hábeas data y acción extraordinaria de protección.",
        regimen_procesal="LOGJCC_CRE",
        normativa_principal=(
            "Constitución de la República del Ecuador (CRE)",
            "Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional (LOGJCC)",
        ),
        normativa_supletoria=(
            "Código Orgánico de la Función Judicial (COFJ)",
            "Código Orgánico Administrativo (COA)",
        ),
        vias_procedimentales=(
            "Acción de Protección (Art. 88 CRE / Art. 39 LOGJCC)",
            "Medidas Cautelares Constitucionales (Art. 87 CRE / Art. 26 LOGJCC)",
            "Acción de Hábeas Corpus (Art. 89 CRE)",
            "Acción de Hábeas Data (Art. 92 CRE)",
            "Acción de Acceso a la Información Pública (Art. 91 CRE)",
            "Acción Extraordinaria de Protección (Art. 94 CRE)",
        ),
        organos_competentes=(
            "Jueces de Primera Instancia (competencia constitucional)",
            "Cortes Provinciales de Justicia (apelación)",
            "Corte Constitucional del Ecuador (CCE)",
        ),
        palabras_clave=(
            "derecho constitucional", "acción de protección", "vulneración de derechos",
            "debido proceso", "seguridad jurídica", "motivación", "hábeas corpus",
            "hábeas data", "medida cautelar", "amparo", "tutela",
        ),
        prohibiciones_regimen=(
            "No aplicar excepciones previas del Art. 153 COGEP ni reconvención del Art. 154 COGEP.",
            "En garantías jurisdiccionales rigen los principios de la LOGJCC (informalidad, celeridad, carga probatoria invertida cuando la entidad pública no demuestra lo contrario - Art. 16 LOGJCC).",
        ),
        enfoque_accionante="Acreditar vulneración directa de derechos constitucionales (Art. 40 LOGJCC), inexistencia de vía ordinaria adecuada y eficaz, y reparación integral (Art. 18 LOGJCC).",
        enfoque_accionado="Alegar causales de improcedencia del Art. 42 LOGJCC (asunto de mera legalidad, inexistencia de violación de derechos, existencia de vía judicial ordinaria adecuada y eficaz), competencia y debida motivación.",
    ),
    LegalMatter(
        id="civil_sucesiones",
        nombre="Civil y Sucesiones",
        descripcion="Obligaciones, contratos civiles, dominio, posesión, prescripción adquisitiva, nulidad, daños y perjuicios, partición y sucesión por causa de muerte.",
        regimen_procesal="COGEP",
        normativa_principal=(
            "Código Civil del Ecuador (CC)",
            "Código Orgánico General de Procesos (COGEP)",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (CRE)",
            "Código Orgánico de la Función Judicial (COFJ)",
            "Ley Notarial",
        ),
        vias_procedimentales=(
            "Procedimiento Ordinario (Art. 289 COGEP)",
            "Procedimiento Sumario (Art. 332 COGEP)",
            "Procedimiento Ejecutivo (Art. 347 COGEP)",
            "Procedimiento Monitorio (Art. 356 COGEP)",
            "Procedimiento Voluntario (Art. 334 COGEP - inventarios, partición)",
        ),
        organos_competentes=(
            "Unidad Judicial Civil",
            "Corte Provincial de Justicia - Sala Civil y Mercantil",
            "Corte Nacional de Justicia - Sala Especializada de lo Civil y Mercantil",
        ),
        palabras_clave=(
            "contrato", "compraventa", "promesa", "prescripción adquisitiva", "reivindicación",
            "posesión", "herencia", "testamento", "sucesión", "partición", "inventario",
            "daños y perjuicios", "pagaré", "letra de cambio", "ejecutivo", "monitorio",
        ),
        prohibiciones_regimen=(
            "Prohibido citar el derogado Código de Procedimiento Civil o la derogada Ley de Casación.",
        ),
        enfoque_accionante="Pretensión civil determinada (Art. 142 COGEP), providencias preventivas (Arts. 124-133 COGEP) y carga probatoria sobre hechos constitutivos (Art. 169 COGEP).",
        enfoque_accionado="Excepciones previas taxativas del Art. 153 COGEP, nulidades del Art. 107 COGEP, contestación de fondo, objeción probatoria y reconvención conexa (Art. 154 COGEP) o mediación.",
    ),
    LegalMatter(
        id="familia_ninez",
        nombre="Familia, Mujer, Niñez y Adolescencia",
        descripcion="Alimentos, tenencia, régimen de visitas, patria potestad, divorcio, unión de hecho, impugnación de paternidad y medidas de protección de niñez.",
        regimen_procesal="COGEP",
        normativa_principal=(
            "Código de la Niñez y Adolescencia (CONA)",
            "Código Civil del Ecuador (Libro I - De las Personas y Familia)",
            "Código Orgánico General de Procesos (COGEP)",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (Arts. 44-46, 67-69 CRE)",
            "Ley Orgánica Integral para Prevenir y Erradicar la Violencia contra las Mujeres",
            "Convención sobre los Derechos del Niño",
        ),
        vias_procedimentales=(
            "Procedimiento Sumario (Art. 332 num. 3 y 4 COGEP: alimentos, divorcio controvertido, tenencia)",
            "Procedimiento Voluntario (Art. 334 COGEP: divorcio por mutuo consentimiento)",
            "Vía Administrativa ante Junta Cantonal de Protección de Derechos",
        ),
        organos_competentes=(
            "Unidad Judicial de Familia, Mujer, Niñez y Adolescencia",
            "Junta Cantonal de Protección de Derechos",
            "Corte Provincial - Sala de Familia, Mujer, Niñez y Adolescencia",
        ),
        palabras_clave=(
            "alimentos", "pensión alimenticia", "tenencia", "visitas", "divorcio",
            "patria potestad", "menor", "niño", "adolescente", "unión de hecho",
            "liquidación de sociedad conyugal", "interés superior del niño", "apremio",
        ),
        prohibiciones_regimen=(
            "En alimentos, recordar que el derecho es irrenunciable e imprescriptible; no cabe transacción que menoscabe el interés superior del niño.",
        ),
        enfoque_accionante="Tutela prioritaria del interés superior del niño (Art. 44 CRE / Art. 11 CONA), fijación o apremio según capacidad económica real y tabla MIES.",
        enfoque_accionado="Control de validez de citación, excepciones previas del Art. 153 COGEP aplicables, prueba de ingresos reales y cargas familiares en procedimiento sumario.",
    ),
    LegalMatter(
        id="penal_vif",
        nombre="Penal y Violencia Intrafamiliar",
        descripcion="Delitos, contravenciones penales, violencia contra la mujer o miembros del núcleo familiar, etapas procesales, medidas cautelares y recursos.",
        regimen_procesal="COIP",
        normativa_principal=(
            "Código Orgánico Integral Penal (COIP)",
            "Constitución de la República del Ecuador (Arts. 76-78 CRE)",
        ),
        normativa_supletoria=(
            "Ley Orgánica Integral para Prevenir y Erradicar la Violencia contra las Mujeres",
            "Código Orgánico de la Función Judicial (COFJ)",
        ),
        vias_procedimentales=(
            "Procedimiento Ordinario Penal (Investigación Previa, Instrucción Fiscal, Evaluación y Preparatoria de Juicio, Juicio)",
            "Procedimiento Directo (Art. 640 COIP - delitos flagrantes)",
            "Procedimiento Abreviado (Art. 635 COIP)",
            "Procedimiento Expedito de Contravenciones y Violencia Intrafamiliar (Arts. 641-643 COIP)",
            "Ejercicio Privado de la Acción Penal (Art. 647 COIP)",
        ),
        organos_competentes=(
            "Fiscalía General del Estado",
            "Unidad Judicial Penal / Unidad Judicial de Violencia contra la Mujer",
            "Tribunal de Garantías Penales",
            "Corte Provincial - Sala Penal / Corte Nacional - Sala Penal",
        ),
        palabras_clave=(
            "delito", "denuncia", "fiscalía", "flagrancia", "prisión preventiva",
            "violencia intrafamiliar", "boleta de auxilio", "lesiones", "estafa",
            "robo", "peculado", "coip", "sobreseimiento", "reparación integral",
        ),
        prohibiciones_regimen=(
            "REGIMEN COIP ESTRICTO: PROHIBIDO citar Art. 153 COGEP (excepciones previas), Art. 154 COGEP (reconvención), Art. 107 COGEP, Art. 142 COGEP o mediación civil en delitos de acción pública.",
        ),
        enfoque_accionante="Acusación particular / impulso fiscal, acreditación de tipicidad, materialidad y responsabilidad más allá de duda razonable (Arts. 453-455 COIP), medidas de protección y reparación integral.",
        enfoque_accionado="Defensa penal bajo presunción de inocencia (Art. 76.2 CRE / Art. 5.4 COIP), duda a favor del reo (Art. 5.3 COIP), atipicidad objetiva/subjetiva (Art. 25 COIP), ausencia de nexo causal (Art. 455 COIP), exclusión de prueba ilícita (Art. 454.6 COIP) y nulidad por falta de motivación (Art. 76.7.l CRE).",
    ),
    LegalMatter(
        id="administrativo",
        nombre="Administrativo y Contencioso Administrativo",
        descripcion="Actos administrativos, silencio administrativo, contratación pública, sumarios disciplinarios, responsabilidad estatal y recursos en sede administrativa o judicial.",
        regimen_procesal="COA_LOSEP_COGEP",
        normativa_principal=(
            "Código Orgánico Administrativo (COA)",
            "Código Orgánico General de Procesos (COGEP - Libro IV, Cap. Contencioso Administrativo)",
            "Ley Orgánica del Sistema Nacional de Contratación Pública (LOSNCP)",
            "Ley Orgánica del Servicio Público (LOSEP)",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (Arts. 173, 226-229 CRE)",
            "Código Orgánico de Organización Territorial, Autonomía y Descentralización (COOTAD)",
        ),
        vias_procedimentales=(
            "Recurso de Apelación o Extraordinario de Revisión en sede administrativa (Arts. 224-232 COA)",
            "Acción Subjetiva o de Plena Jurisdicción (Art. 326 num. 1 COGEP - caducidad 90 días Art. 306)",
            "Acción Objetiva o de Anulación (Art. 326 num. 2 COGEP)",
            "Ejecución de Silencio Administrativo Positivo (Art. 207 COA / Art. 370A COGEP)",
        ),
        organos_competentes=(
            "Entidad Pública emisora del acto (sede administrativa)",
            "Tribunal Distrital de lo Contencioso Administrativo (TDCA)",
            "Corte Nacional de Justicia - Sala Especializada de lo Contencioso Administrativo",
        ),
        palabras_clave=(
            "acto administrativo", "resolución administrativa", "silencio administrativo",
            "contencioso administrativo", "losep", "destitución", "sumario administrativo",
            "contratación pública", "sercop", "multa administrativa", "gad", "municipio",
        ),
        prohibiciones_regimen=(
            "Prohibido citar el derogado ERJAFE o la derogada Ley de la Jurisdicción Contencioso Administrativa.",
            "Distinguir claramente la sede administrativa (COA) de la vía judicial ante el TDCA (COGEP).",
        ),
        enfoque_accionante="Impugnación de nulidad de pleno derecho (Art. 105 COA) o ilegalidad del acto, falta de motivación (Art. 100 COA / Art. 76.7.l CRE) o ejecución de silencio administrativo positivo dentro de término.",
        enfoque_accionado="Defensa de legalidad y presunción de legitimidad del acto administrativo, caducidad de 90 días (Art. 306 COGEP) o improcedencia del silencio administrativo por falta de requisitos esenciales.",
    ),
    LegalMatter(
        id="laboral",
        nombre="Laboral",
        descripcion="Relaciones individuales de trabajo, despido intempestivo, visto bueno, desahucio, liquidación de haberes, jubilación patronal y accidentes laborales.",
        regimen_procesal="COGEP",
        normativa_principal=(
            "Código del Trabajo del Ecuador (CT)",
            "Código Orgánico General de Procesos (COGEP)",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (Arts. 33, 325-328 CRE)",
            "Ley de Seguridad Social",
            "Acuerdos Ministeriales del Ministerio del Trabajo (MDT)",
        ),
        vias_procedimentales=(
            "Procedimiento Sumario Laboral (Art. 332 num. 1 COGEP / Art. 575 CT)",
            "Trámite Administrativo de Visto Bueno ante Inspectoría del Trabajo (Art. 183 CT)",
            "Reclamación ante el Ministerio del Trabajo",
        ),
        organos_competentes=(
            "Inspectoría del Trabajo (Ministerio del Trabajo)",
            "Unidad Judicial de Trabajo",
            "Corte Provincial - Sala Laboral / Corte Nacional - Sala Especializada de lo Laboral",
        ),
        palabras_clave=(
            "despido intempestivo", "visto bueno", "liquidación", "décimo tercero",
            "décimo cuarto", "vacaciones", "iess", "afiliación", "trabajador",
            "empleador", "jubilación patronal", "indemnización laboral", "utilidades",
        ),
        prohibiciones_regimen=(
            "Prohibido desconocer el principio de irrenunciabilidad e intangibilidad de derechos laborales (Art. 326 num. 2 CRE).",
        ),
        enfoque_accionante="Acreditación de relación laboral, despido intempestivo (Art. 188 CT), desahucio (Art. 185 CT) y haberes impagos mediante procedimiento sumario.",
        enfoque_accionado="Excepciones previas del Art. 153 COGEP (prescripción Art. 635 CT, incompetencia), impugnación de la existencia de despido o acreditación de visto bueno / terminación legal.",
    ),
    LegalMatter(
        id="transito",
        nombre="Tránsito y Transporte Terrestre",
        descripcion="Contravenciones de tránsito, impugnación de citaciones y fotorradares, delitos culposos de tránsito, retención vehicular, transporte comercial sin título habilitante y daños materiales.",
        regimen_procesal="COIP",
        normativa_principal=(
            "Código Orgánico Integral Penal (COIP - Cap. Delitos y Contravenciones de Tránsito, Arts. 376-392 y 644)",
            "Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial (LOTTTSV)",
            "Reglamento General para la Aplicación de la LOTTTSV",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (Arts. 76 y 77 CRE)",
            "Código Orgánico de la Función Judicial (COFJ)",
        ),
        vias_procedimentales=(
            "Impugnación de Contravención de Tránsito en Procedimiento Expedito (Art. 644 COIP - término perentorio de 3 días)",
            "Procedimiento Ordinario o Directo en Delitos Culposos de Tránsito (Arts. 376-382 COIP)",
            "Devolución de vehículo retenido ante Juez de Contravenciones de Tránsito",
        ),
        organos_competentes=(
            "Unidad Judicial de Tránsito / Contravenciones de Tránsito",
            "Agencia Nacional de Tránsito (ANT) / CTE / AMT",
            "Fiscalía de Tránsito",
        ),
        palabras_clave=(
            "tránsito", "citación", "boleta", "fotorradar", "multa de tránsito",
            "accidente de tránsito", "choque", "licencia", "puntos", "embriaguez",
            "alcoholemia", "vehículo retenido", "furgoneta", "transporte comercial",
            "título habilitante", "permiso de operación", "operativo", "agente",
        ),
        prohibiciones_regimen=(
            "REGIMEN COIP ESTRICTO: En impugnación de contravenciones de tránsito (Art. 644 COIP) y delitos de tránsito (COIP), PROHIBIDO citar Art. 153 COGEP (excepciones previas), Art. 154 COGEP (reconvención), Art. 107 COGEP, Art. 142 COGEP, Art. 160 COGEP, Art. 202 COGEP o mediación civil.",
        ),
        enfoque_accionante="En infracciones/contravenciones de tránsito, quien impulsa la sanción (agente/Fiscalía/víctima) debe acreditar tipicidad estricta, nexo causal y prueba válida más allá de duda razonable (Arts. 453-455 COIP).",
        enfoque_accionado="El conductor actúa como IMPUGNANTE / PRESUNTO CONTRAVENTOR bajo principios penales-sancionatorios: estricta tipicidad y remisiones normativas (Art. 25 COIP, Art. 76.3 CRE), atipicidad de la conducta (ej. ausencia de contraprestación económica del Art. 57 LOTTTSV en Art. 386 COIP), presunción de inocencia y carga probatoria estatal (Art. 76.2 CRE, Arts. 5.3 y 5.4 COIP), contradicción de la boleta/parte y entrevistas levantadas por el agente (Arts. 453-455 COIP), falta de motivación (Art. 76.7.l CRE) y levantamiento inmediato de retención vehicular dentro del procedimiento expedito del Art. 644 COIP (término de 3 días).",
    ),
    LegalMatter(
        id="mercantil_inquilinato",
        nombre="Mercantil, Societario e Inquilinato",
        descripcion="Contratos mercantiles, títulos valores, compañías y conflictos societarios, arrendamiento de inmuebles urbanos, desahucio de inquilinato y cobro de cánones.",
        regimen_procesal="COGEP",
        normativa_principal=(
            "Código de Comercio del Ecuador (CCo)",
            "Ley de Compañías",
            "Ley de Inquilinato",
            "Código Orgánico General de Procesos (COGEP)",
        ),
        normativa_supletoria=(
            "Código Civil del Ecuador (CC)",
            "Constitución de la República del Ecuador (CRE)",
        ),
        vias_procedimentales=(
            "Procedimiento Sumario en Controversias de Inquilinato (Art. 332 num. 2 COGEP)",
            "Procedimiento Ejecutivo (títulos valores: pagaré, letra de cambio, factura comercial negociable)",
            "Procedimiento Monitorio (deudas determinadas de hasta 50 SBU)",
            "Procedimiento Ordinario Societario / Arbitraje Comercial",
        ),
        organos_competentes=(
            "Unidad Judicial Civil / Inquilinato",
            "Superintendencia de Compañías, Valores y Seguros",
            "Centros de Arbitraje y Mediación",
        ),
        palabras_clave=(
            "inquilinato", "arrendamiento", "arriendo", "canon", "desahucio inquilinato",
            "desalojo", "compañía", "accionista", "gerente", "factura", "cheque",
            "pagaré", "mercantil", "societario", "local comercial",
        ),
        prohibiciones_regimen=(
            "Prohibido citar el derogado Código de Procedimiento Civil.",
        ),
        enfoque_accionante="Ejecución o cobro de títulos valores/cánones vencidos o terminación de contrato de arrendamiento bajo causales taxativas de la Ley de Inquilinato.",
        enfoque_accionado="Excepciones previas del Art. 153 COGEP, nulidades del Art. 107 COGEP, excepciones a títulos ejecutivos (Art. 353 COGEP), prueba de pagos realizados y reconvención/mediación.",
    ),
)

MATTERS_BY_ID: Dict[str, LegalMatter] = {m.id: m for m in LEGAL_MATTERS}

MATTER_ALIASES: Dict[str, str] = {
    "transito_transporte_terrestre": "transito",
    "penal_violencia_intrafamiliar": "penal_vif",
    "administrativo_contencioso": "administrativo",
    "familia_mujer_ninez_adolescencia": "familia_ninez",
    "mercantil_societario_inquilinato": "mercantil_inquilinato",
}

# Lista negra de normas derogadas en Ecuador y legislación extranjera prohibida
DEROGATED_LAWS_BLACKLIST: Tuple[str, ...] = (
    "Código de Procedimiento Civil",
    "Ley de Casación",
    "Código Penal de 1971",
    "Código de Procedimiento Penal de 2000",
    "Estatuto del Régimen Jurídico y Administrativo de la Función Ejecutiva",
    "ERJAFE",
    "Ley de la Jurisdicción Contencioso Administrativa",
    "Ley de Régimen Tributario Interno de 1989",
    "Ley Orgánica de Servicio Civil y Carrera Administrativa",
    "LOSCCA",
    "Código de Menores",
    "Ley de Contratación Pública de 2001",
)

FOREIGN_LAW_PATTERNS: Tuple[str, ...] = (
    "Ley de Enjuiciamiento Civil",
    "Código Civil Federal",
    "Ley Federal del Trabajo",
    "Constitución Política de los Estados Unidos Mexicanos",
    "Constitución Política de Colombia",
    "Código General del Proceso",
    "Código Procesal Civil del Perú",
    "Estatuto de los Trabajadores",
    "Tribunal Supremo de España",
    "Suprema Corte de Justicia de la Nación",
    "Corte Constitucional de Colombia",
    "juicio de amparo",
    "ley de amparo",
    "tutela de colombia",
)

# Patrones COGEP prohibidos cuando el régimen procesal estricto es COIP (Penal o Tránsito)
COIP_FORBIDDEN_COGEP_PATTERNS: Tuple[str, ...] = (
    "Art. 153 COGEP",
    "Art. 153 del COGEP",
    "Artículo 153 del COGEP",
    "Art. 154 COGEP",
    "Art. 154 del COGEP",
    "Artículo 154 del COGEP",
    "Art. 107 COGEP",
    "Art. 107 del COGEP",
    "Art. 142 COGEP",
    "Art. 142 del COGEP",
    "Art. 160 COGEP",
    "Art. 160 del COGEP",
    "Art. 202 COGEP",
    "Art. 202 del COGEP",
    "excepciones previas del Art. 153",
    "reconvención conexa",
    "mediación (Art. 190 CRE",
)

# Lista negra de términos procesales inexistentes o extranjeros en el ordenamiento ecuatoriano (COGEP/COIP/COA/LOGJCC)
NON_EXISTENT_ECUADOR_PROCEDURAL_TERMS: Tuple[Tuple[str, str], ...] = (
    ("junta previa", "audiencia preliminar o audiencia única"),
    ("audiencia de conciliación previa obligatoria", "fase de conciliación dentro de la audiencia preliminar o audiencia única"),
    ("juicio de amparo", "acción de protección (Art. 88 CRE)"),
    ("acción de tutela", "acción de protección (Art. 88 CRE)"),
    ("accion de tutela", "acción de protección (Art. 88 CRE)"),
    ("ley de enjuiciamiento civil", "Código Orgánico General de Procesos (COGEP)"),
    ("recurso de súplica", "recursos horizontales o verticales previstos en el COGEP/COIP"),
    ("recurso de suplica", "recursos horizontales o verticales previstos en el COGEP/COIP"),
)


def resolve_matter_id(matter_id: str) -> str:
    return MATTER_ALIASES.get(matter_id, matter_id)


def get_matter_or_default(matter_id: str) -> LegalMatter:
    resolved = resolve_matter_id(matter_id)
    return MATTERS_BY_ID.get(resolved, LEGAL_MATTERS[0])
