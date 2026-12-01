"""
Auditoría automatizada Legal QA Suite con 6 casos ecuatorianos realistas.
Verifica:
1. Cero normas extranjeras o derogadas en la respuesta final.
2. Validez estricta de citas jurisprudenciales (toda sentencia citada proviene del bundle verificado).
3. Coherencia de postura dual (Accionante / Accionado).
"""

from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

REALISTIC_ECUADOR_CASES = [
    {
        "nombre": "Caso 1: Acción de Protección por destitución sin sumario (Constitucional)",
        "materia_id": "constitucional",
        "canton": "Quito",
        "postura": "ACCIONANTE",
        "fechas_clave": "10/02/2026 notificación de memorando de cesación",
        "documentos_disponibles": "Nombramiento provisional, memorando sin motivación",
        "relato_hechos": (
            "Una servidora pública con nombramiento provisional fue cesada mediante memorando "
            "sin que exista concurso de méritos y oposición ni motivación suficiente, vulnerando "
            "el derecho al debido proceso y la seguridad jurídica."
        ),
    },
    {
        "nombre": "Caso 2: Despido intempestivo y visto bueno (Laboral)",
        "materia_id": "laboral",
        "canton": "Guayaquil",
        "postura": "ACCIONADO",
        "fechas_clave": "05/03/2026 abandono injustificado de 4 días",
        "documentos_disponibles": "Registro biométrico de asistencia, solicitud de visto bueno",
        "relato_hechos": (
            "Un ex trabajador demanda por despido intempestivo, pero la empresa demuestra "
            "mediante registro biométrico que faltó injustificadamente más de tres días consecutivos "
            "y se tramitó el visto bueno ante el Inspector del Trabajo."
        ),
    },
    {
        "nombre": "Caso 3: Pensión alimenticia e incidente de rebaja (Familia y Niñez)",
        "materia_id": "familia_ninez",
        "canton": "Cuenca",
        "postura": "ACCIONANTE",
        "fechas_clave": "01/04/2026 mora de 3 pensiones",
        "documentos_disponibles": "Resolución de alimentos, certificado de liquidación SUPA",
        "relato_hechos": (
            "El alimentante adeuda tres pensiones alimenticias fijadas en el sistema SUPA "
            "y pretende evadir el cumplimiento alegando reducción informal de ingresos."
        ),
    },
    {
        "nombre": "Caso 4: Silencio administrativo positivo en GAD Municipal (Administrativo)",
        "materia_id": "administrativo",
        "canton": "Ambato",
        "postura": "ACCIONANTE",
        "fechas_clave": "12/01/2026 petición ingresada; 30 días término vencidos",
        "documentos_disponibles": "Fe de presentación municipal, declaración juramentada notarial",
        "relato_hechos": (
            "Un ciudadano presentó una petición administrativa de permiso de funcionamiento ante el GAD "
            "y transcurrió el término legal sin notificación de resolución expresa, configurándose silencio administrativo."
        ),
    },
    {
        "nombre": "Caso 5: Impugnación de citación por fotorradar (Tránsito)",
        "materia_id": "transito",
        "canton": "Manta",
        "postura": "ACCIONANTE",
        "fechas_clave": "Notificación electrónica recibida ayer",
        "documentos_disponibles": "Captura de correo electrónico, matrícula vehicular",
        "relato_hechos": (
            "El propietario del vehículo recibió notificación de una multa por fotorradar sin certificado "
            "de calibración vigente ni notificación oportuna dentro del plazo reglamentario."
        ),
    },
    {
        "nombre": "Caso 6: Terminación de contrato de inquilinato por mora (Mercantil e Inquilinato)",
        "materia_id": "mercantil_inquilinato",
        "canton": "Loja",
        "postura": "ACCIONADO",
        "fechas_clave": "Contrato suscrito 01/06/2025",
        "documentos_disponibles": "Comprobantes de transferencia bancaria de arriendos",
        "relato_hechos": (
            "El arrendador solicita el desalojo alegando mora de dos pensiones locativas, pero el inquilino "
            "cuenta con comprobantes de transferencia bancaria realizados dentro del plazo pactado."
        ),
    },
]


def test_legal_qa_suite_6_ecuador_cases():
    for case in REALISTIC_ECUADOR_CASES:
        diag_resp = client.post(
            "/api/v1/casos/diagnosticar",
            json={
                "materia_id": case["materia_id"],
                "relato_hechos": case["relato_hechos"],
                "fechas_clave": case["fechas_clave"],
                "canton": case["canton"],
                "documentos_disponibles": case["documentos_disponibles"],
            },
        )
        assert diag_resp.status_code == 200, f"Fallo diagnóstico en {case['nombre']}"
        case_id = diag_resp.json()["case_id"]

        est_resp = client.post(
            f"/api/v1/casos/{case_id}/estrategia",
            json={"postura": case["postura"]},
        )
        assert est_resp.status_code == 200, f"Fallo estrategia en {case['nombre']}"
        data = est_resp.json()

        # 1. Cero normas extranjeras o derogadas
        compliance = data["compliance_report"]
        assert compliance["cumple_ecuador_exclusivo"] is True, case["nombre"]
        assert compliance["normas_extranjeras_bloqueadas"] == [], case["nombre"]
        assert compliance["normas_derogadas_bloqueadas"] == [], case["nombre"]

        # 2. Validez estricta de citas jurisprudenciales
        bundle_rulings = {
            r["numero_sentencia"]
            for r in (
                data["investigacion"]["sentencias_favorables"]
                + data["investigacion"]["sentencias_adversas_criticas"]
            )
        }
        cited_rulings = {j["numero_sentencia"] for j in data["estrategia"]["jurisprudencia_citable"]}
        assert cited_rulings.issubset(bundle_rulings), f"Cita no verificada en {case['nombre']}"

        # 3. Coherencia de postura dual
        if case["postura"] == "ACCIONANTE":
            assert data["estrategia"]["bloque_accionante"] is not None
            assert data["estrategia"]["bloque_accionado"] is None
        else:
            assert data["estrategia"]["bloque_accionado"] is not None
            assert data["estrategia"]["bloque_accionante"] is None
