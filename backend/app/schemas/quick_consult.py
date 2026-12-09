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


class QuickConsultRequest(BaseModel):
    pregunta: str = Field(..., min_length=4, max_length=1500)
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
    numero_articulo: str = Field(description="Número exacto, ej. 'Art. 385', 'Art. 172 num. 1', 'Art. 48 lit. b'")
    resumen_norma: str
    estado_vigencia: EstadoVigenciaNorma = "VIGENTE"
    url_fuente: Optional[str] = None


class QuickConsultResponse(BaseModel):
    id: str
    parent_id: Optional[str] = None
    pregunta: str
    materia_detectada: str
    tipo_consulta: TipoConsultaRapida
    respuesta_directa: str = Field(
        description="Contestación clara, frontal y ejecutiva en 2 a 4 líneas que resuelve la duda de inmediato"
    )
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
    latencia_ms: int
    created_at: str
