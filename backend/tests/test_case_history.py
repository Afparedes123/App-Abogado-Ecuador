"""
Pruebas automatizadas para Historial de Procesos:
1. Creación de múltiples casos/procesos sin perder ni sobrescribir los anteriores.
2. Listado ordenado por última actualización y búsqueda por texto/materia/partes/SATJE.
3. Borrado individual de un proceso (incluidos documentos en disco y escritos) sin afectar los demás.
4. Borrado completo del historial (`DELETE /api/v1/casos`) limpiando base y almacenamiento.
5. Edición / actualización de borrador (`PATCH /api/v1/casos/{case_id}/borrador`).
"""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.services import document_processor as dp_mod
from app.services import dossier_consolidator as dc_mod
from app.services import pleading_generator as pg_mod

client = TestClient(app)


def _offline_settings():
    return SimpleNamespace(
        GEMINI_API_KEY="",
        GEMINI_MODEL_FAST="gemini-flash-latest",
        GEMINI_MODEL_REASONING="gemini-pro-latest",
        GEMINI_TIMEOUT_SECONDS=30.0,
        GEMINI_MAX_RETRIES=1,
        STAGE_TIMEOUT_SECONDS=30.0,
        use_live_llm=False,
    )


def test_create_multiple_cases_preserves_history_search_and_draft_update(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", _offline_settings)

    tag = uuid.uuid4().hex[:6]

    # Proceso 1: borrador con relato y actualización posterior
    r1 = client.post(
        "/api/v1/casos/borrador",
        json={
            "materia_id": "familia_ninez",
            "canton": "Quito",
            "relato_hechos": f"Proceso 1 alimentos {tag}: demanda contra Juan Perez.",
            "fechas_clave": "10/01/2026",
            "documentos_disponibles": "Cédula",
        },
    )
    assert r1.status_code == 200
    c1 = r1.json()["case_id"]

    r1_patch = client.patch(
        f"/api/v1/casos/{c1}/borrador",
        json={
            "materia_id": "familia_ninez",
            "canton": "Quitumbe",
            "relato_hechos": f"Proceso 1 alimentos {tag} actualizado con historia laboral IESS.",
            "fechas_clave": "10/01/2026; 23/11/2026",
            "documentos_disponibles": "Cédula, Historia IESS",
        },
    )
    assert r1_patch.status_code == 200
    assert r1_patch.json()["updated"] is True

    # Proceso 2: caso diagnosticado en materia laboral (no borra al Proceso 1)
    r2 = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "laboral",
            "canton": "Guayaquil",
            "relato_hechos": f"Proceso 2 despido intempestivo {tag} de trabajadora con 6 años de antigüedad sin liquidación.",
            "fechas_clave": "05/03/2026 despido",
            "documentos_disponibles": "Contrato, Roles de pago",
        },
    )
    assert r2.status_code == 200
    c2 = r2.json()["case_id"]

    # Ambos procesos existen en el historial
    hist = client.get("/api/v1/casos", params={"limit": 100})
    assert hist.status_code == 200
    items = hist.json()
    ids = [it["case_id"] for it in items]
    assert c1 in ids
    assert c2 in ids

    by_id = {it["case_id"]: it for it in items}
    assert by_id[c1]["etapa_actual"] == "BORRADOR"
    assert by_id[c1]["canton"] == "Quitumbe"
    assert by_id[c2]["etapa_actual"] == "DIAGNOSTICADO"
    assert by_id[c2]["canton"] == "Guayaquil"

    # Búsqueda filtrada funciona sin perder precisión
    filtered = client.get("/api/v1/casos", params={"q": f"despido intempestivo {tag}"})
    assert filtered.status_code == 200
    f_ids = [it["case_id"] for it in filtered.json()]
    assert c2 in f_ids
    assert c1 not in f_ids

    # Limpieza individual del test
    client.delete(f"/api/v1/casos/{c1}")
    client.delete(f"/api/v1/casos/{c2}")


def test_delete_individual_case_removes_files_pleadings_and_preserves_others(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", _offline_settings)
    monkeypatch.setattr(dc_mod, "get_settings", _offline_settings)

    tag = uuid.uuid4().hex[:6]

    # Crear Caso A con documento PDF real subido y escrito generado
    r_a = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "transito",
            "canton": "Cuenca",
            "relato_hechos": f"Caso A {tag}: impugnación de boleta de tránsito emitida sin notificación personal.",
            "fechas_clave": "01/04/2026",
            "documentos_disponibles": "Boleta",
        },
    )
    assert r_a.status_code == 200
    case_a = r_a.json()["case_id"]

    fake_pdf = b"%PDF-1.4\n1 0 obj <<>> endobj\ntrailer <<>>\n%%EOF\n"
    r_up = client.post(
        f"/api/v1/casos/{case_a}/documentos",
        files={"file": ("boleta_transito.pdf", fake_pdf, "application/pdf")},
        data={
            "origen": "CONTRAPARTE",
            "categoria_documental": "BOLETA_O_PARTE",
            "nota_abogado": "Boleta impugnada",
        },
    )
    assert r_up.status_code == 200

    r_est = client.post(
        f"/api/v1/casos/{case_a}/estrategia",
        json={"postura": "ACCIONADO"},
    )
    assert r_est.status_code == 200

    r_esc = client.post(
        f"/api/v1/casos/{case_a}/escritos/generar",
        json={"tipo_escrito": "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP"},
    )
    assert r_esc.status_code == 200

    case_a_dir: Path = dp_mod.STORAGE_CASES_DIR / case_a
    assert case_a_dir.exists()

    # Crear Caso B paralelo
    r_b = client.post(
        "/api/v1/casos/borrador",
        json={
            "materia_id": "civil_sucesiones",
            "canton": "Loja",
            "relato_hechos": f"Caso B {tag}: nulidad de contrato de compraventa por falta de consentimiento.",
        },
    )
    assert r_b.status_code == 200
    case_b = r_b.json()["case_id"]

    # Verificar conteos de Caso A en historial antes de borrar
    hist_before = client.get("/api/v1/casos", params={"q": tag}).json()
    map_before = {x["case_id"]: x for x in hist_before}
    assert map_before[case_a]["etapa_actual"] == "CON_ESTRATEGIA"
    assert map_before[case_a]["total_documentos"] == 1
    assert map_before[case_a]["total_escritos"] == 1
    assert case_b in map_before

    # Eliminar individualmente Caso A
    del_a = client.delete(f"/api/v1/casos/{case_a}")
    assert del_a.status_code == 200
    assert del_a.json() == {"deleted": True, "case_id": case_a}

    # Caso A ya no existe en API ni carpeta física en disco; Caso B sigue íntegro
    assert client.get(f"/api/v1/casos/{case_a}").status_code == 404
    assert not case_a_dir.exists()
    assert client.get(f"/api/v1/casos/{case_b}").status_code == 200

    # Segundo borrado devuelve 404 limpio
    assert client.delete(f"/api/v1/casos/{case_a}").status_code == 404

    # Limpiar Caso B
    client.delete(f"/api/v1/casos/{case_b}")


def test_delete_all_cases_clears_entire_history():
    # Asegurar al menos dos procesos en la base antes de vaciar todo
    c1 = client.post(
        "/api/v1/casos/borrador",
        json={"materia_id": "civil_sucesiones", "canton": "Quito", "relato_hechos": "Proceso para vaciado 1"},
    ).json()["case_id"]
    c2 = client.post(
        "/api/v1/casos/borrador",
        json={"materia_id": "laboral", "canton": "Manta", "relato_hechos": "Proceso para vaciado 2"},
    ).json()["case_id"]

    res_all = client.delete("/api/v1/casos")
    assert res_all.status_code == 200
    payload = res_all.json()
    assert payload["deleted"] is True
    assert payload["total_eliminados"] >= 2

    hist_after = client.get("/api/v1/casos")
    assert hist_after.status_code == 200
    assert hist_after.json() == []
    assert client.get(f"/api/v1/casos/{c1}").status_code == 404
    assert client.get(f"/api/v1/casos/{c2}").status_code == 404


def test_matter_scoped_history_summary_and_scoped_delete_all():
    client.delete("/api/v1/casos")

    p1 = client.post(
        "/api/v1/casos/borrador",
        json={"materia_id": "penal_vif", "canton": "Quito", "relato_hechos": "Caso Penal 1 estafa."},
    ).json()["case_id"]
    p2 = client.post(
        "/api/v1/casos/borrador",
        json={"materia_id": "penal_vif", "canton": "Quito", "relato_hechos": "Caso Penal 2 tránsito delito."},
    ).json()["case_id"]
    f1 = client.post(
        "/api/v1/casos/borrador",
        json={"materia_id": "familia_ninez", "canton": "Cuenca", "relato_hechos": "Caso Familia 1 alimentos."},
    ).json()["case_id"]

    # Filtro exclusivo por materia penal_vif
    penal_list = client.get("/api/v1/casos", params={"materia_id": "penal_vif"})
    assert penal_list.status_code == 200
    penal_ids = {x["case_id"] for x in penal_list.json()}
    assert penal_ids == {p1, p2}
    assert f1 not in penal_ids

    # Resumen por materia refleja conteos exactos
    resumen = client.get("/api/v1/casos/resumen-materias")
    assert resumen.status_code == 200
    counts = resumen.json()["counts"]
    assert counts.get("penal_vif") == 2
    assert counts.get("familia_ninez") == 1

    # Borrar únicamente el historial de Penal NO debe borrar Familia
    del_penal = client.delete("/api/v1/casos", params={"materia_id": "penal_vif"})
    assert del_penal.status_code == 200
    assert del_penal.json()["total_eliminados"] == 2

    assert client.get("/api/v1/casos", params={"materia_id": "penal_vif"}).json() == []
    fam_after = client.get("/api/v1/casos", params={"materia_id": "familia_ninez"}).json()
    assert len(fam_after) == 1
    assert fam_after[0]["case_id"] == f1

    # Limpieza final
    client.delete(f"/api/v1/casos/{f1}")
