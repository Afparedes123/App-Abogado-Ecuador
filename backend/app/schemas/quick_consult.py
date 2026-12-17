from __future__ import annotations

from typing import List, Literal, Optional
from pydantic import BaseModel, Field

from app.schemas.strategy import AlcanceYRealismoJuridico, JurisprudenciaRefinamiento


TipoConsultaRapida = Literal[
    "SANCION_O_ESCALA",
    "PROCEDIMIENTO_TRAMITE",
    "REGIMEN_DERECHOS",
    "PLAZO_PRESCRIPCION",
    "OTRO",
]

EstadoVigenciaNorma = Literal["VIGENTE", "REFORMADO", "MODULADO_CCE"]

VerificacionLiteralNorma = Literal[
    "VERIFICADO_EN_PDF",
    "VERIFICADO_EN_CACHE_OFICIAL",
    "VERIFICADO_EN_TAVILY",
    "VERIFICADO_ANCLA_OFICIAL",
    "NO_VERIFICADO_EN_PDF",
    "",
]


class QuickConsultRequest(BaseModel):
    pregunta: str = Field(..., min_length=4, max_length=2500)
    materia_opcional: Optional[str] = Field(default=None, max_length=128)
    parent_id: Optional[str] = Field(default=None, max_length=64)


class TablaEscalasComparativa(BaseModel):
    titulo: str
    columnas: List[str] = Field(default_factory=list)
    filas: List[List[str]] = Field(default_factory=list)


class PasoProcedimiento(BaseModel):
    paso: int = Field(ge=1)
    accion: str
    ante_quien: str
    plazo_o_requisito: str


class BaseLegalExacta(BaseModel):
    cuerpo_legal: str = Field(description="Nombre oficial y sigla, ej. 'Código Orgánico Integral Penal (COIP)'")
    slug_biblioteca: str = Field(description="Slug compatible con Capa 13, ej. 'coip', 'cogep', 'codigo-trabajo', 'losep', 'loei'")
    numero_articulo: str = Field(description="Número exacto con inciso/numeral, ej. 'Art. 385', 'Art. 151 inc. 4', 'Art. 354 inc. 1'")
    resumen_norma: str
    estado_vigencia: EstadoVigenciaNorma = "VIGENTE"
    verificacion_literal: str = Field(default="")
    extracto_verificado: str = Field(default="")
    url_fuente: Optional[str] = None


class MapaNormativoItem(BaseModel):
    eje_normativo: str = Field(description="Eje temático o procesal, ej. 'Términos perentorios e improrrogables'")
    cuerpo_legal: str = Field(description="Cuerpo legal ecuatoriano vigente, ej. 'Código Orgánico General de Procesos (COGEP)'")
    slug_biblioteca: str = Field(default="cogep", description="Slug para abrir el PDF en /biblioteca")
    articulos_exactos: str = Field(description="Artículos con incisos y numerales exactos, ej. 'Arts. 73, 75, 76 y 77'")
    aplicacion_exacta_al_caso: str = Field(description="Regla operativa exacta y consecuencia procesal concreta")
    extracto_verificado: str = Field(default="", description="Extracto literal o síntesis contrastada contra texto oficial")
    estado_vigencia: EstadoVigenciaNorma = "VIGENTE"
    verificacion_literal: str = Field(default="")
    url_fuente: Optional[str] = None


class AlcanceYLimitesReales(BaseModel):
    que_si_produce_o_gana: List[str] = Field(
        default_factory=list,
        description="Efectos jurídicos concretos y ventajas procesales consolidadas",
    )
    que_no_produce_y_riesgos: List[str] = Field(
        default_factory=list,
        description="Lo que la norma NO concede automáticamente y errores fatales a evitar en audiencia",
    )


class HojaRutaEstrategicaItem(BaseModel):
    fase: str = Field(description="Etapa procesal, ej. 'Actuación Escrita Previa', 'Audiencia Única — Primera Fase', 'Límites Recursivos'")
    titulo: str
    actuaciones_concretas: List[str] = Field(default_factory=list)
    fundamento_legal: str = Field(default="")
    limites_recursivos: str = Field(default="")


class QuickConsultResponse(BaseModel):
    id: str
    parent_id: Optional[str] = None
    pregunta: str
    materia_detectada: str
    tipo_consulta: TipoConsultaRapida
    nota_factica_preliminar: str = Field(
        default="",
        description="Aclaración técnica de supuestos procesales si la pregunta admite escenarios alternativos",
    )
    respuesta_directa: str = Field(
        description="Tesis jurídica categórica, matizada y completa que resuelve el fondo y anticipa límites reales"
    )
    mapa_normativo_exacto: List[MapaNormativoItem] = Field(default_factory=list)
    diagnostico_tecnico_procesal: str = Field(
        default="",
        description="Análisis dogmático y práctico profundo: puntos críticos, confusiones frecuentes en unidades judiciales, cómputo exacto de términos y supletoriedad",
    )
    alcance_y_limites_reales: Optional[AlcanceYLimitesReales] = Field(default=None)
    hoja_de_ruta_estrategica: List[HojaRutaEstrategicaItem] = Field(default_factory=list)
    regimenes_o_supuestos: List[str] = Field(default_factory=list)
    tabla_escalas_o_comparativa: Optional[TablaEscalasComparativa] = None
    procedimiento_paso_a_paso: List[PasoProcedimiento] = Field(default_factory=list)
    base_legal_exacta: List[BaseLegalExacta] = Field(default_factory=list)
    requisitos_y_plazos_clave: List[str] = Field(default_factory=list)
    alertas_practicas: List[str] = Field(default_factory=list)
    jurisprudencia_citada: List["JurisprudenciaRefinamiento"] = Field(default_factory=list)
    evaluacion_realismo_y_alternativas: Optional["AlcanceYRealismoJuridico"] = Field(default=None)
    alertas_exactitud_normativa: List[str] = Field(default_factory=list)
    verificado_en_vivo: bool = False
    modelo_usado: str = Field(default="")
    thinking_level_usado: str = Field(default="")
    articulos_verificados_count: int = Field(default=0)
    latencia_ms: int = 0
    created_at: str = ""


class QuickConsultHistoryItem(BaseModel):
    id: str
    parent_id: Optional[str] = None
    pregunta: str
    materia_detectada: str
    tipo_consulta: str
    respuesta_directa: str
    verificado_en_vivo: bool
    modelo_usado: str = ""
    latencia_ms: int
    created_at: str
