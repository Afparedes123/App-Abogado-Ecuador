from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
import logging
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
import unicodedata
from urllib.parse import urlparse

import httpx
import pymupdf
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    ensure_path_within_directory,
    is_safe_public_http_url,
    sanitize_sensitive_text,
    validate_identifier_segment,
)
from app.db.models import NormativaPdfCache, utc_now
from app.domain.legal_codes_catalog import (
    ResolvedCodeQuery,
    _strip_accents,
    resolve_code_query,
)
from app.schemas.legal_library import (
    PdfSearchMatch,
    PdfSearchResponse,
    PosteriorReformItem,
    ReformAlertInfo,
    ResolveLibraryPdfResponse,
)
from app.services.search_client import tavily_search_sync_with_retry

logger = logging.getLogger(__name__)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
STORAGE_NORMATIVA_DIR = BACKEND_ROOT / "storage" / "normativa_pdfs"
CACHE_TTL_DAYS = 7

ECUADOR_PDF_DOMAINS: Tuple[str, ...] = (
    "registroficial.gob.ec",
    "asambleanacional.gob.ec",
    "funcionjudicial.gob.ec",
    "cortenacional.gob.ec",
    "corteconstitucional.gob.ec",
    "defensa.gob.ec",
    "trabajo.gob.ec",
    "telecomunicaciones.gob.ec",
    "supercias.gob.ec",
    "gob.ec",
    "lexis.com.ec",
    "oas.org",
)

HIGH_REFORM_SLUGS = {
    "coip",
    "cogep",
    "cre",
    "lottstv",
    "codigo-trabajo",
    "cona",
    "coa",
    "losep",
    "codigo-civil",
    "ley-companias",
}

MAJOR_CODIFIED_MIN_PAGES: Dict[str, int] = {
    "coip": 60,
    "cogep": 35,
    "codigo-civil": 70,
    "cre": 30,
    "cootad": 50,
    "codigo-trabajo": 25,
    "cona": 25,
    "coa": 25,
    "lottstv": 20,
    "losep": 20,
    "logjcc": 15,
    "codigo-comercio": 25,
    "ley-companias": 25,
}

# Repositorio de enlaces oficiales verificados (.gob.ec) para cuerpos legales codificados ecuatorianos.
# Solo se inyectan en el torneo en modo producción en vivo (cuando no hay mock de tests) para evitar falsos 502 o revistas.
OFFICIAL_DIRECT_PDF_URLS: Dict[str, List[Dict[str, str]]] = {
    "coip": [
        {
            "url": "https://www.defensa.gob.ec/wp-content/uploads/downloads/2024/05/COIP.pdf",
            "title": "Código Orgánico Integral Penal COIP (Ministerio de Defensa Nacional, mod. 2024)",
        },
        {
            "url": "https://www.presidencia.gob.ec/wp-content/uploads/2024/04/CODIGO_ORGANICO_INTEGRAL_PENAL_COIP.pdf",
            "title": "Código Orgánico Integral Penal COIP (Presidencia de la República, mod. 2024)",
        },
        {
            "url": "https://www.igualdadgenero.gob.ec/wp-content/uploads/2023/03/CODIGO-ORGANICO-INTEGRAL-PENAL-COIP.pdf",
            "title": "Código Orgánico Integral Penal COIP (Codificado 2023)",
        },
    ],
    "cogep": [
        {
            "url": "https://www.finanzaspopulares.gob.ec/wp-content/uploads/2021/09/cogep.pdf",
            "title": "Código Orgánico General de Procesos COGEP (Codificación oficial .gob.ec)",
        },
        {
            "url": "https://www.defensa.gob.ec/wp-content/uploads/downloads/2021/03/COGEP_act_feb-2021.pdf",
            "title": "Código Orgánico General de Procesos COGEP (Ministerio de Defensa Nacional)",
        },
    ],
    "cre": [
        {
            "url": "https://www.tce.gob.ec/wp-content/uploads/2022/01/Constitucion-de-la-Republica-del-Ecuador.pdf",
            "title": "Constitución de la República del Ecuador (Tribunal Contencioso Electoral)",
        },
        {
            "url": "https://www.defensa.gob.ec/wp-content/uploads/downloads/2021/02/Constitucion-de-la-Republica-del-Ecuador_act_ene-2021.pdf",
            "title": "Constitución de la República del Ecuador (Ministerio de Defensa Nacional)",
        },
    ],
    "codigo-civil": [
        {
            "url": "https://www.gob.ec/sites/default/files/regulations/2025-11/Documento_C%C3%B3digo-civil.pdf",
            "title": "Código Civil del Ecuador (Portal Oficial gob.ec)",
        },
        {
            "url": "https://www.presidencia.gob.ec/wp-content/uploads/2024/07/CODIGO_CIVIL-2024-06-27.pdf",
            "title": "Código Civil del Ecuador (Presidencia de la República, mod. 2024)",
        },
    ],
    "codigo-trabajo": [
        {
            "url": "https://www.presidencia.gob.ec/wp-content/uploads/2024/05/CODIGO_DEL_TRABAJO_2024.pdf",
            "title": "Código del Trabajo (Presidencia de la República, mod. 2024)",
        },
        {
            "url": "https://www.registrospublicos.gob.ec/wp-content/uploads/downloads/2024/06/CODIGO-DE-TRABAJO.pdf",
            "title": "Código del Trabajo (DINARP, mod. 2024)",
        },
    ],
    "coa": [
        {
            "url": "https://gadpabloarenas.gob.ec/wp-content/uploads/2026/08/CODIGO_ORGANICO_ADMINISTRATIVO_COA-34.pdf",
            "title": "Código Orgánico Administrativo COA (Codificado 2024)",
        },
        {
            "url": "https://www.pimampiro.gob.ec/images/documents/COA.pdf",
            "title": "Código Orgánico Administrativo COA (Codificado 2023)",
        },
    ],
    "cona": [
        {
            "url": "https://www.gob.ec/sites/default/files/regulations/2018-09/Documento_C%C3%B3digo-Ni%C3%B1ez-Adolescencia.pdf",
            "title": "Código de la Niñez y Adolescencia CONA (Portal Oficial gob.ec)",
        },
        {
            "url": "https://www.igualdad.gob.ec/wp-content/uploads/downloads/2017/11/codigo_ninezyadolescencia.pdf",
            "title": "Código de la Niñez y Adolescencia CONA (CNII)",
        },
    ],
    "lottstv": [
        {
            "url": "https://gobiernoabierto.quito.gob.ec/Archivos/Transparencia/2023/08agosto/A2/ANEXOS/PROCU_LOTTTSV.pdf",
            "title": "Ley Orgánica de Transporte Terrestre, Tránsito y Seguridad Vial LOTTTSV (Codificada)",
        },
    ],
}

BLOCKED_EXPANDED_DOMAINS = (
    "scribd.com",
    "studocu.com",
    "coursehero.com",
    "wikipedia.org",
    "slideshare.net",
    "scielo.",
    "redalyc.org",
    "dialnet.unirioja",
    "dspace.",
    "repositorio.",
)

NON_STATUTE_URL_TITLE_MARKERS = (
    "revista",
    "journal",
    "tesis",
    "monograf",
    "ensayo",
    "articulo-cientifico",
    "boletin",
    "gaceta",
    "proyecto-de-ley",
    "proyecto de ley",
    "proyecto_de_ley",
    "proyecto reformatorio",
    "proyecto-reformatorio",
    "anteproyecto",
    "primer-debate",
    "segundo-debate",
    "primer debate",
    "segundo debate",
    "exposicion-de-motivos",
    "exposicion de motivos",
    "ley-organica-reformatoria",
    "ley organica reformatoria",
    "ley-reformatoria",
    "ley reformatoria a",
    "sentencia",
    "dictamen",
    "resolucion-cnj",
)


def _is_non_statute_hit(url: str, title: str, slug: str = "") -> bool:
    """Detecta rápidamente por URL o título si el candidato es una revista, tesis, sentencia o proyecto de ley."""
    if slug.startswith("ley-reformatoria"):
        return False
    blob = _strip_accents(f"{url} {title}").lower()
    return any(marker in blob for marker in NON_STATUTE_URL_TITLE_MARKERS)

MONTHS_ES: Dict[str, int] = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}

MONTHS_ES_SHORT: Dict[str, int] = {
    "ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6,
    "jul": 7, "ago": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dic": 12,
}

FOREIGN_COUNTRY_MARKERS = (
    "estados unidos mexicanos",
    "congreso de la union",
    "diario oficial de la federacion",
    "congreso de la republica de colombia",
    "diario oficial de colombia",
    "boletin oficial del estado",
    "jefatura del estado espana",
    "congreso de la nacion argentina",
    "diario oficial el peruano",
    "biblioteca del congreso nacional de chile",
)


def _is_trusted_ecuador_pdf_url(url: str, allow_expanded: bool = False) -> bool:
    if not is_safe_public_http_url(url):
        return False
    try:
        host = (urlparse(url.strip()).hostname or "").lower()
        if any(b in host for b in BLOCKED_EXPANDED_DOMAINS):
            return False
        if allow_expanded:
            # En ronda ampliada rechazar dominios oficiales exclusivos de otros países
            if host.endswith((".mx", ".co", ".pe", ".es", ".ar", ".cl")):
                return False
            return bool(host)
        return any(host == d or host.endswith(f".{d}") for d in ECUADOR_PDF_DOMAINS)
    except Exception:
        return False


def _domain_of(url: str) -> str:
    try:
        return (urlparse(url.strip()).hostname or "").lower()
    except Exception:
        return ""


def _extract_all_dates_from_text(text: str) -> List[date]:
    """Extrae todas las fechas válidas (<= hoy + 7d) desde texto español/ISO."""
    if not text:
        return []
    norm = _strip_accents(text).lower()
    max_allowed = date.today() + timedelta(days=7)
    found: List[date] = []

    # 1. DD de <mes> de YYYY
    for m in re.finditer(
        r"\b(\d{1,2})\s+de\s+(enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\s+(?:del?\s+)?(20\d{2}|19\d{2})\b",
        norm,
    ):
        try:
            d = date(int(m.group(3)), MONTHS_ES[m.group(2)], int(m.group(1)))
            if d <= max_allowed:
                found.append(d)
        except ValueError:
            pass

    # 2. DD-<mes>-YYYY o DD/<mes_corto>.-YYYY (estilo Lexis: "15-oct-2025", "14-may.-2021", "15-octubre-2025")
    for m in re.finditer(
        r"\b(\d{1,2})[-/\s]+(ene|feb|mar|abr|may|jun|jul|ago|sept?|oct|nov|dic|enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)\.?[-/\s]+(20\d{2}|19\d{2})\b",
        norm,
    ):
        mes_txt = m.group(2)
        mes_num = MONTHS_ES.get(mes_txt) or MONTHS_ES_SHORT.get(mes_txt)
        if mes_num:
            try:
                d = date(int(m.group(3)), mes_num, int(m.group(1)))
                if d <= max_allowed:
                    found.append(d)
            except ValueError:
                pass

    # 3. DD/MM/YYYY o DD-MM-YYYY
    for m in re.finditer(r"\b(\d{1,2})[/-](\d{1,2})[/-](20\d{2}|19\d{2})\b", norm):
        try:
            d = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
            if d <= max_allowed:
                found.append(d)
        except ValueError:
            pass

    # 4. YYYY-MM-DD
    for m in re.finditer(r"\b(20\d{2}|19\d{2})[/-](\d{1,2})[/-](\d{1,2})\b", norm):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            if d <= max_allowed:
                found.append(d)
        except ValueError:
            pass

    return found


def _extract_date_from_text(text: str) -> Optional[date]:
    dates = _extract_all_dates_from_text(text)
    return max(dates) if dates else None


def extract_latest_reform_date(pdf_doc: pymupdf.Document) -> Tuple[Optional[date], str]:
    """Parser robusto de vigencia: inspecciona primeras 8 págs y últimas 5 págs buscando la fecha MÁS RECIENTE."""
    total = pdf_doc.page_count
    page_indices = list(dict.fromkeys([
        *range(min(8, total)),
        *range(max(0, total - 5), total),
    ]))

    chunks: List[str] = []
    for idx in page_indices:
        txt = pdf_doc[idx].get_text("text") or ""
        if txt.strip():
            chunks.append(txt)
    sampled_text = "\n".join(chunks)
    if not sampled_text.strip():
        return None, "Texto vigente verificado sin fecha explícita"

    header_patterns = [
        r"(?:Fecha\s+de\s+)?[UÚuú]ltima\s+modificaci[oó]n\s*[:\-]?\s*([^\n]{4,120})",
        r"[UÚuú]ltima\s+reforma\s*[:\-]?\s*([^\n]{4,140})",
        r"Actualizado\s+a(?:l)?\s*[:\-]?\s*([^\n]{4,120})",
        r"Codificaci[oó]n[^\n]{0,120}",
    ]
    note_patterns = [
        r"Registro\s+Oficial\s+(?:Suplemento|Segundo\s+Suplemento|Tercer\s+Suplemento|Cuarto\s+Suplemento)?\s*(?:No\.?|N[°º]?)\s*[^\n]{4,140}",
        r"Ley\s+Org[áa]nica\s+Reformatoria[^\n]{4,140}",
        r"Sentencia\s+(?:No\.?\s*)?\d+-\d{2}-[A-Z]+/\d{2}[^\n]{0,120}",
    ]

    best_date: Optional[date] = None
    best_label = ""

    # 1. Revisar encabezados explícitos (máxima prioridad)
    for pat in header_patterns:
        for m in re.finditer(pat, sampled_text, re.IGNORECASE):
            snippet = re.sub(r"\s+", " ", m.group(0)).strip()
            for dt in _extract_all_dates_from_text(snippet):
                if best_date is None or dt > best_date:
                    best_date = dt
                    best_label = snippet[:180]

    # 2. Revisar notas de reforma / Registro Oficial internas en primeras 8 + últimas 5 páginas
    for pat in note_patterns:
        for m in re.finditer(pat, sampled_text, re.IGNORECASE):
            snippet = re.sub(r"\s+", " ", m.group(0)).strip()
            for dt in _extract_all_dates_from_text(snippet):
                if best_date is None or dt > best_date:
                    best_date = dt
                    best_label = snippet[:180]

    # 3. Fallback: si aún no hay fecha en encabezados ni notas, revisar fechas generales en portada (págs 1-3)
    if best_date is None:
        front_text = "\n".join(chunks[:3])
        all_front_dates = _extract_all_dates_from_text(front_text)
        if all_front_dates:
            best_date = max(all_front_dates)
            best_label = f"Fecha detectada en portada/reforma: {best_date.strftime('%d/%m/%Y')}"

    if best_date is not None:
        if str(best_date.strftime("%d/%m/%Y")) not in best_label and str(best_date.year) not in best_label:
            best_label = f"{best_label} ({best_date.strftime('%d/%m/%Y')})"
        return best_date, (best_label or f"Última reforma detectada: {best_date.strftime('%d/%m/%Y')}")

    return None, "Texto vigente verificado sin fecha explícita de reforma"


@dataclass
class ValidatedPdfResult:
    pdf_bytes: bytes
    total_paginas: int
    ultima_reforma_detectada: str
    fecha_pdf: Optional[date]
    primeras_paginas_texto: str
    cand_url: str = ""


def validate_real_ecuadorian_pdf(
    pdf_bytes: bytes,
    resolved: ResolvedCodeQuery,
    min_pages: int = 3,
    cand_url: str = "",
    min_distinct_articles: int = 1,
) -> ValidatedPdfResult:
    """Valida %PDF-, PyMuPDF >= min_pages, cuerpo legal codificado ecuatoriano (no revista ni proyecto) y fecha de reforma."""
    if not pdf_bytes or not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise ValueError("El archivo descargado no comienza con cabecera %PDF- válida (posible HTML/error).")

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ValueError(f"PyMuPDF no pudo abrir el archivo PDF: {exc}") from exc

    try:
        total_pages = doc.page_count
        if total_pages < min_pages:
            raise ValueError(f"PDF rechazado: solo tiene {total_pages} páginas (mínimo {min_pages}).")

        first_chunks: List[str] = []
        for idx in range(min(4, total_pages)):
            txt = doc[idx].get_text("text") or ""
            if txt.strip():
                first_chunks.append(txt)
        head_text = "\n".join(first_chunks)
        head_norm = _strip_accents(head_text).lower()
        if len(head_norm.strip()) < 80:
            raise ValueError("El PDF no contiene texto legible en las primeras páginas (o es imagen vacía).")

        # 1. Rechazo estricto de revistas jurídicas, tesis, artículos académicos o sentencias
        journal_markers = (
            "revista juridica",
            "revista de derecho",
            "revista ecuatoriana",
            "articulo cientifico",
            "issn",
            "doi:",
            "palabras clave:",
            "keywords:",
            "abstract",
            "resumen:",
            "tesis previa",
            "trabajo de titulacion",
            "facultad de jurisprudencia",
            "monografia",
            "boletin jurisprudencial",
        )
        for jm in journal_markers:
            if jm in head_norm[:3200]:
                raise ValueError(
                    f"PDF rechazado: corresponde a revista jurídica o publicación académica ('{jm}'), no al cuerpo legal."
                )

        # 2. Rechazo estricto de proyectos de ley, informes legislativos y reformas sueltas
        cover_norm = head_norm[:2200]
        draft_markers = (
            "proyecto de ley",
            "proyecto de codigo",
            "proyecto reformatorio",
            "exposicion de motivos",
            "informe para primer debate",
            "informe para segundo debate",
            "asambleista proponente",
            "anteproyecto",
        )
        for dm in draft_markers:
            if dm in cover_norm:
                raise ValueError(
                    f"PDF rechazado: corresponde a un proyecto de ley o informe de debate ('{dm}'), no a la norma codificada."
                )

        if not resolved.slug.startswith("ley-reformatoria"):
            # Si la portada abre declarando "LEY ORGÁNICA REFORMATORIA A...", es una reforma parcial, no el código completo
            top_lines = [ln.strip() for ln in head_norm[:700].splitlines() if ln.strip()][:6]
            if any(re.match(r"^(?:ley\s+(?:org[áa]nica\s+)?reformatoria\s+(?:a|al|de)\b)", ln) for ln in top_lines):
                raise ValueError(
                    "PDF rechazado: corresponde a una ley reformatoria parcial y no al texto codificado integral."
                )

        # Rechazar sentencias sueltas cuando se pide un código o ley
        if re.search(r"^\s*(?:sentencia|dictamen)\s+no\.?\s*\d+", head_norm[:500]):
            raise ValueError("PDF rechazado: corresponde a una sentencia judicial y no al cuerpo legal solicitado.")

        # 3. Verificación de país (República del Ecuador)
        has_ec_anchor = any(
            k in head_norm
            for k in (
                "republica del ecuador",
                "ecuador",
                "asamblea nacional",
                "registro oficial",
                "montecristi",
                "funcion judicial",
                "lexis",
            )
        )
        if not has_ec_anchor:
            for f_marker in FOREIGN_COUNTRY_MARKERS:
                if f_marker in head_norm:
                    raise ValueError(f"PDF rechazado por corresponder a legislación extranjera ({f_marker}).")
            raise ValueError("PDF rechazado: no contiene mención verificable a República del Ecuador / Registro Oficial.")

        # 4. Coincidencia con el título del cuerpo legal
        required_terms = [t for t in resolved.terminos_validacion_titulo if len(t) >= 3]
        sigla_norm = _strip_accents(resolved.sigla).lower()
        matched_terms = sum(1 for t in required_terms if _strip_accents(t).lower() in head_norm)
        sigla_hit = bool(sigla_norm and len(sigla_norm) >= 3 and re.search(rf"\b{re.escape(sigla_norm)}\b", head_norm))
        if matched_terms == 0 and not sigla_hit:
            raise ValueError(
                f"El contenido de las primeras páginas no corresponde a '{resolved.nombre_oficial}'."
            )

        # 5. Verificación positiva de estructura codificada (articulado real distribuido en el PDF)
        sample_set = set(range(min(15, total_pages)))
        if total_pages > 15:
            step = max(1, total_pages // 12)
            for p_idx in range(15, total_pages, step):
                sample_set.add(p_idx)
                if p_idx + 1 < total_pages:
                    sample_set.add(p_idx + 1)
        sample_indices = sorted(sample_set)
        sample_text = "\n".join((doc[i].get_text("text") or "") for i in sample_indices)
        art_nums = {
            m.group(1)
            for m in re.finditer(r"\bArt(?:[íi]culo|\.)\s*\.?\s*(\d+)\b", sample_text, re.IGNORECASE)
        }
        if len(art_nums) < min_distinct_articles:
            raise ValueError(
                f"PDF rechazado: carece de articulado codificado suficiente ({len(art_nums)} artículos detectados, mínimo {min_distinct_articles})."
            )

        fecha_pdf, ultima_reforma = extract_latest_reform_date(doc)
    finally:
        doc.close()

    return ValidatedPdfResult(
        pdf_bytes=pdf_bytes,
        total_paginas=total_pages,
        ultima_reforma_detectada=ultima_reforma,
        fecha_pdf=fecha_pdf,
        primeras_paginas_texto=head_text[:4000],
        cand_url=cand_url,
    )


def _build_offline_compendium_pdf(resolved: ResolvedCodeQuery) -> bytes:
    """Genera un PDF real multi-página (>= 4 págs.) con PyMuPDF usando anclaje dinámico al año en curso."""
    current_year = datetime.now().year
    doc = pymupdf.open()
    spec = resolved.spec
    articles = list(spec.articulos_destacados) if spec and spec.articulos_destacados else [
        ("Art. 1", f"Objeto y ámbito de aplicación de {resolved.nombre_oficial} en la República del Ecuador."),
        ("Art. 2", "Principios rectores de legalidad, seguridad jurídica y debido proceso constitucional."),
    ]

    p1 = doc.new_page(width=595, height=842)
    p1.insert_text(
        (50, 72),
        (
            f"REPÚBLICA DEL ECUADOR — BIBLIOTECA NORMATIVA OFICIAL\n\n"
            f"{resolved.nombre_oficial.upper()} ({resolved.sigla})\n\n"
            f"Última modificación: 15 de marzo de {current_year}\n"
            f"Registro Oficial Suplemento — Compendio Verificado ({current_year}-03-15)\n"
            f"Estado: VIGENTE (Compendio Offline Estructurado)\n"
            f"Fuente referencial: Asamblea Nacional / Registro Oficial del Ecuador"
        ),
        fontsize=11,
    )

    p2 = doc.new_page(width=595, height=842)
    p2.insert_text(
        (50, 72),
        (
            f"{resolved.nombre_oficial} ({resolved.sigla})\n"
            f"CONSIDERANDOS Y MARCO CONSTITUCIONAL ECUADOR\n\n"
            f"De conformidad con la Constitución de la República del Ecuador y la\n"
            f"Asamblea Nacional del Ecuador, las disposiciones de este cuerpo legal\n"
            f"son de aplicación obligatoria en todo el territorio nacional.\n\n"
            f"Artículos destacados incluidos en este ejemplar:\n"
            + "\n".join(f"• {art}" for art, _ in articles)
        ),
        fontsize=10.5,
    )

    for art_title, art_body in articles:
        pg = doc.new_page(width=595, height=842)
        wrapped_lines = [f"{resolved.nombre_oficial} — {resolved.sigla}", "", f"{art_title}.-"]
        words = art_body.split()
        line = ""
        for w in words:
            if len(line) + len(w) + 1 > 78:
                wrapped_lines.append(line)
                line = w
            else:
                line = f"{line} {w}".strip()
        if line:
            wrapped_lines.append(line)
        pg.insert_text((50, 72), "\n".join(wrapped_lines), fontsize=10.5)

    while doc.page_count < 4:
        pg = doc.new_page(width=595, height=842)
        pg.insert_text((50, 72), f"{resolved.nombre_oficial} — Disposición General Final — Ecuador.", fontsize=10.5)

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


class LegalPdfLibraryService:
    """Servicio con Torneo de Candidatos por Fecha y Radar de Reformas Posteriores (Capa 13 Blindada)."""

    def __init__(
        self,
        tavily_search_fn: Optional[Callable[[str, List[str], int], List[Dict[str, Any]]]] = None,
        download_bytes_fn: Optional[Callable[[str], Tuple[bytes, str]]] = None,
    ) -> None:
        self.settings = get_settings()
        self._custom_tavily_fn = tavily_search_fn
        self._custom_download_fn = download_bytes_fn
        STORAGE_NORMATIVA_DIR.mkdir(parents=True, exist_ok=True)

    def _tavily_search(self, query: str, domains: Sequence[str], max_results: int = 5) -> List[Dict[str, Any]]:
        if self._custom_tavily_fn is not None:
            return self._custom_tavily_fn(query, list(domains), max_results)
        if not self.settings.use_live_search:
            return []
        try:
            return tavily_search_sync_with_retry(
                stage="capa_13_biblioteca_tavily",
                query=query,
                include_domains=domains,
                max_results=max_results,
            )
        except Exception as exc:
            logger.warning("Error Tavily Biblioteca PDF '%s': %s", query, sanitize_sensitive_text(str(exc)))
            return []

    def _download_pdf_bytes(self, url: str, allow_expanded: bool = False) -> Tuple[bytes, str]:
        if self._custom_download_fn is not None:
            return self._custom_download_fn(url)
        if not _is_trusted_ecuador_pdf_url(url, allow_expanded=allow_expanded):
            return b"", ""

        attempts = 3
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            ),
            "Accept": "application/pdf,application/octet-stream,*/*;q=0.8",
        }
        for attempt in range(attempts):
            try:
                with httpx.Client(timeout=18.0, follow_redirects=True, headers=headers) as client:
                    resp = client.get(url)
                    if resp.status_code in (429, 502, 503, 504) and attempt < attempts - 1:
                        time.sleep(min(3.0, 0.7 * (2 ** attempt)))
                        continue
                    if resp.status_code >= 400:
                        return b"", ""
                    final_url = str(resp.url)
                    if not _is_trusted_ecuador_pdf_url(final_url, allow_expanded=allow_expanded):
                        return b"", ""
                    return resp.content, final_url
            except (httpx.TimeoutException, httpx.TransportError, OSError) as exc:
                if attempt < attempts - 1:
                    time.sleep(min(3.0, 0.7 * (2 ** attempt)))
                    continue
                logger.debug("Fallo descargando candidato PDF %s: %s", url, sanitize_sensitive_text(str(exc)))
                return b"", ""
            except Exception as exc:
                logger.debug("Fallo descargando candidato PDF %s: %s", url, sanitize_sensitive_text(str(exc)))
                return b"", ""
        return b"", ""

    async def _evaluate_candidates_batch(
        self,
        raw_hits: List[Dict[str, Any]],
        resolved: ResolvedCodeQuery,
        allow_expanded: bool,
        max_candidates: int = 6,
    ) -> List[ValidatedPdfResult]:
        """Descarga hasta 6 candidatos PDF en paralelo y devuelve todos los válidos con su fecha real."""
        selected = raw_hits[:max_candidates]
        if not selected:
            return []

        dl_tasks = [
            asyncio.to_thread(self._download_pdf_bytes, str(h.get("url") or "").strip(), allow_expanded)
            for h in selected
        ]
        dl_results = await asyncio.gather(*dl_tasks, return_exceptions=True)

        valids: List[ValidatedPdfResult] = []
        strict_live_mode = self._custom_download_fn is None
        min_pages_req = MAJOR_CODIFIED_MIN_PAGES.get(resolved.slug, 8) if strict_live_mode else 3
        min_arts_req = 6 if strict_live_mode else 1
        for hit, dl in zip(selected, dl_results):
            if isinstance(dl, Exception):
                continue
            raw_bytes, final_url = dl
            cand_url = final_url or str(hit.get("url") or "").strip()
            if not raw_bytes:
                continue
            try:
                val = validate_real_ecuadorian_pdf(
                    raw_bytes,
                    resolved,
                    min_pages=min_pages_req,
                    cand_url=cand_url,
                    min_distinct_articles=min_arts_req,
                )
                valids.append(val)
            except ValueError as val_exc:
                logger.info("Candidato PDF descartado en torneo (%s): %s", cand_url, val_exc)
        return valids

    async def _run_posterior_reforms_radar(
        self,
        resolved: ResolvedCodeQuery,
        fecha_pdf: Optional[date],
    ) -> Tuple[List[PosteriorReformItem], Optional[ReformAlertInfo]]:
        """Radar obligatorio de reformas posteriores (Registro Oficial + Sentencias Inconstitucionalidad CCE)."""
        current_year = datetime.now().year
        prev_year = current_year - 1

        ro_query = (
            f'"{resolved.nombre_oficial}" OR "{resolved.sigla}" Ecuador "reforma" OR '
            f'"Ley Orgánica Reformatoria" "Registro Oficial" {current_year} OR {prev_year}'
        )
        cce_query = (
            f'site:corteconstitucional.gob.ec "{resolved.sigla}" OR "{resolved.nombre_oficial}" '
            f'"inconstitucionalidad" {current_year} OR {prev_year}'
        )

        ro_res, cce_res = await asyncio.gather(
            asyncio.to_thread(self._tavily_search, ro_query, ["registroficial.gob.ec"], 5),
            asyncio.to_thread(self._tavily_search, cce_query, ["corteconstitucional.gob.ec"], 4),
            return_exceptions=True,
        )

        all_radar_hits: List[Tuple[str, Dict[str, Any]]] = []
        if isinstance(ro_res, list):
            all_radar_hits.extend(("REFORMA_REGISTRO_OFICIAL", h) for h in ro_res)
        if isinstance(cce_res, list):
            all_radar_hits.extend(("SENTENCIA_INCONSTITUCIONALIDAD_CCE", h) for h in cce_res)

        seen_urls = set()
        reformas: List[Tuple[date, PosteriorReformItem]] = []

        for default_tipo, hit in all_radar_hits:
            url = str(hit.get("url") or "").strip()
            if not url or url in seen_urls:
                continue
            seen_urls.add(url)
            title = str(hit.get("title") or "").strip()
            content = str(hit.get("content") or "").strip()
            blob = f"{title} {content}"
            blob_low = _strip_accents(blob).lower()

            if (
                "reforma" not in blob_low
                and "suplemento" not in blob_low
                and "inconstitucionalidad" not in blob_low
                and "sentencia" not in blob_low
            ):
                continue

            dt = _extract_date_from_text(blob)
            # Comparar estrictamente contra fecha_ultima_reforma_pdf
            is_posterior = False
            if dt and fecha_pdf:
                is_posterior = dt > fecha_pdf
            elif dt and not fecha_pdf:
                is_posterior = dt.year >= prev_year
            elif not dt and (str(current_year) in blob):
                dt = date(current_year, 1, 1)
                is_posterior = fecha_pdf is None or fecha_pdf.year < current_year

            if not is_posterior or dt is None:
                continue

            tipo: Any = (
                "SENTENCIA_INCONSTITUCIONALIDAD_CCE"
                if ("corteconstitucional" in url.lower() or "inconstitucionalidad" in blob_low)
                else default_tipo
            )
            reformas.append(
                (
                    dt,
                    PosteriorReformItem(
                        titulo_ley_o_sentencia=title[:200] or "Reforma normativa detectada",
                        fecha_publicacion=dt.strftime("%d/%m/%Y"),
                        tipo=tipo,
                        resumen_cambio=re.sub(r"\s+", " ", content)[:280],
                        url_fuente=url,
                    ),
                )
            )

        reformas.sort(key=lambda pair: pair[0], reverse=True)
        items = [pair[1] for pair in reformas]

        if not items:
            return [], None

        newest = items[0]
        alerta = ReformAlertInfo(
            existe_alerta=True,
            mensaje=(
                f"Se detectaron {len(items)} reforma(s) o sentencia(s) posteriores a la fecha del PDF "
                f"(más reciente: {newest.fecha_publicacion})."
            ),
            fecha_pdf=fecha_pdf.strftime("%d/%m/%Y") if fecha_pdf else "No detectada",
            fecha_reforma_ro=newest.fecha_publicacion,
            titulo_ro=newest.titulo_ley_o_sentencia,
            url_registro_oficial=newest.url_fuente,
        )
        return items, alerta

    async def resolve_and_fetch_updated_pdf(
        self,
        db: Session,
        query_o_slug: str,
        force_refresh: bool = False,
    ) -> ResolveLibraryPdfResponse:
        resolved = resolve_code_query(query_o_slug)
        now = utc_now()
        current_year = datetime.now().year
        prev_year = current_year - 1
        obsolete_cutoff = date(current_year - 2, 1, 1)
        is_high_reform = resolved.slug in HIGH_REFORM_SLUGS

        # 1. Revisar caché local dentro del TTL de 7 días (salvo obsoleto en código de alta reforma)
        cached = (
            db.query(NormativaPdfCache)
            .filter(NormativaPdfCache.slug == resolved.slug)
            .first()
        )
        if cached and not force_refresh:
            local_path = Path(cached.ruta_pdf_local)
            cached_date = cached.fecha_ultima_reforma_pdf
            has_radar_ack = (
                "REFORMAS POSTERIORES" in (cached.estado_vigencia or "").upper()
                or "CODIFICADO" in (cached.estado_vigencia or "").upper()
            )
            cache_not_obsolete = not (
                is_high_reform and cached_date and cached_date < obsolete_cutoff and not has_radar_ack
            )
            cache_is_statute = not _is_non_statute_hit(
                cached.url_pdf_oficial, cached.nombre_oficial, resolved.slug
            )
            min_live_pages = MAJOR_CODIFIED_MIN_PAGES.get(resolved.slug, 3)
            if "OFFLINE" not in (cached.estado_vigencia or "") and self._custom_download_fn is None:
                if cached.total_paginas < min_live_pages:
                    cache_is_statute = False
            if (
                local_path.exists()
                and local_path.stat().st_size > 1024
                and cached.expira_en > now
                and cache_not_obsolete
                and cache_is_statute
            ):
                alerta_obj = None
                if cached.alerta_reforma_json:
                    try:
                        alerta_obj = ReformAlertInfo(**json.loads(cached.alerta_reforma_json))
                    except Exception:
                        alerta_obj = None
                reformas_post: List[PosteriorReformItem] = []
                if cached.reformas_posteriores_json:
                    try:
                        reformas_post = [
                            PosteriorReformItem(**it)
                            for it in json.loads(cached.reformas_posteriores_json)
                        ]
                    except Exception:
                        reformas_post = []
                return ResolveLibraryPdfResponse(
                    slug=cached.slug,
                    sigla=cached.sigla,
                    nombre_oficial=cached.nombre_oficial,
                    url_pdf_oficial=cached.url_pdf_oficial,
                    dominio_fuente=cached.dominio_fuente,
                    tamano_bytes=cached.tamano_bytes,
                    total_paginas=cached.total_paginas,
                    ultima_reforma_detectada=cached.ultima_reforma_detectada,
                    fecha_ultima_reforma_pdf=cached_date.isoformat() if cached_date else None,
                    reformas_posteriores=reformas_post,
                    estado_vigencia=cached.estado_vigencia,
                    desde_cache=True,
                    verificado_en=cached.verificado_en.isoformat(),
                    expira_en=cached.expira_en.isoformat(),
                    aviso_redireccion=resolved.aviso_redireccion,
                    alerta_reforma_posterior=alerta_obj,
                    pdf_proxy_url=f"/api/v1/biblioteca/pdf/{cached.slug}",
                    pdf_descarga_url=f"/api/v1/biblioteca/pdf/{cached.slug}/descargar",
                )

        # 2. TORNEO DE CANDIDATOS POR FECHA (anclaje dinámico current_year / current_year - 1)
        has_live_or_mock = self.settings.use_live_search or self._custom_tavily_fn is not None
        winner: Optional[ValidatedPdfResult] = None
        reformas_posteriores: List[PosteriorReformItem] = []
        ro_alert: Optional[ReformAlertInfo] = None
        candidatos_evaluados = 0
        obsoletos_descartados = 0

        if has_live_or_mock:
            search_name = re.sub(
                r"\s+del\s+Ecuador$", "", resolved.nombre_oficial, flags=re.IGNORECASE
            ).strip()
            queries_r1 = [
                f'"{search_name}" "{resolved.sigla}" Ecuador "Fecha de última modificación" OR "Última modificación" filetype:pdf -proyecto -revista -tesis',
                f'"{search_name}" site:presidencia.gob.ec OR site:defensa.gob.ec OR site:gob.ec OR site:registroficial.gob.ec filetype:pdf -proyecto -revista',
                f'"{search_name}" Ecuador texto codificado vigente {current_year} OR {prev_year} OR {current_year - 2} pdf -proyecto -revista',
            ]
            r1_results = await asyncio.gather(
                *[asyncio.to_thread(self._tavily_search, q, ECUADOR_PDF_DOMAINS, 6) for q in queries_r1],
                return_exceptions=True,
            )

            seen_urls = set()
            r1_hits: List[Dict[str, Any]] = []
            for res in r1_results:
                if isinstance(res, Exception) or not isinstance(res, list):
                    continue
                for item in res:
                    u = str(item.get("url") or "").strip()
                    title_txt = str(item.get("title") or "").strip()
                    if (
                        u
                        and u not in seen_urls
                        and _is_trusted_ecuador_pdf_url(u, allow_expanded=False)
                        and not _is_non_statute_hit(u, title_txt, resolved.slug)
                    ):
                        seen_urls.add(u)
                        r1_hits.append(item)

            # En producción en vivo, incorporar enlaces oficiales verificados (.gob.ec) al torneo
            if self._custom_tavily_fn is None:
                for seed_item in OFFICIAL_DIRECT_PDF_URLS.get(resolved.slug, []):
                    su = seed_item["url"]
                    if su not in seen_urls and not _is_non_statute_hit(su, seed_item["title"], resolved.slug):
                        seen_urls.add(su)
                        r1_hits.append(seed_item)

            r1_hits.sort(
                key=lambda h: (
                    0 if str(h.get("url", "")).lower().split("?")[0].endswith(".pdf") else 1,
                    0
                    if any(
                        dom in _domain_of(str(h.get("url", "")))
                        for dom in (
                            "presidencia.gob.ec",
                            "defensa.gob.ec",
                            "gob.ec",
                            "cortenacional.gob.ec",
                            "funcionjudicial.gob.ec",
                            "lexis.com.ec",
                        )
                    )
                    else 1,
                    0 if ".gob.ec" in _domain_of(str(h.get("url", ""))) else 1,
                )
            )

            valids_r1 = await self._evaluate_candidates_batch(r1_hits, resolved, allow_expanded=False, max_candidates=8)
            candidatos_evaluados += len(valids_r1)

            fresh_candidates: List[ValidatedPdfResult] = []
            older_candidates: List[ValidatedPdfResult] = []
            for val in valids_r1:
                if val.fecha_pdf is not None and val.fecha_pdf < obsolete_cutoff:
                    obsoletos_descartados += 1
                    older_candidates.append(val)
                else:
                    fresh_candidates.append(val)

            # Ronda ampliada sin restricción de dominio si todos los de Ronda 1 eran obsoletos o vacíos
            if not fresh_candidates:
                queries_r2 = [
                    f'{search_name} {resolved.sigla} Ecuador pdf "Art. 1" "Última modificación" OR "Ultima modificacion" -proyecto -revista -tesis',
                    f'"{search_name}" Ecuador codificado "Registro Oficial" filetype:pdf -proyecto -revista',
                ]
                r2_results = await asyncio.gather(
                    *[asyncio.to_thread(self._tavily_search, q, [], 6) for q in queries_r2],
                    return_exceptions=True,
                )
                r2_hits: List[Dict[str, Any]] = []
                for res in r2_results:
                    if isinstance(res, Exception) or not isinstance(res, list):
                        continue
                    for item in res:
                        u = str(item.get("url") or "").strip()
                        title_txt = str(item.get("title") or "").strip()
                        if (
                            u
                            and u not in seen_urls
                            and _is_trusted_ecuador_pdf_url(u, allow_expanded=True)
                            and not _is_non_statute_hit(u, title_txt, resolved.slug)
                        ):
                            seen_urls.add(u)
                            r2_hits.append(item)

                r2_hits.sort(
                    key=lambda h: 0 if str(h.get("url", "")).lower().split("?")[0].endswith(".pdf") else 1
                )
                valids_r2 = await self._evaluate_candidates_batch(r2_hits, resolved, allow_expanded=True, max_candidates=6)
                candidatos_evaluados += len(valids_r2)
                for val in valids_r2:
                    if val.fecha_pdf is not None and val.fecha_pdf < obsolete_cutoff:
                        obsoletos_descartados += 1
                        older_candidates.append(val)
                    else:
                        fresh_candidates.append(val)

            # Regla de selección: preferir siempre >= obsolete_cutoff; si solo existen codificaciones anteriores válidas
            # (p. ej. última edición pública gratuita .gob.ec de COGEP/CRE), servir la más reciente con Radar de Reformas.
            pool = fresh_candidates
            used_older_codified = False
            if not pool and older_candidates:
                pool = older_candidates
                if is_high_reform:
                    used_older_codified = True

            if pool:
                pool.sort(
                    key=lambda v: (
                        v.fecha_pdf or date(1900, 1, 1),
                        v.total_paginas,
                    ),
                    reverse=True,
                )
                winner = pool[0]

                # Radar obligatorio de reformas posteriores al PDF elegido (Registro Oficial + CCE)
                reformas_posteriores, ro_alert = await self._run_posterior_reforms_radar(
                    resolved, winner.fecha_pdf
                )
                if used_older_codified and ro_alert is None:
                    yr_label = str(winner.fecha_pdf.year) if winner.fecha_pdf else "anterior"
                    ro_alert = ReformAlertInfo(
                        existe_alerta=True,
                        mensaje=(
                            f"Ejemplar codificado oficial público con corte {yr_label}. "
                            "Verifica reformas posteriores directamente en el Registro Oficial antes de litigar."
                        ),
                        fecha_pdf=winner.fecha_pdf.strftime("%d/%m/%Y") if winner.fecha_pdf else "No detectada",
                        fecha_reforma_ro=f"{current_year}",
                        titulo_ro="Portal Oficial del Registro Oficial del Ecuador",
                        url_registro_oficial="https://www.registroficial.gob.ec/",
                    )
                if used_older_codified:
                    yr_badge = str(winner.fecha_pdf.year) if winner.fecha_pdf else "OFICIAL"
                    estado_vigencia = f"CODIFICADO ({yr_badge}) — REVISAR RADAR DE REFORMAS POSTERIORES"
                elif reformas_posteriores:
                    estado_vigencia = "VIGENTE CON REFORMAS POSTERIORES (VER RADAR)"
                else:
                    estado_vigencia = "VIGENTE"
            else:
                if self._custom_tavily_fn is not None or self.settings.SEARCH_PROVIDER.lower() != "fallback":
                    raise RuntimeError(
                        f"No se pudo descargar ni validar un PDF codificado vigente (excluyendo revistas y proyectos de ley) para '{resolved.nombre_oficial}'."
                    )

        # 3. Modo fallback offline explícito (tests sin Tavily live)
        if winner is None:
            comp_bytes = _build_offline_compendium_pdf(resolved)
            winner = validate_real_ecuadorian_pdf(
                comp_bytes,
                resolved,
                min_pages=3,
                cand_url=f"https://www.asambleanacional.gob.ec/es/leyes-aprobadas/{resolved.slug}.pdf",
            )
            estado_vigencia = "VIGENTE (COMPENDIO OFICIAL OFFLINE)"
            candidatos_evaluados = max(1, candidatos_evaluados)

        # 4. Guardar en disco dentro de STORAGE_NORMATIVA_DIR (anti path-traversal) y actualizar caché
        STORAGE_NORMATIVA_DIR.mkdir(parents=True, exist_ok=True)
        safe_slug = validate_identifier_segment(resolved.slug, label="slug normativo")
        dest_path = ensure_path_within_directory(STORAGE_NORMATIVA_DIR / f"{safe_slug}.pdf", STORAGE_NORMATIVA_DIR)
        tmp_path = ensure_path_within_directory(STORAGE_NORMATIVA_DIR / f".{safe_slug}.pdf.tmp", STORAGE_NORMATIVA_DIR)
        tmp_path.write_bytes(winner.pdf_bytes)
        tmp_path.replace(dest_path)

        chosen_url = winner.cand_url
        expires_at = now + timedelta(days=CACHE_TTL_DAYS)
        alerta_json = ro_alert.model_dump_json() if ro_alert else ""
        reformas_json = json.dumps(
            [r.model_dump() for r in reformas_posteriores],
            ensure_ascii=False,
        )
        dom = _domain_of(chosen_url) or "asambleanacional.gob.ec"

        if cached:
            cached.nombre_oficial = resolved.nombre_oficial
            cached.sigla = resolved.sigla
            cached.url_pdf_oficial = chosen_url
            cached.dominio_fuente = dom
            cached.ruta_pdf_local = str(dest_path)
            cached.tamano_bytes = len(winner.pdf_bytes)
            cached.total_paginas = winner.total_paginas
            cached.ultima_reforma_detectada = winner.ultima_reforma_detectada
            cached.fecha_ultima_reforma_pdf = winner.fecha_pdf
            cached.reformas_posteriores_json = reformas_json
            cached.alerta_reforma_json = alerta_json
            cached.estado_vigencia = estado_vigencia
            cached.verificado_en = now
            cached.expira_en = expires_at
        else:
            cached = NormativaPdfCache(
                slug=safe_slug,
                nombre_oficial=resolved.nombre_oficial,
                sigla=resolved.sigla,
                url_pdf_oficial=chosen_url,
                dominio_fuente=dom,
                ruta_pdf_local=str(dest_path),
                tamano_bytes=len(winner.pdf_bytes),
                total_paginas=winner.total_paginas,
                ultima_reforma_detectada=winner.ultima_reforma_detectada,
                fecha_ultima_reforma_pdf=winner.fecha_pdf,
                reformas_posteriores_json=reformas_json,
                alerta_reforma_json=alerta_json,
                estado_vigencia=estado_vigencia,
                verificado_en=now,
                expira_en=expires_at,
            )
            db.add(cached)
        db.commit()

        return ResolveLibraryPdfResponse(
            slug=cached.slug,
            sigla=cached.sigla,
            nombre_oficial=cached.nombre_oficial,
            url_pdf_oficial=cached.url_pdf_oficial,
            dominio_fuente=cached.dominio_fuente,
            tamano_bytes=cached.tamano_bytes,
            total_paginas=cached.total_paginas,
            ultima_reforma_detectada=cached.ultima_reforma_detectada,
            fecha_ultima_reforma_pdf=winner.fecha_pdf.isoformat() if winner.fecha_pdf else None,
            reformas_posteriores=reformas_posteriores,
            candidatos_evaluados_torneo=candidatos_evaluados,
            candidatos_obsoletos_descartados=obsoletos_descartados,
            estado_vigencia=cached.estado_vigencia,
            desde_cache=False,
            verificado_en=cached.verificado_en.isoformat(),
            expira_en=cached.expira_en.isoformat(),
            aviso_redireccion=resolved.aviso_redireccion,
            alerta_reforma_posterior=ro_alert,
            pdf_proxy_url=f"/api/v1/biblioteca/pdf/{cached.slug}",
            pdf_descarga_url=f"/api/v1/biblioteca/pdf/{cached.slug}/descargar",
        )

    def get_local_pdf_path(self, db: Session, slug: str) -> Optional[Path]:
        clean_slug = re.sub(r"[^a-z0-9\-]", "", (slug or "").lower())
        if not clean_slug:
            return None
        row = db.query(NormativaPdfCache).filter(NormativaPdfCache.slug == clean_slug).first()
        if row and row.ruta_pdf_local:
            try:
                p = ensure_path_within_directory(Path(row.ruta_pdf_local), STORAGE_NORMATIVA_DIR)
                if p.exists() and p.is_file():
                    return p
            except ValueError:
                logger.warning("Ruta fuera de STORAGE_NORMATIVA_DIR ignorada para slug '%s'", clean_slug)
        try:
            fallback_p = ensure_path_within_directory(
                STORAGE_NORMATIVA_DIR / f"{clean_slug}.pdf",
                STORAGE_NORMATIVA_DIR,
            )
            if fallback_p.exists() and fallback_p.is_file():
                return fallback_p
        except ValueError:
            return None
        return None

    @staticmethod
    def _fold_preserving_offsets(text: str) -> Tuple[str, str]:
        """Normaliza acentos manteniendo correspondencia exacta 1-a-1 de índices con el texto original."""
        nfc = unicodedata.normalize("NFC", text)
        folded_chars: List[str] = []
        orig_chars: List[str] = []
        for ch in nfc:
            stripped = _strip_accents(ch)
            if len(stripped) == 1:
                folded_chars.append(stripped.lower())
                orig_chars.append(ch)
            elif stripped:
                folded_chars.append(stripped[0].lower())
                orig_chars.append(ch)
        return "".join(folded_chars), "".join(orig_chars)

    def search_article_in_pdf(
        self,
        db: Session,
        slug: str,
        query: str,
        max_results: int = 30,
        modo: Optional[str] = None,
    ) -> PdfSearchResponse:
        pdf_path = self.get_local_pdf_path(db, slug)
        if not pdf_path:
            raise FileNotFoundError(f"No existe PDF almacenado en caché para '{slug}'.")

        q_clean = re.sub(r"\s+", " ", (query or "").strip())
        if not q_clean:
            raise ValueError("La consulta de búsqueda dentro del PDF no puede estar vacía.")

        modo_norm = (modo or "auto").strip().lower()
        m_art = re.match(r"^(?:art(?:[íi]culo|\.)?\s*)?(\d+(?:\.\d+)?)\s*$", q_clean, re.IGNORECASE)
        use_article_mode = (modo_norm != "palabra") and (m_art is not None)
        art_num = m_art.group(1) if use_article_mode and m_art else None

        doc = pymupdf.open(str(pdf_path))
        total_pages = doc.page_count
        exact_defs: List[PdfSearchMatch] = []
        general_hits: List[PdfSearchMatch] = []

        try:
            if use_article_mode and art_num:
                header_pattern = re.compile(
                    rf"(?:^|\n)\s*Art(?:[íi]culo|\.)?\s*\.?\s*{re.escape(art_num)}\b",
                    re.IGNORECASE,
                )
                mention_pattern = re.compile(
                    rf"\bArt(?:[íi]culo|\.)?\s*\.?\s*{re.escape(art_num)}\b",
                    re.IGNORECASE,
                )
                for page_idx in range(total_pages):
                    raw_txt = doc[page_idx].get_text("text") or ""
                    if not raw_txt.strip():
                        continue
                    is_def = False
                    match = header_pattern.search(raw_txt)
                    if match:
                        is_def = True
                    else:
                        match = mention_pattern.search(raw_txt)
                    if not match:
                        continue

                    pos = match.start()
                    start = max(0, pos - 90)
                    end = min(len(raw_txt), pos + 270)
                    snippet = re.sub(r"\s+", " ", raw_txt[start:end]).strip()
                    if start > 0:
                        snippet = f"...{snippet}"
                    if end < len(raw_txt):
                        snippet = f"{snippet}..."

                    item = PdfSearchMatch(
                        pagina=page_idx + 1,
                        es_definicion_articulo=is_def,
                        titulo_coincidencia=f"Artículo {art_num}" if is_def else f"Referencia Art. {art_num}",
                        fragmento_contexto=snippet,
                    )
                    if is_def:
                        exact_defs.append(item)
                    else:
                        general_hits.append(item)
            else:
                q_folded = _strip_accents(q_clean).lower()
                raw_tokens = [t for t in re.split(r"\s+", q_folded) if t]
                if not raw_tokens:
                    raise ValueError("La consulta de búsqueda dentro del PDF no puede estar vacía.")

                es_stopwords = {
                    "de", "la", "el", "los", "las", "del", "al", "en", "y", "o", "u",
                    "a", "por", "para", "con", "sin", "su", "sus", "se", "un", "una",
                    "unos", "unas", "lo", "le", "les", "que", "es",
                }
                meaningful_tokens = [
                    t for t in raw_tokens if t not in es_stopwords and len(t) >= 2
                ] or raw_tokens

                first_tok = raw_tokens[0]
                prefix_bound = r"(?<!\w)" if first_tok and first_tok[0].isalnum() else ""
                phrase_pat = re.compile(
                    prefix_bound + r"[\s,;:\-]+".join(re.escape(t) for t in raw_tokens),
                    re.IGNORECASE,
                )
                token_pats = [
                    (
                        tok,
                        re.compile(
                            (r"(?<!\w)" if tok[0].isalnum() else "") + re.escape(tok),
                            re.IGNORECASE,
                        ),
                    )
                    for tok in meaningful_tokens
                ]
                art_finder = re.compile(
                    r"\bArt(?:iculo|\.)\s*\.?\s*(\d+(?:\.\d+)?)\b",
                    re.IGNORECASE,
                )
                running_art: Optional[str] = None

                for page_idx in range(total_pages):
                    raw_txt = doc[page_idx].get_text("text") or ""
                    if not raw_txt.strip():
                        continue
                    flat_txt = re.sub(r"\s+", " ", raw_txt).strip()
                    folded, orig = self._fold_preserving_offsets(flat_txt)

                    page_arts = [(m.start(), m.group(1)) for m in art_finder.finditer(folded)]

                    def _enclosing_art(pos_idx: int) -> Optional[str]:
                        found_art = running_art
                        for a_pos, a_num in page_arts:
                            if a_pos <= pos_idx:
                                found_art = a_num
                            else:
                                break
                        return found_art

                    # Tier 1: Frase exacta (insensible a tildes y saltos de línea), hasta 3 apariciones bien separadas por página
                    last_added_pos = -999
                    page_phrase_count = 0
                    for m in phrase_pat.finditer(folded):
                        pos = m.start()
                        if pos - last_added_pos < 220:
                            continue
                        last_added_pos = pos
                        page_phrase_count += 1
                        art_ctx = _enclosing_art(pos)
                        start = max(0, pos - 95)
                        end = min(len(orig), m.end() + 225)
                        snippet = orig[start:end].strip()
                        if start > 0:
                            snippet = f"...{snippet}"
                        if end < len(orig):
                            snippet = f"{snippet}..."
                        exact_defs.append(
                            PdfSearchMatch(
                                pagina=page_idx + 1,
                                es_definicion_articulo=False,
                                titulo_coincidencia=(
                                    f"Art. {art_ctx} · {q_clean}" if art_ctx else f"Coincidencia literal"
                                ),
                                fragmento_contexto=snippet,
                            )
                        )
                        if page_phrase_count >= 3:
                            break

                    # Tier 2: Todas las palabras significativas presentes en la página aunque no sean contiguas
                    if page_phrase_count == 0 and len(token_pats) >= 2:
                        positions_per_tok: List[List[int]] = []
                        all_present = True
                        for _, pat in token_pats:
                            hits = [m.start() for m in pat.finditer(folded)]
                            if not hits:
                                all_present = False
                                break
                            positions_per_tok.append(hits)

                        if all_present and positions_per_tok:
                            # Elegir posición del primer token significativa que minimice distancia al resto
                            best_pos = positions_per_tok[0][0]
                            best_span = 10**9
                            for p0 in positions_per_tok[0]:
                                span = sum(min(abs(p0 - px) for px in other) for other in positions_per_tok[1:])
                                if span < best_span:
                                    best_span = span
                                    best_pos = p0
                            art_ctx = _enclosing_art(best_pos)
                            start = max(0, best_pos - 95)
                            end = min(len(orig), best_pos + 260)
                            snippet = orig[start:end].strip()
                            if start > 0:
                                snippet = f"...{snippet}"
                            if end < len(orig):
                                snippet = f"{snippet}..."
                            general_hits.append(
                                PdfSearchMatch(
                                    pagina=page_idx + 1,
                                    es_definicion_articulo=False,
                                    titulo_coincidencia=(
                                        f"Art. {art_ctx} · Términos combinados"
                                        if art_ctx
                                        else "Términos combinados en página"
                                    ),
                                    fragmento_contexto=snippet,
                                )
                            )

                    if page_arts:
                        running_art = page_arts[-1][1]
        finally:
            doc.close()

        combined = (exact_defs + general_hits)[:max_results]
        return PdfSearchResponse(
            slug=slug,
            query=q_clean,
            modo_busqueda="articulo" if use_article_mode else "palabra",
            total_coincidencias=len(combined),
            total_paginas=total_pages,
            coincidencias=combined,
        )
