from typing import List, Literal, Optional
from pydantic import BaseModel, Field


DocumentoOrigen = Literal["PROPIO", "CONTRAPARTE"]

CategoriaDocumental = Literal[
    "DEMANDA_RECIBIDA",
    "CONTESTACION",
    "BOLETA_O_PARTE",
    "ACTO_ADMINISTRATIVO",
    "CONTRATO_O_ESCRITURA",
    "PRUEBA_DOCUMENTAL",
    "CEDULA_O_HABILITANTE",
    "PROVIDENCIA_O_IMPULSO",
    "OTRO",
]


class EntidadesExtraidas(BaseModel):
    personas: List[str] = Field(default_factory=list)
    cedulas_ruc: List[str] = Field(default_factory=list)
    fechas_exactas: List[str] = Field(default_factory=list)
    montos: List[str] = Field(default_factory=list)
    numeros_juicio_satje: List[str] = Field(default_factory=list)
    noticias_del_delito: List[str] = Field(default_factory=list)
    numeros_boleta: List[str] = Field(default_factory=list)
    direcciones: List[str] = Field(default_factory=list)
    placas: List[str] = Field(default_factory=list)
    folios: List[str] = Field(default_factory=list)


class AuditoriaAdversaria(BaseModel):
    afirmaciones_sin_respaldo: List[str] = Field(default_factory=list)
    vicios_forma_o_motivacion: List[str] = Field(default_factory=list)
    plazos_vencidos_o_caducidad: List[str] = Field(default_factory=list)
    contradicciones_internas: List[str] = Field(default_factory=list)
    observaciones_clave: str = Field(default="")


class ExtractedDocumentProfile(BaseModel):
    resumen_probatorio: str = Field(..., min_length=5)
    hechos_verificables: List[str] = Field(default_factory=list)
    citas_literales_relevantes: List[str] = Field(default_factory=list)
    entidades_extraidas: EntidadesExtraidas = Field(default_factory=EntidadesExtraidas)
    auditoria_adversaria: Optional[AuditoriaAdversaria] = None


class ContradictionItem(BaseModel):
    archivo_contraparte: str
    archivo_propio_o_relato: str
    fecha_o_parrafo_referencia: str = Field(default="")
    afirmacion_contraparte: str
    dato_verificado_propio: str
    impacto_juridico: str


class DossierCrossExamination(BaseModel):
    hechos_admitidos_o_no_controvertidos: List[str] = Field(default_factory=list)
    contradicciones_detectadas: List[ContradictionItem] = Field(default_factory=list)
    vicios_formales_competencia_caducidad_motivacion: List[str] = Field(default_factory=list)
    sintesis_estrategica_expediente: str = Field(default="")
    model_used: str = Field(default="")


class DocumentOut(BaseModel):
    id: str
    case_id: str
    nombre_archivo: str
    tipo_mime: str
    origen: DocumentoOrigen
    categoria_documental: CategoriaDocumental
    nota_abogado: str = ""
    metodo_extraccion: str = ""
    texto_extraido: str = ""
    entidades_extraidas: EntidadesExtraidas = Field(default_factory=EntidadesExtraidas)
    auditoria_adversaria: Optional[AuditoriaAdversaria] = None
    resumen_probatorio: str = ""
    hechos_verificables: List[str] = Field(default_factory=list)
    citas_literales_relevantes: List[str] = Field(default_factory=list)
    created_at: str = ""


class DocumentUploadResponse(BaseModel):
    documento: DocumentOut
    cruce_expediente: Optional[DossierCrossExamination] = None
    telemetria: dict = Field(default_factory=dict)


class DossierListResponse(BaseModel):
    case_id: str
    total_documentos: int
    documentos: List[DocumentOut] = Field(default_factory=list)
    cruce_expediente: Optional[DossierCrossExamination] = None
