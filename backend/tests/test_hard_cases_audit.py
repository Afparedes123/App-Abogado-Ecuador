from __future__ import annotations

from datetime import datetime, timedelta
import json
import uuid

from fastapi.testclient import TestClient
import pymupdf

from app.db.models import CasoEscrito, CasoUsuario, SessionLocal
from app.main import app
from app.schemas.pleadings import PleadingGenerateRequest
from app.schemas.strategy import (
    BloqueAccionado,
    NormativaVerificada,
    SentenciaVerificada,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.core.telemetry import CaseTelemetry
from app.services.pleading_generator import PleadingGenerator, _audit_pleading_compliance
from app.services.strategy_engine import ComplianceGuard

client = TestClient(app)


def _make_pdf(text_body: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text_body)
    data = doc.tobytes()
    doc.close()
    return data


def test_caso_1_administrativo_constitucional_caducidad_95_dias_y_pge():
    """Caso 1: Destitución de servidor público sin notificación de pruebas, 95 días después (Art. 306 COGEP vs Art. 42 LOGJCC + PGE Art. 6 LOPGE)."""
    act_date = (datetime.now().date() - timedelta(days=95)).strftime("%d/%m/%Y")

    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "administrativo",
            "canton": "Quito",
            "fechas_clave": f"{act_date} notificación de resolución de destitución (95 días después)",
            "relato_hechos": (
                "Servidor público de carrera del Ministerio de Salud destituido mediante sumario administrativo sin que "
                "jamás se le notifiquen ni corran traslado las pruebas de cargo incorporadas por la autoridad nominadora. "
                "Acude a consulta exactamente 95 días después de emitida la resolución sancionatoria alegando indefensión."
            ),
            "documentos_disponibles": "Acción de personal de destitución, extracto de sumario administrativo sin boleta de notificación de pruebas",
        },
    )
    assert diag_resp.status_code == 200
    d_data = diag_resp.json()
    case_id = d_data["case_id"]

    traps = d_data["auditoria_trampas_procesales"]
    assert traps == d_data["diagnostico"]["auditoria_trampas_procesales"]
    assert traps["computo_caducidad_prescripcion"]["dias_transcurridos"] == 95
    assert traps["computo_caducidad_prescripcion"]["estado_oportunidad"] == "POSIBLEMENTE_CADUCADO_O_PRESCRITO"
    assert "90 días" in traps["computo_caducidad_prescripcion"]["plazo_o_termino_legal_aplicable"]
    assert traps["conflicto_vias_y_subsidiariedad"]["existe_conflicto_o_riesgo"] is True
    assert "42" in traps["conflicto_vias_y_subsidiariedad"]["riesgo_inadmision_o_improcedencia"]
    assert traps["litisconsorcio_y_terceros_obligatorios"]["debe_contar_con_pge"] is True
    assert any("Procuradur" in t for t in traps["litisconsorcio_y_terceros_obligatorios"]["terceros_obligatorios"])
    assert d_data["diagnostico"]["materia_sugerida_id"] == "constitucional"

    # Estrategia en postura ACCIONANTE (evaluando colisión Art. 425 CRE, Plan A/B, Audiencia y Abogado del Diablo)
    est_resp = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONANTE"})
    assert est_resp.status_code == 200
    e_data = est_resp.json()
    assert e_data["compliance_report"]["cumple_ecuador_exclusivo"] is True
    assert e_data["resolucion_antinomias"]["aplica_resolucion_antinomias"] is True
    assert "425" in e_data["resolucion_antinomias"]["criterio_art_425_cre"]
    assert "Acción de Protección" in e_data["estrategia_dual_planes"]["plan_a_estrategia_principal"]
    assert e_data["estrategia_dual_planes"]["plan_b_estrategia_subsidiaria"]
    assert len(e_data["estrategia_audiencia"]["preguntas_clave_contrainterrogatorio"]) >= 3
    assert len(e_data["vulnerabilidades_y_blindaje"]) >= 3
    vulns_text = " ".join(v["ataque_probable_contraparte_o_juez"] for v in e_data["vulnerabilidades_y_blindaje"])
    assert "42" in vulns_text
    assert "Procuradur" in vulns_text

    # Escrito ACCION_DE_PROTECCION_LOGJCC (redirigido automáticamente desde administrativo por trampa de vía)
    pleading_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "ACCION_DE_PROTECCION_LOGJCC",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "Carlos Eduardo Mendoza Vera",
                "cedula_compareciente": "1714567890",
                "nombre_contraparte": "Ministerio de Salud Pública",
            },
        },
    )
    assert pleading_resp.status_code == 200
    p_data = pleading_resp.json()
    md = p_data["contenido_markdown"]
    assert "JURAMENTO" in md.upper()
    assert "10" in md and "LOGJCC" in md.upper()
    assert "PROCURADURÍA GENERAL DEL ESTADO" in md.upper() or "PROCURADURIA GENERAL DEL ESTADO" in md.upper()
    assert "Art. 153 COGEP" not in md
    assert len(p_data["vulnerabilidades_y_blindaje"]) >= 3
    assert p_data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    # Print diagnóstico resumido para trazabilidad en logs pytest -s
    print("\n[CASO 1 HALLAZGOS]:", json.dumps({"traps": traps, "vulns": e_data["vulnerabilidades_y_blindaje"], "auto_fixes": p_data["auto_correcciones_abogado_diablo"]}, ensure_ascii=False))


def test_caso_2_civil_sucesorio_penal_litisconsorcio_y_prejudicialidad():
    """Caso 2: Heredero omitido descubre venta de inmueble sucesorio por hermano mediante poder presuntamente falsificado."""
    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "civil_sucesiones",
            "canton": "Cuenca",
            "fechas_clave": "12/04/2025 escritura pública de compraventa inscrita",
            "relato_hechos": (
                "Heredero omitido descubre que su hermano vendió el bien inmueble sucesorio heredado de su padre fallecido, "
                "utilizando un poder especial presuntamente falsificado ante notaría a favor de un tercero comprador de Cuenca."
            ),
            "documentos_disponibles": "Partida de nacimiento, posesión efectiva, certificado del Registro de la Propiedad y copia de escritura pública de compraventa",
        },
    )
    assert diag_resp.status_code == 200
    d_data = diag_resp.json()
    case_id = d_data["case_id"]
    traps = d_data["auditoria_trampas_procesales"]

    assert traps["litisconsorcio_y_terceros_obligatorios"]["requiere_integracion_litisconsorcio"] is True
    terceros_joined = " ".join(traps["litisconsorcio_y_terceros_obligatorios"]["terceros_obligatorios"]).lower()
    assert "comprador" in terceros_joined
    assert "coherederos" in terceros_joined
    assert traps["procedibilidad_y_prejudicialidad"]["existe_prejudicialidad_penal_civil"] is True
    assert "15 años" in traps["computo_caducidad_prescripcion"]["plazo_o_termino_legal_aplicable"]
    assert traps["conflicto_vias_y_subsidiariedad"]["existe_conflicto_o_riesgo"] is True

    est_resp = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONANTE"})
    assert est_resp.status_code == 200
    e_data = est_resp.json()
    assert e_data["compliance_report"]["cumple_ecuador_exclusivo"] is True
    assert "Petición de Herencia" in e_data["estrategia_dual_planes"]["plan_a_estrategia_principal"]
    assert e_data["estrategia_dual_planes"]["plan_b_estrategia_subsidiaria"]
    assert len(e_data["estrategia_audiencia"]["preguntas_clave_contrainterrogatorio"]) >= 3
    assert len(e_data["vulnerabilidades_y_blindaje"]) >= 3
    assert any("litisconsorcio" in v["ataque_probable_contraparte_o_juez"].lower() for v in e_data["vulnerabilidades_y_blindaje"])

    # Demanda civil ordinaria COGEP con auto-corrección de litisconsorcio necesario + Art. 142 COGEP
    dem_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "DEMANDA_COGEP",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "Lucía Fernanda Cordero Ávila",
                "cedula_compareciente": "0104567891",
                "cuantia": "USD 120,000.00",
                "nombre_contraparte": "Roberto Cordero Ávila y Comprador Tercero Juan Méndez",
            },
        },
    )
    assert dem_resp.status_code == 200
    dem_data = dem_resp.json()
    assert "ART. 142" in dem_data["contenido_markdown"].upper()
    assert "LITISCONSORCIO NECESARIO" in dem_data["contenido_markdown"].upper()
    assert "Art. 644 COIP" not in dem_data["contenido_markdown"]
    assert dem_data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    # Denuncia penal paralela ante Fiscalía (Arts. 327-328, 430 COIP) permitida por prejudicialidad penal-civil detectada
    den_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "DENUNCIA_FISCALIA_COIP",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "Lucía Fernanda Cordero Ávila",
                "cedula_compareciente": "0104567891",
            },
        },
    )
    assert den_resp.status_code == 200
    den_data = den_resp.json()
    assert "430" in den_data["contenido_markdown"]
    assert "Art. 142 COGEP" not in den_data["contenido_markdown"]
    assert "Art. 153 COGEP" not in den_data["contenido_markdown"]
    assert den_data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    print("\n[CASO 2 HALLAZGOS]:", json.dumps({"traps": traps, "vulns": e_data["vulnerabilidades_y_blindaje"], "dem_fixes": dem_data["auto_correcciones_abogado_diablo"]}, ensure_ascii=False))


def test_caso_3_transito_constitucional_celular_y_106_20_in_24():
    """Caso 3: Contravención Art. 386 COIP hace 2 días, retención vehicular, fotos sin orden judicial al celular y dossier completo."""
    boleta_date = (datetime.now().date() - timedelta(days=2)).strftime("%d/%m/%Y")

    draft = client.post(
        "/api/v1/casos/borrador",
        json={
            "materia_id": "transito",
            "canton": "Quito",
            "fechas_clave": f"{boleta_date} 10:15 emisión de boleta",
            "relato_hechos": (
                f"El {boleta_date} (hace 2 días), conductor retenido bajo presunto Art. 386 COIP por transporte comercial con "
                "retención vehicular de 7 días. El agente revisó y tomó fotos al celular del conductor sin orden judicial para presumir "
                "pago en aplicación, pese a que la entrevista escrita del pasajero niega cobro alguno."
            ),
        },
    )
    assert draft.status_code == 200
    case_id = draft.json()["case_id"]

    # Subir dos documentos con datos para ficha auto-llenada (Capa 8 + Capa 11)
    up1 = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("boleta_amt.pdf", _make_pdf(f"BOLETA AMT-2026-88412 del {boleta_date}. Conductor Marco Vinicio Proaño CC 1719988776. Vehículo retenido."), "application/pdf")},
        data={"origen": "CONTRAPARTE", "categoria_documental": "BOLETA_O_PARTE"},
    )
    assert up1.status_code == 200
    up2 = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("entrevista_pasajero.pdf", _make_pdf("ENTREVISTA: Yo soy pasajero y declaro que NO pagué tarifa ni servicio comercial, compartimos viaje sin lucro."), "application/pdf")},
        data={"origen": "PROPIO", "categoria_documental": "PRUEBA_DOCUMENTAL"},
    )
    assert up2.status_code == 200

    # Actualizar ficha consolidada (Capa 11) con datos completos de compareciente y boleta
    dossier_payload = up2.json()["dossier_consolidado"]
    dossier_payload["datos_accionante_o_actor"]["nombres_completos"] = "Marco Vinicio Proaño Salgado"
    dossier_payload["datos_accionante_o_actor"]["cedula_o_ruc"] = "1719988776"
    dossier_payload["datos_accionante_o_actor"]["direccion_domicilio"] = "Av. 10 de Agosto N34-120, Quito"
    dossier_payload["datos_accionante_o_actor"]["correo_electronico"] = "marco.proano@example.ec"
    dossier_payload["datos_proceso"]["numero_boleta_o_acto"] = "AMT-2026-88412"
    put_d = client.put(f"/api/v1/casos/{case_id}/dossier-consolidado", json=dossier_payload)
    assert put_d.status_code == 200

    # Diagnóstico asociado al case_id
    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "case_id": case_id,
            "materia_id": "transito",
            "canton": "Quito",
            "fechas_clave": f"{boleta_date} 10:15 emisión de boleta",
            "relato_hechos": (
                f"El {boleta_date} conductor retenido bajo presunto Art. 386 COIP por transporte comercial con "
                "retención vehicular de 7 días. El agente tomó fotos sin orden judicial al celular del conductor, contradiciendo la entrevista del pasajero."
            ),
            "documentos_disponibles": "boleta_amt.pdf, entrevista_pasajero.pdf",
        },
    )
    assert diag_resp.status_code == 200
    d_data = diag_resp.json()
    traps = d_data["auditoria_trampas_procesales"]
    assert traps["computo_caducidad_prescripcion"]["dias_transcurridos"] == 2
    assert traps["computo_caducidad_prescripcion"]["estado_oportunidad"] == "CRITICO_INMINENTE"
    assert "644" in traps["computo_caducidad_prescripcion"]["plazo_o_termino_legal_aplicable"]
    assert "454.6" in traps["conflicto_vias_y_subsidiariedad"]["riesgo_inadmision_o_improcedencia"]

    # Estrategia en postura ACCIONADO (IMPUGNANTE)
    est_resp = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONADO"})
    assert est_resp.status_code == 200
    e_data = est_resp.json()
    assert e_data["compliance_report"]["cumple_ecuador_exclusivo"] is True
    assert any("106-20-IN/24" in s["numero_sentencia"] for s in e_data["estrategia"]["jurisprudencia_citable"])
    assert "425" in e_data["resolucion_antinomias"]["criterio_art_425_cre"]
    assert "exclusión" in e_data["estrategia_dual_planes"]["plan_b_estrategia_subsidiaria"].lower()
    assert len(e_data["estrategia_audiencia"]["preguntas_clave_contrainterrogatorio"]) >= 3
    assert any("celular" in q.lower() for q in e_data["estrategia_audiencia"]["preguntas_clave_contrainterrogatorio"])
    assert any("celular" in v["ataque_probable_contraparte_o_juez"].lower() for v in e_data["vulnerabilidades_y_blindaje"])

    # Escrito IMPUGNACION_CONTRAVENCION_TRANSITO_COIP con auto-llenado y blindaje celular + 106-20-IN/24
    pleading_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP"},
    )
    assert pleading_resp.status_code == 200
    p_data = pleading_resp.json()
    md = p_data["contenido_markdown"]
    assert "Marco Vinicio Proaño Salgado" in md
    assert "1719988776" in md
    assert "AMT-2026-88412" in md
    assert "106-20-IN/24" in md
    assert "76.4 CRE" in md or "454" in md
    assert "Art. 153 COGEP" not in md
    assert "Art. 142 COGEP" not in md
    # Ningún campo ya existente en ConsolidatedDossierData terminó como [COMPLETAR: ...]
    for ph in p_data["placeholders_pendientes"]:
        low_ph = ph.lower()
        assert "cédula / ruc del compareciente" not in low_ph
        assert "nombre completo del compareciente" not in low_ph
        assert "boleta" not in low_ph
    assert p_data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    # Exportar Word (.docx)
    docx_resp = client.get(f"/api/v1/casos/{case_id}/escritos/{p_data['id']}/exportar-docx")
    assert docx_resp.status_code == 200
    assert len(docx_resp.content) > 2500

    print("\n[CASO 3 HALLAZGOS]:", json.dumps({"traps": traps, "vulns": e_data["vulnerabilidades_y_blindaje"], "compliance": p_data["compliance_report"]}, ensure_ascii=False))


def test_compliance_guard_estricta_bloquea_alucinaciones_en_narrativa_y_refleja_reformas_2026():
    """Valida deterministamente: (1) bloqueo/remoción de sentencias no presentes en bundle, (2) bidireccional COIP↔COGEP, (3) inyección de reforma 2026/CCE."""
    bundle = VerifiedLegalResearchBundle(
        materia_id="transito",
        normativa_verificada=[
            NormativaVerificada(
                cuerpo_normativo="Código Orgánico Integral Penal (COIP)",
                articulo="Art. 386",
                contenido_verificado="Contravención de tránsito de primera clase.",
                estado_vigencia="MODULADA_CCE_2026",
                reforma_detectada="Modulado por Sentencia 106-20-IN/24 y Reforma R.O. 2026 sobre proporcionalidad de retención vehicular.",
                fuente_url="https://www.asambleanacional.gob.ec/coip.pdf",
            )
        ],
        sentencias_favorables=[
            SentenciaVerificada(
                organo="CCE",
                numero_sentencia="Sentencia No. 106-20-IN/24",
                url_oficial="https://esacc.corteconstitucional.gob.ec/106-20-in-24.pdf",
                ratio_decidendi="Retención vehicular proporcional.",
                resumen_factico="Retención vehículo.",
                clasificacion="FAVORABLE",
                relevancia_score=0.95,
            )
        ],
    )

    strat = StrategyPayload(
        resumen_estrategico="Cita legítima Sentencia No. 106-20-IN/24 y cita inventada Sentencia No. 9999-25-EP/26.",
        teoria_del_caso=TeoriaDelCaso(
            factico="Hecho en Quito.",
            juridico="Basado únicamente en norma simple sin mencionar actualización.",
            probatorio="Prueba de tránsito.",
        ),
        bloque_accionado=BloqueAccionado(
            excepciones_previas=["Invoca erróneamente Art. 142 del COGEP en tránsito"],
            nulidades_procesales=[],
            defensa_de_fondo="Además invoca inventada Resolución CNJ No. 88-2025.",
            ataque_prueba_motivacion=[],
            neutralizacion_precedentes_adversos=[],
            reconvencion_o_salidas_alternativas="",
        ),
    )

    sanitized, report = ComplianceGuard.validate_and_sanitize(strat, bundle, regimen_procesal="COIP")
    # 1. Bloqueo y redacción de sentencias no verificadas en narrativas
    assert len(report.sentencias_no_verificadas_bloqueadas) >= 2
    assert "9999-25-EP/26" not in sanitized.resumen_estrategico
    assert "88-2025" not in sanitized.bloque_accionado.defensa_de_fondo
    assert any("106-20-IN/24" in s for s in report.sentencias_citadas_verificadas)
    # 2. Mezcla COGEP en COIP detectada
    assert len(report.violaciones_regimen_procesal) >= 1
    assert report.cumple_ecuador_exclusivo is False
    # 3. Reforma / modulación 2026 obligatoriamente reflejada
    assert len(report.reformas_y_modulaciones_vigentes_aplicadas) == 1
    assert "ACTUALIZACIÓN NORMATIVA" in sanitized.teoria_del_caso.juridico

    # 4. Chequeo bidireccional inverso: COIP procesal (Art. 644/430 COIP) bloqueado dentro de DEMANDA_COGEP
    comp_cogep = _audit_pleading_compliance(
        "Solicito señalamiento de audiencia del Art. 644 del COIP dentro de demanda civil ordinaria.",
        tipo_escrito="DEMANDA_COGEP",
        regimen_procesal="COGEP",
        bundle=bundle,
    )
    assert comp_cogep["cumple_ecuador_exclusivo"] is False
    assert len(comp_cogep["violaciones_regimen_procesal"]) >= 1

    # 5. Sanitizador de escritos inyecta reforma 2026 y bloquea sentencia alucinada
    gen = PleadingGenerator()
    # Verificar coherencia directa en _sanitize_pleading_coherence
    import asyncio

    struct, markdown, _phs, comp_plead, _m = asyncio.run(
        gen.generate_pleading(
            materia_id="transito",
            canton="Quito",
            postura="ACCIONADO",
            relato_hechos="Conductor impugna boleta en término con vehículo retenido.",
            fechas_clave="ayer",
            problema_juridico="¿Procede devolución?",
            diagnostico={},
            bundle=bundle,
            estrategia={},
            refinamientos=[],
            docs_rows=[],
            cruce_expediente=None,
            dossier_consolidado=None,
            request=PleadingGenerateRequest(tipo_escrito="IMPUGNACION_CONTRAVENCION_TRANSITO_COIP"),
            telemetry=CaseTelemetry(),
        )
    )
    assert "106-20-IN/24" in markdown
    assert any("2026" in r or "106-20-IN/24" in r for r in comp_plead["reformas_y_modulaciones_vigentes_aplicadas"])


def test_retrocompatibilidad_con_casos_antiguos_en_base_de_datos():
    """Garantiza que casos guardados antes de Fase 2 (sin los campos nuevos en JSON) sigan cargando, refinando y exportando."""
    legacy_case_id = f"legacy-{uuid.uuid4().hex[:10]}"
    legacy_escrito_id = f"legesc-{uuid.uuid4().hex[:10]}"

    legacy_diag_json = {
        "hechos_relevantes": [
            {
                "orden": 1,
                "fecha_aproximada": "10/01/2025",
                "hecho": "Despido laboral verbal.",
                "relevancia_juridica": "Posible despido intempestivo Art. 188 CT.",
            }
        ],
        "problema_juridico_principal": "¿Procede indemnización por despido intempestivo bajo Art. 188 CT?",
        "subproblemas_conexos": [],
        "via_procedimental_sugerida": "Procedimiento Sumario Laboral (Art. 575 CT)",
        "organo_competente_sugerido": "Unidad Judicial de Trabajo (Quito)",
        "alertas_caducidad_prescripcion": [],
        "lagunas_probatorias": [],
        "materia_corresponde": True,
        "materia_sugerida_id": None,
        "justificacion_materia": "Caso laboral.",
        "articulos_clave": ["Art. 188 CT"],
    }

    legacy_bundle_json = VerifiedLegalResearchBundle(materia_id="laboral").model_dump_json()

    legacy_estrategia_json = {
        "estrategia": {
            "resumen_estrategico": "Resumen histórico pre-Fase 2.",
            "teoria_del_caso": {
                "factico": "Trabajador despedido sin visto bueno.",
                "juridico": "Arts. 185 y 188 del Código del Trabajo.",
                "probatorio": "Mecanizado IESS.",
            },
            "normativa_citable": [],
            "jurisprudencia_citable": [],
            "bloque_accionante": {
                "pretension_tecnica": "Pago de indemnización laboral.",
                "medidas_cautelares_o_preventivas": [],
                "mapa_riesgos_excepciones": [],
            },
            "bloque_accionado": None,
        },
        "compliance_report": {
            "cumple_ecuador_exclusivo": True,
            "regimen_procesal": "COGEP",
            "normas_derogadas_bloqueadas": [],
            "normas_extranjeras_bloqueadas": [],
            "sentencias_no_verificadas_bloqueadas": [],
            "violaciones_regimen_procesal": [],
        },
    }

    legacy_pleading_json = {
        "titulo_documento": "Demanda Laboral Antigua",
        "encabezado_autoridad": "SEÑOR JUEZ DE TRABAJO DE QUITO",
        "referencia_causa": "",
        "compareciente_introduccion": "Yo, Juan Pérez...",
        "secciones": [{"numero_romano": "I", "titulo": "HECHOS", "parrafos": ["Despido verbal."], "items_numerados": []}],
        "peticiones_concretas": ["Pago indemnización."],
        "anexos": ["IESS"],
        "bloque_notificaciones": "Casillero 100.",
        "firma_compareciente": "Juan Pérez",
        "firma_abogado": "Abg. Prueba",
    }

    db = SessionLocal()
    try:
        db.add(
            CasoUsuario(
                id=legacy_case_id,
                materia_id="laboral",
                canton="Quito",
                relato_original="Despido laboral verbal sin visto bueno.",
                fechas_clave="10/01/2025",
                documentos_disponibles="Mecanizado IESS",
                diagnostico_json=json.dumps(legacy_diag_json, ensure_ascii=False),
                problema_juridico_editado="¿Procede indemnización Art. 188 CT?",
                postura="ACCIONANTE",
                investigacion_json=legacy_bundle_json,
                estrategia_json=json.dumps(legacy_estrategia_json, ensure_ascii=False),
                refinamientos_json="[]",
            )
        )
        db.flush()
        db.add(
            CasoEscrito(
                id=legacy_escrito_id,
                case_id=legacy_case_id,
                tipo_escrito="DEMANDA_COGEP",
                titulo="Demanda Laboral Antigua",
                contenido_markdown="# Demanda Laboral Antigua\n\n**SEÑOR JUEZ DE TRABAJO DE QUITO**\n\nDespido verbal.",
                contenido_json=json.dumps(legacy_pleading_json, ensure_ascii=False),
                placeholders_pendientes_json="[]",
                model_used="legacy",
            )
        )
        db.commit()
    finally:
        db.close()

    # Verificar endpoints GET / obtener_caso, exportar-docx, listar escritos y preguntar
    det = client.get(f"/api/v1/casos/{legacy_case_id}")
    assert det.status_code == 200
    docx_exp = client.get(f"/api/v1/casos/{legacy_case_id}/exportar-docx")
    assert docx_exp.status_code == 200 and len(docx_exp.content) > 1500
    esc = client.get(f"/api/v1/casos/{legacy_case_id}/escritos")
    assert esc.status_code == 200 and len(esc.json()) == 1
    assert esc.json()[0]["vulnerabilidades_y_blindaje"] == []
    preg = client.post(
        f"/api/v1/casos/{legacy_case_id}/preguntar",
        json={"pregunta": "¿Prescribió ya la acción laboral o sigue vigente?", "tipo_consulta": "AUTO", "incorporar_a_estrategia": True},
    )
    assert preg.status_code == 200
