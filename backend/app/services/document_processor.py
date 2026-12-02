import asyncio
import os
import re
import uuid
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import List, Tuple

import pymupdf
from docx import Document as DocxDocument

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.services.gemini_client import generate_multimodal_ocr_with_gemini

MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB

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


def _sanitize_filename(filename: str) -> str:
    base = os.path.basename(filename or "documento")
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base)
    return cleaned[:140] or "documento"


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
    mime = MIME_BY_EXTENSION.get(ext) or (content_type or "application/octet-stream")
    return safe_name, mime


def save_case_document_bytes(case_id: str, doc_id: str, safe_name: str, content: bytes) -> str:
    case_dir = STORAGE_CASES_DIR / case_id
    case_dir.mkdir(parents=True, exist_ok=True)
    target_path = case_dir / f"{doc_id}_{safe_name}"
    target_path.write_bytes(content)
    return str(target_path)


def delete_stored_file(ruta_almacenamiento: str) -> None:
    try:
        p = Path(ruta_almacenamiento)
        if p.exists() and p.is_file():
            p.unlink()
    except Exception:
        pass


def _extract_docx_text(content: bytes) -> str:
    doc = DocxDocument(BytesIO(content))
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


def _extract_pdf_digital_and_images(content: bytes, max_ocr_pages: int = 8) -> Tuple[str, int, List[Tuple[bytes, str]]]:
    doc = pymupdf.open(stream=content, filetype="pdf")
    try:
        total_pages = len(doc)
        pages_text: List[str] = []
        for idx in range(total_pages):
            txt = doc[idx].get_text("text") or ""
            pages_text.append(txt.strip())

        combined = "\n\n".join([t for t in pages_text if t]).strip()
        useful_chars = len(re.sub(r"\s+", "", combined))
        avg_useful_per_page = useful_chars / max(1, total_pages)

        if avg_useful_per_page >= 80:
            return combined, total_pages, []

        # Regla crítica: PDF escaneado (< 80 caracteres útiles por página) -> JPEG nítido (150 DPI para letra manuscrita e impresa)
        rendered_images: List[Tuple[bytes, str]] = []
        for idx in range(min(total_pages, max_ocr_pages)):
            pix = doc[idx].get_pixmap(dpi=150)
            rendered_images.append((pix.tobytes("jpeg", jpg_quality=82), "image/jpeg"))
        return combined, total_pages, rendered_images
    finally:
        doc.close()


def _prepare_image_for_ocr(content: bytes, mime: str) -> Tuple[bytes, str]:
    """Optimiza fotos pesadas de celular/escáner (> 2 MB) a JPEG nítido <= 2000px para OCR rápido y estable."""
    if len(content) <= 2 * 1024 * 1024:
        return content, mime
    try:
        doc = pymupdf.open(stream=content, filetype=mime.split("/")[-1])
        page = doc[0]
        rect = page.rect
        max_dim = max(rect.width, rect.height, 1.0)
        zoom = min(1.0, 2000.0 / max_dim)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        out = pix.tobytes("jpeg", jpg_quality=82)
        doc.close()
        return out, "image/jpeg"
    except Exception:
        return content, mime


OCR_LEGAL_PROMPT = (
    "Eres un perito especialista en OCR jurídico ecuatoriano (formularios oficiales, partes, boletas y actas mixtas). "
    "Transcribe íntegramente y con absoluta fidelidad TANTO el texto impreso/a computadora COMO las anotaciones, casillas y firmas manuscritas a mano. "
    "REGLAS CRÍTICAS: "
    "1) Preserva textualmente fechas exactas, números de cédula/RUC, montos ($), números de juicio/SATJE, "
    "números de noticia del delito, números de boleta de tránsito, placas vehiculares, direcciones, nombres propios, "
    "sellos, razones de notificación y textos escritos a mano. "
    "2) Cuando un formulario tenga etiqueta impresa seguida de dato escrito a mano, presérvalos juntos con claridad (ej. 'Observaciones: [texto manuscrito]'). "
    "3) NO inventes ni completes datos ilegibles; si una palabra manuscrita es ilegible indica [ilegible]. "
    "4) Devuelve únicamente la transcripción limpia ordenada por página/sección."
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
            digital_text, total_pages, scanned_images = await asyncio.to_thread(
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

            # PDF escaneado -> Fallback Multimodal con Gemini rápido
            if self.settings.use_live_llm:
                ocr_text, model_used = await generate_multimodal_ocr_with_gemini(
                    stage="capa_8_ocr_pdf_escaneado",
                    images=scanned_images,
                    prompt=OCR_LEGAL_PROMPT,
                    telemetry=telemetry,
                    preferred_model=self.settings.GEMINI_MODEL_FAST,
                )
                return ProcessedDocumentResult(
                    nombre_archivo=safe_name,
                    tipo_mime=mime,
                    ruta_almacenamiento=stored_path,
                    texto_extraido=ocr_text,
                    metodo_extraccion=f"gemini_multimodal_ocr ({model_used}, {len(scanned_images)}/{total_pages} pags)",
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
                preferred_model=self.settings.GEMINI_MODEL_FAST,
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
