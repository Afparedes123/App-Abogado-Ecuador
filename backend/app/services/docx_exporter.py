from io import BytesIO
from typing import List

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import RGBColor

from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import StrategyResponse
from app.services.pleading_docx_exporter import (
    add_judicial_blockquote,
    add_judicial_paragraph,
    add_rich_inline_runs,
    add_styled_judicial_table,
    configure_a4_judicial_page,
    render_markdown_blocks_to_docx,
)


def _add_section_heading(doc: Document, title: str, *, level: int = 1) -> None:
    add_judicial_paragraph(
        doc,
        title.upper() if level == 1 else title,
        bold=True,
        align=WD_ALIGN_PARAGRAPH.LEFT,
        space_before=12 if level == 1 else 8,
        space_after=4,
        size_pt=13 if level == 1 else 12,
        keep_with_next=True,
        color=RGBColor(0x0F, 0x17, 0x2A),
    )


def _render_list_items(doc: Document, items: List[str]) -> None:
    for item in items:
        clean = item.strip()
        if not clean:
            continue
        p = doc.add_paragraph(style="List Bullet")
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.line_spacing = 1.5
        p.paragraph_format.space_before = 0
        add_rich_inline_runs(p, clean)


def build_strategy_docx(strategy_resp: StrategyResponse) -> bytes:
    """Genera un dictamen jurídico estratégico en Word (.docx) A4 con formato judicial y cero Markdown crudo."""
    doc = Document()
    configure_a4_judicial_page(doc)

    matter = get_matter_or_default(strategy_resp.materia_id)
    is_coip = matter.regimen_procesal == "COIP"
    is_constitucional = matter.regimen_procesal == "LOGJCC_CRE"

    add_judicial_paragraph(
        doc,
        "DICTAMEN ESTRATÉGICO JURÍDICO — REPÚBLICA DEL ECUADOR",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.CENTER,
        space_before=0,
        space_after=12,
        size_pt=14,
        keep_with_next=True,
        color=RGBColor(0x0F, 0x17, 0x2A),
    )

    add_styled_judicial_table(
        doc,
        headers=["Parámetro del Expediente", "Detalle Verificado"],
        rows=[
            ["ID del Caso", str(strategy_resp.case_id)],
            ["Materia Jurídica", f"{strategy_resp.materia_nombre} (Régimen: {matter.regimen_procesal})"],
            ["Cantón / Jurisdicción", strategy_resp.canton],
            ["Postura de Patrocinio", strategy_resp.postura],
            ["Problema Jurídico", strategy_resp.problema_juridico],
        ],
        col_widths_cm=[5.2, 10.3],
        font_size_pt=11,
    )

    _add_section_heading(doc, "1. Resumen Estratégico", level=1)
    render_markdown_blocks_to_docx(doc, strategy_resp.estrategia.resumen_estrategico)

    _add_section_heading(doc, "2. Teoría del Caso", level=1)
    _add_section_heading(doc, "2.1 Componente Fáctico", level=2)
    render_markdown_blocks_to_docx(doc, strategy_resp.estrategia.teoria_del_caso.factico)
    _add_section_heading(doc, "2.2 Componente Jurídico", level=2)
    render_markdown_blocks_to_docx(doc, strategy_resp.estrategia.teoria_del_caso.juridico)
    _add_section_heading(doc, "2.3 Componente Probatorio", level=2)
    render_markdown_blocks_to_docx(doc, strategy_resp.estrategia.teoria_del_caso.probatorio)

    _add_section_heading(doc, "3. Normativa Vigente Verificada", level=1)
    if not strategy_resp.estrategia.normativa_citable:
        add_judicial_paragraph(doc, "No se registraron disposiciones normativas verificadas en esta etapa.")
    for idx, n in enumerate(strategy_resp.estrategia.normativa_citable, start=1):
        add_judicial_paragraph(
            doc,
            f"{idx}. {n.cuerpo_normativo} — {n.articulo} [{n.estado_vigencia}]",
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=6,
            space_after=2,
            keep_with_next=True,
        )
        add_judicial_paragraph(doc, f"**Aplicación al caso:** {n.aplicacion_al_caso}", space_after=2)
        if n.fuente_url:
            add_judicial_paragraph(
                doc,
                f"**Fuente oficial:** {n.fuente_url}",
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_after=6,
                size_pt=10.5,
                color=RGBColor(0x33, 0x41, 0x55),
            )

    _add_section_heading(doc, "4. Jurisprudencia Verificada (CCE / CNJ)", level=1)
    if not strategy_resp.estrategia.jurisprudencia_citable:
        add_judicial_paragraph(
            doc,
            "No se incorporaron precedentes adicionales al no existir fallos con analogía fáctica verificada (score >= 40).",
        )
    for idx, j in enumerate(strategy_resp.estrategia.jurisprudencia_citable, start=1):
        add_judicial_paragraph(
            doc,
            f"{idx}. {j.organo} — {j.numero_sentencia} [{j.clasificacion}]",
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=6,
            space_after=2,
            keep_with_next=True,
        )
        if j.extracto_literal_verificado:
            lbl = "Extracto literal verificado"
            if j.ubicacion_extracto:
                lbl += f" ({j.ubicacion_extracto})"
            add_judicial_blockquote(doc, j.extracto_literal_verificado, citation_label=lbl)
        add_judicial_paragraph(doc, f"**Ratio decidendi:** {j.ratio_decidendi}", space_after=3)
        add_judicial_paragraph(doc, f"**Aplicación estratégica:** {j.aplicacion_estrategica}", space_after=3)
        if j.url_oficial:
            add_judicial_paragraph(
                doc,
                f"**Enlace oficial:** {j.url_oficial}",
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_after=6,
                size_pt=10.5,
                color=RGBColor(0x33, 0x41, 0x55),
            )

    if strategy_resp.estrategia.bloque_accionante:
        ba = strategy_resp.estrategia.bloque_accionante
        _add_section_heading(doc, "5. Estrategia Específica — ACCIONANTE", level=1)
        _add_section_heading(doc, "5.1 Pretensión Técnica", level=2)
        render_markdown_blocks_to_docx(doc, ba.pretension_tecnica)
        _add_section_heading(doc, "5.2 Medidas Cautelares o Providencias", level=2)
        _render_list_items(doc, ba.medidas_cautelares_o_preventivas)
        _add_section_heading(doc, "5.3 Mapa de Riesgos Procesales", level=2)
        _render_list_items(doc, ba.mapa_riesgos_excepciones)

    if strategy_resp.estrategia.bloque_accionado:
        bd = strategy_resp.estrategia.bloque_accionado
        titulo_5 = (
            "5. Defensa Técnica — IMPUGNANTE / PRESUNTO CONTRAVENTOR (COIP)"
            if is_coip
            else "5. Defensa Técnica — ACCIONADO"
        )
        _add_section_heading(doc, titulo_5, level=1)
        _add_section_heading(
            doc,
            "5.1 Objeciones de Competencia, Término y Procedimiento (COIP)"
            if is_coip
            else ("5.1 Causales de Improcedencia (Art. 42 LOGJCC)" if is_constitucional else "5.1 Excepciones Previas Aplicables"),
            level=2,
        )
        _render_list_items(doc, bd.excepciones_previas)
        _add_section_heading(
            doc,
            "5.2 Vicios del Debido Proceso, Legalidad y Motivación" if is_coip else "5.2 Nulidades Procesales",
            level=2,
        )
        _render_list_items(doc, bd.nulidades_procesales)
        _add_section_heading(
            doc,
            "5.3 Defensa de Fondo (Atipicidad / Sustento Sustantivo)" if is_coip else "5.3 Defensa de Fondo",
            level=2,
        )
        render_markdown_blocks_to_docx(doc, bd.defensa_de_fondo)
        _add_section_heading(
            doc,
            "5.4 Contradicción de la Prueba y Carga Estatal (Arts. 453-455 COIP)" if is_coip else "5.4 Ataque a la Prueba y Motivación",
            level=2,
        )
        _render_list_items(doc, bd.ataque_prueba_motivacion)
        _add_section_heading(doc, "5.5 Neutralización de Precedentes Adversos", level=2)
        _render_list_items(doc, bd.neutralizacion_precedentes_adversos)
        _add_section_heading(
            doc,
            "5.6 Pretensión Procesal Defensiva (Inocencia y Devolución Vehicular)"
            if is_coip
            else ("5.6 Improcedencia Constitucional" if is_constitucional else "5.6 Reconvención o Salidas Alternativas"),
            level=2,
        )
        render_markdown_blocks_to_docx(doc, bd.reconvencion_o_salidas_alternativas)

    _add_section_heading(doc, "6. Auditoría ComplianceGuard", level=1)
    comp = strategy_resp.compliance_report
    add_styled_judicial_table(
        doc,
        headers=["Indicador de Control ComplianceGuard", "Resultado Verificado"],
        rows=[
            [f"Cumplimiento exclusivo Ecuador ({comp.regimen_procesal})", "SÍ" if comp.cumple_ecuador_exclusivo else "OBSERVADO"],
            ["Normas derogadas bloqueadas", str(len(comp.normas_derogadas_bloqueadas))],
            ["Normas extranjeras bloqueadas", str(len(comp.normas_extranjeras_bloqueadas))],
            ["Sentencias no verificadas bloqueadas", str(len(comp.sentencias_no_verificadas_bloqueadas))],
            ["Violaciones de régimen procesal", str(len(comp.violaciones_regimen_procesal))],
        ],
        col_widths_cm=[10.5, 5.0],
        font_size_pt=11,
    )

    if strategy_resp.refinamientos:
        _add_section_heading(doc, "7. Consultas de Afinamiento, Análisis Probatorio y Guía Procedimental", level=1)
        for idx, ref in enumerate(strategy_resp.refinamientos, start=1):
            _add_section_heading(doc, f"7.{idx} Consulta [{ref.tipo_detectado}]: {ref.pregunta}", level=2)
            render_markdown_blocks_to_docx(doc, ref.respuesta_juridica)
            if ref.peso_probatorio_o_alcance:
                add_judicial_paragraph(doc, f"**Alcance / Peso Probatorio:** {ref.peso_probatorio_o_alcance}")
            if ref.pasos_procedimentales:
                _add_section_heading(doc, "Guía Procedimental Paso a Paso", level=3)
                step_rows = [
                    [
                        f"Paso {paso.paso}",
                        paso.autoridad_o_ventanilla,
                        paso.accion,
                        paso.fundamento_legal or "—",
                    ]
                    for paso in ref.pasos_procedimentales
                ]
                add_styled_judicial_table(
                    doc,
                    headers=["Paso", "Autoridad / Ventanilla", "Acción Procedimental", "Base Legal"],
                    rows=step_rows,
                    col_widths_cm=[1.8, 3.8, 6.7, 3.2],
                    font_size_pt=10.5,
                )
            if ref.documentos_a_presentar:
                _add_section_heading(doc, "Documentos Requeridos", level=3)
                _render_list_items(doc, ref.documentos_a_presentar)
            if ref.derivacion_materia.requiere_otra_materia:
                add_judicial_paragraph(
                    doc,
                    f"**Derivación a otra materia ({ref.derivacion_materia.materia_destino_nombre}):** "
                    f"{ref.derivacion_materia.motivo} | Vía sugerida: {ref.derivacion_materia.via_y_proceso_sugerido}",
                )
            if ref.elemento_defensa_incorporado:
                add_judicial_paragraph(
                    doc,
                    f"**Elemento incorporado a '{ref.seccion_destino}':** {ref.elemento_defensa_incorporado}",
                )

    buffer = BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()
