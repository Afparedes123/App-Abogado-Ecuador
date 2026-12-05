"""
Pruebas automatizadas para Capa 11:
Ficha Consolidada Auto-Llenada del Expediente y Análisis Técnico-Forense de Documentos Adjuntos.
"""

from io import BytesIO
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import pymupdf

from app.main import app

client = TestClient(app)


def _docx_bytes(lines: list[str]) -> bytes:
    doc = DocxDocument()
    for line in lines:
        doc.add_paragraph(line)
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 20
    data = doc.tobytes()
    doc.close()
    return data


def test_capa11_dossier_autofill_strategy_and_anti_placeholder_pleading():
    # 1. Crear caso base en materia Civil
    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "civil_sucesiones",
            "canton": "Cuenca",
            "fechas_clave": "10/03/2026",
            "relato_hechos": (
                "Incumplimiento de contrato de obra civil celebrado en Cuenca. "
                "La contratista recibió anticipo de USD 12,500.00 y pretende cobrar saldo con acta fechada erróneamente."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    # 2. Subir documento PROPIO con datos completos de actor, demandado, cuantía, unidad judicial y proceso
    propio_docx = _docx_bytes(
        [
            "CONTRATO DE OBRA CIVIL Y COMPROBANTE DE PAGO",
            "Unidad Judicial Civil de Cuenca",
            "Juicio N.°: 01333-2026-00412",
            "Actor: Andres Felipe Paredes Mora",
            "Cédula: 0104567890",
            "Estado civil: Casado",
            "Profesión: Ingeniero Civil",
            "Dirección: Av. Remigio Crespo 4-25 y Solano, Cuenca",
            "Correo: andres.paredes@ejemplo.ec",
            "Teléfono: 0991234567",
            "Fecha de suscripción: 10/03/2026",
            "Cuantía: USD 12,500.00",
        ]
    )
    up1 = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={
            "file": (
                "contrato_propio.docx",
                propio_docx,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={
            "origen": "PROPIO",
            "categoria_documental": "CONTRATO_O_ESCRITURA",
            "nota_abogado": "Contrato original suscrito ante notaría",
        },
    )
    assert up1.status_code == 200
    assert up1.json()["dossier_consolidado"] is not None

    # 3. Subir documento CONTRAPARTE con contradicción de fecha/monto y ausencia de motivación
    contra_pdf = _pdf_bytes(
        [
            "ACTA DE LIQUIDACION UNILATERAL",
            "Demandado: Constructora Austral S.A.",
            "RUC: 0190123456001",
            "Lugar de citación: Av. Ordóñez Lasso Km 3, Cuenca",
            "Fecha: 22/04/2026",
            "Se afirma deuda pendiente sin adjuntar planillas aprobadas por monto USD 18,900.00",
        ]
    )
    up2 = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("liquidacion_contraparte.pdf", contra_pdf, "application/pdf")},
        data={
            "origen": "CONTRAPARTE",
            "categoria_documental": "OTRO",
            "nota_abogado": "Acta unilateral sin firma ni respaldo de fiscalización",
        },
    )
    assert up2.status_code == 200

    # 4. Verificar GET /dossier-consolidado y validar campos reales extraídos
    dossier_resp = client.get(f"/api/v1/casos/{case_id}/dossier-consolidado")
    assert dossier_resp.status_code == 200
    dossier = dossier_resp.json()

    actor = dossier["datos_accionante_o_actor"]
    assert actor["nombres_completos"] == "Andres Felipe Paredes Mora"
    assert actor["cedula_o_ruc"] == "0104567890"
    assert actor["estado_civil"] == "Casado"
    assert "Ingeniero" in actor["profesion_ocupacion"]
    assert "Remigio Crespo" in actor["direccion_domicilio"]
    assert actor["correo_electronico"] == "andres.paredes@ejemplo.ec"
    assert actor["fuente_documento"] == "contrato_propio.docx"

    demandado = dossier["datos_accionado_o_demandado"]
    assert "Constructora Austral" in (demandado["nombres_completos"] or "")
    assert "Ordóñez Lasso" in (demandado["lugar_citacion_o_notificacion"] or "")

    proceso = dossier["datos_proceso"]
    assert proceso["numero_proceso_satje"] == "01333-2026-00412"
    assert "12,500.00" in (proceso["cuantia_estimada"] or "")
    assert "Unidad Judicial Civil de Cuenca" in (proceso["unidad_judicial_o_fiscalia"] or "")

    # Línea de tiempo cronológica (10/03/2026 antes que 22/04/2026) y catálogo con fundamento COGEP
    linea = dossier["linea_tiempo_eventos"]
    assert len(linea) == 2
    assert linea[0]["fecha_exacta"] == "10/03/2026"
    assert linea[1]["fecha_exacta"] == "22/04/2026"

    catalogo = dossier["catalogo_pruebas_y_anexos"]
    assert len(catalogo) == 2
    assert catalogo[0]["numero_anexo"] == 1
    assert "COGEP" in catalogo[0]["fundamento_admisibilidad"]

    # Contradicciones preservan ambas fechas/montos en analisis_tecnico_documental
    vicios_txt = " ".join(dossier["analisis_tecnico_documental"]["vicios_y_contradicciones_contraparte"])
    assert "22/04/2026" in vicios_txt or "18,900.00" in vicios_txt
    assert "10/03/2026" in vicios_txt or "12,500.00" in vicios_txt
    assert len(dossier["analisis_tecnico_documental"]["fortalezas_probatorias"]) >= 1
    assert len(dossier["analisis_tecnico_documental"]["hoja_de_ataque_o_defensa_documental"]) >= 1

    # 5. Verificar PUT /dossier-consolidado (edición manual por abogado)
    dossier["datos_proceso"]["juez_o_fiscal"] = "Dr. Rodrigo Alvarado"
    put_resp = client.put(f"/api/v1/casos/{case_id}/dossier-consolidado", json=dossier)
    assert put_resp.status_code == 200
    assert put_resp.json()["datos_proceso"]["juez_o_fiscal"] == "Dr. Rodrigo Alvarado"

    # 6. Construir estrategia (Capa 5) verificando inyección de Capa 11
    est_resp = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONANTE"})
    assert est_resp.status_code == 200
    est_data = est_resp.json()["estrategia"]
    assert "10/03/2026" in est_data["teoria_del_caso"]["factico"]
    assert "contrato_propio.docx" in est_data["teoria_del_caso"]["probatorio"]

    # 7. Generar escrito DEMANDA_COGEP SIN llenar el formulario manual -> debe auto-llenar desde Capa 11
    #    y PROHIBIDO dejar [COMPLETAR: ...] en los datos ya extraídos
    gen_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "DEMANDA_COGEP"},
    )
    assert gen_resp.status_code == 200
    pleading = gen_resp.json()
    md = pleading["contenido_markdown"]
    placeholders_joined = " ".join(pleading["placeholders_pendientes"]).upper()

    assert "Andres Felipe Paredes Mora" in md
    assert "0104567890" in md
    assert "Casado" in md
    assert "Ingeniero Civil" in md
    assert "Remigio Crespo" in md
    assert "andres.paredes@ejemplo.ec" in md
    assert "Constructora Austral" in md
    assert "Ordóñez Lasso" in md
    assert "12,500.00" in md
    assert "Anexo 1" in md
    assert "ANEXO 1: contrato_propio.docx" in md
    assert "ANEXO 2: liquidacion_contraparte.pdf" in md

    # Ningún placeholder innecesario sobre los datos que SÍ existen en ConsolidatedDossierData
    for forbidden in (
        "NOMBRE COMPLETO DEL COMPARECIENTE",
        "CÉDULA / RUC DEL COMPARECIENTE",
        "ESTADO CIVIL",
        "PROFESIÓN",
        "DIRECCIÓN DOMICILIARIA",
        "CORREO ELECTRÓNICO DEL COMPARECIENTE",
        "NOMBRE DE LA CONTRAPARTE",
        "CITACIÓN",
        "CUANTÍA",
    ):
        assert forbidden not in placeholders_joined
