"""
Pruebas automatizadas para Capa 9: Motor Generador de Escritos Procesales.
Genera:
1) IMPUGNACION_CONTRAVENCION_TRANSITO_COIP
2) DENUNCIA_FISCALIA_COIP
3) DEMANDA_COGEP
Verifica requisitos legales obligatorios, placeholders [COMPLETAR: ...] para datos faltantes,
reglas de compatibilidad procesal y exportación A4 .docx válida con resaltado amarillo.
"""

from io import BytesIO
from docx import Document as DocxDocument
from docx.enum.text import WD_COLOR_INDEX
from docx.shared import Cm
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def _inspect_docx(docx_bytes: bytes):
    doc = DocxDocument(BytesIO(docx_bytes))
    sec = doc.sections[0]
    full_text = "\n".join(p.text for p in doc.paragraphs)
    highlighted_texts = []
    for p in doc.paragraphs:
        for r in p.runs:
            if r.font.highlight_color == WD_COLOR_INDEX.YELLOW:
                highlighted_texts.append(r.text)
    return doc, sec, full_text, highlighted_texts


def test_pleading_types_compatibility_filter():
    resp = client.get("/api/v1/escritos/tipos?materia_id=transito&postura=ACCIONADO")
    assert resp.status_code == 200
    tipos = [t["tipo_escrito"] for t in resp.json()]
    assert "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP" in tipos
    assert "DEMANDA_COGEP" not in tipos


def test_generate_impugnacion_transito_coip_and_docx():
    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "transito",
            "canton": "Quito",
            "relato_hechos": (
                "Conductor de furgoneta particular detenido en Quito por presunto transporte comercial "
                "sin permiso de operaciones; llevaba integrantes de una fundación sin lucro que cubrieron solo diésel y peaje."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    est = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONADO"})
    assert est.status_code == 200

    # Intentar generar DEMANDA_COGEP en Tránsito debe ser bloqueado (400)
    bad = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "DEMANDA_COGEP"},
    )
    assert bad.status_code == 400

    # Generar IMPUGNACION_CONTRAVENCION_TRANSITO_COIP sin datos personales -> debe crear placeholders
    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP"},
    )
    assert gen.status_code == 200
    data = gen.json()
    md = data["contenido_markdown"]
    assert "644" in md
    assert "386" in md
    assert "153 COGEP" not in md
    assert "154 COGEP" not in md
    assert len(data["placeholders_pendientes"]) >= 3
    assert any("[COMPLETAR:" in ph for ph in data["placeholders_pendientes"])
    assert data["compliance_report"]["cumple_ecuador_exclusivo"] is True

    # Exportar DOCX A4 y validar formato judicial y resaltado de placeholders
    docx_resp = client.get(f"/api/v1/casos/{case_id}/escritos/{data['id']}/exportar-docx")
    assert docx_resp.status_code == 200
    doc, sec, text, highlighted = _inspect_docx(docx_resp.content)
    assert round(sec.page_width.cm, 1) == 21.0
    assert round(sec.page_height.cm, 1) == 29.7
    assert round(sec.left_margin.cm, 1) == 3.0
    assert len(doc.tables) >= 1  # bloque de firmas doble
    assert any("[COMPLETAR:" in h for h in highlighted)


def test_generate_denuncia_fiscalia_coip_and_docx():
    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "penal_vif",
            "canton": "Guayaquil",
            "fechas_clave": "20/05/2026 14:30",
            "relato_hechos": (
                "Persona sufrió sustracción fraudulenta de fondos mediante suplantación bancaria y transferencia no autorizada en Guayaquil."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "DENUNCIA_FISCALIA_COIP"},
    )
    assert gen.status_code == 200
    data = gen.json()
    md = data["contenido_markdown"]
    assert "FISCAL" in md.upper()
    assert "430" in md
    assert "diligencias" in md.lower() or "versión" in md.lower()
    assert "142 COGEP" not in md
    assert len(data["placeholders_pendientes"]) >= 2

    docx_resp = client.get(f"/api/v1/casos/{case_id}/escritos/{data['id']}/exportar-docx")
    assert docx_resp.status_code == 200
    assert len(docx_resp.content) > 2000


def test_generate_demanda_cogep_edit_and_docx():
    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "civil_sucesiones",
            "canton": "Cuenca",
            "relato_hechos": (
                "El promitente vendedor incumplió la promesa de compraventa suscrita por escritura pública en Cuenca "
                "pese a haber recibido el anticipo pactado."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "DEMANDA_COGEP",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "Juan Carlos Pérez",
                "cuantia": "USD 25,000.00",
            },
        },
    )
    assert gen.status_code == 200
    data = gen.json()
    md = data["contenido_markdown"]
    assert "Juan Carlos Pérez" in md
    assert "USD 25,000.00" in md
    assert "ART. 142" in md.upper()
    assert "CUANTÍA" in md.upper()
    assert "ANUNCIO DE LOS MEDIOS DE PRUEBA" in md.upper()
    assert "PRETENSIÓN" in md.upper()
    assert any("[COMPLETAR:" in ph for ph in data["placeholders_pendientes"])

    # Guardar edición manual vía PUT
    edited_md = md.replace("[COMPLETAR: CÉDULA / RUC DEL COMPARECIENTE]", "0102030405")
    upd = client.put(
        f"/api/v1/casos/{case_id}/escritos/{data['id']}",
        json={"contenido_markdown": edited_md},
    )
    assert upd.status_code == 200
    assert "0102030405" in upd.json()["contenido_markdown"]

    # Listar escritos y exportar DOCX actualizado
    listed = client.get(f"/api/v1/casos/{case_id}/escritos")
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    docx_resp = client.get(f"/api/v1/casos/{case_id}/escritos/{data['id']}/exportar-docx")
    assert docx_resp.status_code == 200
    _, _, full_text, _ = _inspect_docx(docx_resp.content)
    assert "0102030405" in full_text


def test_rehydrate_lost_case_and_generate_pleading_and_docx():
    # Simula un case_id que el frontend mantiene tras un reinicio/redeploy de Render Free Tier
    import uuid
    lost_case_id = f"rehyd-{uuid.uuid4()}"
    rehyd = client.post(
        "/api/v1/casos/rehidratar",
        json={
            "case_id": lost_case_id,
            "materia_id": "familia_ninez",
            "canton": "Quito",
            "relato_original": "Demanda de alimentos contra chofer profesional con certificado del SRI en cero.",
            "problema_juridico_actual": "¿Cómo fijar pensión alimenticia acorde a ingresos reales?",
            "postura": "ACCIONADO",
            "diagnostico": {"problema_juridico_principal": "¿Cómo fijar pensión alimenticia acorde a ingresos reales?"},
        },
    )
    assert rehyd.status_code == 200
    assert rehyd.json()["rehydrated"] is True

    gen = client.post(
        f"/api/v1/casos/{lost_case_id}/escritos/generar",
        json={
            "tipo_escrito": "CONTESTACION_DEMANDA_COGEP",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "Carlos Viteri",
                "cedula_compareciente": "1711223344",
                "nombre_abogado": "Abg. Elena Paz",
                "matricula_abogado": "17-2021-456",
            },
        },
    )
    assert gen.status_code == 200
    escrito_id = gen.json()["id"]
    assert "Carlos Viteri" in gen.json()["contenido_markdown"]

    docx_resp = client.get(f"/api/v1/casos/{lost_case_id}/escritos/{escrito_id}/exportar-docx")
    assert docx_resp.status_code == 200
    _, _, full_text, _ = _inspect_docx(docx_resp.content)
    assert "Carlos Viteri" in full_text

