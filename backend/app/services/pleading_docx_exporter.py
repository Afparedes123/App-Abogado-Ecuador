import re
from io import BytesIO
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.shared import Cm, Pt

from app.schemas.pleadings import GeneratedPleadingStructure

PLACEHOLDER_PATTERN = re.compile(r"(\[COMPLETAR:[^\]]+\])")


def _add_formatted_runs_with_placeholders(paragraph, text: str, bold_default: bool = False) -> None:
    """Inserta texto en Times New Roman 12pt resaltando en amarillo únicamente los placeholders [COMPLETAR: ...]."""
    parts = PLACEHOLDER_PATTERN.split(text)
    for part in parts:
        if not part:
            continue
        run = paragraph.add_run(part)
        run.font.name = "Times New Roman"
        run.font.size = Pt(12)
        if PLACEHOLDER_PATTERN.fullmatch(part):
            run.bold = True
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
        else:
            run.bold = bold_default


def _configure_a4_judicial_page(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(3.0)  # Margen izquierdo 3.0 cm para empaste judicial
    section.right_margin = Cm(2.5)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Times New Roman"
    normal_style.font.size = Pt(12)
    normal_style.paragraph_format.line_spacing = 1.5
    normal_style.paragraph_format.space_after = Pt(6)


def _add_judicial_paragraph(
    doc: Document,
    text: str,
    *,
    bold: bool = False,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
    space_before: float = 0,
    space_after: float = 6,
) -> None:
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(space_after)
    _add_formatted_runs_with_placeholders(p, text, bold_default=bold)


def build_pleading_docx(
    *,
    structure: Optional[GeneratedPleadingStructure] = None,
    markdown_text: str = "",
) -> bytes:
    """Genera un archivo Word (.docx) A4 con estética judicial ecuatoriana y resaltado de placeholders."""
    doc = Document()
    _configure_a4_judicial_page(doc)

    if structure is not None and not markdown_text.strip():
        _render_from_structure(doc, structure)
    elif markdown_text.strip():
        _render_from_markdown(doc, markdown_text)
    elif structure is not None:
        _render_from_structure(doc, structure)

    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _render_from_structure(doc: Document, s: GeneratedPleadingStructure) -> None:
    _add_judicial_paragraph(
        doc,
        s.encabezado_autoridad.upper(),
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_after=8,
    )
    if s.referencia_causa.strip():
        _add_judicial_paragraph(
            doc,
            s.referencia_causa.upper(),
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_after=10,
        )

    _add_judicial_paragraph(doc, s.compareciente_introduccion, space_after=10)

    for sec in s.secciones:
        title = sec.titulo.strip()
        if not title.upper().startswith(sec.numero_romano.upper()):
            title = f"{sec.numero_romano}. {title}"
        _add_judicial_paragraph(
            doc,
            title.upper(),
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=8,
            space_after=4,
        )
        for p_txt in sec.parrafos:
            if p_txt.strip():
                _add_judicial_paragraph(doc, p_txt.strip())
        for idx, item in enumerate(sec.items_numerados, start=1):
            clean = re.sub(r"^\d+[.)]\s*", "", item.strip())
            _add_judicial_paragraph(doc, f"{idx}. {clean}")

    _add_judicial_paragraph(
        doc,
        "PETICIÓN CONCRETA",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=8,
        space_after=4,
    )
    for idx, pet in enumerate(s.peticiones_concretas, start=1):
        clean = re.sub(r"^\d+[.)]\s*", "", pet.strip())
        _add_judicial_paragraph(doc, f"{idx}. {clean}")

    if s.anexos:
        _add_judicial_paragraph(
            doc,
            "ANEXOS",
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=8,
            space_after=4,
        )
        for idx, anx in enumerate(s.anexos, start=1):
            _add_judicial_paragraph(doc, f"{idx}. {anx}")

    _add_judicial_paragraph(
        doc,
        "NOTIFICACIONES Y AUTORIZACIÓN",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=8,
        space_after=4,
    )
    _add_judicial_paragraph(doc, s.bloque_notificaciones, space_after=18)

    _add_double_signature_block(doc, s.firma_compareciente, s.firma_abogado)


def _render_from_markdown(doc: Document, md: str) -> None:
    lines = md.splitlines()
    comp_sig = "[COMPLETAR: NOMBRE Y FIRMA DEL COMPARECIENTE]"
    abg_sig = "[COMPLETAR: NOMBRE DEL ABOGADO PATROCINADOR — MATRÍCULA N.°]"
    body_lines = []

    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("**Compareciente:**"):
            comp_sig = stripped.replace("**Compareciente:**", "").strip()
            continue
        if stripped.startswith("**Abogado Patrocinador:**"):
            abg_sig = stripped.replace("**Abogado Patrocinador:**", "").strip()
            continue
        if stripped == "---":
            continue
        body_lines.append(ln)

    for idx, ln in enumerate(body_lines):
        s = ln.strip()
        if not s:
            continue
        if idx == 0 and s.startswith("# "):
            # Saltar título Markdown de vista previa y empezar con encabezado formal judicial
            continue
        if s.startswith("## "):
            _add_judicial_paragraph(
                doc,
                s[3:].strip().upper(),
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_before=8,
                space_after=4,
            )
        elif s.startswith("**") and s.endswith("**") and len(s) > 4:
            _add_judicial_paragraph(
                doc,
                s[2:-2].strip(),
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_after=8,
            )
        else:
            _add_judicial_paragraph(doc, s)

    _add_double_signature_block(doc, comp_sig, abg_sig)


def _add_double_signature_block(doc: Document, firma_compareciente: str, firma_abogado: str) -> None:
    _add_judicial_paragraph(doc, "Es justicia, sírvase proveer.", align=WD_ALIGN_PARAGRAPH.LEFT, space_before=6, space_after=24)

    table = doc.add_table(rows=1, cols=2)
    table.autofit = True
    cells = table.rows[0].cells

    for cell, sig_text in zip(cells, (firma_compareciente, firma_abogado)):
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.line_spacing = 1.25
        _add_formatted_runs_with_placeholders(p, "_______________________________\n" + sig_text, bold_default=False)
