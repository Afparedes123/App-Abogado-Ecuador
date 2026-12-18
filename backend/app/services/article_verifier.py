from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import logging
from pathlib import Path
import re
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.db.models import NormativaCache, NormativaPdfCache, utc_now
from app.domain.legal_catalog import DEROGATED_LAWS_BLACKLIST, NON_EXISTENT_ECUADOR_PROCEDURAL_TERMS
from app.domain.legal_codes_catalog import resolve_code_query
from app.services.gemini_client import generate_structured_with_gemini
from app.services.search_client import tavily_search_with_retry
from app.services.statute_guard import (
    STATUTE_CANONICAL_ANCHORS,
    sanitize_or_annotate_misattributions,
)

logger = logging.getLogger(__name__)

_STORAGE_PDF_DIR = Path(__file__).resolve().parents[2] / "storage" / "normativa_pdfs"

# Caché en memoria (por slug -> (mtime, list_of_page_texts)) para lecturas PDF instantáneas (<10 ms)
_PDF_TEXT_CACHE: Dict[str, Tuple[float, List[str]]] = {}

VerificacionLiteralStatus = Literal[
    "VERIFICADO_EN_PDF",
    "VERIFICADO_EN_CACHE_OFICIAL",
    "VERIFICADO_EN_TAVILY",
    "VERIFICADO_ANCLA_OFICIAL",
    "NO_VERIFICADO_EN_PDF",
]


@dataclass
class VerifiedArticleLookup:
    cuerpo_legal: str
    slug_biblioteca: str
    numero_articulo: str
    epigrafe: str = ""
    texto_literal: str = ""
    pagina_pdf: Optional[int] = None
    verificacion_literal: VerificacionLiteralStatus = "NO_VERIFICADO_EN_PDF"
    url_fuente: str = ""


@dataclass
class ArticleAuditResult:
    cuerpo_legal: str
    slug_biblioteca: str
    numero_articulo: str
    afirmacion_original: str
    coincide: bool
    accion: Literal["MANTENER", "REEMPLAZAR", "EXPULSAR", "MARCAR_NO_VERIFICADO"]
    verificacion_literal: VerificacionLiteralStatus
    texto_literal_real: str = ""
    articulo_corregido: str = ""
    cuerpo_legal_corregido: str = ""
    slug_corregido: str = ""
    aplicacion_corregida: str = ""
    url_fuente: str = ""
    motivo: str = ""


class _SingleArticleVerdict(BaseModel):
    indice: int
    coincide: bool
    motivo: str = ""
    articulo_reemplazo: str = ""
    cuerpo_legal_reemplazo: str = ""
    resumen_corregido: str = ""


class _BatchArticleAuditOutput(BaseModel):
    veredictos: List[_SingleArticleVerdict] = Field(default_factory=list)


# Reglas deterministas de alta certeza contra errores graves recurrentes en litigio ecuatoriano
_DETERMINISTIC_MISATTRIBUTIONS: Tuple[Dict[str, Any], ...] = (
    {
        "slug": "cogep",
        "art_num": "14",
        "bad_topic_re": re.compile(
            r"\b(?:preclusi[oó]n|t[eé]rmino(?:s)?|traslado|extempor[aá]ne|etapa\s+procesal|oportunidad\s+probatoria)\b",
            re.IGNORECASE,
        ),
        "safe_topic_re": re.compile(r"\b(?:conflicto\s+de\s+competencia|competencia)\b", re.IGNORECASE),
        "replacement_art": "Arts. 73, 75, 76 y 77",
        "replacement_code": "Código Orgánico General de Procesos (COGEP)",
        "replacement_slug": "cogep",
        "replacement_summary": (
            "Los términos legales son irrenunciables e improrrogables (Art. 75 COGEP), se computan en días hábiles "
            "(Art. 73), comienzan al día hábil siguiente a la notificación (Art. 77) y su vencimiento produce "
            "la preclusión de la facultad procesal no ejercida oportunamente."
        ),
        "reason": "Art. 14 COGEP regula exclusivamente el Conflicto de Competencia, NO preclusión ni términos.",
    },
    {
        "slug": "cofj",
        "art_num": "18",
        "bad_topic_re": re.compile(r"\b(?:celeridad|preclusi[oó]n|t[eé]rmino\s+perentorio)\b", re.IGNORECASE),
        "safe_topic_re": re.compile(r"\b(?:sistema-medio|sistema\s+medio|formalidades)\b", re.IGNORECASE),
        "replacement_art": "Art. 20",
        "replacement_code": "Código Orgánico de la Función Judicial (COFJ)",
        "replacement_slug": "cofj",
        "replacement_summary": (
            "Consagra el principio de celeridad: la administración de justicia será rápida y oportuna tanto en la "
            "tramitación y resolución de la causa como en la ejecución de lo decidido."
        ),
        "reason": "Art. 18 COFJ regula el Sistema-medio de la administración de justicia, NO el principio de celeridad (Art. 20 COFJ).",
    },
    {
        "slug": "cofj",
        "art_num": "19",
        "bad_topic_re": re.compile(r"\b(?:celeridad|preclusi[oó]n\s+por\s+t[eé]rmino)\b", re.IGNORECASE),
        "safe_topic_re": re.compile(r"\b(?:dispositivo|inmediaci[oó]n|concentraci[oó]n)\b", re.IGNORECASE),
        "replacement_art": "Art. 20",
        "replacement_code": "Código Orgánico de la Función Judicial (COFJ)",
        "replacement_slug": "cofj",
        "replacement_summary": (
            "Consagra el principio de celeridad (Art. 20 COFJ), diferenciándolo del principio dispositivo, "
            "inmediación y concentración (Art. 19 COFJ)."
        ),
        "reason": "Art. 19 COFJ regula los principios dispositivo, de inmediación y concentración, NO el principio de celeridad (Art. 20 COFJ).",
    },
    {
        "slug": "cogep",
        "art_num": "332",
        "bad_topic_re": re.compile(
            r"\b(?:medidas?\s+cautelar|providencia\s+preventiva|arraigo|prohibici[oó]n\s+de\s+salida\s+aut[oó]noma)\b",
            re.IGNORECASE,
        ),
        "safe_topic_re": re.compile(r"\b(?:procedimiento\s+sumario|sumario)\b", re.IGNORECASE),
        "replacement_art": "Arts. 124, 131 y 133",
        "replacement_code": "Código Orgánico General de Procesos (COGEP)",
        "replacement_slug": "cogep",
        "replacement_summary": (
            "Regula las providencias preventivas (secuestro, retención, prohibición de enajenar y arraigo) y su "
            "caducidad en 15 días si no se demanda lo principal; el Art. 332 COGEP regula el Procedimiento Sumario."
        ),
        "reason": "Art. 332 COGEP regula la procedencia del Procedimiento Sumario, NO medidas cautelares.",
    },
)


def extract_article_numbers(article_label: str) -> List[str]:
    """Extrae los números base de artículos de etiquetas como 'Arts. 73, 75, 76 y 77' o 'Art. 151 inc. 4'."""
    raw = (article_label or "").strip()
    if not raw:
        return []
    # Ignorar números precedidos por 'inc.', 'inciso', 'num.', 'numeral', 'lit.'
    cleaned = re.sub(
        r"\b(?:inc(?:iso)?\.?|num(?:eral)?\.?|lit(?:eral)?\.?|p[aá]rr(?:afo)?\.?)\s*\d+\b",
        " ",
        raw,
        flags=re.IGNORECASE,
    )
    innumerado = re.findall(r"innumerado\s+(\d+)", cleaned, flags=re.IGNORECASE)
    if innumerado:
        return [f"Innumerado {n}" for n in innumerado]
    nums = re.findall(r"\b(\d{1,4}(?:\s*\.?\s*(?:bis|ter|A|B))?)\b", cleaned)
    seen = set()
    out: List[str] = []
    for n in nums:
        norm = re.sub(r"\s+", "", n)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _load_pdf_pages_cached(pdf_path: Path, slug: str) -> List[str]:
    try:
        mtime = pdf_path.stat().st_mtime
    except OSError:
        return []

    cached = _PDF_TEXT_CACHE.get(slug)
    if cached and cached[0] == mtime:
        return cached[1]

    try:
        import pymupdf

        doc = pymupdf.open(str(pdf_path))
        try:
            # Ignorar PDFs stub de prueba (< 10 páginas) como fuente literal autoritativa
            if doc.page_count < 10:
                return []
            pages = [(doc.load_page(i).get_text("text") or "") for i in range(doc.page_count)]
        finally:
            doc.close()
        _PDF_TEXT_CACHE[slug] = (mtime, pages)
        return pages
    except Exception as exc:
        logger.debug("No se pudo abrir PDF local %s para verificación literal: %s", pdf_path, exc)
        return []


def _find_article_in_pdf_pages(pages: List[str], art_num: str) -> Tuple[str, str, Optional[int]]:
    """
    Busca el texto literal de un artículo en las páginas del PDF oficial,
    saltando entradas de índice/tabla de contenido y devolviendo (epigrafe, snippet_900, pagina_1_based).
    """
    if not pages or not art_num:
        return "", "", None

    clean_num = art_num.strip()
    if clean_num.lower().startswith("innumerado"):
        num_only = re.sub(r"(?i)innumerado\s*", "", clean_num).strip()
        pattern = re.compile(
            rf"(?:^|\n)\s*Art(?:[ií]culo|\.)?\s*(?:Innumerado\s*)?{re.escape(num_only)}\s*[.\-–—:]",
            re.IGNORECASE,
        )
    else:
        pattern = re.compile(
            rf"(?:^|\n)\s*Art(?:[ií]culo|\.)?\s*{re.escape(clean_num)}\s*[.\-–—:]",
            re.IGNORECASE,
        )

    fallback_pattern = re.compile(
        rf"\bArt\.\s*{re.escape(clean_num)}\b|\bArt[ií]culo\s*{re.escape(clean_num)}\b",
        re.IGNORECASE,
    )

    best_candidate: Optional[Tuple[int, str, str, int]] = None  # (score, epigrafe, snippet, page)

    for page_idx, text in enumerate(pages):
        if not text:
            continue
        for rx, base_score in ((pattern, 20), (fallback_pattern, 8)):
            for m in rx.finditer(text):
                start = m.start()
                tail = text[start : start + 1100]
                if page_idx + 1 < len(pages) and len(tail) < 700:
                    tail = tail + "\n" + pages[page_idx + 1][:500]
                # Penalizar tablas de contenido con puntos suspensivos '.... 45'
                first_line = tail.splitlines()[0] if tail.splitlines() else tail[:120]
                if "...." in first_line or "…" in first_line:
                    continue
                normalized = re.sub(r"\s+", " ", tail).strip()
                if len(normalized) < 40:
                    continue
                score = base_score
                if re.match(r"^\s*Art(?:[ií]culo|\.)?\s*\d+\s*\.\s*-\s*[A-ZÁÉÍÓÚÑ]", tail.strip()):
                    score += 10
                if len(normalized) >= 220:
                    score += 5
                epigrafe = normalized[:140]
                snippet = normalized[:900]
                if best_candidate is None or score > best_candidate[0]:
                    best_candidate = (score, epigrafe, snippet, page_idx + 1)
                if score >= 30:
                    return epigrafe, snippet, page_idx + 1

    if best_candidate:
        return best_candidate[1], best_candidate[2], best_candidate[3]
    return "", "", None


def _lookup_canonical_anchor(slug: str, art_num: str) -> Optional[Tuple[str, str]]:
    """Consulta anclas normativas verificadas del sistema cuando el PDF aún no está descargado."""
    slug_low = (slug or "").strip().lower()
    art_low = (art_num or "").strip().lower()
    for anchor in STATUTE_CANONICAL_ANCHORS:
        if anchor.slug_biblioteca.lower() != slug_low:
            continue
        anchor_nums = {n.lower() for n in extract_article_numbers(anchor.articulo)}
        if art_low in anchor_nums:
            return anchor.titulo, anchor.contenido_esencial
    return None


def _lookup_normativa_cache(db: Optional[Session], cuerpo_legal: str, art_num: str) -> Tuple[str, str]:
    if db is None:
        return "", ""
    try:
        now = utc_now()
        rows = db.query(NormativaCache).filter(NormativaCache.expira_en > now).all()
        cuerpo_low = (cuerpo_legal or "").lower()
        art_tok = f" {art_num.lower()}"
        for r in rows:
            if (
                any(tok in r.cuerpo_normativo.lower() for tok in cuerpo_low.split() if len(tok) >= 4)
                and (art_num.lower() in r.articulo.lower() or art_tok in f" {r.articulo.lower()}")
            ):
                return (r.contenido_verificado or "")[:900], (r.fuente_url or "")
    except Exception:
        return "", ""
    return "", ""


async def lookup_article_literal_text(
    db: Optional[Session],
    cuerpo_legal: str,
    numero_articulo: str,
    *,
    allow_live_tavily: bool = False,
    tavily_fn: Optional[Callable[[str, List[str], int], List[Dict[str, Any]]]] = None,
) -> VerifiedArticleLookup:
    """
    Paso A del Verificador Determinista de Artículos:
    1) Busca en el PDF oficial descargado (normativa_pdf_cache + PyMuPDF).
    2) Si no está en PDF real, consulta normativa_cache.
    3) Si no está en caché DB, consulta anclas canónicas verificadas del ordenamiento ecuatoriano.
    4) Si sigue sin verificarse y allow_live_tavily=True, dispara verificación dirigida con Tavily.
    """
    resolved = resolve_code_query(cuerpo_legal)
    slug = resolved.slug
    official_name = resolved.nombre_oficial
    nums = extract_article_numbers(numero_articulo)
    primary_num = nums[0] if nums else numero_articulo.strip()

    # 1. Revisar PDF en disco / normativa_pdf_cache
    pdf_url = ""
    pdf_path = _STORAGE_PDF_DIR / f"{slug}.pdf"
    if db is not None:
        try:
            row = db.query(NormativaPdfCache).filter(NormativaPdfCache.slug == slug).first()
            if row:
                pdf_url = row.url_pdf_oficial or ""
                if row.local_pdf_path:
                    cand = Path(row.local_pdf_path)
                    if cand.exists():
                        pdf_path = cand
        except Exception:
            pass

    if pdf_path.exists():
        pages = _load_pdf_pages_cached(pdf_path, slug)
        if pages:
            snippets: List[str] = []
            epigrafe_first = ""
            page_first: Optional[int] = None
            for n in (nums[:3] if nums else [primary_num]):
                ep, sn, pg = _find_article_in_pdf_pages(pages, n)
                if sn:
                    if not epigrafe_first:
                        epigrafe_first = ep
                        page_first = pg
                    snippets.append(f"[Pág. {pg}] {sn}")
            if snippets:
                return VerifiedArticleLookup(
                    cuerpo_legal=official_name,
                    slug_biblioteca=slug,
                    numero_articulo=numero_articulo,
                    epigrafe=epigrafe_first,
                    texto_literal=" || ".join(snippets)[:1200],
                    pagina_pdf=page_first,
                    verificacion_literal="VERIFICADO_EN_PDF",
                    url_fuente=pdf_url,
                )

    # 2. Revisar normativa_cache en BD
    cache_text, cache_url = _lookup_normativa_cache(db, official_name, primary_num)
    if cache_text:
        return VerifiedArticleLookup(
            cuerpo_legal=official_name,
            slug_biblioteca=slug,
            numero_articulo=numero_articulo,
            epigrafe=f"{official_name} — {numero_articulo}",
            texto_literal=cache_text,
            verificacion_literal="VERIFICADO_EN_CACHE_OFICIAL",
            url_fuente=cache_url or pdf_url,
        )

    # 3. Revisar anclas canónicas verificadas del derecho ecuatoriano
    anchor_hit = _lookup_canonical_anchor(slug, primary_num)
    if anchor_hit:
        return VerifiedArticleLookup(
            cuerpo_legal=official_name,
            slug_biblioteca=slug,
            numero_articulo=numero_articulo,
            epigrafe=anchor_hit[0],
            texto_literal=anchor_hit[1],
            verificacion_literal="VERIFICADO_ANCLA_OFICIAL",
            url_fuente=pdf_url,
        )

    # 4. Verificación rápida dirigida con Tavily si está habilitada
    settings = get_settings()
    if allow_live_tavily and (tavily_fn is not None or settings.use_live_search):
        q = f'"{official_name}" "Art. {primary_num}" OR "Artículo {primary_num}" Ecuador texto'
        try:
            if tavily_fn is not None:
                results = await asyncio.to_thread(
                    tavily_fn,
                    q,
                    ["registroficial.gob.ec", "asambleanacional.gob.ec", "funcionjudicial.gob.ec", "gob.ec"],
                    2,
                )
            else:
                results = await tavily_search_with_retry(
                    stage="article_verifier_tavily",
                    query=q,
                    include_domains=(
                        "registroficial.gob.ec",
                        "asambleanacional.gob.ec",
                        "funcionjudicial.gob.ec",
                        "defensa.gob.ec",
                        "gob.ec",
                    ),
                    max_results=2,
                    timeout_seconds=min(10.0, settings.SEARCH_TIMEOUT_SECONDS),
                )
            for item in results or []:
                content = str(item.get("content") or "").strip()
                url = str(item.get("url") or "").strip()
                if content and (
                    re.search(rf"\bArt(?:[ií]culo|\.)?\s*{re.escape(primary_num)}\b", content, re.IGNORECASE)
                    or len(content) >= 120
                ):
                    return VerifiedArticleLookup(
                        cuerpo_legal=official_name,
                        slug_biblioteca=slug,
                        numero_articulo=numero_articulo,
                        epigrafe=str(item.get("title") or "")[:140],
                        texto_literal=content[:900],
                        verificacion_literal="VERIFICADO_EN_TAVILY",
                        url_fuente=url,
                    )
        except Exception as exc:
            logger.debug("Tavily article_verifier falló para %s %s: %s", slug, primary_num, exc)

    return VerifiedArticleLookup(
        cuerpo_legal=official_name,
        slug_biblioteca=slug,
        numero_articulo=numero_articulo,
        verificacion_literal="NO_VERIFICADO_EN_PDF",
        url_fuente=pdf_url,
    )


def _check_deterministic_misattribution(
    slug: str,
    numero_articulo: str,
    afirmacion: str,
) -> Optional[Dict[str, Any]]:
    slug_low = (slug or "").strip().lower()
    nums = {n.lower() for n in extract_article_numbers(numero_articulo)}
    for rule in _DETERMINISTIC_MISATTRIBUTIONS:
        if rule["slug"] != slug_low:
            continue
        if rule["art_num"].lower() not in nums:
            continue
        if rule["bad_topic_re"].search(afirmacion or "") and not rule["safe_topic_re"].search(afirmacion or ""):
            return rule
    return None


async def verify_and_audit_articles(
    db: Optional[Session],
    claims: Sequence[Dict[str, str]],
    *,
    context_text: str = "",
    telemetry: Optional[CaseTelemetry] = None,
    use_live_llm: bool = False,
    allow_live_tavily: bool = False,
    tavily_fn: Optional[Callable[[str, List[str], int], List[Dict[str, Any]]]] = None,
    max_tavily_lookups: int = 4,
) -> Tuple[List[ArticleAuditResult], List[str]]:
    """
    Aduana determinista + auditoría de correspondencia real de artículos antes de responder.
    Cada elemento de `claims` debe tener: `cuerpo_legal`, `slug_biblioteca` (opc), `numero_articulo`, `afirmacion`.
    """
    if not claims:
        return [], []

    audit_warnings: List[str] = []
    results: List[ArticleAuditResult] = []
    llm_candidates: List[Tuple[int, Dict[str, str], VerifiedArticleLookup]] = []
    tavily_budget = max(0, max_tavily_lookups)

    for idx, claim in enumerate(claims):
        cuerpo = str(claim.get("cuerpo_legal") or "").strip()
        num_art = str(claim.get("numero_articulo") or "").strip()
        afirmacion = str(claim.get("afirmacion") or "").strip()
        resolved = resolve_code_query(claim.get("slug_biblioteca") or cuerpo)
        slug = resolved.slug
        official_name = resolved.nombre_oficial

        # 0. Expulsar normas derogadas inmediatamente
        combined_low = f"{cuerpo} {num_art}".lower()
        derog_hit = next((d for d in DEROGATED_LAWS_BLACKLIST if d.lower() in combined_low), None)
        if derog_hit:
            audit_warnings.append(f"NORMA_DEROGADA_EXPULSADA: Se expulsó '{cuerpo} {num_art}' ({derog_hit}).")
            results.append(
                ArticleAuditResult(
                    cuerpo_legal=cuerpo,
                    slug_biblioteca=slug,
                    numero_articulo=num_art,
                    afirmacion_original=afirmacion,
                    coincide=False,
                    accion="EXPULSAR",
                    verificacion_literal="NO_VERIFICADO_EN_PDF",
                    motivo=f"Norma derogada en Ecuador ({derog_hit}).",
                )
            )
            continue

        # 1. Reglas deterministas de alta certeza (Art. 14 COGEP, Arts. 18-19 COFJ, Art. 332 COGEP)
        det_rule = _check_deterministic_misattribution(slug, num_art, afirmacion)
        if det_rule:
            audit_warnings.append(f"ARTICULO_CORREGIDO: {det_rule['reason']}")
            results.append(
                ArticleAuditResult(
                    cuerpo_legal=official_name,
                    slug_biblioteca=slug,
                    numero_articulo=num_art,
                    afirmacion_original=afirmacion,
                    coincide=False,
                    accion="REEMPLAZAR",
                    verificacion_literal="VERIFICADO_ANCLA_OFICIAL",
                    texto_literal_real=det_rule["replacement_summary"],
                    articulo_corregido=det_rule["replacement_art"],
                    cuerpo_legal_corregido=det_rule["replacement_code"],
                    slug_corregido=det_rule["replacement_slug"],
                    aplicacion_corregida=det_rule["replacement_summary"],
                    motivo=det_rule["reason"],
                )
            )
            continue

        # 2. Paso A: Recuperación del texto literal real (PDF -> DB Cache -> Ancla -> Tavily acotado)
        use_tav_here = allow_live_tavily and tavily_budget > 0
        lookup = await lookup_article_literal_text(
            db,
            cuerpo or slug,
            num_art,
            allow_live_tavily=use_tav_here,
            tavily_fn=tavily_fn,
        )
        if lookup.verificacion_literal == "VERIFICADO_EN_TAVILY":
            tavily_budget -= 1

        if lookup.verificacion_literal == "NO_VERIFICADO_EN_PDF":
            audit_warnings.append(
                f"NO_VERIFICADO_EN_PDF: {official_name} {num_art} no pudo contrastarse en PDF/fuente oficial."
            )
            results.append(
                ArticleAuditResult(
                    cuerpo_legal=official_name,
                    slug_biblioteca=slug,
                    numero_articulo=num_art,
                    afirmacion_original=afirmacion,
                    coincide=True,
                    accion="MARCAR_NO_VERIFICADO",
                    verificacion_literal="NO_VERIFICADO_EN_PDF",
                    url_fuente=lookup.url_fuente,
                    motivo="No se encontró texto literal verificable; abstenerse de afirmar contenido de memoria.",
                )
            )
        else:
            res_idx = len(results)
            results.append(
                ArticleAuditResult(
                    cuerpo_legal=official_name,
                    slug_biblioteca=slug,
                    numero_articulo=num_art,
                    afirmacion_original=afirmacion,
                    coincide=True,
                    accion="MANTENER",
                    verificacion_literal=lookup.verificacion_literal,
                    texto_literal_real=lookup.texto_literal,
                    url_fuente=lookup.url_fuente,
                )
            )
            llm_candidates.append((res_idx, claim, lookup))

    # 3. Paso B: Pase auditor rápido en Gemini 4 Hydrogen (thinking_level="high") cuando use_live_llm=True
    # Solo auditar con LLM artículos verificados en PDF/Cache/Tavily (los VERIFICADO_ANCLA_OFICIAL ya fueron
    # validados determinísticamente contra STATUTE_CANONICAL_ANCHORS y no deben sobrescribirse con modelos lite).
    llm_candidates = [
        item for item in llm_candidates if item[2].verificacion_literal != "VERIFICADO_ANCLA_OFICIAL"
    ]
    if use_live_llm and llm_candidates:
        settings = get_settings()
        audit_telemetry = telemetry or CaseTelemetry()
        # Deduplicar por (slug, numero_articulo) para evitar auditar dos veces el mismo artículo en mapa + base_legal
        dedup_groups: Dict[Tuple[str, str], List[int]] = {}
        unique_entries: List[Tuple[Tuple[str, str], Dict[str, str], VerifiedArticleLookup]] = []
        for res_idx, cl, lkp in llm_candidates:
            key = (lkp.slug_biblioteca.lower(), str(cl.get("numero_articulo") or "").strip().lower())
            if key not in dedup_groups:
                dedup_groups[key] = [res_idx]
                unique_entries.append((key, cl, lkp))
            else:
                dedup_groups[key].append(res_idx)

        table_lines: List[str] = []
        for idx_pos, (_key, cl, lkp) in enumerate(unique_entries[:10]):
            table_lines.append(
                f"[{idx_pos}] ARTÍCULO CITADO: {lkp.cuerpo_legal} — {cl.get('numero_articulo')}\n"
                f"    AFIRMACIÓN DEL BORRADOR: {cl.get('afirmacion', '')[:300]}\n"
                f"    TEXTO LITERAL REAL VERIFICADO ({lkp.verificacion_literal}): {lkp.texto_literal[:600]}"
            )

        sys_inst = (
            "Eres un Auditor Normativo Estricto de la República del Ecuador. "
            "Tu ÚNICA misión es comparar la AFIRMACIÓN DEL BORRADOR con el TEXTO LITERAL REAL VERIFICADO de cada artículo.\n"
            "REGLA INQUEBRANTABLE: Si el texto literal real del artículo NO regula lo que la afirmación dice "
            "(ej. Art. 14 COGEP trata de Conflicto de competencia y NO preclusión; Art. 18 COFJ trata de Sistema-medio y NO celeridad; "
            "Art. 332 COGEP trata de Procedimiento Sumario y NO medidas cautelares), marca coincide=false, explica el motivo exacto "
            "y sugiere el artículo ecuatoriano exacto de reemplazo si es indubitable; si sí coincide con el contenido real, marca coincide=true."
        )
        prompt = (
            f"CONTEXTO DE LA CONSULTA:\n{context_text[:700]}\n\n"
            "TABLA DE ARTÍCULOS A AUDITAR:\n" + "\n\n".join(table_lines)
        )
        try:
            verdict_batch, _ = await generate_structured_with_gemini(
                stage="article_verifier_audit",
                system_instruction=sys_inst,
                prompt=prompt,
                schema_cls=_BatchArticleAuditOutput,
                preferred_model=settings.GEMINI_FAST_HIGH_MODEL,
                telemetry=audit_telemetry,
                thinking_level="high",
                use_flash_semaphore=True,
                timeout_seconds=45.0,
                max_output_tokens=8192,
            )
            for v in verdict_batch.veredictos:
                if 0 <= v.indice < len(unique_entries):
                    key, _cl, _lkp = unique_entries[v.indice]
                    if not v.coincide:
                        for res_idx in dedup_groups.get(key, []):
                            target = results[res_idx]
                            target.coincide = False
                            target.motivo = v.motivo or "Discrepancia entre borrador y texto literal verificado."
                            if v.articulo_reemplazo.strip():
                                rep_code = v.cuerpo_legal_reemplazo.strip() or target.cuerpo_legal
                                rep_resolved = resolve_code_query(rep_code)
                                target.accion = "REEMPLAZAR"
                                target.articulo_corregido = v.articulo_reemplazo.strip()
                                target.cuerpo_legal_corregido = rep_resolved.nombre_oficial
                                target.slug_corregido = rep_resolved.slug
                                target.aplicacion_corregida = v.resumen_corregido.strip() or target.texto_literal_real[:320]
                                msg = (
                                    f"ARTICULO_REEMPLAZADO_POR_VERIFICADOR: {target.cuerpo_legal} {target.numero_articulo} "
                                    f"-> {target.cuerpo_legal_corregido} {target.articulo_corregido} ({target.motivo})"
                                )
                                if msg not in audit_warnings:
                                    audit_warnings.append(msg)
                            else:
                                target.accion = "EXPULSAR"
                                msg = (
                                    f"ARTICULO_EXPULSADO_POR_VERIFICADOR: {target.cuerpo_legal} {target.numero_articulo} ({target.motivo})"
                                )
                                if msg not in audit_warnings:
                                    audit_warnings.append(msg)
        except Exception as exc:
            logger.warning("Pase LLM de article_verifier omitido por error transitorio (se conservan reglas deterministas): %s", exc)

    return results, audit_warnings


def audit_and_clean_ecuador_procedural_text(
    text: str,
    *,
    allowed_ruling_codes: Optional[set] = None,
) -> Tuple[str, List[str]]:
    """Paso C: Limpia términos procesales inexistentes en Ecuador y errores deterministas de artículos."""
    if not text or not text.strip():
        return text, []
    cleaned, warns = sanitize_or_annotate_misattributions(text, allowed_ruling_codes=allowed_ruling_codes)
    for bad_term, replacement in NON_EXISTENT_ECUADOR_PROCEDURAL_TERMS:
        if bad_term.lower() in cleaned.lower():
            if not re.search(rf"(?:no\s+existe|inexistente|prohibido).{{0,30}}{re.escape(bad_term)}", cleaned, re.IGNORECASE):
                cleaned = re.sub(re.escape(bad_term), replacement, cleaned, flags=re.IGNORECASE)
                msg = f"TERMINO_INEXISTENTE_BLOQUEADO: '{bad_term}' sustituido por '{replacement}'."
                if msg not in warns:
                    warns.append(msg)
    return cleaned, warns
