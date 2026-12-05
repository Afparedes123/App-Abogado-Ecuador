from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_quick_consult_embriaguez_art_385_coip_scales():
    resp = client.post(
        "/api/v1/consultas-rapidas",
        json={"pregunta": "¿Cuál es la sanción por conducir en estado de embriaguez en Ecuador?"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["tipo_consulta"] == "SANCION_O_ESCALA"
    assert data["respuesta_directa"]

    # Base legal exacta: Art. 385 COIP + slug biblioteca
    arts = " ".join(f"{b['cuerpo_legal']} {b['numero_articulo']}" for b in data["base_legal_exacta"])
    assert "385" in arts
    assert "COIP" in arts
    assert any(b["slug_biblioteca"] == "coip" for b in data["base_legal_exacta"])

    # Tabla de escalas obligatoria con rangos de alcohol, SBU, puntos y privación de libertad
    tabla = data["tabla_escalas_o_comparativa"]
    assert tabla is not None
    joined_tabla = " ".join(
        [*tabla["columnas"], *[cell for row in tabla["filas"] for cell in row]]
    ).lower()
    assert "0,3" in joined_tabla or "0.3" in joined_tabla
    assert "0,8" in joined_tabla or "0.8" in joined_tabla
    assert "1,2" in joined_tabla or "1.2" in joined_tabla
    assert "0,1" in joined_tabla or "0.1" in joined_tabla
    assert "sbu" in joined_tabla
    assert "punto" in joined_tabla
    assert "días" in joined_tabla or "dias" in joined_tabla


def test_quick_consult_docente_faltas_publico_vs_privado():
    resp = client.post(
        "/api/v1/consultas-rapidas",
        json={"pregunta": "¿Qué sucede si un docente falta por más de 5 días sin justificativo?"},
    )
    assert resp.status_code == 200
    data = resp.json()

    full_blob = " ".join(
        [
            data["respuesta_directa"],
            *data["regimenes_o_supuestos"],
            *[f"{b['cuerpo_legal']} {b['numero_articulo']} {b['resumen_norma']}" for b in data["base_legal_exacta"]],
        ]
    ).lower()

    # Régimen público: LOEI / Art. 48 lit. b LOSEP / sumario administrativo / destitución
    assert "loei" in full_blob
    assert "losep" in full_blob
    assert "48" in full_blob
    assert "sumario administrativo" in full_blob
    assert "destituci" in full_blob

    # Régimen privado: Art. 172 num. 1 Código del Trabajo / visto bueno ante Inspector del Trabajo
    assert "172" in full_blob
    assert "código del trabajo" in full_blob or "codigo del trabajo" in full_blob
    assert "visto bueno" in full_blob
    assert "inspector del trabajo" in full_blob


def test_quick_consult_devolucion_vehiculo_transito_coip_y_crud_historial():
    resp = client.post(
        "/api/v1/consultas-rapidas",
        json={
            "pregunta": "¿Cuál es el procedimiento para solicitar la devolución de un vehículo retenido por un accidente de tránsito?"
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    consult_id = data["id"]

    assert data["tipo_consulta"] == "PROCEDIMIENTO_TRAMITE"
    assert len(data["procedimiento_paso_a_paso"]) >= 3

    steps_blob = " ".join(
        f"{s['accion']} {s['ante_quien']} {s['plazo_o_requisito']}"
        for s in data["procedimiento_paso_a_paso"]
    ).lower()
    assert "fiscal" in steps_blob
    assert "juez" in steps_blob
    assert "perici" in steps_blob
    assert "matrícula" in steps_blob or "matricula" in steps_blob
    assert any(b["slug_biblioteca"] == "coip" for b in data["base_legal_exacta"])

    # Repregunta encadenada con parent_id
    follow_resp = client.post(
        "/api/v1/consultas-rapidas",
        json={
            "pregunta": "¿Qué documento adicional necesito si el vehículo está a nombre de otra persona?",
            "parent_id": consult_id,
        },
    )
    assert follow_resp.status_code == 200
    assert follow_resp.json()["parent_id"] == consult_id

    # Historial con filtro q=
    hist_resp = client.get("/api/v1/consultas-rapidas?q=vehículo")
    assert hist_resp.status_code == 200
    hist_list = hist_resp.json()
    assert any(item["id"] == consult_id for item in hist_list)

    # Recuperar detalle por ID
    get_resp = client.get(f"/api/v1/consultas-rapidas/{consult_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["id"] == consult_id

    # Eliminar del historial
    del_resp = client.delete(f"/api/v1/consultas-rapidas/{consult_id}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    # Confirmar 404 tras eliminar
    assert client.get(f"/api/v1/consultas-rapidas/{consult_id}").status_code == 404
