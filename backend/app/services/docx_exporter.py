from io import BytesIO
from typing import List

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import RGBColor

from app.domain.legal_catalog import get_matter_or_default
from app.domain.ruling_guards import format_court_full_name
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
        organo_full = format_court_full_name(j.organo)
        add_judicial_paragraph(
            doc,
            f"{idx}. {organo_full} ({j.organo}) — {j.numero_sentencia} [{j.clasificacion}]",
            bold=True,
            align=WD_ALIGN_PARAGRAPH.LEFT,
            space_before=6,
            space_after=2,
            keep_with_next=True,
        )
        if j.ubicacion_extracto:
            add_judicial_paragraph(
                doc,
                f"**Ubicación exacta en el fallo:** {j.ubicacion_extracto}",
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_after=2,
                size_pt=11,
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

    est = strategy_resp.estrategia
    if est.resolucion_antinomias.criterio_art_425_cre or est.resolucion_antinomias.normas_o_derechos_en_colision:
        ant = est.resolucion_antinomias
        _add_section_heading(doc, "5.7 Resolución de Antinomias y Principios (Art. 425 CRE)", level=2)
        if ant.normas_o_derechos_en_colision:
            add_judicial_paragraph(doc, f"**Colisión detectada:** {ant.normas_o_derechos_en_colision}", space_after=3)
        if ant.criterio_art_425_cre:
            add_judicial_paragraph(doc, f"**Criterio Art. 425 CRE:** {ant.criterio_art_425_cre}", space_after=3)
        if ant.principio_interpretativo_aplicable:
            add_judicial_paragraph(doc, f"**Principio aplicable:** {ant.principio_interpretativo_aplicable}", space_after=3)
        if ant.conclusion_aplicativa:
            add_judicial_paragraph(doc, f"**Conclusión aplicativa:** {ant.conclusion_aplicativa}", space_after=4)

    if est.estrategia_dual_planes.plan_a_estrategia_principal or est.estrategia_dual_planes.plan_b_estrategia_subsidiaria:
        planes = est.estrategia_dual_planes
        _add_section_heading(doc, "5.8 Estrategia Dual: Plan A (Principal) y Plan B (Subsidiaria)", level=2)
        if planes.plan_a_estrategia_principal:
            add_judicial_paragraph(doc, f"**Plan A — Estrategia Principal:** {planes.plan_a_estrategia_principal}", space_after=3)
        if planes.plan_b_estrategia_subsidiaria:
            add_judicial_paragraph(doc, f"**Plan B — Estrategia Subsidiaria:** {planes.plan_b_estrategia_subsidiaria}", space_after=3)
        if planes.supuesto_de_activacion_plan_b:
            add_judicial_paragraph(doc, f"**Activación Plan B:** {planes.supuesto_de_activacion_plan_b}", space_after=4)

    if est.estrategia_audiencia.preguntas_clave_contrainterrogatorio or est.estrategia_audiencia.puntos_alegato_apertura:
        aud = est.estrategia_audiencia
        _add_section_heading(doc, f"5.9 Guion Táctico de Audiencia ({aud.tipo_audiencia or 'Audiencia'})", level=2)
        if aud.puntos_alegato_apertura:
            add_judicial_paragraph(doc, "**Puntos clave de alegato de apertura:**", space_after=2)
            _render_list_items(doc, aud.puntos_alegato_apertura)
        if aud.preguntas_clave_contrainterrogatorio:
            add_judicial_paragraph(doc, "**Preguntas clave de contrainterrogatorio:**", space_after=2)
            _render_list_items(doc, aud.preguntas_clave_contrainterrogatorio)
        if aud.puntos_alegato_cierre:
            add_judicial_paragraph(doc, "**Puntos de alegato de cierre:**", space_after=2)
            _render_list_items(doc, aud.puntos_alegato_cierre)

    if est.vulnerabilidades_y_blindaje:
        _add_section_heading(doc, "5.10 Auditoría 'Abogado del Diablo': Vulnerabilidades y Blindaje", level=2)
        vuln_rows = [
            [v.gravedad, v.ataque_probable_contraparte_o_juez, v.como_blindarse_desde_ahora]
            for v in est.vulnerabilidades_y_blindaje
        ]
        add_styled_judicial_table(
            doc,
            headers=["Gravedad", "Ataque Probable (Contraparte / Juez)", "Blindaje Preventivo"],
            rows=vuln_rows,
            col_widths_cm=[2.2, 6.6, 6.7],
            font_size_pt=10.5,
        )

    _add_section_heading(doc, "6. Auditoría ComplianceGuard", level=1)
    comp = strategy_resp.compliance_report
    add_styled_judicial_table(
        doc,
        headers=["Indicador de Control ComplianceGuard", "Resultado Verificado"],
        rows=[
            [f"Cumplimiento exclusivo Ecuador ({comp.regimen_procesal})", "SÍ" if comp.cumple_ecuador_exclusivo else "OBSERVADO"],
            ["Sentencias verificadas citadas", str(len(comp.sentencias_citadas_verificadas))],
            ["Reformas 2025/2026 / CCE aplicadas", str(len(comp.reformas_y_modulaciones_vigentes_aplicadas))],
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
            if ref.jurisprudencia_verificada_citada:
                _add_section_heading(doc, "Jurisprudencia Verificada Citada (CCE / CNJ)", level=3)
                for jr in ref.jurisprudencia_verificada_citada:
                    court_label = format_court_full_name(jr.organo)
                    fecha_txt = f" ({jr.fecha_sentencia})" if getattr(jr, "fecha_sentencia", "") else ""
                    add_judicial_paragraph(
                        doc,
                        f"**{court_label} — {jr.numero_sentencia}{fecha_txt}**",
                        align=WD_ALIGN_PARAGRAPH.LEFT,
                        space_after=2,
                    )
                    if getattr(jr, "ubicacion_extracto", ""):
                        add_judicial_paragraph(
                            doc,
                            f"**Ubicación exacta:** {jr.ubicacion_extracto}",
                            align=WD_ALIGN_PARAGRAPH.LEFT,
                            space_after=2,
                            size_pt=11,
                        )
                    if getattr(jr, "extracto_literal_verificado", ""):
                        add_judicial_blockquote(
                            doc,
                            jr.extracto_literal_verificado,
                            citation_label=jr.ubicacion_extracto or "Extracto literal verificado",
                        )
                    add_judicial_paragraph(doc, f"**Criterio aplicable:** {jr.criterio_aplicable}", space_after=3)
                    if jr.url_fuente:
                        add_judicial_paragraph(
                            doc,
                            f"**Fuente oficial:** {jr.url_fuente}",
                            align=WD_ALIGN_PARAGRAPH.LEFT,
                            space_after=4,
                            size_pt=10.5,
                            color=RGBColor(0x33, 0x41, 0x55),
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


def build_quick_consult_docx(consult: "QuickConsultResponse") -> bytes:
    """Genera un informe jurídico profesional en Word (.docx) A4 para Consultas Rápidas sin símbolos crudos de Markdown."""
    from app.schemas.quick_consult import QuickConsultResponse  # noqa: F401

    doc = Document()
    configure_a4_judicial_page(doc)

    add_judicial_paragraph(
        doc,
        "ANÁLISIS JURÍDICO PROCESAL — REPÚBLICA DEL ECUADOR",
        bold=True,
        align=WD_ALIGN_PARAGRAPH.CENTER,
        space_before=0,
        space_after=10,
        size_pt=14,
        keep_with_next=True,
        color=RGBColor(0x0F, 0x17, 0x2A),
    )

    meta_rows = [
        ["Consulta", consult.pregunta],
        ["Materia Detectada", consult.materia_detectada],
        ["Tipo de Consulta", consult.tipo_consulta.replace("_", " ")],
        [
            "Verificación Normativa",
            "Verificada en vivo contra normativa oficial"
            if consult.verificado_en_vivo
            else "Contrastada con normativa ecuatoriana vigente",
        ],
    ]
    if consult.modelo_usado:
        thinking_lbl = f" (pensamiento {consult.thinking_level_usado.upper()})" if consult.thinking_level_usado else ""
        meta_rows.append(["Motor Jurídico", f"{consult.modelo_usado}{thinking_lbl}"])

    add_styled_judicial_table(
        doc,
        headers=["Parámetro", "Detalle"],
        rows=meta_rows,
        col_widths_cm=[4.5, 11.0],
        font_size_pt=11,
    )

    sec = 1
    if consult.nota_factica_preliminar:
        _add_section_heading(doc, f"{sec}. Nota Fáctica Preliminar", level=1)
        render_markdown_blocks_to_docx(doc, consult.nota_factica_preliminar)
        sec += 1

    _add_section_heading(doc, f"{sec}. Tesis Jurídica y Respuesta Directa", level=1)
    render_markdown_blocks_to_docx(doc, consult.respuesta_directa)
    sec += 1

    if consult.mapa_normativo_exacto:
        _add_section_heading(doc, f"{sec}. Mapa Normativo Exacto Verificado", level=1)
        norm_rows = [
            [
                item.eje_normativo,
                f"{item.cuerpo_legal}\n{item.articulos_exactos} [{item.estado_vigencia}]",
                item.aplicacion_exacta_al_caso,
            ]
            for item in consult.mapa_normativo_exacto
        ]
        add_styled_judicial_table(
            doc,
            headers=["Eje Normativo", "Artículos Exactos", "Aplicación Operativa al Caso"],
            rows=norm_rows,
            col_widths_cm=[3.8, 4.5, 7.2],
            font_size_pt=10.5,
        )
        sec += 1

    if consult.diagnostico_tecnico_procesal:
        _add_section_heading(doc, f"{sec}. Diagnóstico Técnico-Procesal", level=1)
        render_markdown_blocks_to_docx(doc, consult.diagnostico_tecnico_procesal)
        sec += 1

    if consult.alcance_y_limites_reales and (
        consult.alcance_y_limites_reales.que_si_produce_o_gana
        or consult.alcance_y_limites_reales.que_no_produce_y_riesgos
    ):
        _add_section_heading(doc, f"{sec}. Alcance Real y Límites Procesales", level=1)
        if consult.alcance_y_limites_reales.que_si_produce_o_gana:
            _add_section_heading(doc, "Qué SÍ produce / Ventajas Consolidadas", level=2)
            _render_list_items(doc, consult.alcance_y_limites_reales.que_si_produce_o_gana)
        if consult.alcance_y_limites_reales.que_no_produce_y_riesgos:
            _add_section_heading(doc, "Qué NO produce / Riesgos a Evitar en Audiencia", level=2)
            _render_list_items(doc, consult.alcance_y_limites_reales.que_no_produce_y_riesgos)
        sec += 1

    if consult.hoja_de_ruta_estrategica:
        _add_section_heading(doc, f"{sec}. Hoja de Ruta Estratégica", level=1)
        for idx, item in enumerate(consult.hoja_de_ruta_estrategica, start=1):
            _add_section_heading(doc, f"{idx}. {item.fase}: {item.titulo}", level=2)
            _render_list_items(doc, item.actuaciones_concretas)
            if item.fundamento_legal:
                add_judicial_paragraph(doc, f"**Fundamento legal:** {item.fundamento_legal}", space_after=2)
            if item.limites_recursivos:
                add_judicial_paragraph(doc, f"**Límites recursivos:** {item.limites_recursivos}", space_after=4)
        sec += 1

    if consult.regimenes_o_supuestos:
        _add_section_heading(doc, f"{sec}. Escenarios y Regímenes Aplicables", level=1)
        _render_list_items(doc, consult.regimenes_o_supuestos)
        sec += 1

    if consult.tabla_escalas_o_comparativa and consult.tabla_escalas_o_comparativa.filas:
        _add_section_heading(doc, f"{sec}. {consult.tabla_escalas_o_comparativa.titulo}", level=1)
        cols = consult.tabla_escalas_o_comparativa.columnas
        col_w = round(15.5 / max(1, len(cols)), 2)
        add_styled_judicial_table(
            doc,
            headers=cols,
            rows=consult.tabla_escalas_o_comparativa.filas,
            col_widths_cm=[col_w] * len(cols),
            font_size_pt=10,
        )
        sec += 1

    if consult.procedimiento_paso_a_paso:
        _add_section_heading(doc, f"{sec}. Procedimiento Paso a Paso", level=1)
        step_rows = [
            [f"Paso {p.paso}", p.accion, p.ante_quien, p.plazo_o_requisito]
            for p in consult.procedimiento_paso_a_paso
        ]
        add_styled_judicial_table(
            doc,
            headers=["Paso", "Actuación", "Autoridad", "Plazo / Requisito"],
            rows=step_rows,
            col_widths_cm=[1.8, 6.4, 3.6, 3.7],
            font_size_pt=10.5,
        )
        sec += 1

    if consult.base_legal_exacta:
        _add_section_heading(doc, f"{sec}. Base Legal Exacta Vigente", level=1)
        for idx, b in enumerate(consult.base_legal_exacta, start=1):
            ver_tag = f" | {b.verificacion_literal}" if b.verificacion_literal else ""
            add_judicial_paragraph(
                doc,
                f"{idx}. {b.cuerpo_legal} — {b.numero_articulo} [{b.estado_vigencia}{ver_tag}]",
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_before=5,
                space_after=2,
                keep_with_next=True,
            )
            add_judicial_paragraph(doc, b.resumen_norma, space_after=2)
            if b.extracto_verificado:
                add_judicial_blockquote(doc, b.extracto_verificado, citation_label="Texto contrastado")
        sec += 1

    if consult.jurisprudencia_citada:
        _add_section_heading(doc, f"{sec}. Jurisprudencia Verificada (CCE / CNJ)", level=1)
        for idx, j in enumerate(consult.jurisprudencia_citada, start=1):
            court_label = format_court_full_name(j.organo)
            fecha_txt = f" ({j.fecha_sentencia})" if j.fecha_sentencia else ""
            add_judicial_paragraph(
                doc,
                f"{idx}. {court_label} — {j.numero_sentencia}{fecha_txt}",
                bold=True,
                align=WD_ALIGN_PARAGRAPH.LEFT,
                space_before=5,
                space_after=2,
                keep_with_next=True,
            )
            if j.ubicacion_extracto:
                add_judicial_paragraph(doc, f"**Ubicación exacta:** {j.ubicacion_extracto}", space_after=2)
            if j.extracto_literal_verificado:
                add_judicial_blockquote(doc, j.extracto_literal_verificado, citation_label=j.ubicacion_extracto or "Extracto verificado")
            add_judicial_paragraph(doc, f"**Criterio aplicable:** {j.criterio_aplicable}", space_after=3)
        sec += 1

    if consult.requisitos_y_plazos_clave or consult.alertas_practicas:
        _add_section_heading(doc, f"{sec}. Requisitos, Plazos y Alertas Prácticas", level=1)
        if consult.requisitos_y_plazos_clave:
            _add_section_heading(doc, "Requisitos y Plazos Clave", level=2)
            _render_list_items(doc, consult.requisitos_y_plazos_clave)
        if consult.alertas_practicas:
            _add_section_heading(doc, "Alertas Prácticas de Litigio", level=2)
            _render_list_items(doc, consult.alertas_practicas)

    buffer = BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()
