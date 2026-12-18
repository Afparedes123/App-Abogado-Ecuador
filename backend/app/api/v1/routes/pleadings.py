import asyncio
import json
import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.api.v1.error_handlers import (
    ensure_valid_id_segment,
    llm_error_response,
    timeout_error_response,
)
from app.core.config import get_settings
from app.core.security import sanitize_header_filename
from app.core.telemetry import CaseTelemetry
from app.db.models import CasoDocumento, CasoEscrito, CasoUsuario, get_db
from app.domain.legal_catalog import get_matter_or_default, resolve_matter_id
from app.domain.pleading_templates import TEMPLATES_BY_ID, suggest_pleading_types
from app.schemas.pleadings import (
    GeneratedPleadingStructure,
    PleadingEditInstructionRequest,
    PleadingGenerateRequest,
    PleadingOut,
    PleadingTypeInfo,
    PleadingUpdateRequest,
)
from app.schemas.strategy import VerifiedLegalResearchBundle
from app.services.dossier_consolidator import DossierConsolidator
from app.services.gemini_client import GeminiExecutionError
from app.services.pleading_docx_exporter import build_pleading_docx
from app.services.pleading_generator import (
    PleadingGenerator,
    _audit_pleading_compliance,
    extract_placeholders,
)

router = APIRouter(tags=["Escritos Procesales (Capa 9)"])

pleading_generator = PleadingGenerator()
_pleading_dossier_consolidator = DossierConsolidator()


def _row_to_pleading_out(
    row: CasoEscrito,
    regimen_procesal: str = "",
    bundle: Optional[VerifiedLegalResearchBundle] = None,
    override_compliance: Optional[dict] = None,
) -> PleadingOut:
    struct = GeneratedPleadingStructure.model_validate_json(row.contenido_json)
    placeholders = json.loads(row.placeholders_pendientes_json or "[]")
    compliance = override_compliance or _audit_pleading_compliance(
        row.contenido_markdown,
        tipo_escrito=row.tipo_escrito,
        regimen_procesal=regimen_procesal,
        bundle=bundle,
    )
    return PleadingOut(
        id=row.id,
        case_id=row.case_id,
        tipo_escrito=row.tipo_escrito,  # type: ignore[arg-type]
        titulo=row.titulo,
        contenido_markdown=row.contenido_markdown,
        contenido_json=struct,
        placeholders_pendientes=placeholders,
        compliance_report=compliance,
        vulnerabilidades_y_blindaje=struct.vulnerabilidades_y_blindaje or compliance.get("vulnerabilidades_y_blindaje", []),
        auto_correcciones_abogado_diablo=struct.auto_correcciones_abogado_diablo or compliance.get("auto_correcciones_abogado_diablo", []),
        model_used=row.model_used or "",
        created_at=row.created_at.isoformat() if row.created_at else "",
        updated_at=row.updated_at.isoformat() if row.updated_at else "",
    )


@router.get("/api/v1/escritos/tipos", response_model=List[PleadingTypeInfo])
def listar_tipos_escrito(
    materia_id: str = Query(..., description="ID de la materia jurídica"),
    postura: Optional[str] = Query(default=None, description="ACCIONANTE o ACCIONADO"),
) -> List[PleadingTypeInfo]:
    resolved = resolve_matter_id(materia_id)
    suggestions = suggest_pleading_types(resolved, postura=postura)
    return [
        PleadingTypeInfo(
            tipo_escrito=tpl.tipo_escrito,
            nombre=tpl.nombre,
            descripcion=tpl.descripcion,
            fundamento_procesal=tpl.fundamento_procesal,
            recomendado=recomendado,
            secciones_obligatorias=list(tpl.secciones_obligatorias),
        )
        for tpl, recomendado in suggestions
    ]


@router.post("/api/v1/casos/{case_id}/escritos/generar", response_model=PleadingOut)
async def generar_escrito(
    case_id: str,
    payload: PleadingGenerateRequest,
    db: Session = Depends(get_db),
):
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    matter = get_matter_or_default(caso.materia_id)
    from app.domain.pleading_templates import resolve_effective_pleading_type

    resolved_tipo = resolve_effective_pleading_type(
        payload.tipo_escrito,
        payload.instrucciones_adicionales,
        materia_id=matter.id,
    )
    if resolved_tipo != payload.tipo_escrito:
        payload = payload.model_copy(update={"tipo_escrito": resolved_tipo})
    tpl = TEMPLATES_BY_ID.get(payload.tipo_escrito)
    if not tpl:
        raise HTTPException(status_code=400, detail="Tipo de escrito no válido.")

    diagnostico = json.loads(caso.diagnostico_json) if caso.diagnostico_json else {}
    suggested_matter = diagnostico.get("materia_sugerida_id")
    is_penal_prejud = bool(
        (diagnostico.get("auditoria_trampas_procesales") or {})
        .get("procedibilidad_y_prejudicialidad", {})
        .get("existe_prejudicialidad_penal_civil")
    )
    effective_matter_id = matter.id
    if matter.id not in tpl.materias_compatibles:
        if payload.tipo_escrito == "DENUNCIA_FISCALIA_COIP" and is_penal_prejud:
            effective_matter_id = "penal_vif"
        elif suggested_matter and suggested_matter in tpl.materias_compatibles:
            effective_matter_id = suggested_matter

    effective_matter = get_matter_or_default(effective_matter_id)
    if effective_matter.id not in tpl.materias_compatibles:
        raise HTTPException(
            status_code=400,
            detail=(
                f"El tipo de escrito '{tpl.tipo_escrito}' no es compatible con la materia '{matter.nombre}' "
                f"(régimen {matter.regimen_procesal}). Consulta GET /api/v1/escritos/tipos?materia_id={matter.id}."
            ),
        )

    bundle = (
        VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
        if caso.investigacion_json
        else VerifiedLegalResearchBundle(materia_id=effective_matter.id)
    )
    estrategia = (
        json.loads(caso.estrategia_json).get("estrategia", {})
        if caso.estrategia_json
        else {}
    )
    refinamientos = json.loads(caso.refinamientos_json) if caso.refinamientos_json else []
    cruce = json.loads(caso.cruce_expediente_json) if caso.cruce_expediente_json else None
    dossier_consolidado = (
        json.loads(caso.dossier_consolidado_json)
        if caso.dossier_consolidado_json
        else None
    )

    doc_rows_orm = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == caso.id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    docs_rows = []
    docs_for_consolidate = []
    for d in doc_rows_orm:
        ent = json.loads(d.entidades_extraidas_json or "{}")
        if isinstance(ent, dict):
            ent = {k: v for k, v in ent.items() if not k.startswith("_")}
        docs_rows.append(
            {
                "id": d.id,
                "nombre_archivo": d.nombre_archivo,
                "origen": d.origen,
                "categoria_documental": d.categoria_documental,
                "nota_abogado": d.nota_abogado or "",
                "texto_extraido": d.texto_extraido or "",
                "resumen_probatorio": d.resumen_probatorio,
                "entidades_extraidas": ent,
                "auditoria_adversaria": json.loads(d.auditoria_adversaria_json or "{}"),
            }
        )
        docs_for_consolidate.append(
            {
                "id": d.id,
                "nombre_archivo": d.nombre_archivo,
                "origen": d.origen,
                "categoria_documental": d.categoria_documental,
                "nota_abogado": d.nota_abogado or "",
                "texto_extraido": d.texto_extraido or "",
                "entidades_extraidas": ent,
                "auditoria_adversaria": json.loads(d.auditoria_adversaria_json or "{}"),
                "resumen_probatorio": d.resumen_probatorio or "",
            }
        )

    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))

    if not dossier_consolidado and docs_for_consolidate:
        try:
            computed_dossier = await asyncio.wait_for(
                _pleading_dossier_consolidator.consolidate(
                    materia_id=effective_matter.id,
                    canton=caso.canton,
                    postura=caso.postura or ("ACCIONADO" if "CONTESTACION" in tpl.tipo_escrito else "ACCIONANTE"),
                    relato_usuario=caso.relato_original,
                    fechas_clave=caso.fechas_clave,
                    docs_data=docs_for_consolidate,
                    cruce_expediente=cruce,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )
            dossier_consolidado = computed_dossier.model_dump()
            caso.dossier_consolidado_json = computed_dossier.model_dump_json()
        except Exception:
            pass

    if isinstance(payload.dossier_consolidado_override, dict) and payload.dossier_consolidado_override:
        ov = payload.dossier_consolidado_override
        if not dossier_consolidado:
            dossier_consolidado = ov
            caso.dossier_consolidado_json = json.dumps(ov, ensure_ascii=False)
        else:
            for block_key in ("datos_accionante_o_actor", "datos_accionado_o_demandado", "datos_proceso"):
                ov_blk = ov.get(block_key)
                if isinstance(ov_blk, dict):
                    cur_blk = dict(dossier_consolidado.get(block_key) or {})
                    for fk, fv in ov_blk.items():
                        if isinstance(fv, str) and fv.strip() and not str(cur_blk.get(fk) or "").strip():
                            cur_blk[fk] = fv.strip()
                    dossier_consolidado[block_key] = cur_blk
            for list_key in ("linea_tiempo_eventos", "catalogo_pruebas_y_anexos"):
                if ov.get(list_key) and not dossier_consolidado.get(list_key):
                    dossier_consolidado[list_key] = ov[list_key]

    try:
        with telemetry.track_stage("capa_9_escrito_procesal"):
            struct, markdown, placeholders, compliance, model_used = await asyncio.wait_for(
                pleading_generator.generate_pleading(
                    materia_id=effective_matter.id,
                    canton=caso.canton,
                    postura=caso.postura or ("ACCIONADO" if "CONTESTACION" in tpl.tipo_escrito or "IMPUGNACION" in tpl.tipo_escrito else "ACCIONANTE"),
                    relato_hechos=caso.relato_original,
                    fechas_clave=caso.fechas_clave,
                    problema_juridico=caso.problema_juridico_editado,
                    diagnostico=diagnostico,
                    bundle=bundle,
                    estrategia=estrategia,
                    refinamientos=refinamientos,
                    docs_rows=docs_rows,
                    cruce_expediente=cruce,
                    dossier_consolidado=dossier_consolidado,
                    request=payload,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_9_escrito_procesal", stage_timeout)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)

    escrito_id = str(uuid.uuid4())
    row = CasoEscrito(
        id=escrito_id,
        case_id=caso.id,
        tipo_escrito=payload.tipo_escrito,
        titulo=struct.titulo_documento[:250],
        contenido_markdown=markdown,
        contenido_json=struct.model_dump_json(),
        placeholders_pendientes_json=json.dumps(placeholders, ensure_ascii=False),
        model_used=model_used,
    )
    db.add(row)
    db.commit()
    db.refresh(row)

    return _row_to_pleading_out(
        row,
        regimen_procesal=effective_matter.regimen_procesal,
        bundle=bundle,
        override_compliance=compliance,
    )


@router.get("/api/v1/casos/{case_id}/escritos", response_model=List[PleadingOut])
def listar_escritos_caso(
    case_id: str,
    db: Session = Depends(get_db),
) -> List[PleadingOut]:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    matter = get_matter_or_default(caso.materia_id)
    bundle = (
        VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
        if caso.investigacion_json
        else None
    )
    rows = (
        db.query(CasoEscrito)
        .filter(CasoEscrito.case_id == case_id)
        .order_by(CasoEscrito.created_at.desc())
        .all()
    )
    return [_row_to_pleading_out(r, regimen_procesal=matter.regimen_procesal, bundle=bundle) for r in rows]


@router.put("/api/v1/casos/{case_id}/escritos/{escrito_id}", response_model=PleadingOut)
def actualizar_escrito(
    case_id: str,
    escrito_id: str,
    payload: PleadingUpdateRequest,
    db: Session = Depends(get_db),
) -> PleadingOut:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    escrito_id = ensure_valid_id_segment(escrito_id, "escrito_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    row = (
        db.query(CasoEscrito)
        .filter(CasoEscrito.id == escrito_id, CasoEscrito.case_id == case_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Escrito no encontrado.")

    if payload.titulo:
        row.titulo = payload.titulo.strip()[:250]
    row.contenido_markdown = payload.contenido_markdown
    row.placeholders_pendientes_json = json.dumps(
        extract_placeholders(payload.contenido_markdown), ensure_ascii=False
    )
    db.commit()
    db.refresh(row)

    matter = get_matter_or_default(caso.materia_id)
    bundle = (
        VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
        if caso.investigacion_json
        else None
    )
    return _row_to_pleading_out(row, regimen_procesal=matter.regimen_procesal, bundle=bundle)


@router.post("/api/v1/casos/{case_id}/escritos/{escrito_id}/modificar", response_model=PleadingOut)
async def modificar_escrito_por_instruccion(
    case_id: str,
    escrito_id: str,
    payload: PleadingEditInstructionRequest,
    db: Session = Depends(get_db),
):
    """Aplica órdenes directas (aumentar, quitar o corregir) sobre cualquier escrito ya generado."""
    case_id = ensure_valid_id_segment(case_id, "case_id")
    escrito_id = ensure_valid_id_segment(escrito_id, "escrito_id")
    caso = db.query(CasoUsuario).filter(CasoUsuario.id == case_id).first()
    if not caso:
        raise HTTPException(status_code=404, detail="Caso no encontrado.")

    row = (
        db.query(CasoEscrito)
        .filter(CasoEscrito.id == escrito_id, CasoEscrito.case_id == case_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Escrito no encontrado.")

    matter = get_matter_or_default(caso.materia_id)
    tpl = TEMPLATES_BY_ID.get(row.tipo_escrito)
    effective_matter_id = matter.id
    if tpl and effective_matter_id not in tpl.materias_compatibles:
        diagnostico = json.loads(caso.diagnostico_json) if caso.diagnostico_json else {}
        suggested_matter = diagnostico.get("materia_sugerida_id")
        if row.tipo_escrito == "DENUNCIA_FISCALIA_COIP" and "penal_vif" in tpl.materias_compatibles:
            effective_matter_id = "penal_vif"
        elif suggested_matter and suggested_matter in tpl.materias_compatibles:
            effective_matter_id = suggested_matter

    effective_matter = get_matter_or_default(effective_matter_id)
    bundle = (
        VerifiedLegalResearchBundle.model_validate_json(caso.investigacion_json)
        if caso.investigacion_json
        else VerifiedLegalResearchBundle(materia_id=effective_matter.id)
    )
    dossier_consolidado = (
        json.loads(caso.dossier_consolidado_json)
        if caso.dossier_consolidado_json
        else None
    )
    doc_rows_orm = (
        db.query(CasoDocumento)
        .filter(CasoDocumento.case_id == caso.id)
        .order_by(CasoDocumento.created_at.asc())
        .all()
    )
    docs_rows = [
        {
            "id": d.id,
            "nombre_archivo": d.nombre_archivo,
            "origen": d.origen,
            "categoria_documental": d.categoria_documental,
            "nota_abogado": d.nota_abogado or "",
            "texto_extraido": d.texto_extraido or "",
            "resumen_probatorio": d.resumen_probatorio,
            "entidades_extraidas": {
                k: v
                for k, v in json.loads(d.entidades_extraidas_json or "{}").items()
                if not k.startswith("_")
            },
        }
        for d in doc_rows_orm
    ]
    current_struct = GeneratedPleadingStructure.model_validate_json(row.contenido_json)

    telemetry = CaseTelemetry()
    settings = get_settings()
    stage_timeout = max(0.05, float(settings.STAGE_TIMEOUT_SECONDS))
    try:
        with telemetry.track_stage("capa_9_modificar_escrito"):
            new_struct, markdown, placeholders, compliance, model_used = await asyncio.wait_for(
                pleading_generator.modify_pleading(
                    current_struct=current_struct,
                    current_markdown=row.contenido_markdown,
                    tipo_escrito=row.tipo_escrito,
                    materia_id=effective_matter.id,
                    canton=caso.canton,
                    postura=caso.postura or ("ACCIONADO" if "CONTESTACION" in row.tipo_escrito or "IMPUGNACION" in row.tipo_escrito else "ACCIONANTE"),
                    fechas_clave=caso.fechas_clave,
                    relato_hechos=caso.relato_original or "",
                    bundle=bundle,
                    docs_rows=docs_rows,
                    dossier_consolidado=dossier_consolidado,
                    request=payload,
                    telemetry=telemetry,
                ),
                timeout=stage_timeout,
            )
    except asyncio.TimeoutError:
        return timeout_error_response("capa_9_modificar_escrito", stage_timeout)
    except GeminiExecutionError as exc:
        return llm_error_response(exc)

    row.titulo = new_struct.titulo_documento[:250]
    row.contenido_markdown = markdown
    row.contenido_json = new_struct.model_dump_json()
    row.placeholders_pendientes_json = json.dumps(placeholders, ensure_ascii=False)
    row.model_used = model_used
    db.commit()
    db.refresh(row)

    return _row_to_pleading_out(
        row,
        regimen_procesal=effective_matter.regimen_procesal,
        bundle=bundle,
        override_compliance=compliance,
    )


@router.get("/api/v1/casos/{case_id}/escritos/{escrito_id}/exportar-docx")
def exportar_escrito_docx(
    case_id: str,
    escrito_id: str,
    db: Session = Depends(get_db),
) -> Response:
    case_id = ensure_valid_id_segment(case_id, "case_id")
    escrito_id = ensure_valid_id_segment(escrito_id, "escrito_id")
    row = (
        db.query(CasoEscrito)
        .filter(CasoEscrito.id == escrito_id, CasoEscrito.case_id == case_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Escrito no encontrado.")

    struct = GeneratedPleadingStructure.model_validate_json(row.contenido_json)
    docx_bytes = build_pleading_docx(
        structure=struct,
        markdown_text=row.contenido_markdown,
    )
    filename = sanitize_header_filename(
        f"escrito_{row.tipo_escrito.lower()}_{row.id[:8]}.docx",
        fallback="escrito.docx",
    )
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
