from typing import Annotated, Any, Dict, List, Literal, Optional
from pydantic import BaseModel, BeforeValidator, Field


def _coerce_p_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "\n".join(str(x).strip() for x in value if x is not None and str(x).strip())
    return str(value)


def _coerce_p_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if x is not None and str(x).strip()]
    if isinstance(value, str):
        lines = [ln.strip(" •-\t") for ln in value.splitlines() if ln.strip(" •-\t")]
        return lines if lines else ([value.strip()] if value.strip() else [])
    return [str(value)]


PleadStr = Annotated[str, BeforeValidator(_coerce_p_str)]
PleadStrList = Annotated[List[str], BeforeValidator(_coerce_p_list)]


TipoEscrito = Literal[
    "DEMANDA_COGEP",
    "CONTESTACION_DEMANDA_COGEP",
    "DENUNCIA_FISCALIA_COIP",
    "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
    "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
    "ACCION_DE_PROTECCION_LOGJCC",
    "ESCRITO_UNIDAD_JUDICIAL_TRAMITE",
]


class DatosPartesYAbogado(BaseModel):
    nombre_compareciente: str = ""
    cedula_compareciente: str = ""
    domicilio_compareciente: str = ""
    correo_compareciente: str = ""
    nombre_contraparte: str = ""
    cedula_ruc_contraparte: str = ""
    direccion_citacion_contraparte: str = ""
    numero_proceso_satje: str = ""
    numero_ndd: str = ""
    numero_boleta: str = ""
    fecha_boleta: str = ""
    cuantia: str = ""
    nombre_abogado: str = ""
    matricula_abogado: str = ""
    casillero_judicial: str = ""
    correo_abogado: str = ""


class PleadingGenerateRequest(BaseModel):
    tipo_escrito: TipoEscrito
    datos_partes_y_abogado: Optional[DatosPartesYAbogado] = None
    instrucciones_adicionales: str = Field(default="")


class PleadingSection(BaseModel):
    numero_romano: PleadStr
    titulo: PleadStr
    parrafos: PleadStrList = Field(default_factory=list)
    items_numerados: PleadStrList = Field(default_factory=list)


class GeneratedPleadingStructure(BaseModel):
    titulo_documento: PleadStr
    encabezado_autoridad: PleadStr
    referencia_causa: PleadStr = ""
    compareciente_introduccion: PleadStr
    secciones: List[PleadingSection] = Field(..., min_length=1)
    peticiones_concretas: PleadStrList = Field(default_factory=list)
    anexos: PleadStrList = Field(default_factory=list)
    bloque_notificaciones: PleadStr = ""
    firma_compareciente: PleadStr = "[COMPLETAR: NOMBRE Y FIRMA DEL COMPARECIENTE]"
    firma_abogado: PleadStr = "[COMPLETAR: NOMBRE DEL ABOGADO PATROCINADOR — MATRÍCULA N.°]"


class PleadingTypeInfo(BaseModel):
    tipo_escrito: str
    nombre: str
    descripcion: str
    fundamento_procesal: str
    recomendado: bool = True
    secciones_obligatorias: List[str] = Field(default_factory=list)


class PleadingOut(BaseModel):
    id: str
    case_id: str
    tipo_escrito: TipoEscrito
    titulo: str
    contenido_markdown: str
    contenido_json: GeneratedPleadingStructure
    placeholders_pendientes: List[str] = Field(default_factory=list)
    compliance_report: Dict[str, Any] = Field(default_factory=dict)
    model_used: str = ""
    created_at: str = ""
    updated_at: str = ""


class PleadingUpdateRequest(BaseModel):
    titulo: Optional[str] = None
    contenido_markdown: str = Field(..., min_length=30)
