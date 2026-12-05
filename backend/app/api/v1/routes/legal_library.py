from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db.models import NormativaPdfCache, get_db, utc_now
from app.domain.legal_codes_catalog import search_catalog
from app.schemas.legal_library import (
    LegalCodeCatalogItem,
    PdfSearchResponse,
    ResolveLibraryPdfRequest,
    ResolveLibraryPdfResponse,
)
from app.services.legal_pdf_library_service import LegalPdfLibraryService

router = APIRouter(prefix="/api/v1/biblioteca", tags=["Biblioteca Normativa Oficial"])

library_service = LegalPdfLibraryService()


@router.get("/catalogo", response_model=List[LegalCodeCatalogItem])
def listar_catalogo_normativo(
    q: str = Query(default="", description="Filtro por sigla, alias o nombre de ley"),
    db: Session = Depends(get_db),
) -> List[LegalCodeCatalogItem]:
    specs = search_catalog(q)
    now = utc_now()
    cached_rows = {
        row.slug: row
        for row in db.query(NormativaPdfCache).all()
        if row.ruta_pdf_local and Path(row.ruta_pdf_local).exists() and row.expira_en > now
    }
    items: List[LegalCodeCatalogItem] = []
    for spec in specs:
        c_row: Optional[NormativaPdfCache] = cached_rows.get(spec.slug)
        items.append(
            LegalCodeCatalogItem(
                slug=spec.slug,
                sigla=spec.sigla,
                nombre_oficial=spec.nombre_oficial,
                categoria=spec.categoria,
                aliases=list(spec.aliases),
                descripcion_breve=spec.descripcion_breve,
                en_cache=c_row is not None,
                ultima_reforma_detectada=c_row.ultima_reforma_detectada if c_row else "",
            )
        )
    return items


@router.post("/resolver", response_model=ResolveLibraryPdfResponse)
async def resolver_pdf_normativo(
    payload: ResolveLibraryPdfRequest,
    db: Session = Depends(get_db),
) -> ResolveLibraryPdfResponse:
    try:
        return await library_service.resolve_and_fetch_updated_pdf(
            db=db,
            query_o_slug=payload.query,
            force_refresh=payload.force_refresh,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Error resolviendo PDF normativo para '{payload.query}': {exc}",
        ) from exc


@router.get("/pdf/{slug}")
def ver_pdf_normativo_inline(
    slug: str,
    db: Session = Depends(get_db),
):
    pdf_path = library_service.get_local_pdf_path(db, slug)
    if not pdf_path:
        raise HTTPException(
            status_code=404,
            detail=f"PDF normativo '{slug}' no se encuentra en caché. Invoca primero POST /api/v1/biblioteca/resolver.",
        )
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{pdf_path.name}"',
            "Cache-Control": "public, max-age=3600",
        },
    )


@router.get("/pdf/{slug}/descargar")
def descargar_pdf_normativo(
    slug: str,
    db: Session = Depends(get_db),
):
    pdf_path = library_service.get_local_pdf_path(db, slug)
    if not pdf_path:
        raise HTTPException(
            status_code=404,
            detail=f"PDF normativo '{slug}' no se encuentra disponible para descarga.",
        )
    return FileResponse(
        path=str(pdf_path),
        media_type="application/pdf",
        filename=pdf_path.name,
    )


@router.get("/pdf/{slug}/buscar", response_model=PdfSearchResponse)
def buscar_en_pdf_normativo(
    slug: str,
    q: str = Query(..., min_length=1, max_length=120, description="Ej. 'Art. 142', '386' o palabras clave"),
    modo: Optional[str] = Query(default=None, description="Modo de búsqueda: 'auto', 'articulo' o 'palabra'"),
    db: Session = Depends(get_db),
) -> PdfSearchResponse:
    try:
        return library_service.search_article_in_pdf(db=db, slug=slug, query=q, modo=modo)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
