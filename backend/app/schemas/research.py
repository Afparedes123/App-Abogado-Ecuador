from __future__ import annotations

from typing import Annotated, Any, Dict, List, Literal, Optional
from pydantic import BaseModel, BeforeValidator, Field


def _coerce_str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, list):
        return "; ".join(str(x) for x in v if x is not None)
    if isinstance(v, dict):
        return "; ".join(f"{k}: {val}" for k, val in v.items() if val is not None)
    return str(v)


CoercedStr = Annotated[str, BeforeValidator(_coerce_str)]

OrganoJurisprudencial = Literal["CCE", "CNJ"]
NivelBusquedaOrigen = Literal[
    "NIVEL_1_ANALOGIA_DIRECTA",
    "NIVEL_2_INSTITUCION_JURIDICA",
    "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
]
NivelVinculacion = Literal[
    "VINCULANTE_ERGA_OMNES",
    "JURISPRUDENCIA_TRIPLE_REITERACION",
    "CRITERIO_ORIENTADOR_CNJ",
    "PRECEDENTE_CCE_APLICABLE",
]
DireccionEstrategica = Literal["FAVORABLE", "ADVERSO_CRITICO"]


class VerifiedPrecedent(BaseModel):
    """Precedente jurisprudencial verificado de CCE o CNJ con extracto literal auditado (Capa 12)."""

    organo: OrganoJurisprudencial = Field(description="'CCE' | 'CNJ'")
    identificador: CoercedStr = Field(
        description="Ej. 'Sentencia No. 1158-17-EP/21' o 'Resolución CNJ No. 12-2021'"
    )
    fecha_o_anio: CoercedStr = Field(default="")
    nivel_busqueda_origen: NivelBusquedaOrigen = Field(
        default="NIVEL_1_ANALOGIA_DIRECTA"
    )
    nivel_vinculacion: NivelVinculacion = Field(
        default="PRECEDENTE_CCE_APLICABLE"
    )
    direccion_estrategica: DireccionEstrategica = Field(default="FAVORABLE")
    extracto_literal_verificado: CoercedStr = Field(
        description="Cita textual exacta de 250-900 caracteres extraída del texto oficial del documento"
    )
    ubicacion_extracto: CoercedStr = Field(
        default="Ratio decidendi",
        description="Ej. 'Párr. 61', 'Considerando Cuarto', 'Resuelve Art. 2', 'Ratio decidendi'",
    )
    por_que_sirve_en_este_caso: CoercedStr = Field(
        description="Explicación concreta conectando la ratio decidendi con los hechos, postura y documentos del caso"
    )
    como_citar_en_escrito: CoercedStr = Field(
        description="Párrafo de subsunción listo para copiar en los Fundamentos de Derecho de Capa 9"
    )
    url_fuente: CoercedStr = Field(default="")
    score_factico: int = Field(default=75, ge=0, le=100)
    score_juridico: int = Field(default=75, ge=0, le=100)
    desde_cache: bool = Field(default=False)


class CascadingSearchMetadata(BaseModel):
    """Trazabilidad transparente del motor jurisprudencial en cascada de 3 niveles."""

    queries_ejecutadas: List[str] = Field(default_factory=list)
    niveles_activados: List[str] = Field(default_factory=list)
    nivel_donde_se_encontraron: Dict[str, int] = Field(default_factory=dict)
    candidatos_totales: int = Field(default=0, ge=0)
    candidatos_aprobados: int = Field(default=0, ge=0)
    candidatos_descartados: int = Field(default=0, ge=0)
    fallo_verificacion_literal: int = Field(default=0, ge=0)
    influencia_documentos_adjuntos: List[str] = Field(default_factory=list)
