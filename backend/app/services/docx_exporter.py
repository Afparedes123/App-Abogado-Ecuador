from io import BytesIO
from docx import Document
from docx.shared import Pt

from app.domain.legal_catalog import get_matter_or_default
from app.schemas.strategy import StrategyResponse


def build_strategy_docx(strategy_resp: StrategyResponse) -> bytes:
    """Genera un informe jurídico en formato Word (.docx) respetando el régimen procesal."""
    doc = Document()
    matter = get_matter_or_default(strategy_resp.materia_id)
    is_coip = matter.regimen_procesal == "COIP"
    is_constitucional = matter.regimen_procesal == "LOGJCC_CRE"

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading("DICTAMEN ESTRATÉGICO JURÍDICO — REPÚBLICA DEL ECUADOR", level=0)
    doc.add_paragraph(f"ID del Caso: {strategy_resp.case_id}")
    doc.add_paragraph(f"Materia Jurídica: {strategy_resp.materia_nombre} (Régimen: {matter.regimen_procesal})")
    doc.add_paragraph(f"Cantón / Jurisdicción: {strategy_resp.canton}")
    doc.add_paragraph(f"Postura de Patrocinio: {strategy_resp.postura}")
    doc.add_paragraph(f"Problema Jurídico: {strategy_resp.problema_juridico}")

    doc.add_heading("1. Resumen Estratégico", level=1)
    doc.add_paragraph(strategy_resp.estrategia.resumen_estrategico)

    doc.add_heading("2. Teoría del Caso", level=1)
    doc.add_heading("2.1 Componente Fáctico", level=2)
    doc.add_paragraph(strategy_resp.estrategia.teoria_del_caso.factico)
    doc.add_heading("2.2 Componente Jurídico", level=2)
    doc.add_paragraph(strategy_resp.estrategia.teoria_del_caso.juridico)
    doc.add_heading("2.3 Componente Probatorio", level=2)
    doc.add_paragraph(strategy_resp.estrategia.teoria_del_caso.probatorio)

    doc.add_heading("3. Normativa Vigente Verificada", level=1)
    for idx, n in enumerate(strategy_resp.estrategia.normativa_citable, start=1):
        p = doc.add_paragraph()
        p.add_run(f"{idx}. {n.cuerpo_normativo} — {n.articulo} [{n.estado_vigencia}]\n").bold = True
        p.add_run(f"Aplicación: {n.aplicacion_al_caso}\n")
        p.add_run(f"Fuente oficial: {n.fuente_url}")

    doc.add_heading("4. Jurisprudencia Verificada (CCE / CNJ)", level=1)
    if not strategy_resp.estrategia.jurisprudencia_citable:
        doc.add_paragraph("No se incorporaron precedentes adicionales al no existir fallos con analogía fáctica verificada (score >= 40).")
    for idx, j in enumerate(strategy_resp.estrategia.jurisprudencia_citable, start=1):
        p = doc.add_paragraph()
        p.add_run(f"{idx}. {j.organo} — {j.numero_sentencia} [{j.clasificacion}]\n").bold = True
        p.add_run(f"Ratio decidendi: {j.ratio_decidendi}\n")
        p.add_run(f"Aplicación estratégica: {j.aplicacion_estrategica}\n")
        p.add_run(f"Enlace oficial: {j.url_oficial}")

    if strategy_resp.estrategia.bloque_accionante:
        ba = strategy_resp.estrategia.bloque_accionante
        doc.add_heading("5. Estrategia Específica — ACCIONANTE", level=1)
        doc.add_heading("5.1 Pretensión Técnica", level=2)
        doc.add_paragraph(ba.pretension_tecnica)
        doc.add_heading("5.2 Medidas Cautelares o Providencias", level=2)
        for item in ba.medidas_cautelares_o_preventivas:
            doc.add_paragraph(item, style="List Bullet")
        doc.add_heading("5.3 Mapa de Riesgos Procesales", level=2)
        for item in ba.mapa_riesgos_excepciones:
            doc.add_paragraph(item, style="List Bullet")

    if strategy_resp.estrategia.bloque_accionado:
        bd = strategy_resp.estrategia.bloque_accionado
        titulo_5 = (
            "5. Defensa Técnica — IMPUGNANTE / PRESUNTO CONTRAVENTOR (COIP)"
            if is_coip
            else "5. Defensa Técnica — ACCIONADO"
        )
        doc.add_heading(titulo_5, level=1)
        doc.add_heading(
            "5.1 Objeciones de Competencia, Término y Procedimiento (COIP)"
            if is_coip
            else ("5.1 Causales de Improcedencia (Art. 42 LOGJCC)" if is_constitucional else "5.1 Excepciones Previas Aplicables"),
            level=2,
        )
        for item in bd.excepciones_previas:
            doc.add_paragraph(item, style="List Bullet")
        doc.add_heading(
            "5.2 Vicios del Debido Proceso, Legalidad y Motivación" if is_coip else "5.2 Nulidades Procesales",
            level=2,
        )
        for item in bd.nulidades_procesales:
            doc.add_paragraph(item, style="List Bullet")
        doc.add_heading("5.3 Defensa de Fondo (Atipicidad / Sustento Sustantivo)" if is_coip else "5.3 Defensa de Fondo", level=2)
        doc.add_paragraph(bd.defensa_de_fondo)
        doc.add_heading("5.4 Contradicción de la Prueba y Carga Estatal (Arts. 453-455 COIP)" if is_coip else "5.4 Ataque a la Prueba y Motivación", level=2)
        for item in bd.ataque_prueba_motivacion:
            doc.add_paragraph(item, style="List Bullet")
        doc.add_heading("5.5 Neutralización de Precedentes Adversos", level=2)
        for item in bd.neutralizacion_precedentes_adversos:
            doc.add_paragraph(item, style="List Bullet")
        doc.add_heading(
            "5.6 Pretensión Procesal Defensiva (Inocencia y Devolución Vehicular)"
            if is_coip
            else ("5.6 Improcedencia Constitucional" if is_constitucional else "5.6 Reconvención o Salidas Alternativas"),
            level=2,
        )
        doc.add_paragraph(bd.reconvencion_o_salidas_alternativas)

    doc.add_heading("6. Auditoría ComplianceGuard", level=1)
    comp = strategy_resp.compliance_report
    doc.add_paragraph(
        f"Cumplimiento exclusivo Ecuador ({comp.regimen_procesal}): {'SÍ' if comp.cumple_ecuador_exclusivo else 'OBSERVADO'} | "
        f"Normas derogadas bloqueadas: {len(comp.normas_derogadas_bloqueadas)} | "
        f"Normas extranjeras bloqueadas: {len(comp.normas_extranjeras_bloqueadas)} | "
        f"Sentencias no verificadas bloqueadas: {len(comp.sentencias_no_verificadas_bloqueadas)} | "
        f"Violaciones de régimen procesal: {len(comp.violaciones_regimen_procesal)}"
    )

    if strategy_resp.refinamientos:
        doc.add_heading("7. Consultas de Afinamiento, Análisis Probatorio y Guía Procedimental", level=1)
        for idx, ref in enumerate(strategy_resp.refinamientos, start=1):
            doc.add_heading(f"7.{idx} Consulta [{ref.tipo_detectado}]: {ref.pregunta}", level=2)
            doc.add_paragraph(ref.respuesta_juridica)
            if ref.peso_probatorio_o_alcance:
                p_alc = doc.add_paragraph()
                p_alc.add_run("Alcance / Peso Probatorio: ").bold = True
                p_alc.add_run(ref.peso_probatorio_o_alcance)
            if ref.pasos_procedimentales:
                doc.add_heading("Guía Procedimental Paso a Paso", level=3)
                for paso in ref.pasos_procedimentales:
                    p_paso = doc.add_paragraph()
                    p_paso.add_run(f"Paso {paso.paso} — {paso.autoridad_o_ventanilla}: ").bold = True
                    p_paso.add_run(f"{paso.accion} ")
                    if paso.fundamento_legal:
                        p_paso.add_run(f"[Base legal: {paso.fundamento_legal}]")
            if ref.documentos_a_presentar:
                doc.add_heading("Documentos Requeridos", level=3)
                for doc_item in ref.documentos_a_presentar:
                    doc.add_paragraph(doc_item, style="List Bullet")
            if ref.derivacion_materia.requiere_otra_materia:
                p_der = doc.add_paragraph()
                p_der.add_run(
                    f"Derivación a otra materia ({ref.derivacion_materia.materia_destino_nombre}): "
                ).bold = True
                p_der.add_run(
                    f"{ref.derivacion_materia.motivo} | Vía sugerida: {ref.derivacion_materia.via_y_proceso_sugerido}"
                )
            if ref.elemento_defensa_incorporado:
                p_inc = doc.add_paragraph()
                p_inc.add_run(f"Elemento incorporado a '{ref.seccion_destino}': ").bold = True
                p_inc.add_run(ref.elemento_defensa_incorporado)

    buffer = BytesIO()
    doc.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()
