from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


PosturaLitigio = Literal["ACCIONANTE", "ACCIONADO"]

TipoConsultaRefinamiento = Literal[
    "AUTO",
    "PROBATORIA",
    "PROCEDIMENTAL",
    "SANCION_O_RESPONSABILIDAD",
    "DERIVACION_MATERIA",
]

SeccionDestinoEstrategia = Literal[
    "defensa_de_fondo",
    "ataque_prueba_motivacion",
    "nulidades_procesales",
    "excepciones_previas",
    "reconvencion_o_salidas_alternativas",
    "pretension_tecnica",
    "medidas_cautelares_o_preventivas",
    "mapa_riesgos_excepciones",
]


class NormativaVerificada(BaseModel):
    cuerpo_normativo: str
    articulo: str
    contenido_verificado: str
    estado_vigencia: str = Field(default="VIGENTE")
    reforma_detectada: str = Field(default="")
    fuente_url: str
    desde_cache: bool = Field(default=False)


class SentenciaVerificada(BaseModel):
    organo: str
    numero_sentencia: str
    fecha_sentencia: str = Field(default="")
    url_oficial: str
    ratio_decidendi: str
    resumen_factico: str
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO"]
    relevancia_score: float = Field(ge=0.0, le=1.0)
    score_factico: int = Field(default=80, ge=0, le=100)
    fuente_tipo: str = Field(default="PDF_OFICIAL")
    desde_cache: bool = Field(default=False)


class VerifiedLegalResearchBundle(BaseModel):
    materia_id: str
    normativa_verificada: List[NormativaVerificada] = Field(default_factory=list)
    sentencias_favorables: List[SentenciaVerificada] = Field(default_factory=list)
    sentencias_adversas_criticas: List[SentenciaVerificada] = Field(default_factory=list)
    sentencias_descartadas_count: int = Field(default=0, ge=0)


class StrategyRequest(BaseModel):
    postura: PosturaLitigio = Field(..., description="Enfoque de patrocinio: ACCIONANTE o ACCIONADO")
    problema_juridico_confirmado: Optional[str] = Field(
        default=None,
        description="Opcional: si se envía, actualiza el problema jurídico antes de investigar",
    )


class TeoriaDelCaso(BaseModel):
    factico: str
    juridico: str
    probatorio: str


class NormaCitable(BaseModel):
    cuerpo_normativo: str
    articulo: str
    aplicacion_al_caso: str
    estado_vigencia: str
    fuente_url: str


class JurisprudenciaCitable(BaseModel):
    organo: str
    numero_sentencia: str
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO"]
    ratio_decidendi: str
    aplicacion_estrategica: str
    url_oficial: str


class BloqueAccionante(BaseModel):
    pretension_tecnica: str
    medidas_cautelares_o_preventivas: List[str]
    mapa_riesgos_excepciones: List[str]


class BloqueAccionado(BaseModel):
    excepciones_previas: List[str]
    nulidades_procesales: List[str]
    defensa_de_fondo: str
    ataque_prueba_motivacion: List[str]
    neutralizacion_precedentes_adversos: List[str]
    reconvencion_o_salidas_alternativas: str


class ComplianceReport(BaseModel):
    cumple_ecuador_exclusivo: bool = True
    regimen_procesal: str = ""
    normas_derogadas_bloqueadas: List[str] = Field(default_factory=list)
    normas_extranjeras_bloqueadas: List[str] = Field(default_factory=list)
    sentencias_no_verificadas_bloqueadas: List[str] = Field(default_factory=list)
    violaciones_regimen_procesal: List[str] = Field(default_factory=list)


class StrategyPayload(BaseModel):
    resumen_estrategico: str
    teoria_del_caso: TeoriaDelCaso
    normativa_citable: List[NormaCitable]
    jurisprudencia_citable: List[JurisprudenciaCitable]
    bloque_accionante: Optional[BloqueAccionante] = None
    bloque_accionado: Optional[BloqueAccionado] = None


class PasoProcedimental(BaseModel):
    paso: int = Field(..., ge=1)
    accion: str = Field(..., min_length=5)
    autoridad_o_ventanilla: str = Field(..., min_length=3)
    documentos_requeridos: List[str] = Field(default_factory=list)
    fundamento_legal: str = Field(default="")


class DerivacionMateria(BaseModel):
    requiere_otra_materia: bool = False
    materia_destino_id: Optional[str] = None
    materia_destino_nombre: Optional[str] = None
    puede_ventilarse_en_mismo_proceso: bool = True
    via_y_proceso_sugerido: str = ""
    motivo: str = ""


class RefinementRequest(BaseModel):
    pregunta: str = Field(..., min_length=5, description="Pregunta jurídica, probatoria o procedimental sobre el caso")
    tipo_consulta: TipoConsultaRefinamiento = Field(default="AUTO")
    incorporar_a_estrategia: bool = Field(default=True)


class RefinementItem(BaseModel):
    id: str
    pregunta: str
    tipo_detectado: Literal[
        "ESTRATEGICA",
        "PROBATORIA",
        "PROCEDIMENTAL",
        "SANCION_O_RESPONSABILIDAD",
        "DERIVACION_MATERIA",
    ]
    respuesta_juridica: str
    peso_probatorio_o_alcance: str = ""
    pasos_procedimentales: List[PasoProcedimental] = Field(default_factory=list)
    documentos_a_presentar: List[str] = Field(default_factory=list)
    derivacion_materia: DerivacionMateria = Field(default_factory=DerivacionMateria)
    elemento_defensa_incorporado: str = ""
    seccion_destino: SeccionDestinoEstrategia = "defensa_de_fondo"
    incorporado_en_estrategia: bool = True
    normas_citadas: List[str] = Field(default_factory=list)
    model_used: str = ""
    created_at: str = ""


class RefinementResponse(BaseModel):
    case_id: str
    refinamiento: RefinementItem
    estrategia_actualizada: StrategyPayload
    compliance_report: ComplianceReport
    refinamientos: List[RefinementItem]
    telemetria: Dict[str, Any]


class StrategyResponse(BaseModel):
    case_id: str
    materia_id: str
    materia_nombre: str
    canton: str
    postura: PosturaLitigio
    problema_juridico: str
    investigacion: VerifiedLegalResearchBundle
    estrategia: StrategyPayload
    compliance_report: ComplianceReport
    refinamientos: List[RefinementItem] = Field(default_factory=list)
    telemetria: Dict[str, Any]


class CaseDetailResponse(BaseModel):
    case_id: str
    materia_id: str
    canton: str
    relato_original: str
    fechas_clave: str
    documentos_disponibles: str
    problema_juridico_actual: str
    postura: str
    diagnostico: Dict[str, Any]
    investigacion: Optional[Dict[str, Any]] = None
    estrategia: Optional[Dict[str, Any]] = None
    refinamientos: List[RefinementItem] = Field(default_factory=list)
    telemetria: Optional[Dict[str, Any]] = None
