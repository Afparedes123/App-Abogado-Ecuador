from __future__ import annotations

import asyncio
import json
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.api.v1.error_handlers import (
    ensure_valid_id_segment,
    llm_error_response,
    search_error_response,
    timeout_error_response,
)
from app.core.config import get_settings
from app.core.security import sanitize_sensitive_text
from app.db.models import ConsultaRapida, get_db
from app.schemas.quick_consult import (
    QuickConsultHistoryItem,
    QuickConsultRequest,
    QuickConsultResponse,
)
from app.services.docx_exporter import build_quick_consult_docx
from app.services.gemini_client import GeminiExecutionError
from app.services.quick_consult_service import QuickConsultService
from app.services.search_client import ExternalSearchError

router = APIRouter(prefix="/api/v1/consultas-rapidas", tags=["Consultas Jurídicas Rápidas"])

quick_consult_service = QuickConsultService()


@router.post("", response_model=QuickConsultResponse)
async def crear_consulta_rapida(
    payload: QuickConsultRequest,
    db: Session = Depends(get_db),
):
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        return await asyncio.wait_for(
            quick_consult_service.ask(db=db, payload=payload),
            timeout=stage_timeout,
        )
    except asyncio.TimeoutError:
        return timeout_error_response("consulta_rapida", stage_timeout)
    except ExternalSearchError as exc:
        return search_error_response(exc)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Error procesando consulta jurídica rápida: {sanitize_sensitive_text(str(exc))}",
        ) from exc


@router.get("", response_model=List[QuickConsultHistoryItem])
def listar_consultas_rapidas(
    limit: int = Query(default=30, ge=1, le=100),
    q: str = Query(default="", description="Filtro por texto en pregunta, materia o respuesta"),
    db: Session = Depends(get_db),
) -> List[QuickConsultHistoryItem]:
    query_db = db.query(ConsultaRapida)
    clean_q = q.strip()
    if clean_q:
        like_pat = f"%{clean_q}%"
        query_db = query_db.filter(
            or_(
                ConsultaRapida.pregunta.ilike(like_pat),
                ConsultaRapida.materia_detectada.ilike(like_pat),
                ConsultaRapida.respuesta_json.ilike(like_pat),
            )
        )
    rows = query_db.order_by(desc(ConsultaRapida.created_at)).limit(limit).all()
    items: List[QuickConsultHistoryItem] = []
    for r in rows:
        resp_directa = ""
        modelo_usado = ""
        try:
            parsed = json.loads(r.respuesta_json)
            resp_directa = str(parsed.get("respuesta_directa") or "")
            modelo_usado = str(parsed.get("modelo_usado") or "")
        except Exception:
            resp_directa = ""
        items.append(
            QuickConsultHistoryItem(
                id=r.id,
                parent_id=r.parent_id,
                pregunta=r.pregunta,
                materia_detectada=r.materia_detectada,
                tipo_consulta=r.tipo_consulta,
                respuesta_directa=resp_directa,
                verificado_en_vivo=bool(r.verificado_en_vivo),
                modelo_usado=modelo_usado,
                latencia_ms=r.latencia_ms or 0,
                created_at=r.created_at.isoformat() if r.created_at else "",
            )
        )
    return items


@router.get("/{consult_id}", response_model=QuickConsultResponse)
def obtener_consulta_rapida(
    consult_id: str,
    db: Session = Depends(get_db),
) -> QuickConsultResponse:
    consult_id = ensure_valid_id_segment(consult_id, "consult_id")
    row = db.query(ConsultaRapida).filter(ConsultaRapida.id == consult_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Consulta rápida no encontrada.")
    return QuickConsultResponse(**json.loads(row.respuesta_json))


@router.get("/{consult_id}/exportar-docx")
def exportar_consulta_rapida_docx(
    consult_id: str,
    db: Session = Depends(get_db),
) -> Response:
    consult_id = ensure_valid_id_segment(consult_id, "consult_id")
    row = db.query(ConsultaRapida).filter(ConsultaRapida.id == consult_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Consulta rápida no encontrada.")
    consult = QuickConsultResponse(**json.loads(row.respuesta_json))
    docx_bytes = build_quick_consult_docx(consult)
    filename = f"analisis_juridico_{consult_id[:8]}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/{consult_id}")
def eliminar_consulta_rapida(
    consult_id: str,
    db: Session = Depends(get_db),
) -> dict:
    consult_id = ensure_valid_id_segment(consult_id, "consult_id")
    row = db.query(ConsultaRapida).filter(ConsultaRapida.id == consult_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Consulta rápida no encontrada.")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": consult_id}
