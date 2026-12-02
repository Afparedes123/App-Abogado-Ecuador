"""
Pruebas automatizadas para Capa 8: Bóveda Documental y Análisis Contradictorio de Expediente.
Sube un documento PROPIO (factura/acta) y un documento CONTRAPARTE (boleta/demanda con
contradicción de fecha y monto), verificando extracción real de archivos (.docx y .pdf)
y detección exacta de la contradicción sin inventar datos.
"""

from io import BytesIO
from docx import Document as DocxDocument
from fastapi.testclient import TestClient
import pymupdf

from app.main import app

client = TestClient(app)


def _build_docx_bytes(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    doc = DocxDocument()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_rows:
        tbl = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, val in enumerate(row):
                tbl.cell(r_idx, c_idx).text = val
    buf = BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf.getvalue()


def _build_digital_pdf_bytes(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 60
    for line in lines:
        page.insert_text((50, y), line, fontsize=11)
        y += 20
    data = doc.tobytes()
    doc.close()
    return data


def _build_scanned_like_pdf_bytes() -> bytes:
    # PDF con menos de 80 caracteres útiles (simula documento escaneado sin capa de texto)
    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(50, 50, 300, 200), color=(0, 0, 0))
    data = doc.tobytes()
    doc.close()
    return data


def test_document_vault_upload_extraction_and_contradiction_detection():
    # 1. Crear un caso base en materia Tránsito
    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "transito",
            "canton": "Quito",
            "fechas_clave": "10/05/2026",
            "relato_hechos": (
                "Conductor particular detenido en Quito por presunto transporte comercial sin título habilitante. "
                "Llevaba integrantes de una fundación sin fines de lucro que cubrieron únicamente gastos de diésel."
            ),
        },
    )
    assert diag_resp.status_code == 200
    case_id = diag_resp.json()["case_id"]

    # 2. Subir documento PROPIO (.docx): Factura / Acta de gastos operativos con fecha 10/05/2026 y monto $45.00
    propio_bytes = _build_docx_bytes(
        paragraphs=[
            "ACTA DE REPOSICION DE GASTOS OPERATIVOS - FUNDACION FUTURO INFANTIL",
            "Fecha de traslado solidario: 10/05/2026 en Quito, vehículo placa ABC-1234.",
            "Se deja constancia de que los pasajeros NO pagaron tarifa comercial; "
            "únicamente cubrieron gasto operativo directo de diésel en estación de servicio.",
        ],
        table_rows=[
            ["Concepto", "Comprobante", "Monto"],
            ["Combustible diésel directo", "Factura 001-002-0004512", "USD 45.00"],
        ],
    )
    up_propio = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={
            "file": (
                "acta_gastos_propio.docx",
                propio_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={
            "origen": "PROPIO",
            "categoria_documental": "PRUEBA_DOCUMENTAL",
            "nota_abogado": "Factura pagada directamente en gasolinera",
        },
    )
    assert up_propio.status_code == 200
    doc_propio = up_propio.json()["documento"]
    assert doc_propio["origen"] == "PROPIO"
    assert doc_propio["metodo_extraccion"] == "python_docx"
    assert "10/05/2026" in doc_propio["entidades_extraidas"]["fechas_exactas"]
    assert "USD 45.00" in doc_propio["entidades_extraidas"]["montos"]
    assert "ABC-1234" in doc_propio["entidades_extraidas"]["placas"]
    assert doc_propio["auditoria_adversaria"] is None

    # 3. Subir documento CONTRAPARTE (.pdf digital): Boleta / Parte policial con contradicción de fecha (12/05/2026) y monto ($180.00)
    contra_pdf = _build_digital_pdf_bytes(
        [
            "BOLETA DE CITACION Y PARTE INFORMATIVO DE TRANSITO N. B-998877",
            "Fecha del presunto operativo: 12/05/2026 en Quito, placa ABC-1234.",
            "El agente presume cobro de tarifa comercial por un valor de USD 180.00 sin adjuntar recibo.",
            "Conductor retenido bajo presunto Art. 386 COIP sin motivacion adicional.",
        ]
    )
    up_contra = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("boleta_contraparte.pdf", contra_pdf, "application/pdf")},
        data={
            "origen": "CONTRAPARTE",
            "categoria_documental": "BOLETA_O_PARTE",
            "nota_abogado": "Boleta impugnada con fecha y monto contradictorios",
        },
    )
    assert up_contra.status_code == 200
    body_contra = up_contra.json()
    doc_contra = body_contra["documento"]
    assert doc_contra["origen"] == "CONTRAPARTE"
    assert doc_contra["metodo_extraccion"].startswith("pymupdf_digital")
    assert "12/05/2026" in doc_contra["entidades_extraidas"]["fechas_exactas"]
    assert "USD 180.00" in doc_contra["entidades_extraidas"]["montos"]
    assert doc_contra["auditoria_adversaria"] is not None

    # 4. Verificar que el análisis cruzado detectó las contradicciones exactas sin inventar datos
    cruce = body_contra["cruce_expediente"]
    assert cruce is not None
    contradicciones = cruce["contradicciones_detectadas"]
    assert len(contradicciones) >= 2
    refs = " ".join(c["fecha_o_parrafo_referencia"] + " " + c["afirmacion_contraparte"] for c in contradicciones)
    assert "12/05/2026" in refs
    assert "USD 180.00" in refs
    assert all(c["archivo_contraparte"] == "boleta_contraparte.pdf" for c in contradicciones)
    assert all(c["archivo_propio_o_relato"] == "acta_gastos_propio.docx" for c in contradicciones)

    # 5. Probar regla de PDF escaneado (< 80 caracteres útiles/página)
    scanned_pdf = _build_scanned_like_pdf_bytes()
    up_scan = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("anexo_escaneado.pdf", scanned_pdf, "application/pdf")},
        data={"origen": "PROPIO", "categoria_documental": "OTRO"},
    )
    assert up_scan.status_code == 200
    assert up_scan.json()["documento"]["metodo_extraccion"] == "pymupdf_scanned_offline_fallback"

    # 6. Verificar listado GET, recálculo POST /cruce, inyección en /estrategia y DELETE
    listed = client.get(f"/api/v1/casos/{case_id}/documentos")
    assert listed.status_code == 200
    assert listed.json()["total_documentos"] == 3

    recalc = client.post(f"/api/v1/casos/{case_id}/documentos/cruce")
    assert recalc.status_code == 200
    assert len(recalc.json()["contradicciones_detectadas"]) >= 2

    rediag = client.post(f"/api/v1/casos/{case_id}/rediagnosticar")
    assert rediag.status_code == 200
    assert "acta_gastos_propio.docx" in rediag.json()["diagnostico"]["justificacion_materia"]
    assert "Bóveda Documental" in " ".join(rediag.json()["diagnostico"]["subproblemas_conexos"])

    est = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONADO"})
    assert est.status_code == 200
    assert "acta_gastos_propio.docx" in est.json()["estrategia"]["teoria_del_caso"]["probatorio"]
    assert "boleta_contraparte.pdf" in est.json()["estrategia"]["teoria_del_caso"]["probatorio"]

    # Eliminar el documento escaneado
    scan_id = up_scan.json()["documento"]["id"]
    deleted = client.delete(f"/api/v1/casos/{case_id}/documentos/{scan_id}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True


def test_document_upload_rejects_invalid_extension():
    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "civil_sucesiones",
            "relato_hechos": "Controversia contractual por incumplimiento de promesa de compraventa en Quito.",
            "canton": "Quito",
        },
    )
    case_id = diag_resp.json()["case_id"]
    bad = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("script.exe", b"MZ123", "application/octet-stream")},
        data={"origen": "PROPIO", "categoria_documental": "OTRO"},
    )
    assert bad.status_code == 400


def test_draft_case_with_documents_feeds_initial_diagnosis():
    # 1. Inicializar caso borrador desde Paso 2
    draft_resp = client.post(
        "/api/v1/casos/borrador",
        json={
            "materia_id": "transito",
            "canton": "Quito",
            "relato_hechos": "",
        },
    )
    assert draft_resp.status_code == 200
    draft_case_id = draft_resp.json()["case_id"]

    # 2. Subir documento PROPIO y CONTRAPARTE antes de diagnosticar
    propio_bytes = _build_docx_bytes(
        paragraphs=[
            "COMPROBANTE DE COMBUSTIBLE - REPOSICION DE GASTOS",
            "Fecha: 10/05/2026. Monto: USD 45.00. Sin lucro.",
        ]
    )
    up_p = client.post(
        f"/api/v1/casos/{draft_case_id}/documentos",
        files={
            "file": (
                "combustible_paso2.docx",
                propio_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        data={"origen": "PROPIO", "categoria_documental": "PRUEBA_DOCUMENTAL"},
    )
    assert up_p.status_code == 200

    contra_pdf = _build_digital_pdf_bytes(
        [
            "BOLETA DE CITACION ANT-2026-9999",
            "Fecha infraccion: 12/05/2026 en Quito.",
            "Supuesto cobro comercial de USD 180.00 sin titulo habilitante.",
        ]
    )
    up_c = client.post(
        f"/api/v1/casos/{draft_case_id}/documentos",
        files={"file": ("boleta_paso2.pdf", contra_pdf, "application/pdf")},
        data={"origen": "CONTRAPARTE", "categoria_documental": "BOLETA_O_PARTE"},
    )
    assert up_c.status_code == 200

    # 3. Ejecutar diagnóstico inicial pasando case_id del borrador
    diag_resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "case_id": draft_case_id,
            "materia_id": "transito",
            "canton": "Quito",
            "fechas_clave": "10/05/2026",
            "relato_hechos": (
                "Conductor detenido en Quito por presunta contravención de transporte sin título habilitante, "
                "cuando trasladaba voluntarios sin fines de lucro."
            ),
        },
    )
    assert diag_resp.status_code == 200
    data = diag_resp.json()
    assert data["case_id"] == draft_case_id
    assert "combustible_paso2.docx" in data["diagnostico"]["justificacion_materia"]
    assert "Bóveda Documental" in " ".join(data["diagnostico"]["subproblemas_conexos"])

    listed = client.get(f"/api/v1/casos/{draft_case_id}/documentos")
    assert listed.status_code == 200
    assert listed.json()["total_documentos"] == 2

