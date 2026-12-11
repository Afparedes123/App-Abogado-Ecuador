import asyncio
import json
import uuid
from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import desc, func, or_
from sqlalchemy.orm import Session

from app.api.v1.error_handlers import (
    ensure_valid_id_segment,
    llm_error_response,
    search_error_response,
    timeout_error_response,
)
from app.core.config import get_settings
from app.core.security import sanitize_header_filename
from app.core.telemetry import CaseTelemetry
from app.db.models import CasoDocumento, CasoEscrito, CasoUsuario, get_db, utc_now
from app.domain.legal_catalog import MATTERS_BY_ID, get_matter_or_default, resolve_matter_id
from app.schemas.diagnosis import (
    DiagnosisRequest,
    DiagnosisResponse,
    DiagnosisUpdateRequest,
    DraftCaseRequest,
    RehydrateCaseRequest,
)
from app.schemas.strategy import (
    CaseDetailResponse,
    CaseHistoryItem,
    ComplianceReport,
    PosturaLitigio,
    RefinementItem,
    RefinementRequest,
    RefinementResponse,
    StrategyPayload,
    StrategyRequest,
    StrategyResponse,
    VerifiedLegalResearchBundle,
)
from app.services.diagnosis_engine import GeminiStructuredGenerator
from app.services.document_processor import delete_case_storage_dir, delete_stored_file
from app.services.docx_exporter import build_strategy_docx
from app.services.gemini_client import GeminiExecutionError
from app.services.refinement_engine import RefinementEngine, apply_refinement_to_strategy
from app.services.research_orchestrator import ResearchOrchestrator
from app.services.search_client import ExternalSearchError
from app.services.strategy_engine import ComplianceGuard, GeminiStrategicOpinionGenerator

router = APIRouter(prefix="/api/v1/casos", tags=["Casos y Estrategia"])

diagnosis_engine = GeminiStructuredGenerator()
research_orchestrator = ResearchOrchestrator()
strategy_engine = GeminiStrategicOpinionGenerator()
refinement_engine = RefinementEngine()

_llm_error_response = llm_error_response


def _load_refinements(raw: str) -> List[RefinementItem]:
    if not raw:
        return []
    try:
        items = json.loads(raw)
        return [RefinementItem.model_validate(x) for x in items]
    except Exception:
        return []


def _safe_json_dict(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _build_dossier_context(caso: CasoUsuario, db: Session) -> str:
    docs = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == caso.id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    if not docs and not caso.cruce_expediente_json:
        return ""

    parts: List[str] = []
    if caso.cruce_expediente_json:
        parts.append(f"MATRIZ CONTRADICTORIA DEL EXPEDIENTE: {caso.cruce_expediente_json}")

    for d in docs:
        ent = json.loads(d.entidades_extraidas_json or "{}")
        hechos = []
        if isinstance(ent, dict):
            hechos = ent.pop("_hechos_verificables", [])
            ent.pop("_citas_literales", None)
            ent = {k: v for k, v in ent.items() if v}
        parts.append(
            f"- Archivo [{d.origen} | {d.categoria_documental}]: {d.nombre_archivo} "
            f"(Resumen: {d.resumen_probatorio}; Entidades: {json.dumps(ent, ensure_ascii=False)}; "
            f"Hechos: {'; '.join(hechos[:4])})"
        )
        if d.origen == "CONTRAPARTE" and d.auditoria_adversaria_json and d.auditoria_adversaria_json != "{}":
            parts.append(f"  Auditoría adversaria ({d.nombre_archivo}): {d.auditoria_adversaria_json}")

    if caso.dossier_consolidado_json:
        parts.append(
            f"FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE DEL EXPEDIENTE (CAPA 11):\n{caso.dossier_consolidado_json}"
        )

    return "\n".join(parts)


@router.get("/resumen-materias")
def resumen_casos_por_materia(db: Session = Depends(get_db)) -> dict:
    rows = (
        db.query(CasoUsuario.materia_id, func.count(CasoUsuario.id))
        .group_by(CasoUsuario.materia_id)
        .all()
    )
    counts = {str(mid): int(cnt) for mid, cnt in rows if mid}
    return {"counts": counts}


@router.get("", response_model=List[CaseHistoryItem])
def listar_casos(
    limit: int = Query(default=60, ge=1, le=200),
    q: str = Query(default="", description="Filtro por asunto, materia, cantón, partes o SATJE"),
    materia_id: str = Query(default="", description="Filtrar historial exclusivamente por materia jurídica"),
    db: Session = Depends(get_db),
) -> List[CaseHistoryItem]:
    query_db = db.query(CasoUsuario)
    clean_materia = materia_id.strip()
    if clean_materia:
        resolved_m = resolve_matter_id(clean_materia)
        if resolved_m not in MATTERS_BY_ID:
            raise HTTPException(
                status_code=400,
                detail=f"Materia '{materia_id}' no válida en el catálogo ecuatoriano.",
            )
        query_db = query_db.filter(CasoUsuario.materia_id == resolved_m)

    clean_q = q.strip()
    if clean_q:
        like_pat = f"%{clean_q}%"
        query_db = query_db.filter(
            or_(
                CasoUsuario.id.ilike(like_pat),
                CasoUsuario.materia_id.ilike(like_pat),
                CasoUsuario.canton.ilike(like_pat),
                CasoUsuario.problema_juridico_editado.ilike(like_pat),
                CasoUsuario.relato_original.ilike(like_pat),
                CasoUsuario.dossier_consolidado_json.ilike(like_pat),
            )
        )

    rows = (
        query_db.order_by(desc(CasoUsuario.updated_at), desc(CasoUsuario.created_at))
        .limit(limit)
        .all()
    )
    if not rows:
        return []

    case_ids = [r.id for r in rows]
    doc_counts = dict(
        db.query(CasoDocumento.case_id, func.count(CasoDocumento.id))
        .filter(CasoDocumento.case_id.in_(case_ids))
        .group_by(CasoDocumento.case_id)
        .all()
    )
    pleading_counts = dict(
        db.query(CasoEscrito.case_id, func.count(CasoEscrito.id))
        .filter(CasoEscrito.case_id.in_(case_ids))
        .group_by(CasoEscrito.case_id)
        .all()
    )

    items: List[CaseHistoryItem] = []
    for r in rows:
        matter = get_matter_or_default(r.materia_id)
        diag_raw = _safe_json_dict(r.diagnostico_json) or {}
        has_diag = bool(diag_raw.get("hechos_relevantes"))
        has_strategy = bool(r.estrategia_json and r.estrategia_json.strip() not in ("", "{}"))
        if has_strategy:
            etapa = "CON_ESTRATEGIA"
        elif has_diag:
            etapa = "DIAGNOSTICADO"
        else:
            etapa = "BORRADOR"

        dossier_raw = _safe_json_dict(r.dossier_consolidado_json) or {}
        actor_nom = str((dossier_raw.get("datos_accionante_o_actor") or {}).get("nombres_completos") or "").strip()
        dem_nom = str((dossier_raw.get("datos_accionado_o_demandado") or {}).get("nombres_completos") or "").strip()
        satje = str((dossier_raw.get("datos_proceso") or {}).get("numero_proceso_satje") or "").strip()

        partes_parts = []
        if actor_nom and actor_nom.upper() != "N/D":
            partes_parts.append(actor_nom)
        if dem_nom and dem_nom.upper() != "N/D":
            partes_parts.append(dem_nom)
        partes_resumen = " vs. ".join(partes_parts)

        relato_clean = " ".join((r.relato_original or "").split())
        relato_extracto = relato_clean[:180] + ("..." if len(relato_clean) > 180 else "")

        titulo = (r.problema_juridico_editado or "").strip()
        if not titulo:
            titulo = relato_clean[:110] + ("..." if len(relato_clean) > 110 else "")
        if not titulo:
            titulo = f"Expediente en borrador — {matter.nombre}"

        items.append(
            CaseHistoryItem(
                case_id=r.id,
                materia_id=r.materia_id,
                materia_nombre=matter.nombre,
                canton=r.canton or "",
                titulo_resumen=titulo,
                relato_extracto=relato_extracto,
                postura=r.postura or "",
                etapa_actual=etapa,  # type: ignore[arg-type]
                total_documentos=int(doc_counts.get(r.id, 0)),
                total_escritos=int(pleading_counts.get(r.id, 0)),
                partes_resumen=partes_resumen,
                numero_proceso_satje=satje,
                created_at=r.created_at.isoformat() if r.created_at else "",
                updated_at=r.updated_at.isoformat() if r.updated_at else "",
            )
        )
    return items


@router.delete("")
def eliminar_todos_los_casos(
    materia_id: str = Query(default="", description="Si se especifica, borra únicamente los procesos de esa materia"),
    db: Session = Depends(get_db),
) -> dict:
    clean_materia = materia_id.strip()
    if clean_materia:
        resolved_m = resolve_matter_id(clean_materia)
        if resolved_m not in MATTERS_BY_ID:
            raise HTTPException(
                status_code=400,
                detail=f"Materia '{materia_id}' no válida en el catálogo ecuatoriano.",
            )
        target_ids = [
            cid for (cid,) in db.query(CasoUsuario.id).filter(CasoUsuario.materia_id == resolved_m).all() if cid
        ]
        if not target_ids:
            return {"deleted": True, "total_eliminados": 0, "materia_id": resolved_m}

        docs = (
            db.query(CasoDocumento.ruta_almacenamiento, CasoDocumento.case_id)
            .filter(CasoDocumento.case_id.in_(target_ids))
            .all()
        )
        for ruta, _ in docs:
            delete_stored_file(ruta)
        for cid in target_ids:
            delete_case_storage_dir(cid)

        db.query(CasoDocumento).filter(CasoDocumento.case_id.in_(target_ids)).delete(
            synchronize_session=False
        )
        db.query(CasoEscrito).filter(CasoEscrito.case_id.in_(target_ids)).delete(
            synchronize_session=False
        )
        total_casos = (
            db.query(CasoUsuario)
            .filter(CasoUsuario.materia_id == resolved_m)
            .delete(synchronize_session=False)
        )
        db.commit()
        return {"deleted": True, "total_eliminados": int(total_casos), "materia_id": resolved_m}

    docs = db.query(CasoDocumento.ruta_almacenamiento, CasoDocumento.case_id).all()
    case_ids = {cid for _, cid in docs if cid}
    for cid_row in db.query(CasoUsuario.id).all():
        if cid_row[0]:
            case_ids.add(cid_row[0])

    for ruta, _ in docs:
        delete_stored_file(ruta)
    for cid in case_ids:
        delete_case_storage_dir(cid)

    db.query(CasoDocumento).delete(synchronize_session=False)
    db.query(CasoEscrito).delete(synchronize_session=False)
    total_casos = db.query(CasoUsuario).delete(synchronize_session=False)
    db.commit()
    return {"deleted": True, "total_eliminados": int(total_casos)}


@router.delete("/{case_id}")
def eliminar_caso(case_id: str, db: Session = Depends(get_db)) -> dict:
    clean_case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == clean_case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Proceso o caso no encontrado.")

    docs = db.query(CasoDocumento).filter(CasoDocumento.case_id == clean_case_id).all()
    for d in docs:
        delete_stored_file(d.ruta_almacenamiento)
    delete_case_storage_dir(clean_case_id)

    db.query(CasoDocumento).filter(CasoDocumento.case_id == clean_case_id).delete(
        synchronize_session=False
    )
    db.query(CasoEscrito).filter(CasoEscrito.case_id == clean_case_id).delete(
        synchronize_session=False
    )
    db.delete(caso)
    db.commit()
    return {"deleted": True, "case_id": clean_case_id}


@router.post("/borrador")
def crear_caso_borrador(
    payload: DraftCaseRequest,
    db: Session = Depends(get_db),
) -> dict:
    resolved_id = resolve_matter_id(payload.materia_id)
    if resolved_id not in MATTERS_BY_ID:
        raise HTTPException(
            status_code=400,
            detail=f"Materia '{payload.materia_id}' no válida en el catálogo ecuatoriano.",
        )
    matter = get_matter_or_default(resolved_id)
    case_id = str(uuid.uuid4())
    caso = CasoUsuario(
        id=case_id,
        materia_id=matter.id,
        canton=payload.canton.strip() or "Quito",
        relato_original=payload.relato_hechos.strip(),
        fechas_clave=payload.fechas_clave.strip(),
        documentos_disponibles=payload.documentos_disponibles.strip(),
        diagnostico_json="{}",
        problema_juridico_editado="",
        telemetria_json="{}",
    )
    db.add(caso)
    db.commit()
    return {"case_id": case_id, "materia_id": matter.id, "canton": caso.canton}


@router.patch("/{case_id}/borrador")
def actualizar_caso_borrador(
    case_id: str,
    payload: DraftCaseRequest,
    db: Session = Depends(get_db),
) -> dict:
    clean_case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == clean_case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Borrador de caso no encontrado.")

    resolved_id = resolve_matter_id(payload.materia_id)
    if resolved_id not in MATTERS_BY_ID:
        raise HTTPException(
            status_code=400,
            detail=f"Materia '{payload.materia_id}' no válida en el catálogo ecuatoriano.",
        )
    matter = get_matter_or_default(resolved_id)
    caso.materia_id = matter.id
    caso.canton = payload.canton.strip() or caso.canton or "Quito"
    if payload.relato_hechos.strip():
        caso.relato_original = payload.relato_hechos.strip()
    caso.fechas_clave = payload.fechas_clave.strip()
    caso.documentos_disponibles = payload.documentos_disponibles.strip()
    caso.updated_at = utc_now()
    db.commit()
    return {"updated": True, "case_id": caso.id, "materia_id": caso.materia_id, "canton": caso.canton}


@router.post("/rehidratar")
def rehidratar_caso(
    payload: RehydrateCaseRequest,
    db: Session = Depends(get_db),
) -> dict:
    from app.db.models import CasoDocumento

    clean_case_id = ensure_valid_id_segment(payload.case_id, "case_id")
    existing = db.query(CasoUsuario).filter(CasoUsuario.id == clean_case_id).first()

    def _restore_docs_if_missing(target_case_id: str) -> int:
        if not payload.documentos:
            return 0
        existing_count = (
            db.query(CasoDocumento)
            .filter(CasoDocumento.case_id == target_case_id)
            .count()
        )
        if existing_count > 0:
            return 0
        restored = 0
        for item in payload.documentos[:20]:
            if not isinstance(item, dict):
                continue
            fname = str(item.get("nombre_archivo") or "").strip()
            if not fname:
                continue
            raw_doc_id = str(item.get("id") or "").strip()
            try:
                doc_id = ensure_valid_id_segment(raw_doc_id, "doc_id") if raw_doc_id else str(uuid.uuid4())
            except HTTPException:
                doc_id = str(uuid.uuid4())
            ent_dict = dict(item.get("entidades_extraidas") or {})
            if item.get("hechos_verificables"):
                ent_dict["_hechos_verificables"] = item["hechos_verificables"]
            if item.get("citas_literales_relevantes"):
                ent_dict["_citas_literales"] = item["citas_literales_relevantes"]
            aud_val = item.get("auditoria_adversaria")
            doc_row = CasoDocumento(
                id=doc_id,
                case_id=target_case_id,
                nombre_archivo=fname[:250],
                tipo_mime=str(item.get("tipo_mime") or "application/pdf")[:120],
                ruta_almacenamiento="",
                origen=str(item.get("origen") or "PROPIO")[:32],
                categoria_documental=str(item.get("categoria_documental") or "PRUEBA_DOCUMENTAL")[:64],
                nota_abogado=str(item.get("nota_abogado") or ""),
                metodo_extraccion=str(item.get("metodo_extraccion") or "rehidratado")[:120],
                texto_extraido=str(item.get("texto_extraido") or ""),
                entidades_extraidas_json=json.dumps(ent_dict, ensure_ascii=False),
                auditoria_adversaria_json=json.dumps(aud_val, ensure_ascii=False) if aud_val else "{}",
                resumen_probatorio=str(item.get("resumen_probatorio") or ""),
            )
            db.add(doc_row)
            restored += 1
        return restored

    if existing:
        changed = False
        if payload.dossier_consolidado and not existing.dossier_consolidado_json:
            existing.dossier_consolidado_json = json.dumps(payload.dossier_consolidado, ensure_ascii=False)
            changed = True
        if payload.cruce_expediente and not existing.cruce_expediente_json:
            existing.cruce_expediente_json = json.dumps(payload.cruce_expediente, ensure_ascii=False)
            changed = True
        restored_docs = _restore_docs_if_missing(existing.id)
        if changed or restored_docs:
            db.commit()
        return {"rehydrated": bool(changed or restored_docs), "case_id": existing.id, "restored_docs": restored_docs}

    resolved_id = resolve_matter_id(payload.materia_id)
    matter = get_matter_or_default(resolved_id)

    caso = CasoUsuario(
        id=clean_case_id,
        materia_id=matter.id,
        canton=payload.canton.strip() or "Quito",
        relato_original=payload.relato_original.strip(),
        fechas_clave=payload.fechas_clave.strip(),
        documentos_disponibles=payload.documentos_disponibles.strip(),
        diagnostico_json=json.dumps(payload.diagnostico or {}, ensure_ascii=False),
        problema_juridico_editado=payload.problema_juridico_actual.strip(),
        postura=payload.postura.strip(),
        investigacion_json=json.dumps(payload.investigacion, ensure_ascii=False)
        if payload.investigacion
        else "",
        estrategia_json=json.dumps(payload.estrategia, ensure_ascii=False)
        if payload.estrategia
        else "",
        refinamientos_json=json.dumps(payload.refinamientos or [], ensure_ascii=False),
        cruce_expediente_json=json.dumps(payload.cruce_expediente, ensure_ascii=False)
        if payload.cruce_expediente
        else "",
        dossier_consolidado_json=json.dumps(payload.dossier_consolidado, ensure_ascii=False)
        if payload.dossier_consolidado
        else "",
        telemetria_json=json.dumps(payload.telemetria or {}, ensure_ascii=False),
    )
    db.add(caso)
    db.flush()
    restored_docs = _restore_docs_if_missing(caso.id)
    db.commit()
    return {"rehydrated": True, "case_id": caso.id, "restored_docs": restored_docs}


@router.post("/diagnosticar", response_model=DiagnosisResponse)
async def diagnosticar_caso(
    payload: DiagnosisRequest,
    db: Session = Depends(get_db),
):
    resolved_id = resolve_matter_id(payload.materia_id)
    if resolved_id not in MATTERS_BY_ID:
        raise HTTPException(
            status_code=400,
            detail=f"Materia '{payload.materia_id}' no válida en el catálogo ecuatoriano.",
        )

    existing_caso = None
    dossier_context = ""
    if payload.case_id:
        clean_id = ensure_valid_id_segment(payload.case_id, "case_id")
        existing_caso = db.query(CasoUsuario).filter(CasoUsuario.id == clean_id).first()
        if existing_caso:
            dossier_context = _build_dossier_context(existing_caso, db)

    normalized_payload = payload.model_copy(update={"materia_id": resolved_id})
    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        with telemetry.track_stage("capa_3_diagnostico"):
            diagnostico, provider_mode = await asyncio.wait_for(
                diagnosis_engine.generate_diagnosis(
                    normalized_payload, telemetry, dossier_summary=dossier_context
                ),
                timeout=stage_timeout,
            )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_3_diagnostico", stage_timeout)
    except GeminiExecutionError as exc:
        return _llm_error_response(exc)

    matter = get_matter_or_default(resolved_id)

    if existing_caso:
        case_id = existing_caso.id
        existing_caso.materia_id = matter.id
        existing_caso.canton = normalized_payload.canton
        existing_caso.relato_original = normalized_payload.relato_hechos
        existing_caso.fechas_clave = normalized_payload.fechas_clave
        existing_caso.documentos_disponibles = normalized_payload.documentos_disponibles
        existing_caso.diagnostico_json = diagnostico.model_dump_json()
        existing_caso.problema_juridico_editado = diagnostico.problema_juridico_principal
        existing_caso.telemetria_json = json.dumps(telemetry.to_dict(), ensure_ascii=False)
        db.commit()
    else:
        case_id = str(uuid.uuid4())
        caso = CasoUsuario(
            id=case_id,
            materia_id=matter.id,
            canton=normalized_payload.canton,
            relato_original=normalized_payload.relato_hechos,
            fechas_clave=normalized_payload.fechas_clave,
            documentos_disponibles=normalized_payload.documentos_disponibles,
            diagnostico_json=diagnostico.model_dump_json(),
            problema_juridico_editado=diagnostico.problema_juridico_principal,
            telemetria_json=json.dumps(telemetry.to_dict(), ensure_ascii=False),
        )
        db.add(caso)
        db.commit()

    return DiagnosisResponse(
        case_id=case_id,
        materia_id=matter.id,
        materia_nombre=matter.nombre,
        canton=normalized_payload.canton,
        diagnostico=diagnostico,
        problema_juridico_actual=diagnostico.problema_juridico_principal,
        provider_mode=provider_mode,
        model_used=telemetry.model_used,
    )


@router.post("/{case_id}/rediagnosticar", response_model=DiagnosisResponse)
async def rediagnosticar_con_documentos(
    case_id: str,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    dossier_context = _build_dossier_context(caso, db)
    req = DiagnosisRequest(
        materia_id=caso.materia_id,
        relato_hechos=caso.relato_original,
        fechas_clave=caso.fechas_clave,
        canton=caso.canton,
        documentos_disponibles=caso.documentos_disponibles,
    )
    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        with telemetry.track_stage("capa_3_rediagnostico_dossier"):
            diagnostico, provider_mode = await asyncio.wait_for(
                diagnosis_engine.generate_diagnosis(
                    req, telemetry, dossier_summary=dossier_context
                ),
                timeout=stage_timeout,
            )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_3_rediagnostico_dossier", stage_timeout)
    except GeminiExecutionError as exc:
        return _llm_error_response(exc)

    caso.diagnostico_json = diagnostico.model_dump_json()
    caso.problema_juridico_editado = diagnostico.problema_juridico_principal
    caso.telemetria_json = json.dumps(telemetry.to_dict(), ensure_ascii=False)
    db.commit()

    matter = get_matter_or_default(caso.materia_id)
    return DiagnosisResponse(
        case_id=caso.id,
        materia_id=matter.id,
        materia_nombre=matter.nombre,
        canton=caso.canton,
        diagnostico=diagnostico,
        problema_juridico_actual=diagnostico.problema_juridico_principal,
        provider_mode=provider_mode,
        model_used=telemetry.model_used,
    )


@router.patch("/{case_id}/problema")
def actualizar_problema_juridico(
    case_id: str,
    payload: DiagnosisUpdateRequest,
    db: Session = Depends(get_db),
) -> dict:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    caso.problema_juridico_editado = payload.problema_juridico_editado.strip()
    db.commit()
    return {
        "case_id": case_id,
        "problema_juridico_actual": caso.problema_juridico_editado,
    }


@router.post("/{case_id}/estrategia", response_model=StrategyResponse)
async def construir_estrategia(
    case_id: str,
    payload: StrategyRequest,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    if payload.problema_juridico_confirmado:
        caso.problema_juridico_editado = payload.problema_juridico_confirmado.strip()

    diag_data = json.loads(caso.diagnostico_json) if caso.diagnostico_json else {}
    problema_final = caso.problema_juridico_editado or diag_data.get(
        "problema_juridico_principal", ""
    )
    dossier_context = _build_dossier_context(caso, db)
    dossier_consolidado_dict = None
    if getattr(caso, "dossier_consolidado_json", ""):
        try:
            dossier_consolidado_dict = json.loads(caso.dossier_consolidado_json)
        except Exception:
            dossier_consolidado_dict = None

    telemetry = CaseTelemetry()
    settings = get_settings()
    combined_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS) * 1.5)

    async def _run_research_and_strategy():
        bundle_res = await research_orchestrator.execute(
            db=db,
            materia_id=caso.materia_id,
            problema_juridico=problema_final,
            postura=payload.postura,
            telemetry=telemetry,
            articulos_clave=diag_data.get("articulos_clave") or [],
            terminos_busqueda_normativa=diag_data.get("terminos_busqueda_normativa") or [],
            terminos_busqueda_jurisprudencia=diag_data.get("terminos_busqueda_jurisprudencia") or [],
            relato_hechos=caso.relato_original or "",
            dossier_consolidado=dossier_consolidado_dict,
            dossier_summary=dossier_context,
        )

        with telemetry.track_stage("capa_5_estrategia"):
            estrategia_res, compliance_res = await strategy_engine.generate_strategy(
                materia_id=caso.materia_id,
                canton=caso.canton,
                relato_hechos=caso.relato_original,
                problema_juridico=problema_final,
                postura=payload.postura,
                bundle=bundle_res,
                telemetry=telemetry,
                dossier_summary=dossier_context,
            )
        return bundle_res, estrategia_res, compliance_res

    try:
        bundle, estrategia, compliance = await asyncio.wait_for(
            _run_research_and_strategy(),
            timeout=combined_timeout,
        )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_4_5_investigacion_y_estrategia", combined_timeout)
    except ExternalSearchError as exc:
        return search_error_response(exc)
    except GeminiExecutionError as exc:
        return _llm_error_response(exc)

    caso.postura = payload.postura
    caso.investigacion_json = bundle.model_dump_json()
    caso.estrategia_json = json.dumps(
        {
            "estrategia": estrategia.model_dump(),
            "compliance_report": compliance.model_dump(),
        },
        ensure_ascii=False,
    )
    caso.refinamientos_json = json.dumps([], ensure_ascii=False)
    caso.telemetria_json = json.dumps(telemetry.to_dict(), ensure_ascii=False)
    db.commit()

    matter = get_matter_or_default(caso.materia_id)
    return StrategyResponse(
        case_id=caso.id,
        materia_id=matter.id,
        materia_nombre=matter.nombre,
        canton=caso.canton,
        postura=payload.postura,
        problema_juridico=problema_final,
        investigacion=bundle,
        estrategia=estrategia,
        compliance_report=compliance,
        refinamientos=[],
        telemetria=telemetry.to_dict(),
    )


@router.post("/{case_id}/preguntar", response_model=RefinementResponse)
async def preguntar_y_afinar_estrategia(
    case_id: str,
    payload: RefinementRequest,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")
    if not caso.estrategia_json or not caso.investigacion_json:
        raise HTTPException(
            status_code=400,
            detail="Primero debes generar la estrategia inicial antes de realizar preguntas de refinamiento.",
        )

    matter = get_matter_or_default(caso.materia_id)
    bundle = VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
    est_raw = json.loads(caso.estrategia_json)
    estrategia_actual = StrategyPayload.model_validate(est_raw["estrategia"])
    compliance_actual = ComplianceReport.model_validate(est_raw["compliance_report"])
    refinamientos_previos = _load_refinements(caso.refinamientos_json)
    postura: PosturaLitigio = (
        caso.postura if caso.postura in ("ACCIONANTE", "ACCIONADO") else "ACCIONADO"  # type: ignore[assignment]
    )

    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        with telemetry.track_stage("capa_6_refinamiento"):
            item = await asyncio.wait_for(
                refinement_engine.answer_and_refine(
                    materia_id=caso.materia_id,
                    canton=caso.canton,
                    postura=postura,
                    relato_hechos=caso.relato_original,
                    problema_juridico=caso.problema_juridico_editado,
                    bundle=bundle,
                    estrategia_actual=estrategia_actual,
                    refinamientos_previos=refinamientos_previos,
                    request=payload,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_6_refinamiento", stage_timeout)
    except GeminiExecutionError as exc:
        return _llm_error_response(exc)

    if payload.incorporar_a_estrategia and item.elemento_defensa_incorporado.strip():
        estrategia_nueva = apply_refinement_to_strategy(estrategia_actual, item)
        estrategia_actual, compliance_actual = ComplianceGuard.validate_and_sanitize(
            estrategia_nueva,
            bundle,
            regimen_procesal=matter.regimen_procesal,
        )

    refinamientos_previos.append(item)
    caso.estrategia_json = json.dumps(
        {
            "estrategia": estrategia_actual.model_dump(),
            "compliance_report": compliance_actual.model_dump(),
        },
        ensure_ascii=False,
    )
    caso.refinamientos_json = json.dumps(
        [r.model_dump() for r in refinamientos_previos],
        ensure_ascii=False,
    )
    caso.updated_at = utc_now()
    db.commit()

    return RefinementResponse(
        case_id=caso.id,
        refinamiento=item,
        estrategia_actualizada=estrategia_actual,
        compliance_report=compliance_actual,
        refinamientos=refinamientos_previos,
        telemetria=telemetry.to_dict(),
    )


@router.get("/{case_id}", response_model=CaseDetailResponse)
def obtener_caso(case_id: str, db: Session = Depends(get_db)) -> CaseDetailResponse:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    return CaseDetailResponse(
        case_id=caso.id,
        materia_id=caso.materia_id,
        canton=caso.canton,
        relato_original=caso.relato_original,
        fechas_clave=caso.fechas_clave,
        documentos_disponibles=caso.documentos_disponibles,
        problema_juridico_actual=caso.problema_juridico_editado,
        postura=caso.postura,
        diagnostico=_safe_json_dict(caso.diagnostico_json) or {},
        investigacion=_safe_json_dict(caso.investigacion_json),
        estrategia=_safe_json_dict(caso.estrategia_json),
        refinamientos=_load_refinements(caso.refinamientos_json),
        dossier_consolidado=_safe_json_dict(caso.dossier_consolidado_json),
        cruce_expediente=_safe_json_dict(caso.cruce_expediente_json),
        telemetria=_safe_json_dict(caso.telemetria_json),
    )


@router.get("/{case_id}/exportar-docx")
def exportar_docx(case_id: str, db: Session = Depends(get_db)) -> Response:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")
    if not caso.estrategia_json or not caso.investigacion_json:
        raise HTTPException(
            status_code=400,
            detail="Primero debes construir la estrategia del caso antes de exportar a Word.",
        )

    matter = get_matter_or_default(caso.materia_id)
    bundle = VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
    est_raw = json.loads(caso.estrategia_json)
    estrategia = StrategyPayload.model_validate(est_raw["estrategia"])
    compliance = ComplianceReport.model_validate(est_raw["compliance_report"])
    refinamientos = _load_refinements(caso.refinamientos_json)
    telemetria = json.loads(caso.telemetria_json) if caso.telemetria_json else {}

    strategy_resp = StrategyResponse(
        case_id=caso.id,
        materia_id=matter.id,
        materia_nombre=matter.nombre,
        canton=caso.canton,
        postura=caso.postura,  # type: ignore[arg-type]
        problema_juridico=caso.problema_juridico_editado,
        investigacion=bundle,
        estrategia=estrategia,
        compliance_report=compliance,
        refinamientos=refinamientos,
        telemetria=telemetria,
    )

    docx_bytes = build_strategy_docx(strategy_resp)
    filename = sanitize_header_filename(
        f"dictamen_{caso.materia_id}_{caso.id[:8]}.docx",
        fallback="dictamen.docx",
    )
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
