from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas._coercions import MultilineStr as DocStr
from app.schemas._coercions import StrList as DocStrList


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
    personas: DocStrList = Field(default_factory=list)
    cedulas_ruc: DocStrList = Field(default_factory=list)
    fechas_exactas: DocStrList = Field(default_factory=list)
    montos: DocStrList = Field(default_factory=list)
    numeros_juicio_satje: DocStrList = Field(default_factory=list)
    noticias_del_delito: DocStrList = Field(default_factory=list)
    numeros_boleta: DocStrList = Field(default_factory=list)
    direcciones: DocStrList = Field(default_factory=list)
    placas: DocStrList = Field(default_factory=list)
    folios: DocStrList = Field(default_factory=list)


class AuditoriaAdversaria(BaseModel):
    afirmaciones_sin_respaldo: DocStrList = Field(default_factory=list)
    vicios_forma_o_motivacion: DocStrList = Field(default_factory=list)
    plazos_vencidos_o_caducidad: DocStrList = Field(default_factory=list)
    contradicciones_internas: DocStrList = Field(default_factory=list)
    observaciones_clave: DocStr = Field(default="")


class ExtractedDocumentProfile(BaseModel):
    resumen_probatorio: DocStr = Field(default="Documento procesado.")
    hechos_verificables: DocStrList = Field(default_factory=list)
    citas_literales_relevantes: DocStrList = Field(default_factory=list)
    entidades_extraidas: EntidadesExtraidas = Field(default_factory=EntidadesExtraidas)
    auditoria_adversaria: Optional[AuditoriaAdversaria] = None


class ContradictionItem(BaseModel):
    archivo_contraparte: DocStr
    archivo_propio_o_relato: DocStr
    fecha_o_parrafo_referencia: DocStr = Field(default="")
    afirmacion_contraparte: DocStr
    dato_verificado_propio: DocStr
    impacto_juridico: DocStr


class DossierCrossExamination(BaseModel):
    hechos_admitidos_o_no_controvertidos: DocStrList = Field(default_factory=list)
    contradicciones_detectadas: List[ContradictionItem] = Field(default_factory=list)
    vicios_formales_competencia_caducidad_motivacion: DocStrList = Field(default_factory=list)
    sintesis_estrategica_expediente: DocStr = Field(default="")
    model_used: DocStr = Field(default="")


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


from app.schemas.dossier import ConsolidatedDossierData


class DocumentUploadResponse(BaseModel):
    documento: DocumentOut
    cruce_expediente: Optional[DossierCrossExamination] = None
    dossier_consolidado: Optional[ConsolidatedDossierData] = None
    telemetria: dict = Field(default_factory=dict)


class DossierListResponse(BaseModel):
    case_id: str
    total_documentos: int
    documentos: List[DocumentOut] = Field(default_factory=list)
    cruce_expediente: Optional[DossierCrossExamination] = None
    dossier_consolidado: Optional[ConsolidatedDossierData] = None
