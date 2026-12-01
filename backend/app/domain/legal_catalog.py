from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class LegalMatter:
    id: str
    nombre: str
    descripcion: str
    normativa_principal: Tuple[str, ...]
    normativa_supletoria: Tuple[str, ...]
    vias_procedimentales: Tuple[str, ...]
    organos_competentes: Tuple[str, ...]
    palabras_clave: Tuple[str, ...]


LEGAL_MATTERS: Tuple[LegalMatter, ...] = (
    LegalMatter(
        id="constitucional",
        nombre="Constitucional",
        descripcion="Garantías jurisdiccionales, control constitucional, acción de protección, hábeas corpus, hábeas data y acción extraordinaria de protección.",
        normativa_principal=(
            "Constitución de la República del Ecuador (CRE)",
            "Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional (LOGJCC)",
        ),
        normativa_supletoria=(
            "Código Orgánico de la Función Judicial (COFJ)",
            "Código Orgánico General de Procesos (COGEP)",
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
    ),
    LegalMatter(
        id="civil_sucesiones",
        nombre="Civil y Sucesiones",
        descripcion="Obligaciones, contratos civiles, dominio, posesión, prescripción adquisitiva, nulidad, daños y perjuicios, partición y sucesión por causa de muerte.",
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
    ),
    LegalMatter(
        id="familia_ninez",
        nombre="Familia, Mujer, Niñez y Adolescencia",
        descripcion="Alimentos, tenencia, régimen de visitas, patria potestad, divorcio, unión de hecho, impugnación de paternidad y medidas de protección de niñez.",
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
    ),
    LegalMatter(
        id="penal_vif",
        nombre="Penal y Violencia Intrafamiliar",
        descripcion="Delitos, contravenciones penales, violencia contra la mujer o miembros del núcleo familiar, etapas procesales, medidas cautelares y recursos.",
        normativa_principal=(
            "Código Orgánico Integral Penal (COIP)",
            "Constitución de la República del Ecuador (Arts. 76-78 CRE)",
        ),
        normativa_supletoria=(
            "Ley Orgánica Integral para Prevenir y Erradicar la Violencia contra las Mujeres",
            "Código Orgánico de la Función Judicial (COFJ)",
            "Código Orgánico General de Procesos (COGEP - en lo no previsto sobre reparación)",
        ),
        vias_procedimentales=(
            "Procedimiento Ordinario Penal (Investigación Previa, Instrucción Fiscal, Evaluación y Preparatoria de Juicio, Juicio)",
            "Procedimiento Directo (Art. 640 COIP - delitos flagrantes)",
            "Procedimiento Abreviado (Art. 635 COIP)",
            "Procedimiento Expedito de Contravenciones y Violencia Intrafamiliar (Art. 641-643 COIP)",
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
    ),
    LegalMatter(
        id="administrativo",
        nombre="Administrativo y Contencioso Administrativo",
        descripcion="Actos administrativos, silencio administrativo, contratación pública, sumarios disciplinarios, responsabilidad estatal y recursos en sede administrativa o judicial.",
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
            "Recurso de Apelación o Extraordinario de Revisión en sede administrativa (COA)",
            "Acción Subjetiva o de Plena Jurisdicción (Art. 326 num. 1 COGEP - 90 días)",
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
    ),
    LegalMatter(
        id="laboral",
        nombre="Laboral",
        descripcion="Relaciones individuales de trabajo, despido intempestivo, visto bueno, desahucio, liquidación de haberes, jubilación patronal y accidentes laborales.",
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
    ),
    LegalMatter(
        id="transito",
        nombre="Tránsito y Transporte Terrestre",
        descripcion="Contravenciones de tránsito, impugnación de citaciones y fotorradares, delitos culposos de tránsito, accidentes, retención vehicular y daños materiales.",
        normativa_principal=(
            "Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial (LOTTTSV)",
            "Código Orgánico Integral Penal (COIP - Cap. Delitos y Contravenciones de Tránsito)",
            "Reglamento General para la Aplicación de la LOTTTSV",
        ),
        normativa_supletoria=(
            "Constitución de la República del Ecuador (Art. 76 CRE)",
            "Código Orgánico General de Procesos (COGEP - acciones civiles de daños)",
        ),
        vias_procedimentales=(
            "Impugnación de Contravención de Tránsito (Art. 644 COIP - término de 3 días)",
            "Procedimiento Penal Ordinario o Directo en Delitos de Tránsito (Arts. 376-382 COIP)",
            "Procedimiento Sumario por Daños Materiales en Tránsito (cuando no hay delito)",
        ),
        organos_competentes=(
            "Unidad Judicial de Tránsito / Contravenciones de Tránsito",
            "Agencia Nacional de Tránsito (ANT) / CTE / AMT",
            "Fiscalía de Tránsito",
        ),
        palabras_clave=(
            "tránsito", "citación", "fotorradar", "multa de tránsito", "accidente de tránsito",
            "choque", "licencia", "puntos", "embriaguez", "alcoholemia", "vehículo retenido",
        ),
    ),
    LegalMatter(
        id="mercantil_inquilinato",
        nombre="Mercantil, Societario e Inquilinato",
        descripcion="Contratos mercantiles, títulos valores, compañías y conflictos societarios, arrendamiento de inmuebles urbanos, desahucio de inquilinato y cobro de cánones.",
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
    ),
)

MATTERS_BY_ID: Dict[str, LegalMatter] = {m.id: m for m in LEGAL_MATTERS}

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


def get_matter_or_default(matter_id: str) -> LegalMatter:
    return MATTERS_BY_ID.get(matter_id, LEGAL_MATTERS[0])
