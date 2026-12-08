from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import httpx
from tavily import TavilyClient

from app.core.config import get_settings
from app.core.security import sanitize_sensitive_text

logger = logging.getLogger("app.search_client")


class ExternalSearchError(Exception):
    """Error explícito cuando Tavily está configurado y falla tras reintentos o timeout."""

    def __init__(self, message: str, stage: str, http_status: int = 502) -> None:
        clean_msg = sanitize_sensitive_text(message)
        super().__init__(clean_msg)
        self.message = clean_msg
        self.stage = stage
        self.http_status = http_status


def _classify_search_error(exc: Exception) -> Tuple[int, bool, str]:
    raw_msg = sanitize_sensitive_text(str(exc))
    low = raw_msg.lower()

    if any(k in low for k in ("401", "unauthorized", "invalid api key", "api key")):
        return 401, False, f"Clave TAVILY_API_KEY inválida o no autorizada: {raw_msg}"
    if "429" in low or "rate limit" in low or "too many requests" in low:
        return 429, True, f"Límite de peticiones en proveedor de búsqueda (429): {raw_msg}"
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError, httpx.TimeoutException)) or "timeout" in low or "timed out" in low:
        return 504, True, f"Tiempo de espera agotado al consultar fuentes oficiales: {raw_msg}"
    if any(k in low for k in ("500", "502", "503", "504", "connection", "temporarily unavailable", "reset by peer")):
        return 503, True, f"Servicio externo de búsqueda temporalmente no disponible: {raw_msg}"
    if isinstance(exc, (httpx.TransportError, ConnectionError, OSError)):
        return 503, True, f"Error de red al consultar fuentes oficiales: {raw_msg}"
    return 502, False, f"Error inesperado en motor de búsqueda oficial: {raw_msg}"


def tavily_search_sync_with_retry(
    *,
    stage: str,
    query: str,
    include_domains: Sequence[str] = (),
    exclude_domains: Sequence[str] = (),
    max_results: int = 4,
    search_depth: str = "basic",
    max_retries: Optional[int] = None,
) -> List[Dict[str, Any]]:
    settings = get_settings()
    api_key = settings.TAVILY_API_KEY.strip()
    if not api_key:
        raise ExternalSearchError("TAVILY_API_KEY no está configurada.", stage=stage, http_status=500)

    attempts = max(1, min(max_retries or settings.SEARCH_MAX_RETRIES, 3))
    client = TavilyClient(api_key=api_key)
    kwargs: Dict[str, Any] = {
        "query": query,
        "search_depth": search_depth,
        "max_results": max_results,
    }
    if include_domains:
        kwargs["include_domains"] = list(include_domains)
    if exclude_domains:
        kwargs["exclude_domains"] = list(exclude_domains)

    last_err: Optional[ExternalSearchError] = None
    for attempt in range(attempts):
        try:
            resp = client.search(**kwargs)
            return resp.get("results", []) or []
        except Exception as exc:
            status, retryable, msg = _classify_search_error(exc)
            logger.warning(
                "[%s] Error Tavily '%s' (intento %d/%d): %s",
                stage,
                query[:80],
                attempt + 1,
                attempts,
                msg,
            )
            last_err = ExternalSearchError(message=msg, stage=stage, http_status=status)
            if retryable and attempt < attempts - 1:
                time.sleep(min(4.0, 0.75 * (2 ** attempt)))
                continue
            raise last_err from exc

    assert last_err is not None
    raise last_err


async def tavily_search_with_retry(
    *,
    stage: str,
    query: str,
    include_domains: Sequence[str] = (),
    exclude_domains: Sequence[str] = (),
    max_results: int = 4,
    search_depth: str = "basic",
    timeout_seconds: Optional[float] = None,
    max_retries: Optional[int] = None,
) -> List[Dict[str, Any]]:
    settings = get_settings()
    api_key = settings.TAVILY_API_KEY.strip()
    if not api_key:
        raise ExternalSearchError("TAVILY_API_KEY no está configurada.", stage=stage, http_status=500)

    attempts = max(1, min(max_retries or settings.SEARCH_MAX_RETRIES, 3))
    per_attempt_timeout = max(2.0, timeout_seconds or settings.SEARCH_TIMEOUT_SECONDS)

    def _call_once() -> List[Dict[str, Any]]:
        client = TavilyClient(api_key=api_key)
        kwargs: Dict[str, Any] = {
            "query": query,
            "search_depth": search_depth,
            "max_results": max_results,
        }
        if include_domains:
            kwargs["include_domains"] = list(include_domains)
        if exclude_domains:
            kwargs["exclude_domains"] = list(exclude_domains)
        resp = client.search(**kwargs)
        return resp.get("results", []) or []

    last_err: Optional[ExternalSearchError] = None
    for attempt in range(attempts):
        try:
            return await asyncio.wait_for(asyncio.to_thread(_call_once), timeout=per_attempt_timeout)
        except Exception as exc:
            status, retryable, msg = _classify_search_error(exc)
            logger.warning(
                "[%s] Error async Tavily '%s' (intento %d/%d): %s",
                stage,
                query[:80],
                attempt + 1,
                attempts,
                msg,
            )
            last_err = ExternalSearchError(message=msg, stage=stage, http_status=status)
            if retryable and attempt < attempts - 1:
                await asyncio.sleep(min(4.0, 0.75 * (2 ** attempt)))
                continue
            raise last_err from exc

    assert last_err is not None
    raise last_err
