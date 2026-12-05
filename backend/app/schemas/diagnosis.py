from typing import List, Optional
from pydantic import BaseModel, Field


class DraftCaseRequest(BaseModel):
    materia_id: str = Field(..., min_length=2, description="ID de una de las 8 ramas del derecho ecuatoriano")
    canton: str = Field(default="Quito", description="Cantón o jurisdicción territorial en Ecuador")
    relato_hechos: str = Field(default="", description="Borrador del relato fáctico")
    fechas_clave: str = Field(default="", description="Fechas relevantes")
    documentos_disponibles: str = Field(default="", description="Documentos o pruebas")


class DiagnosisRequest(BaseModel):
    materia_id: str = Field(..., min_length=2, description="ID de una de las 8 ramas del derecho ecuatoriano")
    relato_hechos: str = Field(..., min_length=20, description="Relato fáctico del caso")
    fechas_clave: str = Field(default="", description="Fechas relevantes (ej. notificación, despido, contrato)")
    canton: str = Field(default="Quito", description="Cantón o jurisdicción territorial en Ecuador")
    documentos_disponibles: str = Field(default="", description="Documentos o pruebas con las que cuenta el cliente")
    case_id: Optional[str] = Field(
        default=None,
        description="ID de caso borrador previo si ya se subieron documentos en Paso 2",
    )


class HechoRelevante(BaseModel):
    orden: int = Field(..., ge=1)
    fecha_aproximada: str = Field(default="No precisada")
    hecho: str = Field(..., min_length=5)
    relevancia_juridica: str = Field(..., min_length=5)


class DiagnosisPayload(BaseModel):
    hechos_relevantes: List[HechoRelevante] = Field(..., min_length=1)
    problema_juridico_principal: str = Field(..., min_length=10)
    subproblemas_conexos: List[str] = Field(default_factory=list)
    via_procedimental_sugerida: str = Field(..., min_length=5)
    organo_competente_sugerido: str = Field(..., min_length=5)
    alertas_caducidad_prescripcion: List[str] = Field(default_factory=list)
    lagunas_probatorias: List[str] = Field(default_factory=list)
    materia_corresponde: bool = Field(default=True)
    materia_sugerida_id: Optional[str] = Field(default=None)
    justificacion_materia: str = Field(..., min_length=5)
    articulos_clave: List[str] = Field(default_factory=list)
    terminos_busqueda_normativa: List[str] = Field(default_factory=list)
    terminos_busqueda_jurisprudencia: List[str] = Field(default_factory=list)


class DiagnosisResponse(BaseModel):
    case_id: str
    materia_id: str
    materia_nombre: str
    canton: str
    diagnostico: DiagnosisPayload
    problema_juridico_actual: str
    provider_mode: str
    model_used: str = ""


class DiagnosisUpdateRequest(BaseModel):
    problema_juridico_editado: str = Field(..., min_length=10, description="Problema jurídico afinado por el abogado")


class RehydrateCaseRequest(BaseModel):
    case_id: str = Field(..., min_length=4)
    materia_id: str = Field(..., min_length=2)
    canton: str = Field(default="Quito")
    relato_original: str = Field(default="")
    fechas_clave: str = Field(default="")
    documentos_disponibles: str = Field(default="")
    problema_juridico_actual: str = Field(default="")
    postura: str = Field(default="")
    diagnostico: Optional[dict] = None
    investigacion: Optional[dict] = None
    estrategia: Optional[dict] = None
    refinamientos: Optional[List[dict]] = None
    dossier_consolidado: Optional[dict] = None
    telemetria: Optional[dict] = None
