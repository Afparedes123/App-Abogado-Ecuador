from typing import List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from app.schemas._coercions import CoercedStr, StrList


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


class ConflictoViaAnalisis(BaseModel):
    existe_conflicto_o_riesgo: bool = False
    via_seleccionada_es_idonea: bool = True
    via_correcta_recomendada: CoercedStr = ""
    riesgo_inadmision_o_improcedencia: CoercedStr = ""


class ComputoPlazoProcesal(BaseModel):
    fecha_referencia_actual: CoercedStr = ""
    fecha_hecho_o_notificacion_detectada: CoercedStr = ""
    dias_transcurridos: Optional[int] = None
    plazo_o_termino_legal_aplicable: CoercedStr = ""
    estado_oportunidad: Literal[
        "EN_TERMINO",
        "ALERTA_PROXIMO_A_VENCER",
        "CRITICO_INMINENTE",
        "POSIBLEMENTE_CADUCADO_O_PRESCRITO",
        "SIN_CADUCIDAD_CONSTITUCIONAL",
        "INDETERMINADO_SIN_FECHA",
    ] = "INDETERMINADO_SIN_FECHA"
    detalle_calculo_y_advertencia: CoercedStr = ""


class LitisconsorcioAnalisis(BaseModel):
    requiere_integracion_litisconsorcio: bool = False
    debe_contar_con_pge: bool = False
    terceros_obligatorios: StrList = Field(default_factory=list)
    riesgo_nulidad_procesal: CoercedStr = ""


class ProcedibilidadAnalisis(BaseModel):
    existe_prejudicialidad_penal_civil: bool = False
    requiere_agotamiento_via_administrativa: bool = False
    mediacion_obligatoria_o_recomendada: CoercedStr = ""
    requisitos_previos_obligatorios: StrList = Field(default_factory=list)
    detalle_procedibilidad: CoercedStr = ""


class AuditoriaTrampasProcesales(BaseModel):
    conflicto_vias_y_subsidiariedad: ConflictoViaAnalisis = Field(default_factory=ConflictoViaAnalisis)
    computo_caducidad_prescripcion: ComputoPlazoProcesal = Field(default_factory=ComputoPlazoProcesal)
    litisconsorcio_y_terceros_obligatorios: LitisconsorcioAnalisis = Field(default_factory=LitisconsorcioAnalisis)
    procedibilidad_y_prejudicialidad: ProcedibilidadAnalisis = Field(default_factory=ProcedibilidadAnalisis)
    nivel_alerta_trampas: Literal["BAJO", "MEDIO", "ALTO", "CRITICO"] = "BAJO"
    resumen_ejecutivo_trampas: CoercedStr = ""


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
    auditoria_trampas_procesales: AuditoriaTrampasProcesales = Field(
        default_factory=AuditoriaTrampasProcesales
    )


class DiagnosisResponse(BaseModel):
    case_id: str
    materia_id: str
    materia_nombre: str
    canton: str
    diagnostico: DiagnosisPayload
    problema_juridico_actual: str
    provider_mode: str
    model_used: str = ""
    auditoria_trampas_procesales: Optional[AuditoriaTrampasProcesales] = Field(default=None)

    @model_validator(mode="after")
    def _sync_procedural_traps(self) -> "DiagnosisResponse":
        if self.auditoria_trampas_procesales is None:
            self.auditoria_trampas_procesales = self.diagnostico.auditoria_trampas_procesales
        return self


LegalDiagnosisResponse = DiagnosisResponse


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
    cruce_expediente: Optional[dict] = None
    documentos: Optional[List[dict]] = None
    telemetria: Optional[dict] = None
