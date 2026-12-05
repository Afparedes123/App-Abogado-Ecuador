from __future__ import annotations

from typing import List, Optional
from pydantic import BaseModel, Field


class LegalCodeCatalogItem(BaseModel):
    slug: str
    sigla: str
    nombre_oficial: str
    categoria: str
    aliases: List[str] = Field(default_factory=list)
    descripcion_breve: str = ""
    en_cache: bool = False
    ultima_reforma_detectada: str = ""


class ResolveLibraryPdfRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=200)
    force_refresh: bool = False


class ReformAlertInfo(BaseModel):
    existe_alerta: bool = False
    mensaje: str = ""
    fecha_pdf: str = ""
    fecha_reforma_ro: str = ""
    titulo_ro: str = ""
    url_registro_oficial: str = ""


class ResolveLibraryPdfResponse(BaseModel):
    slug: str
    sigla: str
    nombre_oficial: str
    url_pdf_oficial: str
    dominio_fuente: str
    tamano_bytes: int
    total_paginas: int
    ultima_reforma_detectada: str
    estado_vigencia: str
    desde_cache: bool
    verificado_en: str
    expira_en: str
    aviso_redireccion: str = ""
    alerta_reforma_posterior: Optional[ReformAlertInfo] = None
    pdf_proxy_url: str
    pdf_descarga_url: str


class PdfSearchMatch(BaseModel):
    pagina: int = Field(ge=1)
    es_definicion_articulo: bool = False
    titulo_coincidencia: str = ""
    fragmento_contexto: str


class PdfSearchResponse(BaseModel):
    slug: str
    query: str
    total_coincidencias: int
    total_paginas: int
    coincidencias: List[PdfSearchMatch] = Field(default_factory=list)
