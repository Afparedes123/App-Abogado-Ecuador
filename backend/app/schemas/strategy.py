from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas._coercions import CoercedStr
from app.schemas._coercions import StrList as CoercedStrList
from app.schemas.research import CascadingSearchMetadata, VerifiedPrecedent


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
    # Campos enriquecidos Capa 12 (opcionales para compatibilidad retroactiva)
    nivel_busqueda_origen: Optional[str] = Field(default=None)
    nivel_vinculacion: Optional[str] = Field(default=None)
    extracto_literal_verificado: str = Field(default="")
    ubicacion_extracto: str = Field(default="")
    por_que_sirve_en_este_caso: str = Field(default="")
    como_citar_en_escrito: str = Field(default="")


class VerifiedLegalResearchBundle(BaseModel):
    materia_id: str
    normativa_verificada: List[NormativaVerificada] = Field(default_factory=list)
    sentencias_favorables: List[SentenciaVerificada] = Field(default_factory=list)
    sentencias_adversas_criticas: List[SentenciaVerificada] = Field(default_factory=list)
    sentencias_descartadas_count: int = Field(default=0, ge=0)
    # Capa 12: Precedentes con extracto literal verificado y trazabilidad en cascada
    precedentes_verificados: List[VerifiedPrecedent] = Field(default_factory=list)
    resumen_busqueda_cascada: Optional[CascadingSearchMetadata] = Field(default=None)


class StrategyRequest(BaseModel):
    postura: PosturaLitigio = Field(..., description="Enfoque de patrocinio: ACCIONANTE o ACCIONADO")
    problema_juridico_confirmado: Optional[str] = Field(
        default=None,
        description="Opcional: si se envía, actualiza el problema jurídico antes de investigar",
    )


class TeoriaDelCaso(BaseModel):
    factico: CoercedStr
    juridico: CoercedStr
    probatorio: CoercedStr


class NormaCitable(BaseModel):
    cuerpo_normativo: CoercedStr
    articulo: CoercedStr
    aplicacion_al_caso: CoercedStr
    estado_vigencia: CoercedStr = "VIGENTE"
    fuente_url: CoercedStr = ""


class JurisprudenciaCitable(BaseModel):
    organo: CoercedStr
    numero_sentencia: CoercedStr
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO"]
    ratio_decidendi: CoercedStr
    aplicacion_estrategica: CoercedStr
    url_oficial: CoercedStr = ""
    nivel_busqueda_origen: CoercedStr = ""
    nivel_vinculacion: CoercedStr = ""
    extracto_literal_verificado: CoercedStr = ""
    ubicacion_extracto: CoercedStr = ""
    como_citar_en_escrito: CoercedStr = ""


class BloqueAccionante(BaseModel):
    pretension_tecnica: CoercedStr
    medidas_cautelares_o_preventivas: CoercedStrList = Field(default_factory=list)
    mapa_riesgos_excepciones: CoercedStrList = Field(default_factory=list)


class BloqueAccionado(BaseModel):
    excepciones_previas: CoercedStrList = Field(default_factory=list)
    nulidades_procesales: CoercedStrList = Field(default_factory=list)
    defensa_de_fondo: CoercedStr
    ataque_prueba_motivacion: CoercedStrList = Field(default_factory=list)
    neutralizacion_precedentes_adversos: CoercedStrList = Field(default_factory=list)
    reconvencion_o_salidas_alternativas: CoercedStr = ""


class AntinomiaYColisionAnalisis(BaseModel):
    aplica_resolucion_antinomias: bool = False
    normas_o_derechos_en_colision: CoercedStr = ""
    criterio_art_425_cre: CoercedStr = ""
    principio_interpretativo_aplicable: CoercedStr = ""
    conclusion_aplicativa: CoercedStr = ""


class PlanEstrategicoAlternativo(BaseModel):
    plan_a_estrategia_principal: CoercedStr = ""
    plan_b_estrategia_subsidiaria: CoercedStr = ""
    supuesto_de_activacion_plan_b: CoercedStr = ""


class GuionTacticoAudiencia(BaseModel):
    tipo_audiencia: CoercedStr = ""
    puntos_alegato_apertura: CoercedStrList = Field(default_factory=list)
    preguntas_clave_contrainterrogatorio: CoercedStrList = Field(default_factory=list)
    puntos_alegato_cierre: CoercedStrList = Field(default_factory=list)


class VulnerabilidadYBlindaje(BaseModel):
    ataque_probable_contraparte_o_juez: CoercedStr
    gravedad: Literal["ALTA", "MEDIA"] = "ALTA"
    como_blindarse_desde_ahora: CoercedStr


class ComplianceReport(BaseModel):
    cumple_ecuador_exclusivo: bool = True
    regimen_procesal: str = ""
    normas_derogadas_bloqueadas: List[str] = Field(default_factory=list)
    normas_extranjeras_bloqueadas: List[str] = Field(default_factory=list)
    sentencias_no_verificadas_bloqueadas: List[str] = Field(default_factory=list)
    violaciones_regimen_procesal: List[str] = Field(default_factory=list)
    sentencias_citadas_verificadas: List[str] = Field(default_factory=list)
    reformas_y_modulaciones_vigentes_aplicadas: List[str] = Field(default_factory=list)
    placeholders_evitados_por_dossier: List[str] = Field(default_factory=list)
    alertas_coherencia: List[str] = Field(default_factory=list)


class SolucionAlternativaRealista(BaseModel):
    titulo: str
    via_y_base_legal: str
    resultado_esperado: str
    riesgos_o_condiciones: str = ""


class AlcanceYRealismoJuridico(BaseModel):
    solucion_total_disponible_en_ley_o_jurisprudencia: bool = True
    nivel_expectativa_real: Literal["COMPLETO", "PARCIAL", "LIMITADO_O_INVIABLE_DIRECTO"] = "COMPLETO"
    diagnostico_realista: str = ""
    soluciones_alternativas: List[SolucionAlternativaRealista] = Field(default_factory=list)


class JurisprudenciaRefinamiento(BaseModel):
    organo: str
    numero_sentencia: str
    fecha_sentencia: str = ""
    criterio_aplicable: str
    ubicacion_extracto: str = ""
    extracto_literal_verificado: str = ""
    como_citar_en_escrito: str = ""
    url_fuente: Optional[str] = None


class StrategyPayload(BaseModel):
    resumen_estrategico: CoercedStr
    teoria_del_caso: TeoriaDelCaso
    normativa_citable: List[NormaCitable] = Field(default_factory=list)
    jurisprudencia_citable: List[JurisprudenciaCitable] = Field(default_factory=list)
    bloque_accionante: Optional[BloqueAccionante] = None
    bloque_accionado: Optional[BloqueAccionado] = None
    resolucion_antinomias: AntinomiaYColisionAnalisis = Field(default_factory=AntinomiaYColisionAnalisis)
    estrategia_dual_planes: PlanEstrategicoAlternativo = Field(default_factory=PlanEstrategicoAlternativo)
    estrategia_audiencia: GuionTacticoAudiencia = Field(default_factory=GuionTacticoAudiencia)
    vulnerabilidades_y_blindaje: List[VulnerabilidadYBlindaje] = Field(default_factory=list)
    evaluacion_realismo_y_alternativas: AlcanceYRealismoJuridico = Field(
        default_factory=AlcanceYRealismoJuridico
    )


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
    jurisprudencia_verificada_citada: List[JurisprudenciaRefinamiento] = Field(default_factory=list)
    alcance_y_realismo: AlcanceYRealismoJuridico = Field(default_factory=AlcanceYRealismoJuridico)
    alertas_exactitud_normativa: List[str] = Field(default_factory=list)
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
    resolucion_antinomias: Optional[AntinomiaYColisionAnalisis] = Field(default=None)
    estrategia_dual_planes: Optional[PlanEstrategicoAlternativo] = Field(default=None)
    estrategia_audiencia: Optional[GuionTacticoAudiencia] = Field(default=None)
    vulnerabilidades_y_blindaje: Optional[List[VulnerabilidadYBlindaje]] = Field(default=None)
    evaluacion_realismo_y_alternativas: Optional[AlcanceYRealismoJuridico] = Field(default=None)

    def model_post_init(self, __context: Any) -> None:
        if self.resolucion_antinomias is None:
            self.resolucion_antinomias = self.estrategia.resolucion_antinomias
        if self.estrategia_dual_planes is None:
            self.estrategia_dual_planes = self.estrategia.estrategia_dual_planes
        if self.estrategia_audiencia is None:
            self.estrategia_audiencia = self.estrategia.estrategia_audiencia
        if self.vulnerabilidades_y_blindaje is None:
            self.vulnerabilidades_y_blindaje = list(self.estrategia.vulnerabilidades_y_blindaje)
        if self.evaluacion_realismo_y_alternativas is None:
            self.evaluacion_realismo_y_alternativas = self.estrategia.evaluacion_realismo_y_alternativas


StrategicOpinionResponse = StrategyResponse


class CaseHistoryItem(BaseModel):
    case_id: str
    materia_id: str
    materia_nombre: str
    canton: str = ""
    titulo_resumen: str = ""
    relato_extracto: str = ""
    postura: str = ""
    etapa_actual: Literal["BORRADOR", "DIAGNOSTICADO", "CON_ESTRATEGIA"] = "BORRADOR"
    total_documentos: int = 0
    total_escritos: int = 0
    partes_resumen: str = ""
    numero_proceso_satje: str = ""
    created_at: str = ""
    updated_at: str = ""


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
    dossier_consolidado: Optional[Dict[str, Any]] = None
    cruce_expediente: Optional[Dict[str, Any]] = None
    telemetria: Optional[Dict[str, Any]] = None
