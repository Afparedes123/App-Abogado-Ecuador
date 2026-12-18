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

# Semáforo global para limitar concurrencia máxima = 2 en tareas rápidas / Capa 4
_FLASH_SEMAPHORE = asyncio.Semaphore(2)

# Cache en memoria de modelos temporalmente indisponibles (403 tier / 404 / 429 limit:0 / 503)
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}

GEMINI_4_FALLBACK_CHAIN = (
    "gemini-4-carbon",
    "gemini-4-neon",
    "gemini-4-hydrogen",
)

# Respaldo de alta cuota en capa gratuita estrictamente al final (solo si toda la cadena Gemini 4 agota cuota o para OCR/extracción masiva)
HIGH_QUOTA_EXTRACTION_FALLBACKS = (
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
)

_ALLOWED_GEMINI_4_THINKING_LEVELS = {"low", "medium", "high", "xhigh"}


def is_gemini_4_model(model_name: str) -> bool:
    return "gemini-4" in (model_name or "").strip().lower()


def _is_gemini_3_or_4_model(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    return "gemini-4" in low or "gemini-3" in low


def _is_carbon_model(model_name: str) -> bool:
    return "carbon" in (model_name or "").strip().lower()


def _resolve_gemini_4_thinking_level(
    model_name: str,
    requested_level: Optional[str],
    *,
    is_tier_fallback: bool,
    deep_reasoning: bool,
) -> str:
    """Resuelve thinking_level seguro para Gemini 4 (PROHIBIDO 'minimal' y PROHIBIDO 'xhigh' en Carbon)."""
    settings = get_settings()
    base_high = (settings.GEMINI_THINKING_LEVEL or "high").strip().lower()
    deep_xhigh = (settings.GEMINI_DEEP_THINKING_LEVEL or "xhigh").strip().lower()

    if base_high not in _ALLOWED_GEMINI_4_THINKING_LEVELS:
        base_high = "high"
    if deep_xhigh not in _ALLOWED_GEMINI_4_THINKING_LEVELS:
        deep_xhigh = "xhigh"

    if _is_carbon_model(model_name):
        # En gemini-4-carbon el máximo permitido es 'high'
        req = (requested_level or base_high).strip().lower()
        if req not in {"low", "medium", "high"}:
            return "high"
        return req

    # En gemini-4-neon y gemini-4-hydrogen se admite 'high' o 'xhigh'
    if is_tier_fallback or deep_reasoning:
        req = (requested_level or deep_xhigh).strip().lower()
        if is_tier_fallback and req in ("", "high", "xhigh"):
            return deep_xhigh
        return req if req in _ALLOWED_GEMINI_4_THINKING_LEVELS else deep_xhigh

    req = (requested_level or base_high).strip().lower()
    if req == "minimal" or req not in _ALLOWED_GEMINI_4_THINKING_LEVELS:
        return base_high
    return req


def _build_candidate_models(preferred_model: str, fast_model: str) -> List[str]:
    settings = get_settings()
    primary = settings.GEMINI_PRIMARY_MODEL
    secondary = settings.GEMINI_SECONDARY_MODEL
    fast_high = fast_model or settings.GEMINI_FAST_HIGH_MODEL
    extraction_model = getattr(settings, "GEMINI_EXTRACTION_MODEL", "gemini-3.5-flash-lite")

    ordered: List[str] = []
    if preferred_model and preferred_model in (extraction_model, *HIGH_QUOTA_EXTRACTION_FALLBACKS):
        # Ingesta documental / OCR: priorizar modelos rápidos de alta cuota y reservar Gemini 4 solo como respaldo
        chain = (preferred_model, extraction_model, *HIGH_QUOTA_EXTRACTION_FALLBACKS, fast_high)
    elif preferred_model and preferred_model == fast_high:
        # Tareas rápidas / auditoría: intentar Hydrogen primero y solo caer a alta cuota si agota cuota diaria
        chain = (fast_high, *HIGH_QUOTA_EXTRACTION_FALLBACKS)
    else:
        # Razonamiento jurídico profundo: SIEMPRE toda la cadena Gemini 4 primero (Carbon -> Neon -> Hydrogen),
        # y solo si toda la cadena Gemini 4 está sin cuota (429 FreeTier), respaldar con alta cuota para no bloquear al usuario.
        chain = (preferred_model, primary, secondary, fast_high, *GEMINI_4_FALLBACK_CHAIN, *HIGH_QUOTA_EXTRACTION_FALLBACKS)

    for m in chain:
        clean = (m or "").strip()
        if clean and clean not in ordered:
            ordered.append(clean)

    now = time.monotonic()
    healthy = [m for m in ordered if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now]
    return healthy or ordered


def _is_tier_restriction_or_zero_quota(http_status: int, readable_msg: str) -> bool:
    low = (readable_msg or "").lower()
    if "api_key_invalid" in low or "api key not valid" in low:
        return False
    if http_status == 404:
        return True
    if http_status == 403:
        return True
    if http_status == 429 and any(
        tok in low
        for tok in (
            "limit: 0",
            "free_tier",
            "freetier",
            "perday",
            "generaterequestsperday",
            "plan and billing",
            "exceeded your current quota",
        )
    ):
        return True
    return False


def _mark_model_cooldown(model_name: str, http_status: int, readable_msg: str) -> None:
    now = time.monotonic()
    if http_status in (403, 404):
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 3600.0
    elif http_status == 429 and _is_tier_restriction_or_zero_quota(http_status, readable_msg):
        _MODEL_COOLDOWN_UNTIL[model_name] = now + 1800.0
    # Nota: NO enfriar modelos por errores transitorios 503/504/RPM; se recuperan en segundos y podrían bloquear gemini-4-hydrogen.


def _format_user_friendly_error(message: str, http_status: int, model: str) -> str:
    """Convierte errores crudos de Google RPC en mensajes breves y claros en español para el usuario."""
    clean = sanitize_sensitive_text(message or "")
    low = clean.lower()
    if http_status == 429 or "resource_exhausted" in low or "quota" in low:
        return (
            f"Cuota temporal de Google Gemini alcanzada (429) en {model}. "
            "Espere unos segundos y reintente, o verifique los límites de su clave API en Google AI Studio."
        )
    if http_status == 503 or "unavailable" in low or "high demand" in low:
        return (
            f"El servicio de Google Gemini ({model}) presenta alta demanda momentánea (503). "
            "Por favor reintente en unos segundos."
        )
    if http_status == 504 or "timeout" in low:
        return f"Tiempo de espera agotado esperando respuesta de Google Gemini ({model}). Reintente nuevamente."
    if len(clean) > 360:
        return clean[:357] + "..."
    return clean


class GeminiExecutionError(Exception):
    """Error explícito cuando Gemini está configurado pero falla (prohibido fallback silencioso)."""

    def __init__(self, message: str, stage: str, model: str, http_status: int = 502) -> None:
        clean_msg = _format_user_friendly_error(message, http_status, model)
        super().__init__(clean_msg)
        self.message = clean_msg
        self.raw_message = sanitize_sensitive_text(message)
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
        if code == 401:
            return 401, False, f"Credenciales rechazadas por Google Gemini API (401): {msg}"
        if code == 403:
            return 403, False, f"Acceso restringido por tier/permisos en Google Gemini API (403): {msg}"
        if is_rate_limit:
            return 429, True, f"Límite de cuota / rate limit (429) en Gemini API: {msg}"
        if code == 404:
            return 404, False, f"Modelo Gemini no encontrado o no habilitado en esta cuenta (404): {msg}"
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


def _build_generate_config(
    *,
    model_name: str,
    system_instruction: Optional[str],
    response_mime_type: Optional[str],
    json_schema: Optional[dict],
    temperature: Optional[float],
    max_output_tokens: int,
    resolved_thinking_level: Optional[str],
) -> genai_types.GenerateContentConfig:
    """Construye GenerateContentConfig respetando reglas estrictas de Gemini 4 (sin temperature/top_p/top_k ni thinking_budget)."""
    kwargs: Dict[str, object] = {}
    if system_instruction is not None:
        kwargs["system_instruction"] = system_instruction
    if response_mime_type is not None:
        kwargs["response_mime_type"] = response_mime_type
    if json_schema is not None:
        kwargs["response_json_schema"] = json_schema
    if max_output_tokens:
        kwargs["max_output_tokens"] = max_output_tokens

    if is_gemini_4_model(model_name):
        # REGLAS GEMINI 4: NUNCA enviar temperature, top_p, top_k ni thinking_budget
        if resolved_thinking_level:
            kwargs["thinking_config"] = genai_types.ThinkingConfig(
                thinking_level=resolved_thinking_level
            )
    else:
        if temperature is not None and not _is_gemini_3_or_4_model(model_name):
            kwargs["temperature"] = temperature
        elif temperature is not None:
            kwargs["temperature"] = temperature

    return genai_types.GenerateContentConfig(**kwargs)


async def generate_structured_with_gemini(
    *,
    stage: str,
    system_instruction: str,
    prompt: str,
    schema_cls: Type[T],
    preferred_model: str,
    telemetry: CaseTelemetry,
    temperature: Optional[float] = None,
    thinking_level: Optional[str] = None,
    deep_reasoning: bool = False,
    use_flash_semaphore: bool = False,
    timeout_seconds: Optional[float] = None,
    max_output_tokens: Optional[int] = None,
) -> Tuple[T, str]:
    """
    Invoca Gemini 4 (v1beta) con ThinkingConfig (HIGH/XHIGH), backoff exponencial (máx. 3 intentos),
    rotación inteligente de tier (Carbon -> Neon -> Hydrogen en xhigh) y cero fallback silencioso.
    """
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

    candidate_models = _build_candidate_models(preferred_model, settings.GEMINI_FAST_HIGH_MODEL)
    json_schema = schema_cls.model_json_schema()
    last_error: Optional[GeminiExecutionError] = None
    max_attempts = max(1, min(settings.GEMINI_MAX_RETRIES, 3))
    call_timeout = max(5.0, timeout_seconds or settings.GEMINI_TIMEOUT_SECONDS)
    requested_max_tokens = max_output_tokens or settings.GEMINI_MAX_OUTPUT_TOKENS

    fell_back_from_premium = False
    preferred_is_premium = bool(
        preferred_model
        and preferred_model in (settings.GEMINI_PRIMARY_MODEL, settings.GEMINI_SECONDARY_MODEL)
    )

    try:
        for model_idx, model_name in enumerate(candidate_models):
            use_strict_schema = True
            active_max_tokens = requested_max_tokens
            # Si veníamos de Carbon/Neon (por cooldown o error de tier) hacia Hydrogen, elevar a xhigh
            is_tier_fb = fell_back_from_premium or (
                preferred_is_premium and model_name == settings.GEMINI_FAST_HIGH_MODEL
            )
            resolved_thinking = (
                _resolve_gemini_4_thinking_level(
                    model_name,
                    thinking_level,
                    is_tier_fallback=is_tier_fb,
                    deep_reasoning=deep_reasoning,
                )
                if is_gemini_4_model(model_name)
                else None
            )

            attempt = 0
            stepped_down_from_xhigh = False
            while attempt < max_attempts:
                try:
                    attempt_timeout = (
                        min(call_timeout, 65.0)
                        if resolved_thinking == "xhigh" and is_gemini_4_model(model_name)
                        else call_timeout
                    )
                    config = _build_generate_config(
                        model_name=model_name,
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        json_schema=json_schema if use_strict_schema else None,
                        temperature=temperature,
                        max_output_tokens=active_max_tokens,
                        resolved_thinking_level=resolved_thinking,
                    )

                    async def _do_call():
                        return await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=prompt,
                                config=config,
                            ),
                            timeout=attempt_timeout,
                        )

                    if use_flash_semaphore and not deep_reasoning:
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
                    telemetry.thinking_level_used = resolved_thinking or ""
                    return validated, model_name

                except Exception as exc:
                    tb = sanitize_sensitive_text(traceback.format_exc())
                    http_status, is_retryable, readable_msg = _classify_genai_error(exc)
                    logger.error(
                        "[%s] Fallo llamando a Gemini (modelo=%s, thinking=%s, intento=%d/%d): %s\n%s",
                        stage,
                        model_name,
                        resolved_thinking or "none",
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
                    if http_status == 401:
                        raise last_error from exc

                    # En Carbon no-streaming, si el SDK/API limita max_output_tokens a 32768, reducir y reintentar
                    if (
                        http_status == 400
                        and active_max_tokens > 32768
                        and "max_output_tokens" in readable_msg.lower()
                        and attempt < max_attempts - 1
                    ):
                        active_max_tokens = 32768
                        attempt += 1
                        continue

                    if http_status == 400 and use_strict_schema and attempt < max_attempts - 1:
                        use_strict_schema = False
                        attempt += 1
                        continue

                    # Restricción de tier (403/404/429 cuota 0): enfriar siempre y rotar inmediatamente sin gastar reintentos
                    if _is_tier_restriction_or_zero_quota(http_status, readable_msg):
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        if model_idx < len(candidate_models) - 1:
                            if model_name in (settings.GEMINI_PRIMARY_MODEL, settings.GEMINI_SECONDARY_MODEL):
                                fell_back_from_premium = True
                            logger.warning(
                                "[%s] Modelo %s restringido por tier/cuota (%d); rotando a %s.",
                                stage,
                                model_name,
                                http_status,
                                candidate_models[model_idx + 1],
                            )
                            break
                        raise last_error from exc

                    if http_status == 403:
                        raise last_error from exc

                    # Si xhigh agota el timeout (504), bajar a high con presupuesto de reintento limpio
                    if (
                        http_status == 504
                        and resolved_thinking == "xhigh"
                        and not stepped_down_from_xhigh
                        and is_gemini_4_model(model_name)
                    ):
                        logger.warning(
                            "[%s] Timeout en %s con thinking_level=xhigh; cambiando a thinking_level=high.",
                            stage,
                            model_name,
                        )
                        resolved_thinking = "high"
                        stepped_down_from_xhigh = True
                        attempt = 0
                        await asyncio.sleep(1.0)
                        continue

                    # Errores transitorios (429 RPM, 503, 504/timeout, 502 JSON): backoff exponencial (máx. 3 intentos)
                    if is_retryable and attempt < max_attempts - 1:
                        backoff = min(6.0, 1.0 * (2 ** attempt))
                        await asyncio.sleep(backoff)
                        attempt += 1
                        continue

                    # Agotados reintentos en este modelo: rotar si queda otro candidato Gemini 4
                    if model_idx < len(candidate_models) - 1 and http_status in (429, 502, 503, 504):
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        if model_name in (settings.GEMINI_PRIMARY_MODEL, settings.GEMINI_SECONDARY_MODEL):
                            fell_back_from_premium = True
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
    preferred_model: Optional[str] = None,
    timeout_seconds: Optional[float] = None,
) -> Tuple[str, str]:
    """Ejecuta OCR jurídico multimodal en Gemini 4 con backoff exponencial (máx. 3 intentos)."""
    settings = get_settings()
    chosen_preferred = preferred_model or getattr(settings, "GEMINI_EXTRACTION_MODEL", settings.GEMINI_FAST_HIGH_MODEL)
    if not settings.GEMINI_API_KEY.strip():
        raise GeminiExecutionError(
            "GEMINI_API_KEY no está configurada para OCR multimodal.",
            stage=stage,
            model=chosen_preferred,
            http_status=500,
        )

    client = genai.Client(
        api_key=settings.GEMINI_API_KEY.strip(),
        http_options=genai_types.HttpOptions(
            api_version="v1beta",
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )

    candidate_models = _build_candidate_models(chosen_preferred, settings.GEMINI_FAST_HIGH_MODEL)
    parts: list = [prompt]
    for img_bytes, mime in images:
        parts.append(genai_types.Part.from_bytes(data=img_bytes, mime_type=mime))

    last_error: Optional[GeminiExecutionError] = None
    max_attempts = max(1, min(settings.GEMINI_MAX_RETRIES, 3))
    call_timeout = max(10.0, timeout_seconds or max(settings.GEMINI_TIMEOUT_SECONDS, 60.0))

    try:
        for model_idx, model_name in enumerate(candidate_models):
            resolved_thinking = (
                _resolve_gemini_4_thinking_level(
                    model_name,
                    "low",
                    is_tier_fallback=False,
                    deep_reasoning=False,
                )
                if is_gemini_4_model(model_name)
                else None
            )
            for attempt in range(max_attempts):
                try:
                    config = _build_generate_config(
                        model_name=model_name,
                        system_instruction=None,
                        response_mime_type=None,
                        json_schema=None,
                        temperature=None if is_gemini_4_model(model_name) else 0.05,
                        max_output_tokens=min(settings.GEMINI_MAX_OUTPUT_TOKENS, 32768),
                        resolved_thinking_level=resolved_thinking,
                    )
                    async with _FLASH_SEMAPHORE:
                        response = await asyncio.wait_for(
                            client.aio.models.generate_content(
                                model=model_name,
                                contents=parts,
                                config=config,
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
                    telemetry.thinking_level_used = resolved_thinking or ""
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
                    if http_status == 401:
                        raise last_error from exc

                    if (
                        _is_tier_restriction_or_zero_quota(http_status, readable_msg)
                        and model_idx < len(candidate_models) - 1
                    ):
                        _mark_model_cooldown(model_name, http_status, readable_msg)
                        break

                    if http_status == 403:
                        raise last_error from exc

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
