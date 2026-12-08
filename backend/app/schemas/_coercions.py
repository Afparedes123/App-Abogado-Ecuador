from __future__ import annotations

from typing import Annotated, Any, List, Optional
from pydantic import BeforeValidator


def coerce_str(
    value: Any,
    *,
    strip_text: bool = False,
    list_sep: str = "\n",
    bullet_multi: bool = False,
    format_dict: bool = False,
) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip() if strip_text else value
    if isinstance(value, list):
        parts = [str(item).strip() for item in value if item is not None and str(item).strip()]
        if not parts:
            return ""
        if bullet_multi and len(parts) > 1:
            return "\n".join(f"• {p}" for p in parts)
        return parts[0] if (bullet_multi and len(parts) == 1) else list_sep.join(parts)
    if format_dict and isinstance(value, dict):
        return list_sep.join(f"{k}: {val}" for k, val in value.items() if val is not None)
    raw = str(value)
    return raw.strip() if strip_text else raw


def coerce_opt_str(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else None
    if isinstance(value, list):
        parts = [str(x).strip() for x in value if x is not None and str(x).strip()]
        return "; ".join(parts) if parts else None
    cleaned = str(value).strip()
    return cleaned if cleaned else None


def coerce_req_str(value: Any) -> str:
    return coerce_str(value, strip_text=True, list_sep="; ")


def coerce_bullet_str(value: Any) -> str:
    return coerce_str(value, strip_text=False, list_sep="\n", bullet_multi=True)


def coerce_multiline_str(value: Any) -> str:
    return coerce_str(value, strip_text=False, list_sep="\n")


def coerce_research_str(value: Any) -> str:
    return coerce_str(value, strip_text=False, list_sep="; ", format_dict=True)


def coerce_str_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if item is not None and str(item).strip()]
    if isinstance(value, str):
        lines = [ln.strip(" •-\t") for ln in value.splitlines() if ln.strip(" •-\t")]
        return lines if lines else ([value.strip()] if value.strip() else [])
    cleaned = str(value).strip()
    return [cleaned] if cleaned else []


OptStr = Annotated[Optional[str], BeforeValidator(coerce_opt_str)]
ReqStr = Annotated[str, BeforeValidator(coerce_req_str)]
CoercedStr = Annotated[str, BeforeValidator(coerce_bullet_str)]
MultilineStr = Annotated[str, BeforeValidator(coerce_multiline_str)]
ResearchStr = Annotated[str, BeforeValidator(coerce_research_str)]
StrList = Annotated[List[str], BeforeValidator(coerce_str_list)]
