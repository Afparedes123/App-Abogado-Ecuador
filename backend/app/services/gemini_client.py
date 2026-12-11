import asyncio
import json
import logging
import re
import time
import traceback
from typing import Dict, List, Optional, Tuple, Type, TypeVar

import httpx
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.security import sanitize_sensitive_text
from app.core.telemetry import CaseTelemetry

logger = logging.getLogger("app.gemini_client")

T = TypeVar("T", bound=BaseModel)

# Semáforo global para limitar concurrencia máxima = 2 en Capa 4 (Flash)
_FLASH_SEMAPHORE = asyncio.Semaphore(2)

# Cache en memoria de modelos temporalmente indisponibles (404 / 429 / 503) para no repetir esperas
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}

FAST_MODEL_FALLBACKS = (
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-flash-latest",
    "gemini-3.1-flash-lite",
)


def _build_candidate_models(preferred_model: str, fast_model: str) -> List[str]:
    ordered: List[str] = []
    for m in (preferred_model, fast_model, *FAST_MODEL_FALLBACKS):
        if m and m not in ordered:
            ordered.append(m)
    now = time.monotonic()
    healthy = [m for m in ordered if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now]
    return healthy or ordered


def _mark_model_cooldown(model_name: str, http_status: int, readable_msg: str) -> None:
    now = time.monotonic()
    if http_status == 404:
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 3600.0
    elif http_status == 429 and (
        "PerDay" in readable_msg
        or "FreeTier" in readable_msg
        or "GenerateRequestsPerDay" in readable_msg
    ):
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 900.0
    elif http_status in (429, 503, 504):
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 60.0


class GeminiExecutionError(Exception):
    """Error explícito cuando Gemini está configurado pero falla (prohibido fallback silencioso)."""

    def __init__(self, message: str, stage: str, model: str, http_status: int = 502) -> None:
        clean_msg = sanitize_sensitive_text(message)
        super().__init__(clean_msg)
        self.message = clean_msg
        self.stage = stage
        self.model = model
        self.http_status = http_status


def _extract_json_object(raw_text: str) -> dict:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        candidate = match.group(0) if match else cleaned
        candidate_fixed = re.sub(r",\s*([}\]])", r"\1", candidate)
        return json.loads(candidate_fixed)


def _classify_genai_error(exc: Exception) -> Tuple[int, bool, str]:
    """Devuelve (http_status, is_retryable, mensaje_legible_sanitizado)."""
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", 502) or 502
        msg = sanitize_sensitive_text(str(exc))
        is_rate_limit = code == 429 or "429" in msg or "RESOURCE_EXHAUSTED" in msg
        is_transient = is_rate_limit or code in (500, 502, 503, 504)
        if code == 400 and "API_KEY_INVALID" in msg:
            return 400, False, f"GEMINI_API_KEY inválida según Google Gemini API: {msg}"
        if code in (401, 403):
            return code, False, f"Credenciales rechazadas por Google Gemini API ({code}): {msg}"
        if is_rate_limit:
            return 429, True, f"Límite de cuota / rate limit (429) en Gemini API: {msg}"
        if code == 404:
            return 404, False, f"Modelo Gemini no encontrado o retirado (404): {msg}"
        return (code if 400 <= code < 600 else 502), is_transient, f"Error de Gemini API ({code}): {msg}"

    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)):
        return 504, True, "Tiempo de espera agotado (timeout) esperando respuesta de Google Gemini API."
    if isinstance(exc, (httpx.TransportError, ConnectionError, OSError)):
        return 503, True, f"Error de conexión con Google Gemini API: {sanitize_sensitive_text(str(exc))}"
    if isinstance(exc, (json.JSONDecodeError, ValueError)):
        return 502, True, f"Respuesta JSON malformada o incompatible con el esquema Pydantic: {sanitize_sensitive_text(str(exc))}"
    clean_msg = sanitize_sensitive_text(str(exc))
    low = clean_msg.lower()
    if "429" in low or "resource_exhausted" in low or "rate limit" in low:
        return 429, True, f"Límite de cuota / rate limit (429) en Gemini API: {clean_msg}"
    if any(k in low for k in ("503", "unavailable", "overloaded", "502", "500")):
        return 503, True, f"Servicio Gemini API temporalmente no disponible: {clean_msg}"
    if any(k in low for k in ("timeout", "timed out", "504", "deadline")):
        return 504, True, f"Tiempo de espera agotado invocando Gemini API: {clean_msg}"
    return 502, False, f"Error inesperado invocando Gemini: {clean_msg}"


async def _close_genai_client(client: genai.Client) -> None:
    try:
        if hasattr(client, "aio") and hasattr(client.aio, "aclose"):
            await client.aio.aclose()
    except Exception:
        pass
    try:
        client.close()
    except Exception:
        pass


async def generate_structured_with_gemini(
    *,
    stage: str,
    system_instruction: str,
    prompt: str,
    schema_cls: Type[T],
    preferred_model: str,
    telemetry: CaseTelemetry,
    temperature: float = 0.15,
    use_flash_semaphore: bool = False,
    timeout_seconds: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
) -> Tuple[T, str]:
    """Invoca Gemini (v1beta) con backoff exponencial (máx. 3 intentos), rotación de modelos y cero fallback silencioso."""
    settings = get_settings()
    if not settings.GEMINI_API_KEY.strip():
        raise GeminiExecutionError(
            "GEMINI_API_KEY no está configurada.",
            stage=stage,
            model=preferred_model,
            http_status=500,
        )

    client = genai.Client(
        api_key=settings.GEMINI_API_KEY.strip(),
        http_options=genai_types.HttpOptions(
            api_version="v1beta",
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )

    candidate_models = _build_candidate_models(preferred_model, settings.GEMINI_MODEL_FAST)
    json_schema = schema_cls.model_json_schema()
    last_error: Optional[GeminiExecutionError] = None
    max_attempts = max(1, min(settings.GEMINI_MAX_RETRIES, 3))
    call_timeout = max(3.0, timeout_seconds or settings.GEMINI_TIMEOUT_SECONDS)

    try:
        for model_idx, model_name in enumerate(candidate_models):
            use_strict_schema = True
            for attempt in range(max_attempts):
                try:
                    config = genai_types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=temperature,
                        response_mime_type="application/json",
                        **({"max_output_tokens": max_output_tokens} if max_output_tokens else {}),
                        **({"response_json_schema": json_schema} if use_strict_schema else {}),
                    )

                    async def _do_call():
                        return await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=prompt,
                                config=config,
                            ),
                            timeout=call_timeout,
                        )

                    if use_flash_semaphore or model_name == settings.GEMINI_MODEL_FAST:
                        async with _FLASH_SEMAPHORE:
                            response = await _do_call()
                    else:
                        response = await _do_call()

                    usage = getattr(response, "usage_metadata", None)
                    if usage is not None:
                        telemetry.add_tokens(
                            prompt=getattr(usage, "prompt_token_count", 0) or 0,
                            completion=getattr(usage, "candidates_token_count", 0) or 0,
                        )

                    raw_text = response.text or ""
                    if not raw_text.strip():
                        raise ValueError("Gemini devolvió una respuesta vacía.")

                    parsed_dict = _extract_json_object(raw_text)
                    validated = schema_cls.model_validate(parsed_dict)
                    telemetry.model_used = model_name
                    return validated, model_name

                except Exception as exc:
                    tb = sanitize_sensitive_text(traceback.format_exc())
                    http_status, is_retryable, readable_msg = _classify_genai_error(exc)
                    logger.error(
                        "[%s] Fallo llamando a Gemini (modelo=%s, intento=%d/%d): %s\n%s",
                        stage,
                        model_name,
                        attempt + 1,
                        max_attempts,
                        readable_msg,
                        tb,
                    )
                    last_error = GeminiExecutionError(
                        message=readable_msg,
                        stage=stage,
                        model=model_name,
                        http_status=http_status,
                    )

                    if http_status == 400 and "API_KEY_INVALID" in readable_msg:
                        raise last_error from exc
                    if http_status in (401, 403):
                        raise last_error from exc

                    if http_status == 400 and use_strict_schema and attempt < max_attempts - 1:
                        use_strict_schema = False
                        continue

                    # Modelo inexistente o cuota diaria agotada: rotar inmediatamente al siguiente modelo
                    is_daily_exhaustion = http_status == 429 and any(
                        tok in readable_msg for tok in ("PerDay", "FreeTier", "GenerateRequestsPerDay")
                    )
                    if (http_status == 404 or is_daily_exhaustion) and model_idx < len(candidate_models) - 1:
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        logger.warning(
                            "[%s] Modelo %s no disponible (%d); rotando a %s.",
                            stage,
                            model_name,
                            http_status,
                            candidate_models[model_idx + 1],
                        )
                        break

                    # Errores transitorios (429 RPM, 503, 504/timeout, 502 JSON): reintento con backoff exponencial (máx. 3 intentos)
                    if is_retryable and attempt < max_attempts - 1:
                        backoff = min(4.0, 0.75 * (2 ** attempt))
                        await asyncio.sleep(backoff)
                        continue

                    # Agotados reintentos en este modelo: rotar si queda otro candidato alternativo
                    if model_idx < len(candidate_models) - 1 and http_status in (429, 502, 503, 504):
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        logger.warning(
                            "[%s] Agotados %d intentos en %s (%d); probando modelo alternativo %s.",
                            stage,
                            max_attempts,
                            model_name,
                            http_status,
                            candidate_models[model_idx + 1],
                        )
                        break

                    raise last_error from exc

        assert last_error is not None
        raise last_error
    finally:
        await _close_genai_client(client)


async def generate_multimodal_ocr_with_gemini(
    *,
    stage: str,
    images: List[Tuple[bytes, str]],
    prompt: str,
    telemetry: CaseTelemetry,
    preferred_model: str = "gemini-3.5-flash-lite",
    timeout_seconds: Optional[float] = None,
) -> Tuple[str, str]:
    """Ejecuta OCR jurídico multimodal con backoff exponencial (máx. 3 intentos) sobre páginas escaneadas."""
    settings = get_settings()
    if not settings.GEMINI_API_KEY.strip():
        raise GeminiExecutionError(
            "GEMINI_API_KEY no está configurada para OCR multimodal.",
            stage=stage,
            model=preferred_model,
            http_status=500,
        )

    client = genai.Client(
        api_key=settings.GEMINI_API_KEY.strip(),
        http_options=genai_types.HttpOptions(
            api_version="v1beta",
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )

    candidate_models = _build_candidate_models(preferred_model, settings.GEMINI_MODEL_FAST)
    parts: list = [prompt]
    for img_bytes, mime in images:
        parts.append(genai_types.Part.from_bytes(data=img_bytes, mime_type=mime))

    last_error: Optional[GeminiExecutionError] = None
    max_attempts = max(1, min(settings.GEMINI_MAX_RETRIES, 3))
    call_timeout = max(5.0, timeout_seconds or max(settings.GEMINI_TIMEOUT_SECONDS, 40.0))

    try:
        for model_idx, model_name in enumerate(candidate_models):
            for attempt in range(max_attempts):
                try:
                    async with _FLASH_SEMAPHORE:
                        response = await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=parts,
                                config=genai_types.GenerateContentConfig(temperature=0.05),
                            ),
                            timeout=call_timeout,
                        )

                    usage = getattr(response, "usage_metadata", None)
                    if usage is not None:
                        telemetry.add_tokens(
                            prompt=getattr(usage, "prompt_token_count", 0) or 0,
                            completion=getattr(usage, "candidates_token_count", 0) or 0,
                        )

                    raw_text = (response.text or "").strip()
                    if not raw_text:
                        raise ValueError("Gemini Multimodal devolvió OCR vacío.")
                    telemetry.model_used = model_name
                    return raw_text, model_name

                except Exception as exc:
                    tb = sanitize_sensitive_text(traceback.format_exc())
                    http_status, is_retryable, readable_msg = _classify_genai_error(exc)
                    logger.error(
                        "[%s] Fallo OCR multimodal Gemini (modelo=%s, intento=%d/%d): %s\n%s",
                        stage,
                        model_name,
                        attempt + 1,
                        max_attempts,
                        readable_msg,
                        tb,
                    )
                    last_error = GeminiExecutionError(
                        message=readable_msg,
                        stage=stage,
                        model=model_name,
                        http_status=http_status,
                    )
                    if http_status == 400 and "API_KEY_INVALID" in readable_msg:
                        raise last_error from exc
                    if http_status in (401, 403):
                        raise last_error from exc

                    is_daily_exhaustion = http_status == 429 and any(
                        tok in readable_msg for tok in ("PerDay", "FreeTier", "GenerateRequestsPerDay")
                    )
                    if (http_status == 404 or is_daily_exhaustion) and model_idx < len(candidate_models) - 1:
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        break

                    if is_retryable and attempt < max_attempts - 1:
                        await asyncio.sleep(min(4.0, 0.75 * (2 ** attempt)))
                        continue

                    if model_idx < len(candidate_models) - 1 and http_status in (429, 502, 503, 504):
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        break

                    raise last_error from exc

        assert last_error is not None
        raise last_error
    finally:
        await _close_genai_client(client)
