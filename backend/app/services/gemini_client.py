import asyncio
import json
import logging
import re
import traceback
from typing import Optional, Tuple, Type, TypeVar

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from pydantic import BaseModel

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry

logger = logging.getLogger("app.gemini_client")

T = TypeVar("T", bound=BaseModel)

# Semáforo global para limitar concurrencia máxima = 2 en Capa 4 (gemini-2.5-flash)
_FLASH_SEMAPHORE = asyncio.Semaphore(2)


class GeminiExecutionError(Exception):
    """Error explícito cuando Gemini está configurado pero falla (prohibido fallback silencioso)."""

    def __init__(self, message: str, stage: str, model: str, http_status: int = 502) -> None:
        super().__init__(message)
        self.message = message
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
        if match:
            return json.loads(match.group(0))
        raise


def _classify_genai_error(exc: Exception) -> Tuple[int, bool, str]:
    """Devuelve (http_status, is_retryable_429_or_503, mensaje_legible)."""
    if isinstance(exc, genai_errors.APIError):
        code = getattr(exc, "code", 502) or 502
        msg = str(exc)
        is_rate_limit = code == 429 or "429" in msg or "RESOURCE_EXHAUSTED" in msg
        is_transient = is_rate_limit or code in (500, 502, 503, 504)
        if code == 400 and "API_KEY_INVALID" in msg:
            return 400, False, f"GEMINI_API_KEY inválida según Google Gemini API: {msg}"
        if is_rate_limit:
            return 429, True, f"Límite de cuota / rate limit (429) en Gemini API: {msg}"
        if code == 404:
            return 400, False, f"Modelo Gemini no encontrado o no disponible (404): {msg}"
        return (code if 400 <= code < 600 else 502), is_transient, f"Error de Gemini API ({code}): {msg}"

    if isinstance(exc, asyncio.TimeoutError):
        return 504, True, "Timeout esperando respuesta de Google Gemini API."
    if isinstance(exc, (json.JSONDecodeError, ValueError)):
        return 502, False, f"Respuesta JSON malformada o incompatible con el esquema Pydantic: {exc}"
    return 502, False, f"Error inesperado invocando Gemini: {exc}"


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
    allow_flash_quota_fallback: bool = True,
) -> Tuple[T, str]:
    """Invoca Gemini con SDK google-genai, backoff exponencial en 429 y cero fallback silencioso."""
    settings = get_settings()
    if not settings.GEMINI_API_KEY.strip():
        raise GeminiExecutionError(
            "GEMINI_API_KEY no está configurada.",
            stage=stage,
            model=preferred_model,
            http_status=500,
        )

    client = genai.Client(api_key=settings.GEMINI_API_KEY.strip())
    models_to_try = [preferred_model]
    if allow_flash_quota_fallback and preferred_model != settings.GEMINI_MODEL_FAST:
        models_to_try.append(settings.GEMINI_MODEL_FAST)

    last_error: Optional[GeminiExecutionError] = None

    for model_idx, model_name in enumerate(models_to_try):
        for attempt in range(settings.GEMINI_MAX_RETRIES):
            try:
                async def _do_call():
                    return await asyncio.wait_for(
                        client.aio.models.generate_content(
                            model=model_name,
                            contents=prompt,
                            config=genai_types.GenerateContentConfig(
                                system_instruction=system_instruction,
                                temperature=temperature,
                                response_mime_type="application/json",
                            ),
                        ),
                        timeout=settings.GEMINI_TIMEOUT_SECONDS,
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
                tb = traceback.format_exc()
                http_status, is_retryable, readable_msg = _classify_genai_error(exc)
                logger.error(
                    "[%s] Fallo llamando a Gemini (modelo=%s, intento=%d/%d): %s\n%s",
                    stage,
                    model_name,
                    attempt + 1,
                    settings.GEMINI_MAX_RETRIES,
                    readable_msg,
                    tb,
                )
                last_error = GeminiExecutionError(
                    message=readable_msg,
                    stage=stage,
                    model=model_name,
                    http_status=http_status,
                )

                # Si es 400 clave inválida o 404 modelo inválido (sin fallback útil), abortar de inmediato
                if http_status == 400 and "API_KEY_INVALID" in readable_msg:
                    raise last_error from exc

                if is_retryable and attempt < settings.GEMINI_MAX_RETRIES - 1:
                    delay = 2 ** attempt  # 1s, 2s, 4s
                    await asyncio.sleep(delay)
                    continue

                # Si agotó reintentos por 429 en gemini-2.5-pro y hay otro modelo (flash) en la lista
                if http_status == 429 and model_idx < len(models_to_try) - 1:
                    logger.warning(
                        "[%s] Cuota 429 agotada en %s; reintentando con %s.",
                        stage,
                        model_name,
                        models_to_try[model_idx + 1],
                    )
                    break

                raise last_error from exc

    assert last_error is not None
    raise last_error
