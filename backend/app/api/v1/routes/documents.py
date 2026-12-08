import asyncio
import json
import uuid
from typing import List, Optional, get_args
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.error_handlers import (
    ensure_valid_id_segment,
    llm_error_response,
    search_error_response,
    timeout_error_response,
)
from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.db.models import CasoDocumento, CasoUsuario, get_db
from app.schemas.documents import (
    AuditoriaAdversaria,
    CategoriaDocumental,
    DocumentOut,
    DocumentUploadResponse,
    DocumentoOrigen,
    DossierCrossExamination,
    DossierListResponse,
    EntidadesExtraidas,
)
from app.schemas.dossier import ConsolidatedDossierData
from app.services.case_dossier_analyzer import CaseDossierAnalyzer
from app.services.document_processor import (
    DocumentValidationError,
    HybridDocumentProcessor,
    delete_stored_file,
)
from app.services.dossier_consolidator import DossierConsolidator
from app.services.gemini_client import GeminiExecutionError
from app.services.search_client import ExternalSearchError

router = APIRouter(prefix="/api/v1/casos", tags=["Bóveda Documental (Capa 8)"])

doc_processor = HybridDocumentProcessor()
dossier_analyzer = CaseDossierAnalyzer()
dossier_consolidator = DossierConsolidator()

VALID_ORIGENES = set(get_args(DocumentoOrigen))
VALID_CATEGORIAS = set(get_args(CategoriaDocumental))


def _row_to_doc_out(row: CasoDocumento) -> DocumentOut:
    ent_raw = json.loads(row.entidades_extraidas_json or "{}")
    # Compatibilidad si guardamos lista de hechos/citas dentro de entidades_extraidas_json o aparte
    hechos = ent_raw.pop("_hechos_verificables", []) if isinstance(ent_raw, dict) else []
    citas = ent_raw.pop("_citas_literales", []) if isinstance(ent_raw, dict) else []
    entidades = EntidadesExtraidas.model_validate(ent_raw or {})

    aud_raw = json.loads(row.auditoria_adversaria_json or "{}")
    auditoria = (
        AuditoriaAdversaria.model_validate(aud_raw)
        if row.origen == "CONTRAPARTE" and aud_raw
        else None
    )

    return DocumentOut(
        id=row.id,
        case_id=row.case_id,
        nombre_archivo=row.nombre_archivo,
        tipo_mime=row.tipo_mime,
        origen=row.origen,  # type: ignore[arg-type]
        categoria_documental=row.categoria_documental,  # type: ignore[arg-type]
        nota_abogado=row.nota_abogado or "",
        metodo_extraccion=row.metodo_extraccion or "",
        texto_extraido=row.texto_extraido or "",
        entidades_extraidas=entidades,
        auditoria_adversaria=auditoria,
        resumen_probatorio=row.resumen_probatorio or "",
        hechos_verificables=hechos,
        citas_literales_relevantes=citas,
        created_at=row.created_at.isoformat() if row.created_at else "",
    )


def _docs_rows_to_cross_input(rows: List[CasoDocumento]) -> List[dict]:
    items = []
    for row in rows:
        ent_raw = json.loads(row.entidades_extraidas_json or "{}")
        if isinstance(ent_raw, dict):
            ent_raw = {k: v for k, v in ent_raw.items() if not k.startswith("_")}
        aud_raw = json.loads(row.auditoria_adversaria_json or "{}")
        items.append(
            {
                "id": row.id,
                "nombre_archivo": row.nombre_archivo,
                "origen": row.origen,
                "categoria_documental": row.categoria_documental,
                "nota_abogado": row.nota_abogado or "",
                "texto_extraido": row.texto_extraido or "",
                "entidades_extraidas": ent_raw,
                "auditoria_adversaria": aud_raw,
                "resumen_probatorio": row.resumen_probatorio or "",
            }
        )
    return items


async def _recompute_cross_exam(
    caso: CasoUsuario, db: Session, telemetry: CaseTelemetry
) -> tuple[Optional[DossierCrossExamination], Optional[ConsolidatedDossierData]]:
    rows = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == caso.id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    if not rows:
        caso.cruce_expediente_json = ""
        caso.dossier_consolidado_json = ""
        db.commit()
        return None, None

    docs_data = _docs_rows_to_cross_input(rows)
    with telemetry.track_stage("capa_8_cruce_expediente"):
        cruce = await dossier_analyzer.cross_examine_dossier(
            materia_id=caso.materia_id,
            relato_usuario=caso.relato_original,
            fechas_clave=caso.fechas_clave,
            docs_data=docs_data,
            telemetry=telemetry,
        )
    caso.cruce_expediente_json = cruce.model_dump_json()

    with telemetry.track_stage("capa_11_dossier_consolidado"):
        consolidated = await dossier_consolidator.consolidate(
            materia_id=caso.materia_id,
            canton=caso.canton,
            postura=caso.postura or "ACCIONADO",
            relato_usuario=caso.relato_original,
            fechas_clave=caso.fechas_clave,
            docs_data=docs_data,
            cruce_expediente=cruce.model_dump() if cruce else None,
            telemetry=telemetry,
        )
    caso.dossier_consolidado_json = consolidated.model_dump_json()
    db.commit()
    return cruce, consolidated


@router.post("/{case_id}/documentos", response_model=DocumentUploadResponse)
async def subir_documento_caso(
    case_id: str,
    file: UploadFile = File(...),
    origen: str = Form("PROPIO"),
    categoria_documental: str = Form("PRUEBA_DOCUMENTAL"),
    nota_abogado: str = Form(""),
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    origen_clean = origen.strip().upper()
    if origen_clean not in VALID_ORIGENES:
        raise HTTPException(
            status_code=400,
            detail=f"Origen '{origen}' inválido. Debe ser 'PROPIO' o 'CONTRAPARTE'.",
        )
    cat_clean = categoria_documental.strip().upper()
    if cat_clean not in VALID_CATEGORIAS:
        raise HTTPException(
            status_code=400,
            detail=f"Categoría documental '{categoria_documental}' no válida.",
        )

    raw_bytes = await file.read()
    doc_id = str(uuid.uuid4())
    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    stored_rel_path: Optional[str] = None
    doc_committed = False

    try:
        with telemetry.track_stage("capa_8_extraccion_archivo"):
            processed = await asyncio.wait_for(
                doc_processor.process_and_store(
                    case_id=case_id,
                    doc_id=doc_id,
                    filename=file.filename or "documento",
                    content=raw_bytes,
                    content_type=file.content_type,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )
            stored_rel_path = processed.ruta_almacenamiento

        with telemetry.track_stage("capa_8_perfil_documental"):
            profile = await asyncio.wait_for(
                dossier_analyzer.extract_document_profile(
                    materia_id=caso.materia_id,
                    nombre_archivo=processed.nombre_archivo,
                    origen=origen_clean,
                    categoria_documental=cat_clean,
                    nota_abogado=nota_abogado.strip(),
                    texto_extraido=processed.texto_extraido,
                    relato_usuario=caso.relato_original,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )

        ent_dict = profile.entidades_extraidas.model_dump()
        ent_dict["_hechos_verificables"] = profile.hechos_verificables
        ent_dict["_citas_literales"] = profile.citas_literales_relevantes

        aud_json = (
            profile.auditoria_adversaria.model_dump_json()
            if origen_clean == "CONTRAPARTE" and profile.auditoria_adversaria is not None
            else "{}"
        )

        doc_row = CasoDocumento(
            id=doc_id,
            case_id=case_id,
            nombre_archivo=processed.nombre_archivo,
            tipo_mime=processed.tipo_mime,
            ruta_almacenamiento=processed.ruta_almacenamiento,
            origen=origen_clean,
            categoria_documental=cat_clean,
            nota_abogado=nota_abogado.strip(),
            metodo_extraccion=processed.metodo_extraccion,
            texto_extraido=processed.texto_extraido,
            entidades_extraidas_json=json.dumps(ent_dict, ensure_ascii=False),
            auditoria_adversaria_json=aud_json,
            resumen_probatorio=profile.resumen_probatorio,
        )
        db.add(doc_row)
        db.commit()
        db.refresh(doc_row)
        doc_committed = True

        cruce, consolidated = await asyncio.wait_for(
            _recompute_cross_exam(caso, db, telemetry),
            timeout=stage_timeout,
        )
    except DocumentValidationError as exc:
        if stored_rel_path and not doc_committed:
            delete_stored_file(stored_rel_path)
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except asyncio.TimeoutError:
        db.rollback()
        if stored_rel_path and not doc_committed:
            delete_stored_file(stored_rel_path)
        return timeout_error_response("capa_8_documentos", stage_timeout)
    except ExternalSearchError as exc:
        db.rollback()
        if stored_rel_path and not doc_committed:
            delete_stored_file(stored_rel_path)
        return search_error_response(exc)
    except GeminiExecutionError as exc:
        db.rollback()
        if stored_rel_path and not doc_committed:
            delete_stored_file(stored_rel_path)
        return llm_error_response(exc)
    except Exception:
        db.rollback()
        if stored_rel_path and not doc_committed:
            delete_stored_file(stored_rel_path)
        raise

    return DocumentUploadResponse(
        documento=_row_to_doc_out(doc_row),
        cruce_expediente=cruce,
        dossier_consolidado=consolidated,
        telemetria=telemetry.to_dict(),
    )


@router.get("/{case_id}/documentos", response_model=DossierListResponse)
def listar_documentos_caso(
    case_id: str,
    db: Session = Depends(get_db),
) -> DossierListResponse:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    rows = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == case_id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    cruce = (
        DossierCrossExamination.model_validate_json(caso.cruce_expediente_json)
        if caso.cruce_expediente_json
        else None
    )
    consolidated = (
        ConsolidatedDossierData.model_validate_json(caso.dossier_consolidado_json)
        if caso.dossier_consolidado_json
        else None
    )
    return DossierListResponse(
        case_id=case_id,
        total_documentos=len(rows),
        documentos=[_row_to_doc_out(r) for r in rows],
        cruce_expediente=cruce,
        dossier_consolidado=consolidated,
    )


@router.delete("/{case_id}/documentos/{doc_id}")
async def eliminar_documento_caso(
    case_id: str,
    doc_id: str,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    doc_id = ensure_valid_id_segment(doc_id, "doc_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    doc_row = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.id == doc_id, CasoDocumento.case_id == case_id)
        .first()
    )
    if not doc_row:
        raise HTTPException(status_code=404, detail="Documento no encontrado en este caso.")

    delete_stored_file(doc_row.ruta_almacenamiento)
    db.delete(doc_row)
    db.commit()

    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        cruce, consolidated = await asyncio.wait_for(
            _recompute_cross_exam(caso, db, telemetry),
            timeout=stage_timeout,
        )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_8_recalculo_post_eliminacion", stage_timeout)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)

    return {
        "deleted": True,
        "doc_id": doc_id,
        "cruce_expediente": cruce.model_dump() if cruce else None,
        "dossier_consolidado": consolidated.model_dump() if consolidated else None,
    }


@router.post("/{case_id}/documentos/cruce", response_model=DossierCrossExamination)
async def recalcular_cruce_expediente(
    case_id: str,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        cruce, _consolidated = await asyncio.wait_for(
            _recompute_cross_exam(caso, db, telemetry),
            timeout=stage_timeout,
        )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_8_cruce_expediente", stage_timeout)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)

    if cruce is None:
        return DossierCrossExamination(
            hechos_admitidos_o_no_controvertidos=[],
            contradicciones_detectadas=[],
            vicios_formales_competencia_caducidad_motivacion=[],
            sintesis_estrategica_expediente="No hay documentos cargados en la bóveda de este caso.",
            model_used="sin_documentos",
        )
    return cruce


@router.get("/{case_id}/dossier-consolidado", response_model=ConsolidatedDossierData)
async def obtener_dossier_consolidado(
    case_id: str,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    if caso.dossier_consolidado_json:
        return ConsolidatedDossierData.model_validate_json(caso.dossier_consolidado_json)

    rows = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == case_id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    if not rows:
        return ConsolidatedDossierData(model_used="sin_documentos")

    telemetry = CaseTelemetry()
    cruce = (
        json.loads(caso.cruce_expediente_json)
        if caso.cruce_expediente_json
        else None
    )
    docs_data = _docs_rows_to_cross_input(rows)
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        consolidated = await asyncio.wait_for(
            dossier_consolidator.consolidate(
                materia_id=caso.materia_id,
                canton=caso.canton,
                postura=caso.postura or "ACCIONADO",
                relato_usuario=caso.relato_original,
                fechas_clave=caso.fechas_clave,
                docs_data=docs_data,
                cruce_expediente=cruce,
                telemetry=telemetry,
            ),
            timeout=stage_timeout,
        )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_11_dossier_consolidado", stage_timeout)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)
    caso.dossier_consolidado_json = consolidated.model_dump_json()
    db.commit()
    return consolidated


@router.put("/{case_id}/dossier-consolidado", response_model=ConsolidatedDossierData)
def actualizar_dossier_consolidado(
    case_id: str,
    payload: ConsolidatedDossierData,
    db: Session = Depends(get_db),
) -> ConsolidatedDossierData:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    caso.dossier_consolidado_json = payload.model_dump_json()
    db.commit()
    return payload
