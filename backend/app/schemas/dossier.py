from typing import Annotated, Any, List, Optional
from pydantic import BaseModel, BeforeValidator, Field


def _coerce_optional_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    if isinstance(value, list):
        parts = [str(x).strip() for x in value if x is not None and str(x).strip()]
        return "; ".join(parts) if parts else None
    cleaned = str(value).strip()
    return cleaned if cleaned else None


def _coerce_req_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "; ".join(str(x).strip() for x in value if x is not None and str(x).strip())
    return str(value).strip()


def _coerce_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if x is not None and str(x).strip()]
    if isinstance(value, str):
        lines = [ln.strip(" •-\t") for ln in value.splitlines() if ln.strip(" •-\t")]
        return lines if lines else ([value.strip()] if value.strip() else [])
    return [str(value).strip()]


OptStr = Annotated[Optional[str], BeforeValidator(_coerce_optional_str)]
ReqStr = Annotated[str, BeforeValidator(_coerce_req_str)]
StrList = Annotated[List[str], BeforeValidator(_coerce_str_list)]


class ParteProcesalData(BaseModel):
    nombres_completos: OptStr = None
    cedula_o_ruc: OptStr = None
    estado_civil: OptStr = None
    edad_o_fecha_nacimiento: OptStr = None
    profesion_ocupacion: OptStr = None
    direccion_domicilio: OptStr = None
    correo_electronico: OptStr = None
    telefono: OptStr = None
    calidad_comparecencia: OptStr = None
    fuente_documento: OptStr = None


class ParteAccionadaData(ParteProcesalData):
    lugar_citacion_o_notificacion: OptStr = None
    representante_legal: OptStr = None


class DatosProcesoDossier(BaseModel):
    numero_proceso_satje: OptStr = None
    numero_ndd_fiscalia: OptStr = None
    numero_boleta_o_acto: OptStr = None
    unidad_judicial_o_fiscalia: OptStr = None
    juez_o_fiscal: OptStr = None
    canton: OptStr = None
    provincia: OptStr = None
    cuantia_estimada: OptStr = None
    fuente_documento: OptStr = None


class EventoLineaTiempo(BaseModel):
    fecha_exacta: ReqStr = ""
    hora: OptStr = None
    hecho_verificado: ReqStr = ""
    participantes: StrList = Field(default_factory=list)
    documento_respaldo: ReqStr = ""
    relevancia_juridica: ReqStr = ""


class PruebaCatalogoItem(BaseModel):
    numero_anexo: int = Field(default=1, ge=1)
    nombre_archivo: ReqStr = ""
    origen: ReqStr = "PROPIO"
    tipo_prueba: ReqStr = "Documental"
    fecha_documento: OptStr = None
    que_prueba_especificamente: ReqStr = ""
    fundamento_admisibilidad: ReqStr = ""


class AnalisisTecnicoDocumental(BaseModel):
    fortalezas_probatorias: StrList = Field(default_factory=list)
    debilidades_y_riesgos_detectados: StrList = Field(default_factory=list)
    vicios_y_contradicciones_contraparte: StrList = Field(default_factory=list)
    hoja_de_ataque_o_defensa_documental: StrList = Field(default_factory=list)


class ConsolidatedDossierData(BaseModel):
    datos_accionante_o_actor: ParteProcesalData = Field(default_factory=ParteProcesalData)
    datos_accionado_o_demandado: ParteAccionadaData = Field(default_factory=ParteAccionadaData)
    datos_proceso: DatosProcesoDossier = Field(default_factory=DatosProcesoDossier)
    linea_tiempo_eventos: List[EventoLineaTiempo] = Field(default_factory=list)
    catalogo_pruebas_y_anexos: List[PruebaCatalogoItem] = Field(default_factory=list)
    analisis_tecnico_documental: AnalisisTecnicoDocumental = Field(
        default_factory=AnalisisTecnicoDocumental
    )
    model_used: ReqStr = ""
