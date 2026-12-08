import re
from io import BytesIO
from typing import List, Optional, Tuple

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from app.schemas.pleadings import GeneratedPleadingStructure

PLACEHOLDER_PATTERN = re.compile(r"(\[COMPLETAR:[^\]]+\])")
MARKDOWN_LINK_PATTERN = re.compile(r"\[((?!COMPLETAR:)[^\]]+)\]\((https?://[^)\s]+)\)")
INLINE_TOKEN_PATTERN = re.compile(
    r"(\[COMPLETAR:[^\]]+\]"
    r"|\*\*\*[^*\n]+?\*\*\*"
    r"|\*\*[^*\n]+?\*\*"
    r"|__[^_\n]+?__"
    r"|`[^`\n]+?`"
    r"|(?<!\*)\*(?!\s)[^*\n]+?(?<!\s)\*(?!\*))"
)

HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
UL_LINE_RE = re.compile(r"^(?:[-*•])\s+(.+?)\s*$")
OL_LINE_RE = re.compile(r"^(\d+)[.)]\s+(.+?)\s*$")
HR_LINE_RE = re.compile(r"^(?:---+|\*\*\*+|___+)\s*$")
TABLE_SEP_RE = re.compile(r"^\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$")


def _apply_times_new_roman(run, size_pt: float = 12) -> None:
    run.font.name = "Times New Roman"
    run.font.size = Pt(size_pt)
    rPr = run._r.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rFonts.set(qn(attr), "Times New Roman")


def _set_cell_shading(cell, hex_color: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for child in list(tcPr):
        if child.tag == qn("w:shd"):
            tcPr.remove(child)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    tcPr.append(shd)


def _set_cell_margins(cell, top: int = 80, bottom: int = 80, left: int = 120, right: int = 120) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = parse_xml(
        f'<w:tcMar {nsdecls("w")}>'
        f'<w:top w:w="{top}" w:type="dxa"/>'
        f'<w:bottom w:w="{bottom}" w:type="dxa"/>'
        f'<w:left w:w="{left}" w:type="dxa"/>'
        f'<w:right w:w="{right}" w:type="dxa"/>'
        f'</w:tcMar>'
    )
    tcPr.append(tcMar)


def _mark_row_header(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn("w:tblHeader")) is None:
        trPr.append(OxmlElement("w:tblHeader"))


def _mark_row_cant_split(row) -> None:
    trPr = row._tr.get_or_add_trPr()
    if trPr.find(qn("w:cantSplit")) is None:
        trPr.append(OxmlElement("w:cantSplit"))


def _set_table_borders(table, *, borderless: bool = False) -> None:
    tblPr = table._tbl.tblPr
    for child in list(tblPr):
        if child.tag == qn("w:tblBorders"):
            tblPr.remove(child)
    if borderless:
        borders = parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
            f'</w:tblBorders>'
        )
    else:
        borders = parse_xml(
            f'<w:tblBorders {nsdecls("w")}>'
            f'<w:top w:val="single" w:sz="6" w:space="0" w:color="94A3B8"/>'
            f'<w:left w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="94A3B8"/>'
            f'<w:right w:val="single" w:sz="4" w:space="0" w:color="CBD5E1"/>'
            f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="E2E8F0"/>'
            f'</w:tblBorders>'
        )
    tblPr.append(borders)


def _normalize_inline_links(text: str) -> str:
    def _repl(match: re.Match) -> str:
        label = match.group(1).strip()
        url = match.group(2).strip()
        if url in label:
            return label
        return f"{label} ({url})"

    return MARKDOWN_LINK_PATTERN.sub(_repl, text)


def _emit_leaf_runs(
    paragraph,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    size_pt: float = 12,
    color: Optional[RGBColor] = None,
) -> None:
    cleaned = text.replace("`", "").replace("**", "").replace("__", "")
    parts = PLACEHOLDER_PATTERN.split(cleaned)
    for part in parts:
        if not part:
            continue
        run = paragraph.add_run(part)
        _apply_times_new_roman(run, size_pt=size_pt)
        if PLACEHOLDER_PATTERN.fullmatch(part):
            run.bold = True
            run.italic = False
            run.font.highlight_color = WD_COLOR_INDEX.YELLOW
            run.font.color.rgb = RGBColor(0x11, 0x18, 0x27)
        else:
            run.bold = bold
            run.italic = italic
            if color is not None:
                run.font.color.rgb = color


def add_rich_inline_runs(
    paragraph,
    text: str,
    *,
    bold_default: bool = False,
    italic_default: bool = False,
    size_pt: float = 12,
    color: Optional[RGBColor] = None,
) -> None:
    """Convierte sintaxis inline (**negrita**, *cursiva*, `código`, [texto](url)) a runs nativos sin dejar Markdown crudo."""
    if not text:
        return
    normalized = _normalize_inline_links(text)
    tokens = INLINE_TOKEN_PATTERN.split(normalized)
    for tok in tokens:
        if not tok:
            continue
        if PLACEHOLDER_PATTERN.fullmatch(tok):
            _emit_leaf_runs(
                paragraph,
                tok,
                bold=bold_default,
                italic=italic_default,
                size_pt=size_pt,
                color=color,
            )
        elif tok.startswith("***") and tok.endswith("***") and len(tok) > 6:
            add_rich_inline_runs(
                paragraph,
                tok[3:-3],
                bold_default=True,
                italic_default=True,
                size_pt=size_pt,
                color=color,
            )
        elif (tok.startswith("**") and tok.endswith("**") and len(tok) > 4) or (
            tok.startswith("__") and tok.endswith("__") and len(tok) > 4
        ):
            add_rich_inline_runs(
                paragraph,
                tok[2:-2],
                bold_default=True,
                italic_default=italic_default,
                size_pt=size_pt,
                color=color,
            )
        elif tok.startswith("`") and tok.endswith("`") and len(tok) > 2:
            _emit_leaf_runs(
                paragraph,
                tok[1:-1],
                bold=bold_default,
                italic=italic_default,
                size_pt=size_pt,
                color=color,
            )
        elif tok.startswith("*") and tok.endswith("*") and len(tok) > 2:
            add_rich_inline_runs(
                paragraph,
                tok[1:-1],
                bold_default=bold_default,
                italic_default=True,
                size_pt=size_pt,
                color=color,
            )
        else:
            _emit_leaf_runs(
                paragraph,
                tok,
                bold=bold_default,
                italic=italic_default,
                size_pt=size_pt,
                color=color,
            )


def configure_a4_judicial_page(doc: Document) -> None:
    """Configura hoja A4 judicial (márgenes 3.0 cm izq., 2.5 cm resto), Times New Roman 12 pt e interlineado 1.5."""
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(3.0)  # Margen izquierdo 3.0 cm para empaste judicial
    section.right_margin = Cm(2.5)

    for style_name in ("Normal", "List Bullet", "List Number"):
        if style_name in doc.styles:
            st = doc.styles[style_name]
            st.font.name = "Times New Roman"
            st.font.size = Pt(12)
            st.font.color.rgb = RGBColor(0x11, 0x18, 0x27)
            st.paragraph_format.line_spacing = 1.5
            st.paragraph_format.space_after = Pt(6 if style_name == "Normal" else 4)

    for h_name, h_size in (("Title", 14), ("Heading 1", 13), ("Heading 2", 12), ("Heading 3", 12)):
        if h_name in doc.styles:
            hst = doc.styles[h_name]
            hst.font.name = "Times New Roman"
            hst.font.size = Pt(h_size)
            hst.font.bold = True
            hst.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)
            hst.paragraph_format.line_spacing = 1.25
            hst.paragraph_format.keep_with_next = True


def add_judicial_paragraph(
    doc: Document,
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
    space_before: float = 0,
    space_after: float = 6,
    line_spacing: float = 1.5,
    size_pt: float = 12,
    keep_with_next: bool = False,
    left_indent_cm: Optional[float] = None,
    first_line_indent_cm: Optional[float] = None,
    color: Optional[RGBColor] = None,
) -> None:
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.line_spacing = line_spacing
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.keep_with_next = keep_with_next
    if left_indent_cm is not None:
        p.paragraph_format.left_indent = Cm(left_indent_cm)
    if first_line_indent_cm is not None:
        p.paragraph_format.first_line_indent = Cm(first_line_indent_cm)
    add_rich_inline_runs(
        p,
        text,
        bold_default=bold,
        italic_default=italic,
        size_pt=size_pt,
        color=color,
    )


def add_judicial_blockquote(
    doc: Document,
    text: str,
    *,
    citation_label: str = "",
) -> None:
    """Renderiza extractos literales o citas doctrinales en bloque sangrado con barra lateral formal."""
    if citation_label.strip():
        p_lbl = doc.add_paragraph()
        p_lbl.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_lbl.paragraph_format.left_indent = Cm(1.0)
        p_lbl.paragraph_format.space_before = Pt(4)
        p_lbl.paragraph_format.space_after = Pt(2)
        p_lbl.paragraph_format.keep_with_next = True
        pPr = p_lbl._p.get_or_add_pPr()
        pPr.append(
            parse_xml(
                f'<w:pBdr {nsdecls("w")}>'
                f'<w:left w:val="single" w:sz="18" w:space="10" w:color="334155"/>'
                f'</w:pBdr>'
            )
        )
        pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F8FAFC"/>'))
        add_rich_inline_runs(
            p_lbl,
            citation_label.strip(),
            bold_default=True,
            size_pt=11,
            color=RGBColor(0x1E, 0x29, 0x3B),
        )

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.left_indent = Cm(1.0)
    p.paragraph_format.right_indent = Cm(0.4)
    p.paragraph_format.line_spacing = 1.35
    p.paragraph_format.space_before = Pt(2 if citation_label.strip() else 4)
    p.paragraph_format.space_after = Pt(6)
    pPr = p._p.get_or_add_pPr()
    pPr.append(
        parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'<w:left w:val="single" w:sz="18" w:space="10" w:color="475569"/>'
            f'</w:pBdr>'
        )
    )
    pPr.append(parse_xml(f'<w:shd {nsdecls("w")} w:fill="F8FAFC"/>'))
    add_rich_inline_runs(
        p,
        text.strip(),
        italic_default=True,
        size_pt=11.5,
        color=RGBColor(0x1E, 0x29, 0x3B),
    )


def add_styled_judicial_table(
    doc: Document,
    headers: List[str],
    rows: List[List[str]],
    *,
    col_widths_cm: Optional[List[float]] = None,
    font_size_pt: float = 10.5,
) -> None:
    """Crea tabla nativa con bordes limpios, fila de encabezado repetible (w:tblHeader) y filas indivisibles."""
    if not headers:
        return
    num_cols = len(headers)
    table = doc.add_table(rows=len(rows) + 1, cols=num_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_borders(table, borderless=False)

    header_row = table.rows[0]
    _mark_row_header(header_row)
    _mark_row_cant_split(header_row)
    for col_idx, h_text in enumerate(headers):
        cell = header_row.cells[col_idx]
        if col_widths_cm and col_idx < len(col_widths_cm):
            cell.width = Cm(col_widths_cm[col_idx])
        _set_cell_shading(cell, "1E293B")
        _set_cell_margins(cell, top=100, bottom=100, left=120, right=120)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.line_spacing = 1.2
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        add_rich_inline_runs(
            p,
            h_text.strip(),
            bold_default=True,
            size_pt=font_size_pt,
            color=RGBColor(0xFF, 0xFF, 0xFF),
        )

    for row_idx, row_data in enumerate(rows):
        row = table.rows[row_idx + 1]
        _mark_row_cant_split(row)
        bg = "F8FAFC" if row_idx % 2 == 1 else "FFFFFF"
        for col_idx in range(num_cols):
            cell_text = row_data[col_idx] if col_idx < len(row_data) else ""
            cell = row.cells[col_idx]
            if col_widths_cm and col_idx < len(col_widths_cm):
                cell.width = Cm(col_widths_cm[col_idx])
            _set_cell_shading(cell, bg)
            _set_cell_margins(cell, top=80, bottom=80, left=120, right=120)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.line_spacing = 1.25
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            add_rich_inline_runs(
                p,
                cell_text.strip(),
                bold_default=(col_idx == 0),
                size_pt=font_size_pt,
            )


def _split_md_table_row(line: str) -> List[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.strip() for c in stripped.split("|")]


def render_markdown_blocks_to_docx(
    doc: Document,
    markdown_text: str,
    *,
    skip_top_h1: bool = False,
    default_align=WD_ALIGN_PARAGRAPH.JUSTIFY,
) -> None:
    """Parsea bloques Markdown (#, ##, ###, **, *, >, -, 1., |tabla|) en elementos Word nativos sin sintaxis cruda."""
    lines = markdown_text.splitlines()
    n = len(lines)
    i = 0
    saw_first_content = False

    while i < n:
        raw = lines[i]
        s = raw.strip()
        if not s or HR_LINE_RE.match(s):
            i += 1
            continue

        # Bloque de código con cercas ```
        if s.startswith("```"):
            i += 1
            code_lines: List[str] = []
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i].rstrip())
                i += 1
            if i < n:
                i += 1
            if code_lines:
                add_judicial_blockquote(doc, "\n".join(code_lines))
                saw_first_content = True
            continue

        # Tabla Markdown
        if "|" in s and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_md_table_row(s)
            i += 2
            rows: List[List[str]] = []
            while i < n:
                row_line = lines[i].strip()
                if not row_line or "|" not in row_line or HR_LINE_RE.match(row_line):
                    break
                rows.append(_split_md_table_row(row_line))
                i += 1
            add_styled_judicial_table(doc, headers, rows)
            doc.add_paragraph().paragraph_format.space_after = Pt(2)
            saw_first_content = True
            continue

        # Encabezados # / ## / ### / ####
        h_match = HEADING_LINE_RE.match(s)
        if h_match:
            level = len(h_match.group(1))
            h_title = h_match.group(2).strip()
            if skip_top_h1 and not saw_first_content and level == 1:
                saw_first_content = True
                i += 1
                continue
            saw_first_content = True
            display_title = h_title.upper() if level <= 2 else h_title
            add_judicial_paragraph(
                doc,
                display_title,
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_before=10 if level <= 2 else 6,
                space_after=4,
                size_pt=13 if level == 1 else 12,
                keep_with_next=True,
            )
            i += 1
            continue

        # Cita en bloque (> ...)
        if s.startswith(">"):
            quote_lines: List[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_line = re.sub(r"^>\s?", "", lines[i].strip())
                if q_line:
                    quote_lines.append(q_line)
                i += 1
            if quote_lines:
                add_judicial_blockquote(doc, " ".join(quote_lines))
                saw_first_content = True
            continue

        # Lista con viñetas (- / * / •)
        ul_match = UL_LINE_RE.match(s)
        if ul_match:
            item_text = ul_match.group(1).strip()
            p = doc.add_paragraph(style="List Bullet")
            p.alignment = default_align
            p.paragraph_format.line_spacing = 1.5
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(4)
            add_rich_inline_runs(p, item_text)
            saw_first_content = True
            i += 1
            continue

        # Lista numerada (1. / 1))
        ol_match = OL_LINE_RE.match(s)
        if ol_match:
            num_lbl = ol_match.group(1)
            item_text = ol_match.group(2).strip()
            add_judicial_paragraph(
                doc,
                f"{num_lbl}. {item_text}",
                align=default_align,
                space_after=4,
                left_indent_cm=0.6,
                first_line_indent_cm=-0.6,
            )
            saw_first_content = True
            i += 1
            continue

        # Línea completamente en negrita usada como subtítulo judicial (ej. **SEÑOR JUEZ DE ...**)
        if (
            (s.startswith("**") and s.endswith("**") and len(s) > 4 and s.count("**") == 2)
            or (s.startswith("__") and s.endswith("__") and len(s) > 4 and s.count("__") == 2)
        ):
            saw_first_content = True
            add_judicial_paragraph(
                doc,
                s[2:-2].strip(),
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_before=6,
                space_after=6,
                keep_with_next=True,
            )
            i += 1
            continue

        # Párrafo normal (agrupa líneas contiguas que no inicien otro bloque)
        para_parts = [s]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or nxt.startswith("```")
                or HR_LINE_RE.match(nxt)
                or UL_LINE_RE.match(nxt)
                or OL_LINE_RE.match(nxt)
                or ("|" in nxt and i + 1 < n and TABLE_SEP_RE.match(lines[i + 1].strip()))
            ):
                break
            if (
                nxt.startswith("**")
                and nxt.endswith("**")
                and len(nxt) > 4
                and nxt.count("**") == 2
            ):
                break
            para_parts.append(nxt)
            i += 1

        saw_first_content = True
        add_judicial_paragraph(doc, " ".join(para_parts), align=default_align)


# Alias interno retrocompatible
def _add_formatted_runs_with_placeholders(paragraph, text: str, bold_default: bool = False) -> None:
    add_rich_inline_runs(paragraph, text, bold_default=bold_default)


def _configure_a4_judicial_page(doc: Document) -> None:
    configure_a4_judicial_page(doc)


def build_pleading_docx(
    *,
    structure: Optional[GeneratedPleadingStructure] = None,
    markdown_text: str = "",
) -> bytes:
    """Genera un archivo Word (.docx) A4 con estética judicial ecuatoriana, cero Markdown crudo y placeholders resaltados."""
    doc = Document()
    configure_a4_judicial_page(doc)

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
    add_judicial_paragraph(
        doc,
        s.encabezado_autoridad.upper(),
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_after=8,
        keep_with_next=True,
    )
    if s.referencia_causa.strip():
        add_judicial_paragraph(
            doc,
            s.referencia_causa.upper(),
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_after=10,
            keep_with_next=True,
        )

    render_markdown_blocks_to_docx(doc, s.compareciente_introduccion)

    for sec in s.secciones:
        title = sec.titulo.strip()
        if not title.upper().startswith(sec.numero_romano.upper()):
            title = f"{sec.numero_romano}. {title}"
        add_judicial_paragraph(
            doc,
            title.upper(),
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=10,
            space_after=4,
            keep_with_next=True,
        )
        for p_txt in sec.parrafos:
            if p_txt.strip():
                render_markdown_blocks_to_docx(doc, p_txt.strip())
        for idx, item in enumerate(sec.items_numerados, start=1):
            clean = re.sub(r"^\d+[.)]\s*", "", item.strip())
            add_judicial_paragraph(
                doc,
                f"{idx}. {clean}",
                space_after=4,
                left_indent_cm=0.6,
                first_line_indent_cm=-0.6,
            )

    add_judicial_paragraph(
        doc,
        "PETICIÓN CONCRETA",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=10,
        space_after=4,
        keep_with_next=True,
    )
    for idx, pet in enumerate(s.peticiones_concretas, start=1):
        clean = re.sub(r"^\d+[.)]\s*", "", pet.strip())
        add_judicial_paragraph(
            doc,
            f"{idx}. {clean}",
            space_after=4,
            left_indent_cm=0.6,
            first_line_indent_cm=-0.6,
        )

    if s.anexos:
        add_judicial_paragraph(
            doc,
            "ANEXOS",
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=10,
            space_after=4,
            keep_with_next=True,
        )
        for idx, anx in enumerate(s.anexos, start=1):
            add_judicial_paragraph(
                doc,
                f"{idx}. {anx}",
                space_after=4,
                left_indent_cm=0.6,
                first_line_indent_cm=-0.6,
            )

    add_judicial_paragraph(
        doc,
        "NOTIFICACIONES Y AUTORIZACIÓN",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=10,
        space_after=4,
        keep_with_next=True,
    )
    render_markdown_blocks_to_docx(doc, s.bloque_notificaciones)

    _add_double_signature_block(doc, s.firma_compareciente, s.firma_abogado)


def _render_from_markdown(doc: Document, md: str) -> None:
    lines = md.splitlines()
    comp_sig = "[COMPLETAR: NOMBRE Y FIRMA DEL COMPARECIENTE]"
    abg_sig = "[COMPLETAR: NOMBRE DEL ABOGADO PATROCINADOR — MATRÍCULA N.°]"
    body_lines: List[str] = []

    for ln in lines:
        stripped = ln.strip()
        plain_prefix = stripped.replace("**", "").replace("__", "").strip()
        if plain_prefix.lower().startswith("compareciente:"):
            comp_sig = plain_prefix.split(":", 1)[1].strip() or comp_sig
            continue
        if plain_prefix.lower().startswith("abogado patrocinador:"):
            abg_sig = plain_prefix.split(":", 1)[1].strip() or abg_sig
            continue
        if stripped == "---":
            continue
        body_lines.append(ln)

    render_markdown_blocks_to_docx(doc, "\n".join(body_lines), skip_top_h1=True)
    _add_double_signature_block(doc, comp_sig, abg_sig)


def _add_double_signature_block(doc: Document, firma_compareciente: str, firma_abogado: str) -> None:
    add_judicial_paragraph(
        doc,
        "Es justicia, sírvase proveer.",
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=8,
        space_after=24,
        keep_with_next=True,
    )

    table = doc.add_table(rows=1, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_borders(table, borderless=True)
    _mark_row_cant_split(table.rows[0])
    cells = table.rows[0].cells

    for cell, sig_text in zip(cells, (firma_compareciente, firma_abogado)):
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        add_rich_inline_runs(p, "_______________________________\n" + sig_text, bold_default=False)
