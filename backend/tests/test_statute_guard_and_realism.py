import asyncio
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.main import app
from app.schemas.strategy import (
    BloqueAccionante,
    NormaCitable,
    NormativaVerificada,
    RefinementRequest,
    SentenciaVerificada,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.services.refinement_engine import RefinementEngine, _GeminiRefinementOutput
from app.services.statute_guard import (
    detect_statute_misattributions_and_vague_rulings,
    format_statute_anchors_for_prompt,
    get_relevant_statute_anchors,
    sanitize_or_annotate_misattributions,
)
from app.services.strategy_engine import ComplianceGuard


def _dummy_bundle() -> VerifiedLegalResearchBundle:
    return VerifiedLegalResearchBundle(
        materia_id="familia_ninez",
        normativa_verificada=[
            NormativaVerificada(
                cuerpo_normativo="COGEP / CONA",
                articulo="Art. 332 num. 3 COGEP / Art. Innumerado 25 CONA",
                contenido_verificado="Procedimiento sumario en alimentos y prohibición de salida en primera providencia.",
                estado_vigencia="VIGENTE",
                fuente_url="https://www.asambleanacional.gob.ec",
            )
        ],
        sentencias_favorables=[
            SentenciaVerificada(
                organo="Corte Constitucional del Ecuador",
                numero_sentencia="012-17-SIN-CC",
                url_oficial="https://www.corteconstitucional.gob.ec",
                ratio_decidendi="Proporcionalidad de medidas coercitivas y apremios en materia de alimentos.",
                resumen_factico="Acción pública de inconstitucionalidad sobre apremios personales.",
                clasificacion="FAVORABLE",
                relevancia_score=0.95,
                extracto_literal_verificado="Modulación de medidas en juicios de alimentos.",
                ubicacion_extracto="Resolución",
            )
        ],
        sentencias_adversas_criticas=[],
    )


def _dummy_strategy() -> StrategyPayload:
    return StrategyPayload(
        resumen_estrategico="Estrategia inicial de alimentos para accionante en Quito.",
        teoria_del_caso=TeoriaDelCaso(
            factico="Padre obligado principal omite asistencia económica y proyecta viajar fuera del país.",
            juridico="Demanda sumaria de alimentos Art. 332 num. 3 COGEP con prohibición de salida Art. Innumerado 25 CONA.",
            probatorio="Partida de nacimiento y certificados de riesgo migratorio.",
        ),
        normativa_citable=[
            NormaCitable(
                cuerpo_normativo="CONA",
                articulo="Art. Innumerado 25",
                aplicacion_al_caso="Solicitud de prohibición de salida en primera providencia.",
            )
        ],
        bloque_accionante=BloqueAccionante(
            pretension_tecnica="Fijar pensión alimenticia y decretar prohibición de salida en primera providencia.",
            medidas_cautelares_o_preventivas=["Prohibición de salida del país Art. Innumerado 25 CONA."],
            mapa_riesgos_excepciones=["Evitar intentar prohibición de salida en mediación."],
        ),
    )


def test_statute_guard_detects_art_332_misattribution_and_vague_ruling():
    erroneous_text = (
        "No es estrictamente un requisito tener juicio previo porque la jurisprudencia constitucional y la "
        "doctrina procesal moderna admiten medidas urgentes autónomas, pudiendo plantearse la cautelar "
        "bajo la regla general del artículo 332 del COGEP. Además, el mediador puede dictar prohibición de salida."
    )
    findings = detect_statute_misattributions_and_vague_rulings(
        erroneous_text, allowed_ruling_codes={"012-17-SIN-CC"}
    )
    codes = {f["code"] for f in findings}
    assert "ART_332_COGEP_AS_CAUTELAR" in codes
    assert "MEDIATOR_CAN_ORDER_TRAVEL_BAN" in codes
    assert "UNVERIFIED_ABSTRACT_JURISPRUDENCE" in codes

    cleaned, warnings = sanitize_or_annotate_misattributions(
        erroneous_text, allowed_ruling_codes={"012-17-SIN-CC"}
    )
    assert len(warnings) >= 3
    assert "Procedimiento Sumario" in cleaned
    assert "NO medidas cautelares" in cleaned or "NO constituye una regla" in cleaned
    assert "carece de potestad coercitiva" in cleaned
    assert "[Afirmación genérica sin sentencia verificada removida" in cleaned


def test_statute_guard_avoids_false_positives_on_accurate_text():
    accurate_text = (
        "El Art. 332 del COGEP regula el Procedimiento Sumario (incluidos alimentos en su num. 3) y NO es una medida "
        "cautelar; las providencias preventivas constan en los Arts. 124, 131 y 133 COGEP. Asimismo, el mediador "
        "carece de potestad coercitiva para ordenar prohibición de salida del país. Conforme a la Sentencia CCE 012-17-SIN-CC, "
        "la Corte Constitucional ha establecido criterios de proporcionalidad en apremios alimentarios."
    )
    findings = detect_statute_misattributions_and_vague_rulings(
        accurate_text, allowed_ruling_codes={"012-17-SIN-CC"}
    )
    assert findings == []


def test_statute_guard_anchors_select_family_and_ignore_stub_pdfs():
    anchors = get_relevant_statute_anchors(
        "es necesario juicio de alimentos o mediacion para prohibicion de salida del pais y Art. 332 COGEP",
        "familia_ninez",
    )
    keys = {a["key"] for a in anchors}
    assert "COGEP_332" in keys
    assert "CONA_INN_25" in keys
    assert "LAM_47" in keys
    assert "COGEP_131" in keys
    assert all(a["pdf_extracto"] == "" for a in anchors)

    prompt_block = format_statute_anchors_for_prompt(
        "prohibicion de salida en alimentos vs mediacion", "familia_ninez"
    )
    assert "Procedimiento Sumario" in prompt_block
    assert "Art. Innumerado 25" in prompt_block


def test_refinement_engine_deterministic_alimentos_mediacion_prohibicion_salida():
    engine = RefinementEngine()
    req = RefinementRequest(
        pregunta=(
            "entonces es necesario que previo a solicitar la prohibicion de salida del pais "
            "tenga un juicio de alimentos iniciado o se efectue por mediacion"
        ),
        tipo_consulta="AUTO",
        incorporar_a_estrategia=True,
    )
    item = asyncio.run(
        engine.answer_and_refine(
            materia_id="familia_ninez",
            canton="Quito",
            postura="ACCIONANTE",
            relato_hechos="Padre pretende salir del país antes de fijar pensión alimenticia.",
            problema_juridico="Determinar vía procesal para prohibición de salida en alimentos.",
            bundle=_dummy_bundle(),
            estrategia_actual=_dummy_strategy(),
            refinamientos_previos=[],
            request=req,
            telemetry=CaseTelemetry(),
        )
    )

    txt = item.respuesta_juridica
    assert "Procedimiento Sumario" in txt
    assert "Art. 332" in txt
    assert "Art. Innumerado 25" in txt
    assert "Arts. 124" in txt and "131" in txt and "133" in txt
    assert "Art. 47" in txt and "363" in txt
    assert item.alertas_exactitud_normativa == []
    assert any("24-04-2018" in j.numero_sentencia for j in item.jurisprudencia_verificada_citada)
    assert any("012-17-SIN-CC" in j.numero_sentencia for j in item.jurisprudencia_verificada_citada)
    assert item.alcance_y_realismo.solucion_total_disponible_en_ley_o_jurisprudencia is False
    assert item.alcance_y_realismo.nivel_expectativa_real == "PARCIAL"
    assert len(item.alcance_y_realismo.soluciones_alternativas) >= 2


def test_refinement_engine_live_self_corrects_statute_misattribution(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-for-mock")
    monkeypatch.setenv("TAVILY_API_KEY", "")
    get_settings.cache_clear()

    broken_first_output = _GeminiRefinementOutput(
        tipo_detectado="PROCEDIMENTAL",
        respuesta_juridica=(
            "La jurisprudencia constitucional y la doctrina procesal moderna admiten medidas urgentes autónomas "
            "pudiendo plantearse la cautelar bajo la regla general del artículo 332 del COGEP."
        ),
        elemento_defensa_incorporado="Invocar la cautelar bajo la regla general del artículo 332 del COGEP.",
        seccion_destino="medidas_cautelares_o_preventivas",
        normas_citadas=["Art. 332 COGEP"],
    )
    repaired_second_output = _GeminiRefinementOutput(
        tipo_detectado="PROCEDIMENTAL",
        respuesta_juridica=(
            "El Art. 332 del COGEP regula el Procedimiento Sumario (no las medidas cautelares). Para alimentos aplica "
            "el Art. Innumerado 25 del CONA desde la primera providencia judicial, conforme a Sentencia CCE 012-17-SIN-CC."
        ),
        elemento_defensa_incorporado=(
            "Iniciar juicio sumario de alimentos (Art. 332 num. 3 COGEP) solicitando prohibición de salida "
            "bajo el Art. Innumerado 25 del CONA."
        ),
        seccion_destino="medidas_cautelares_o_preventivas",
        normas_citadas=["Art. 332 num. 3 COGEP", "Art. Innumerado 25 CONA"],
    )

    mock_gemini = AsyncMock(
        side_effect=[(broken_first_output, "gemini-2.5-flash"), (repaired_second_output, "gemini-2.5-flash")]
    )

    try:
        engine = RefinementEngine()
        req = RefinementRequest(
            pregunta="es necesario juicio de alimentos previo para prohibicion de salida del pais",
            tipo_consulta="AUTO",
            incorporar_a_estrategia=True,
        )
        with patch(
            "app.services.refinement_engine.generate_structured_with_gemini", mock_gemini
        ):
            item = asyncio.run(
                engine.answer_and_refine(
                    materia_id="familia_ninez",
                    canton="Quito",
                    postura="ACCIONANTE",
                    relato_hechos="Padre pretende viajar sin fijar pensión.",
                    problema_juridico="Prohibición de salida en alimentos.",
                    bundle=_dummy_bundle(),
                    estrategia_actual=_dummy_strategy(),
                    refinamientos_previos=[],
                    request=req,
                    telemetry=CaseTelemetry(),
                )
            )
        assert mock_gemini.call_count == 2
        assert "Procedimiento Sumario" in item.respuesta_juridica
        assert "regla general del artículo 332" not in item.respuesta_juridica.lower()
    finally:
        get_settings.cache_clear()


def test_compliance_guard_sanitizes_statute_misattribution_in_strategy():
    bad_strat = _dummy_strategy()
    bad_strat.resumen_estrategico = (
        "Solicitar cautelar autónoma bajo la regla general del artículo 332 del COGEP."
    )
    sanitized, report = ComplianceGuard.validate_and_sanitize(
        bad_strat,
        _dummy_bundle(),
        regimen_procesal="COGEP",
    )
    assert "Procedimiento Sumario" in sanitized.resumen_estrategico
    assert any("ART_332_COGEP_AS_CAUTELAR" in a for a in report.alertas_coherencia)


def test_quick_consult_alimentos_mediacion_api_roundtrip():
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/consultas-rapidas",
            json={
                "pregunta": "Es necesario juicio de alimentos previo o mediación para solicitar prohibición de salida del país en Ecuador?",
                "materia_opcional": "Familia, Mujer, Niñez y Adolescencia",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "Procedimiento Sumario" in data["respuesta_directa"]
        assert "Art. Innumerado 25" in data["respuesta_directa"]
        assert len(data["procedimiento_paso_a_paso"]) == 2
        assert len(data["jurisprudencia_citada"]) >= 1
        assert data["evaluacion_realismo_y_alternativas"]["solucion_total_disponible_en_ley_o_jurisprudencia"] is False
        assert data["evaluacion_realismo_y_alternativas"]["nivel_expectativa_real"] == "PARCIAL"
        assert len(data["evaluacion_realismo_y_alternativas"]["soluciones_alternativas"]) >= 2
