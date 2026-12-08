from __future__ import annotations

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from app.core.security import sanitize_sensitive_text, validate_identifier_segment
from app.services.gemini_client import GeminiExecutionError
from app.services.search_client import ExternalSearchError


def ensure_valid_id_segment(value: str, label: str = "case_id") -> str:
    try:
        return validate_identifier_segment(value, label=label)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def llm_error_response(exc: GeminiExecutionError) -> JSONResponse:
    clean_msg = sanitize_sensitive_text(exc.message)
    return JSONResponse(
        status_code=exc.http_status,
        content={
            "detail": f"Error en motor Gemini ({exc.stage}, modelo {exc.model}): {clean_msg}",
            "error_llm": clean_msg,
            "stage": exc.stage,
            "model": exc.model,
        },
    )


def search_error_response(exc: ExternalSearchError) -> JSONResponse:
    clean_msg = sanitize_sensitive_text(exc.message)
    return JSONResponse(
        status_code=exc.http_status,
        content={
            "detail": f"Error en búsqueda normativa/jurisprudencial ({exc.stage}): {clean_msg}",
            "error_search": clean_msg,
            "stage": exc.stage,
        },
    )


def timeout_error_response(stage: str, timeout_seconds: float) -> JSONResponse:
    return JSONResponse(
        status_code=504,
        content={
            "detail": (
                f"La etapa '{stage}' superó el tiempo máximo permitido ({round(timeout_seconds, 1)}s) "
                "al esperar respuesta de proveedores externos. Intenta nuevamente."
            ),
            "error_timeout": True,
            "stage": stage,
        },
    )
