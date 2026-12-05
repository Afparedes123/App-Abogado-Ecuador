from __future__ import annotations

import json
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import desc, or_
from sqlalchemy.orm import Session

from app.db.models import ConsultaRapida, get_db
from app.schemas.quick_consult import (
    QuickConsultHistoryItem,
    QuickConsultRequest,
    QuickConsultResponse,
)
from app.services.gemini_client import GeminiExecutionError
from app.services.quick_consult_service import QuickConsultService

router = APIRouter(prefix="/api/v1/consultas-rapidas", tags=["Consultas Jurídicas Rápidas"])

quick_consult_service = QuickConsultService()


@router.post("", response_model=QuickConsultResponse)
async def crear_consulta_rapida(
    payload: QuickConsultRequest,
    db: Session = Depends(get_db),
):
    try:
        return await quick_consult_service.ask(db=db, payload=payload)
    except GeminiExecutionError as exc:
        return JSONResponse(
            status_code=exc.http_status,
            content={
                "detail": f"Error en motor rápido ({exc.stage}, modelo {exc.model}): {exc.message}",
                "error_llm": exc.message,
                "stage": exc.stage,
                "model": exc.model,
            },
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail=f"Error procesando consulta jurídica rápida: {exc}",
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
        try:
            parsed = json.loads(r.respuesta_json)
            resp_directa = str(parsed.get("respuesta_directa") or "")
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
    row = db.query(ConsultaRapida).filter(ConsultaRapida.id == consult_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Consulta rápida no encontrada.")
    return QuickConsultResponse(**json.loads(row.respuesta_json))


@router.delete("/{consult_id}")
def eliminar_consulta_rapida(
    consult_id: str,
    db: Session = Depends(get_db),
) -> dict:
    row = db.query(ConsultaRapida).filter(ConsultaRapida.id == consult_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Consulta rápida no encontrada.")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": consult_id}
