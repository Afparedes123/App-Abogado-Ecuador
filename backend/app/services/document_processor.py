import asyncio
import os
import re
import shutil
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import List, Tuple

import pymupdf
from docx import Document as DocxDocument

from app.core.config import get_settings
from app.core.security import ensure_path_within_directory, validate_identifier_segment
from app.core.telemetry import CaseTelemetry
from app.services.gemini_client import generate_multimodal_ocr_with_gemini

MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB
HEAVY_DOC_CHUNK_THRESHOLD = 25_000

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".jpg", ".jpeg", ".png", ".webp"}

MIME_BY_EXTENSION = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

BACKEND_ROOT = Path(__file__).resolve().parents[2]
STORAGE_CASES_DIR = BACKEND_ROOT / "storage" / "cases"

_CRITICAL_LEGAL_SIGNAL_RE = re.compile(
    r"(?:"
    r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"
    r"|\b\d{4}-\d{2}-\d{2}\b"
    r"|\b\d{10}(?:001)?\b"
    r"|\b\d{5}-\d{4}-\d{4,6}\b"
    r"|(?:USD|\$)\s*\d+(?:[.,]\d{1,3})*"
    r"|resuelve|parte\s+resolutiva|administrando\s+justicia|por\s+tanto|pretensi[oó]n"
    r"|petici[oó]n\s+concreta|cuant[ií]a|actor|demandado|comparec|imputad|procesad"
    r"|boleta|citaci[oó]n|sentencia|resoluci[oó]n\s+n|fallo|condena|indemniz"
    r")",
    re.IGNORECASE,
)


class DocumentValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class ProcessedDocumentResult:
    nombre_archivo: str
    tipo_mime: str
    ruta_almacenamiento: str
    texto_extraido: str
    metodo_extraccion: str


def split_legal_text_into_chunks(
    text: str,
    *,
    chunk_size: int = 12_000,
    overlap: int = 500,
) -> List[str]:
    """Divide textos judiciales extensos en bloques coherentes respetando párrafos/oraciones."""
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    if len(cleaned) <= chunk_size:
        return [cleaned]

    chunks: List[str] = []
    n = len(cleaned)
    start = 0
    safe_overlap = max(0, min(overlap, chunk_size // 4))

    while start < n:
        end = min(n, start + chunk_size)
        if end < n:
            split_para = cleaned.rfind("\n\n", start + chunk_size // 2, end)
            split_line = cleaned.rfind("\n", start + chunk_size // 2, end)
            split_sent = cleaned.rfind(". ", start + chunk_size // 2, end)
            cut = max(split_para, split_line, split_sent + 1 if split_sent != -1 else -1)
            if cut > start + chunk_size // 3:
                end = cut
        chunk = cleaned[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= n:
            break
        start = max(end - safe_overlap, start + 1)
    return chunks


def build_preservative_legal_digest(
    text: str,
    *,
    threshold: int = HEAVY_DOC_CHUNK_THRESHOLD,
    budget: int = 16_000,
) -> str:
    """Si el documento supera `threshold` (ej. 25,000 chars), extrae bloques clave sin desbordar tokens,
    preservando portada/comparecencia, fechas, nombres, cédulas, montos, pretensiones y parte resolutiva.
    """
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= threshold and len(cleaned) <= budget:
        return cleaned

    effective_budget = max(2000, budget)
    head_budget = min(len(cleaned) // 3, int(effective_budget * 0.25))
    tail_budget = min(len(cleaned) // 3, int(effective_budget * 0.30))
    middle_budget = max(800, effective_budget - head_budget - tail_budget)

    head_txt = cleaned[:head_budget].rstrip()
    tail_txt = cleaned[-tail_budget:].lstrip() if tail_budget > 0 else ""

    middle_src = cleaned[head_budget : len(cleaned) - tail_budget] if len(cleaned) > (head_budget + tail_budget) else ""
    chunks = split_legal_text_into_chunks(middle_src, chunk_size=10_000, overlap=300) if middle_src.strip() else []

    extracted_blocks: List[str] = [f"[BLOQUE INICIAL / COMPARECENCIA]\n{head_txt}"]
    used_middle = 0
    seen_lines = set()

    for idx, ch in enumerate(chunks, start=1):
        if used_middle >= middle_budget:
            break
        important_lines: List[str] = []
        for raw_ln in re.split(r"\n+|(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ\[])", ch):
            ln = re.sub(r"\s+", " ", raw_ln).strip()
            if len(ln) < 12:
                continue
            if _CRITICAL_LEGAL_SIGNAL_RE.search(ln):
                key = ln[:120].lower()
                if key not in seen_lines:
                    seen_lines.add(key)
                    important_lines.append(ln[:450])
            if sum(len(x) + 1 for x in important_lines) >= max(400, middle_budget // max(1, len(chunks))):
                break
        if important_lines:
            block_str = f"[EXTRACTO CLAVE BLOQUE {idx}/{len(chunks)}]\n" + "\n".join(important_lines)
            remaining = middle_budget - used_middle
            if len(block_str) > remaining:
                block_str = block_str[:remaining].rstrip()
            extracted_blocks.append(block_str)
            used_middle += len(block_str)

    if tail_txt:
        extracted_blocks.append(f"[PARTE RESOLUTIVA Y CIERRE DEL DOCUMENTO]\n{tail_txt}")

    return "\n\n".join(extracted_blocks)


def _sanitize_filename(filename: str) -> str:
    raw = (filename or "documento").replace("\x00", "")
    base = os.path.basename(raw.replace("\\", "/"))
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).lstrip(".")
    while ".." in cleaned:
        cleaned = cleaned.replace("..", ".")
    return cleaned[:140] or "documento"


def _validate_file_magic_bytes(ext: str, content: bytes, safe_name: str) -> None:
    if ext == ".pdf":
        if not content.lstrip()[:16].startswith(b"%PDF-"):
            raise DocumentValidationError(
                f"El archivo '{safe_name}' tiene extensión .pdf pero su contenido real no corresponde a un PDF válido.",
                status_code=400,
            )
    elif ext == ".docx":
        if not content.startswith(b"PK"):
            raise DocumentValidationError(
                f"El archivo '{safe_name}' no corresponde a un documento Word (.docx) válido.",
                status_code=400,
            )
    elif ext in {".jpg", ".jpeg"}:
        if not content.startswith(b"\xff\xd8\xff"):
            raise DocumentValidationError(
                f"El archivo '{safe_name}' no corresponde a una imagen JPEG válida.",
                status_code=400,
            )
    elif ext == ".png":
        if not content.startswith(b"\x89PNG\r\n\x1a\n"):
            raise DocumentValidationError(
                f"El archivo '{safe_name}' no corresponde a una imagen PNG válida.",
                status_code=400,
            )
    elif ext == ".webp":
        if not (len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP"):
            raise DocumentValidationError(
                f"El archivo '{safe_name}' no corresponde a una imagen WEBP válida.",
                status_code=400,
            )


def validate_file_upload(filename: str, content: bytes, content_type: str | None = None) -> Tuple[str, str]:
    safe_name = _sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise DocumentValidationError(
            f"Extensión '{ext or 'desconocida'}' no permitida. Solo se aceptan: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
            status_code=400,
        )
    if not content:
        raise DocumentValidationError("El archivo enviado está vacío.", status_code=400)
    if len(content) > MAX_FILE_SIZE_BYTES:
        raise DocumentValidationError(
            f"El archivo '{safe_name}' supera el límite máximo permitido de 15 MB.",
            status_code=413,
        )
    _validate_file_magic_bytes(ext, content, safe_name)
    mime = MIME_BY_EXTENSION.get(ext) or (content_type or "application/octet-stream")
    return safe_name, mime


def save_case_document_bytes(case_id: str, doc_id: str, safe_name: str, content: bytes) -> str:
    try:
        clean_case_id = validate_identifier_segment(case_id, label="ID de caso")
        clean_doc_id = validate_identifier_segment(doc_id, label="ID de documento")
        clean_name = _sanitize_filename(safe_name)
        STORAGE_CASES_DIR.mkdir(parents=True, exist_ok=True)
        case_dir = ensure_path_within_directory(STORAGE_CASES_DIR / clean_case_id, STORAGE_CASES_DIR)
        case_dir.mkdir(parents=True, exist_ok=True)
        target_path = ensure_path_within_directory(case_dir / f"{clean_doc_id}_{clean_name}", case_dir)
    except ValueError as exc:
        raise DocumentValidationError(str(exc), status_code=400) from exc

    target_path.write_bytes(content)
    return str(target_path)


def delete_stored_file(ruta_almacenamiento: str) -> None:
    try:
        if not ruta_almacenamiento:
            return
        p = ensure_path_within_directory(Path(ruta_almacenamiento), STORAGE_CASES_DIR)
        if p.exists() and p.is_file():
            p.unlink()
    except Exception:
        pass


def delete_case_storage_dir(case_id: str) -> None:
    try:
        clean_case_id = validate_identifier_segment(case_id, label="ID de caso")
        case_dir = ensure_path_within_directory(
            STORAGE_CASES_DIR / clean_case_id,
            STORAGE_CASES_DIR,
        )
        if case_dir.exists() and case_dir.is_dir():
            shutil.rmtree(case_dir, ignore_errors=True)
    except Exception:
        pass


def _extract_docx_text(content: bytes) -> str:
    try:
        doc = DocxDocument(BytesIO(content))
    except Exception as exc:
        raise DocumentValidationError("No se pudo abrir el archivo Word (.docx); verifica que no esté dañado.", status_code=400) from exc
    chunks: List[str] = []
    for p in doc.paragraphs:
        txt = p.text.strip()
        if txt:
            chunks.append(txt)
    for table in doc.tables:
        for row in table.rows:
            row_cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(row_cells):
                chunks.append(" | ".join(row_cells))
    return "\n".join(chunks).strip()


def _extract_pdf_digital_and_images(
    content: bytes, max_ocr_pages: int = 10
) -> Tuple[str, int, List[Tuple[bytes, str]], List[int]]:
    try:
        doc = pymupdf.open(stream=content, filetype="pdf")
    except Exception as exc:
        raise DocumentValidationError("No se pudo abrir el archivo PDF; puede estar dañado o cifrado.", status_code=400) from exc
    try:
        total_pages = len(doc)
        pages_text: List[str] = []
        scanned_candidate_indices: List[int] = []
        for idx in range(total_pages):
            page = doc[idx]
            txt = (page.get_text("text") or "").strip()
            pages_text.append(txt)
            useful_page_chars = len(re.sub(r"\s+", "", txt))
            try:
                has_embedded_images = len(page.get_images(full=False)) > 0
            except Exception:
                has_embedded_images = False
            # Si esta página individual prácticamente no tiene texto o es un escaneo/imagen incrustada con muy poco texto OCR previo
            if useful_page_chars < 80 or (has_embedded_images and useful_page_chars < 180):
                scanned_candidate_indices.append(idx)

        combined = "\n\n".join([t for t in pages_text if t]).strip()
        if not scanned_candidate_indices:
            return combined, total_pages, [], []

        # Regla crítica: preservar primeras páginas + últimas páginas resolutivas entre las páginas escaneadas
        if len(scanned_candidate_indices) <= max_ocr_pages:
            sample_pages = scanned_candidate_indices
        else:
            head_n = max(1, (max_ocr_pages * 6) // 10)
            tail_n = max(1, max_ocr_pages - head_n)
            sample_pages = sorted(
                set(scanned_candidate_indices[:head_n] + scanned_candidate_indices[-tail_n:])
            )

        render_dpi = 190 if len(sample_pages) <= 6 else 155
        rendered_images: List[Tuple[bytes, str]] = []
        for idx in sample_pages:
            pix = doc[idx].get_pixmap(dpi=render_dpi)
            rendered_images.append((pix.tobytes("jpeg", jpg_quality=85), "image/jpeg"))
        return combined, total_pages, rendered_images, [i + 1 for i in sample_pages]
    finally:
        doc.close()


def _prepare_image_for_ocr(content: bytes, mime: str) -> Tuple[bytes, str]:
    """Optimiza fotos pesadas de celular/escáner (> 2 MB) a JPEG nítido <= 2000px para OCR rápido y estable."""
    if len(content) <= 2 * 1024 * 1024:
        return content, mime
    doc = None
    try:
        doc = pymupdf.open(stream=content, filetype=mime.split("/")[-1])
        page = doc[0]
        rect = page.rect
        max_dim = max(rect.width, rect.height, 1.0)
        zoom = min(1.0, 2000.0 / max_dim)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        out = pix.tobytes("jpeg", jpg_quality=82)
        return out, "image/jpeg"
    except Exception:
        return content, mime
    finally:
        if doc is not None:
            doc.close()


OCR_LEGAL_PROMPT = (
    "Eres un perito especialista en OCR jurídico ecuatoriano (cédulas de ciudadanía, matrículas vehiculares, actas de sorteo, "
    "historias laborales IESS, sentencias, formularios oficiales, partes, boletas y actas mixtas). "
    "Transcribe íntegramente y con absoluta fidelidad TANTO el texto impreso/a computadora COMO las anotaciones, casillas, sellos y firmas manuscritas. "
    "REGLAS CRÍTICAS DE PRECISIÓN:\n"
    "1) Preserva textualmente TODOS los identificadores: números de cédula/NUI/RUC (incluyendo guión si figura, ej. 171197546-4 / 1711975464), "
    "números de juicio SATJE (ej. 17981-2026-04465), noticia del delito (NDD), números de boleta, placas vehiculares (ej. ABC-1234), "
    "teléfonos celulares/convencionales, correos electrónicos, direcciones completas (provincia, cantón, parroquia, barrio, calles, numeración), "
    "fechas exactas, edades, montos ($), tipo de servicio (PARTICULAR/COMERCIAL) y nombres propios completos.\n"
    "2) Cuando un campo o formulario tenga etiqueta impresa seguida del dato o anotación manuscrita, presérvalos juntos en una misma línea (ej. 'NUI: 171197546-4', 'Dirección: ...', 'Teléfono: ...').\n"
    "3) NO inventes ni completes datos ilegibles; si una palabra es ilegible indica [ilegible].\n"
    "4) Devuelve únicamente la transcripción completa y ordenada por página/sección."
)


class HybridDocumentProcessor:
    """Capa 8: Extractor híbrido (.docx, .pdf digital/escaneado y .jpg/.png/.webp con Gemini Multimodal)."""

    @property
    def settings(self):
        return get_settings()

    async def process_and_store(
        self,
        *,
        case_id: str,
        doc_id: str,
        filename: str,
        content: bytes,
        content_type: str | None,
        telemetry: CaseTelemetry,
    ) -> ProcessedDocumentResult:
        safe_name, mime = validate_file_upload(filename, content, content_type)
        ext = Path(safe_name).suffix.lower()
        stored_path = await asyncio.to_thread(save_case_document_bytes, case_id, doc_id, safe_name, content)

        if ext == ".docx":
            text = await asyncio.to_thread(_extract_docx_text, content)
            return ProcessedDocumentResult(
                nombre_archivo=safe_name,
                tipo_mime=mime,
                ruta_almacenamiento=stored_path,
                texto_extraido=text,
                metodo_extraccion="python_docx",
            )

        if ext == ".pdf":
            digital_text, total_pages, scanned_images, scanned_page_nums = await asyncio.to_thread(
                _extract_pdf_digital_and_images, content
            )
            if not scanned_images:
                return ProcessedDocumentResult(
                    nombre_archivo=safe_name,
                    tipo_mime=mime,
                    ruta_almacenamiento=stored_path,
                    texto_extraido=digital_text,
                    metodo_extraccion=f"pymupdf_digital ({total_pages} pags)",
                )

            # PDF escaneado o mixto (páginas digitales + páginas escaneadas) -> OCR Multimodal con Gemini
            if self.settings.use_live_llm:
                ocr_text, model_used = await generate_multimodal_ocr_with_gemini(
                    stage="capa_8_ocr_pdf_escaneado",
                    images=scanned_images,
                    prompt=OCR_LEGAL_PROMPT,
                    telemetry=telemetry,
                    preferred_model=getattr(self.settings, "GEMINI_EXTRACTION_MODEL", None) or self.settings.GEMINI_MODEL_FAST,
                )
                merged_parts: List[str] = []
                if digital_text:
                    merged_parts.append(f"[TEXTO DIGITAL DEL PDF]\n{digital_text}")
                if ocr_text.strip():
                    pages_tag = ", ".join(str(p) for p in scanned_page_nums[:12])
                    merged_parts.append(f"[TRANSCRIPCIÓN OCR DE PÁGINAS ESCANEADAS ({pages_tag})]\n{ocr_text.strip()}")
                merged_text = "\n\n".join(merged_parts).strip() or ocr_text
                mode_tag = "hibrido_digital_ocr" if digital_text else "gemini_multimodal_ocr"
                return ProcessedDocumentResult(
                    nombre_archivo=safe_name,
                    tipo_mime=mime,
                    ruta_almacenamiento=stored_path,
                    texto_extraido=merged_text,
                    metodo_extraccion=f"{mode_tag} ({model_used}, {len(scanned_images)}/{total_pages} pags OCR)",
                )

            fallback_text = digital_text or "[PDF escaneado sin texto digital extraíble en modo offline sin GEMINI_API_KEY]"
            return ProcessedDocumentResult(
                nombre_archivo=safe_name,
                tipo_mime=mime,
                ruta_almacenamiento=stored_path,
                texto_extraido=fallback_text,
                metodo_extraccion="pymupdf_scanned_offline_fallback",
            )

        # Imágenes (.jpg, .jpeg, .png, .webp) -> Gemini Multimodal directo
        if self.settings.use_live_llm:
            img_bytes, img_mime = await asyncio.to_thread(_prepare_image_for_ocr, content, mime)
            ocr_text, model_used = await generate_multimodal_ocr_with_gemini(
                stage="capa_8_ocr_imagen",
                images=[(img_bytes, img_mime)],
                prompt=OCR_LEGAL_PROMPT,
                telemetry=telemetry,
                preferred_model=getattr(self.settings, "GEMINI_EXTRACTION_MODEL", None) or self.settings.GEMINI_MODEL_FAST,
            )
            return ProcessedDocumentResult(
                nombre_archivo=safe_name,
                tipo_mime=mime,
                ruta_almacenamiento=stored_path,
                texto_extraido=ocr_text,
                metodo_extraccion=f"gemini_multimodal_imagen ({model_used})",
            )

        return ProcessedDocumentResult(
            nombre_archivo=safe_name,
            tipo_mime=mime,
            ruta_almacenamiento=stored_path,
            texto_extraido=f"[Imagen {safe_name} almacenada; requiere GEMINI_API_KEY activa para OCR multimodal]",
            metodo_extraccion="imagen_offline_fallback",
        )
