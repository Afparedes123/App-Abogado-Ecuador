from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_and_materias():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"

    mat_resp = client.get("/api/v1/materias")
    assert mat_resp.status_code == 200
    materias = mat_resp.json()
    assert len(materias) == 8


def test_full_case_flow_and_docx_export():
    diag_payload = {
        "materia_id": "laboral",
        "relato_hechos": (
            "El 15 de enero de 2026 el gerente de la empresa impidió el ingreso del trabajador "
            "a su puesto habitual sin existir trámite de visto bueno previo ante el Inspector del Trabajo. "
            "Trabajó de forma continua durante 4 años con afiliación al IESS."
        ),
        "fechas_clave": "15/01/2026 despido verbal",
        "canton": "Quito",
        "documentos_disponibles": "Contrato indefinido, mecanizado IESS, chat de WhatsApp",
    }
    diag_resp = client.post("/api/v1/casos/diagnosticar", json=diag_payload)
    assert diag_resp.status_code == 200
    diag_data = diag_resp.json()
    case_id = diag_data["case_id"]
    assert diag_data["materia_id"] == "laboral"
    assert len(diag_data["diagnostico"]["hechos_relevantes"]) >= 1

    # Editar problema jurídico
    nuevo_problema = "¿Procede el pago de indemnización por despido intempestivo y desahucio conforme al Art. 188 y 185 del Código del Trabajo?"
    patch_resp = client.patch(
        f"/api/v1/casos/{case_id}/problema",
        json={"problema_juridico_editado": nuevo_problema},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["problema_juridico_actual"] == nuevo_problema

    # Construir estrategia ACCIONANTE
    est_resp = client.post(
        f"/api/v1/casos/{case_id}/estrategia",
        json={"postura": "ACCIONANTE"},
    )
    assert est_resp.status_code == 200
    est_data = est_resp.json()
    assert est_data["postura"] == "ACCIONANTE"
    assert est_data["estrategia"]["bloque_accionante"] is not None
    assert est_data["estrategia"]["bloque_accionado"] is None
    assert est_data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    # Exportar a Word (.docx)
    docx_resp = client.get(f"/api/v1/casos/{case_id}/exportar-docx")
    assert docx_resp.status_code == 200
    assert (
        docx_resp.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert len(docx_resp.content) > 1000
