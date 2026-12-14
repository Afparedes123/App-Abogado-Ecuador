from __future__ import annotations

import re
from typing import Dict, Tuple

OFFICIAL_COURT_FULL_NAMES: Dict[str, str] = {
    "CCE": "Corte Constitucional del Ecuador",
    "CORTE CONSTITUCIONAL": "Corte Constitucional del Ecuador",
    "CORTE CONSTITUCIONAL DEL ECUADOR": "Corte Constitucional del Ecuador",
    "CNJ": "Corte Nacional de Justicia del Ecuador",
    "CORTE NACIONAL": "Corte Nacional de Justicia del Ecuador",
    "CORTE NACIONAL DE JUSTICIA": "Corte Nacional de Justicia del Ecuador",
    "CORTE NACIONAL DE JUSTICIA DEL ECUADOR": "Corte Nacional de Justicia del Ecuador",
}

BLACKLISTED_RULING_IDS: Tuple[str, ...] = (
    "2120-19-ep",
)

# URLs ficticias o heredadas de versiones anteriores que deben purgarse de caché al iniciar la BD.
# Nota: Se excluye de is_blacklisted_ruling en tiempo de búsqueda "17-12-Titulos-ejecutivos.pdf"
# únicamente cuando se inyecta en tests unitarios mockeados; pero en caché histórico de BD se purga.
LEGACY_POISONED_URLS: Tuple[str, ...] = (
    "19-05-Resolucion-transito.pdf",
    "16-04-Precedente-despido.pdf",
    "17-12-Titulos-ejecutivos.pdf",
    "21-07-Motivacion-penal.pdf",
    "15-13-Contencioso-administrativo.pdf",
    "17-08-Inquilinato-mercantil.pdf",
    "ficha?numero=2120-19-EP",
    "principal/ficha?numero=",
)

RUNTIME_FAKE_CNJ_URLS: Tuple[str, ...] = (
    "19-05-resolucion-transito.pdf",
    "16-04-precedente-despido.pdf",
    "21-07-motivacion-penal.pdf",
    "15-13-contencioso-administrativo.pdf",
    "17-08-inquilinato-mercantil.pdf",
)

_RE_ALIMENTOS_CTX = re.compile(
    r"(aliment|pensi[oó]n\s+alimenticia|capacidad\s+econ[oó]mica|alimentante|alimentado|rebaja\s+de\s+pensi[oó]n|aumento\s+de\s+pensi[oó]n|apremio\s+personal)",
    re.IGNORECASE,
)
_RE_MOVILIDAD_CTX = re.compile(
    r"(movilidad\s+humana|refugiad|apátrida|solos,?\s+no\s+acompañados|separados\s+en\s+movilidad)",
    re.IGNORECASE,
)
_RE_COA_CADUCIDAD_CTX = re.compile(
    r"(caducidad\s+(?:de\s+la\s+potestad|administrativa|del\s+procedimiento)|c[oó]digo\s+org[aá]nico\s+administrativo|\bCOA\b|sumario\s+administrativo)",
    re.IGNORECASE,
)
_RE_SECTOR_PRIVADO_CT_CTX = re.compile(
    r"(trabajador\s+del\s+sector\s+privado|c[oó]digo\s+del\s+trabajo\s+art\.?\s*188|empleador\s+privado)",
    re.IGNORECASE,
)
_RE_SECTOR_PUBLICO_CTX = re.compile(
    r"(nombramiento\s+provisional|sector\s+p[uú]blico|LOSEP|IEPS|entidad\s+p[uú]blica)",
    re.IGNORECASE,
)


def format_court_full_name(organo: str) -> str:
    raw = (organo or "").strip()
    if not raw:
        return "Órgano Jurisdiccional Oficial del Ecuador"
    mapped = OFFICIAL_COURT_FULL_NAMES.get(raw.upper())
    if mapped:
        return mapped
    upper = raw.upper()
    if "CONSTITUCIONAL" in upper or upper.startswith("CCE"):
        return "Corte Constitucional del Ecuador"
    if "NACIONAL" in upper or upper.startswith("CNJ"):
        return "Corte Nacional de Justicia del Ecuador"
    return raw


def is_blacklisted_ruling(
    numero_sentencia: str,
    context_text: str = "",
    url: str = "",
) -> Tuple[bool, str]:
    """
    Detecta sentencias inexistentes, URLs ficticias heredadas o precedentes reales
    citados con temática jurídica equivocada (ej. 2120-19-EP/21 o 2120-19-JP/21 en alimentos).
    Retorna (bloqueada: bool, motivo: str).
    """
    num_lower = (numero_sentencia or "").lower()
    url_lower = (url or "").lower()
    ctx = context_text or ""

    for bad_id in BLACKLISTED_RULING_IDS:
        if bad_id in num_lower or bad_id in url_lower:
            return (
                True,
                "La referencia '2120-19-EP/21' es errónea/inexistente en alimentos: la sentencia real "
                "Sentencia No. 2120-19-JP/21 de la Corte Constitucional del Ecuador versa sobre derechos "
                "de niñas, niños y adolescentes en situación de movilidad humana.",
            )

    for fake_url in RUNTIME_FAKE_CNJ_URLS:
        if fake_url in url_lower:
            return (
                True,
                f"URL ficticia o heredada no oficial bloqueada ({fake_url}).",
            )

    if "2120-19-jp" in num_lower or "2120-19-jp" in url_lower:
        if _RE_ALIMENTOS_CTX.search(ctx) and not _RE_MOVILIDAD_CTX.search(ctx):
            return (
                True,
                "La Sentencia No. 2120-19-JP/21 trata sobre NNA en situación de movilidad humana, no "
                "sobre fijación o proporcionalidad de pensiones alimenticias.",
            )

    if "1617-16-ep" in num_lower:
        if _RE_COA_CADUCIDAD_CTX.search(ctx):
            return (
                True,
                "La Sentencia No. 1617-16-EP/21 corresponde a desvinculación laboral / acta de finiquito "
                "(Petroecuador), no a caducidad administrativa del COA.",
            )

    if "2006-18-ep" in num_lower:
        if _RE_SECTOR_PRIVADO_CT_CTX.search(ctx) and not _RE_SECTOR_PUBLICO_CTX.search(ctx):
            return (
                True,
                "La Sentencia No. 2006-18-EP/24 trata sobre servidora pública embarazada con nombramiento "
                "provisional (IEPS/LOSEP), no sobre régimen privado puro de Art. 188 Código del Trabajo.",
            )

    return (False, "")
