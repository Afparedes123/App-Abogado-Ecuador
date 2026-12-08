from __future__ import annotations

import ipaddress
from pathlib import Path
import re
import secrets
from urllib.parse import urlparse

from app.core.config import get_settings

_SECRET_PATTERNS = (
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"tvly-[0-9A-Za-z\-_]{16,}"), "[REDACTED_TAVILY_KEY]"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{10,}", re.IGNORECASE), r"\1[REDACTED_TOKEN]"),
    (re.compile(r"([?&](?:key|api_key|token|secret|password|pin)=)[^&\s\"']+", re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r"((?:postgres(?:ql)?|mysql)://[^:/\s]+:)[^@\s]+(@)", re.IGNORECASE), r"\1[REDACTED]\2"),
)

_ID_SEGMENT_RE = re.compile(r"^[A-Za-z0-9_-]{2,100}$")


def sanitize_sensitive_text(text: str) -> str:
    """Elimina claves API, PIN, contraseñas de BD y tokens de cualquier log o respuesta HTTP."""
    if not text:
        return ""
    scrubbed = str(text)
    settings = get_settings()
    for secret_val, placeholder in (
        (settings.GEMINI_API_KEY, "[REDACTED_GEMINI_KEY]"),
        (settings.TAVILY_API_KEY, "[REDACTED_TAVILY_KEY]"),
        (settings.APP_ACCESS_PIN, "[REDACTED_APP_PIN]"),
    ):
        clean_secret = (secret_val or "").strip()
        if len(clean_secret) >= 4 and clean_secret in scrubbed:
            scrubbed = scrubbed.replace(clean_secret, placeholder)

    for rx, repl in _SECRET_PATTERNS:
        scrubbed = rx.sub(repl, scrubbed)
    return scrubbed


def verify_app_pin(provided_pin: str | None, expected_pin: str | None) -> bool:
    """Comparación en tiempo constante para clave maestra X-App-Pin."""
    expected = (expected_pin or "").strip()
    if not expected:
        return True
    provided = (provided_pin or "").strip()
    if not provided:
        return False
    return secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def sanitize_header_filename(filename: str, fallback: str = "documento") -> str:
    """Sanitiza nombres de archivo en Content-Disposition contra inyección de cabeceras y path traversal."""
    normalized = (filename or fallback).replace("\\", "/").split("/")[-1]
    normalized = normalized.replace("\x00", "").replace("\r", "").replace("\n", "")
    normalized = re.sub(r"[^A-Za-z0-9._-]", "_", normalized).lstrip(".")
    while ".." in normalized:
        normalized = normalized.replace("..", ".")
    return normalized[:140] or fallback


def validate_identifier_segment(value: str, label: str = "identificador") -> str:
    """Valida que un ID de ruta o documento no contenga path traversal ('..', '/', '\\')."""
    clean = (value or "").strip()
    if not _ID_SEGMENT_RE.fullmatch(clean) or ".." in clean:
        raise ValueError(f"{label} inválido o potencialmente inseguro.")
    return clean


def ensure_path_within_directory(candidate_path: Path, allowed_root: Path) -> Path:
    """Garantiza que una ruta resuelta permanezca estrictamente dentro de allowed_root."""
    root_resolved = allowed_root.resolve()
    cand_resolved = candidate_path.resolve()
    if not cand_resolved.is_relative_to(root_resolved):
        raise ValueError("Ruta de archivo fuera del directorio de almacenamiento autorizado.")
    return cand_resolved


def is_safe_public_http_url(url: str) -> bool:
    """Bloquea esquemas distintos de http/https y direcciones loopback/privadas (anti-SSRF)."""
    if not url:
        return False
    try:
        parsed = urlparse(url.strip())
    except Exception:
        return False
    if parsed.scheme.lower() not in {"http", "https"}:
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "localhost.localdomain", "0.0.0.0"}:
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            return False
    except ValueError:
        pass
    return True
