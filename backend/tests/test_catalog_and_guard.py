from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.domain.legal_catalog import DEROGATED_LAWS_BLACKLIST, LEGAL_MATTERS
from app.main import app
from app.schemas.strategy import (
    BloqueAccionado,
    JurisprudenciaCitable,
    NormaCitable,
    SentenciaVerificada,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.services.live_norm_researcher import clean_legal_text, is_clean_official_url
from app.services.strategy_engine import ComplianceGuard


def test_catalog_has_eight_ecuador_matters():
    assert len(LEGAL_MATTERS) == 8
    ids = {m.id for m in LEGAL_MATTERS}
    assert ids == {
        "constitucional",
        "civil_sucesiones",
        "familia_ninez",
        "penal_vif",
        "administrativo",
        "laboral",
        "transito",
        "mercantil_inquilinato",
    }
    assert "Código de Procedimiento Civil" in DEROGATED_LAWS_BLACKLIST


def test_compliance_guard_blocks_hallucinated_ruling_and_foreign_law():
    bundle = VerifiedLegalResearchBundle(
        materia_id="laboral",
        normativa_verificada=[],
        sentencias_favorables=[
            SentenciaVerificada(
                organo="Corte Nacional de Justicia",
                numero_sentencia="Resolución No. 07-2019",
                url_oficial="https://www.cortenacional.gob.ec/",
                ratio_decidendi="Regla verificada.",
                resumen_factico="Despido intempestivo.",
                clasificacion="FAVORABLE",
                relevancia_score=0.9,
            )
        ],
        sentencias_adversas_criticas=[],
        sentencias_descartadas_count=0,
    )

    strategy = StrategyPayload(
        resumen_estrategico="Resumen limpio.",
        teoria_del_caso=TeoriaDelCaso(
            factico="Hecho en Quito.",
            juridico="Basado en Código del Trabajo.",
            probatorio="Prueba documental.",
        ),
        normativa_citable=[
            NormaCitable(
                cuerpo_normativo="Ley Federal del Trabajo",
                articulo="Art. 48",
                aplicacion_al_caso="Norma extranjera infiltrada",
                estado_vigencia="VIGENTE",
                fuente_url="https://example.com",
            ),
            NormaCitable(
                cuerpo_normativo="Código de Procedimiento Civil",
                articulo="Art. 113",
                aplicacion_al_caso="Norma derogada infiltrada",
                estado_vigencia="DEROGADA",
                fuente_url="https://example.com",
            ),
            NormaCitable(
                cuerpo_normativo="Código del Trabajo del Ecuador (CT)",
                articulo="Art. 188",
                aplicacion_al_caso="Indemnización por despido intempestivo.",
                estado_vigencia="VIGENTE",
                fuente_url="https://www.trabajo.gob.ec/",
            ),
        ],
        jurisprudencia_citable=[
            JurisprudenciaCitable(
                organo="CNJ",
                numero_sentencia="Resolución No. 07-2019",
                clasificacion="FAVORABLE",
                ratio_decidendi="Regla verificada.",
                aplicacion_estrategica="Sustento directo.",
                url_oficial="https://www.cortenacional.gob.ec/",
            ),
            JurisprudenciaCitable(
                organo="Corte Inventada",
                numero_sentencia="Sentencia Falsa 999-2025",
                clasificacion="FAVORABLE",
                ratio_decidendi="Inventada.",
                aplicacion_estrategica="No debería pasar.",
                url_oficial="https://fake.example.com",
            ),
        ],
    )

    sanitized, report = ComplianceGuard.validate_and_sanitize(strategy, bundle, regimen_procesal="COGEP")
    assert len(sanitized.normativa_citable) == 1
    assert sanitized.normativa_citable[0].cuerpo_normativo == "Código del Trabajo del Ecuador (CT)"
    assert len(sanitized.jurisprudencia_citable) == 1
    assert sanitized.jurisprudencia_citable[0].numero_sentencia == "Resolución No. 07-2019"
    assert "Ley Federal del Trabajo" in report.normas_extranjeras_bloqueadas
    assert "Código de Procedimiento Civil" in report.normas_derogadas_bloqueadas
    assert "Sentencia Falsa 999-2025" in report.sentencias_no_verificadas_bloqueadas
    assert report.cumple_ecuador_exclusivo is False


def test_compliance_guard_detects_cogep_leakage_in_coip_regime():
    bundle = VerifiedLegalResearchBundle(materia_id="transito")
    strategy = StrategyPayload(
        resumen_estrategico="Defensa en tránsito.",
        teoria_del_caso=TeoriaDelCaso(
            factico="Hecho en Quito.",
            juridico="Art. 386 COIP.",
            probatorio="Arts. 453-455 COIP.",
        ),
        normativa_citable=[],
        jurisprudencia_citable=[],
        bloque_accionado=BloqueAccionado(
            excepciones_previas=["Excepciones previas del Art. 153 COGEP"],
            nulidades_procesales=[],
            defensa_de_fondo="Atipicidad.",
            ataque_prueba_motivacion=[],
            neutralizacion_precedentes_adversos=[],
            reconvencion_o_salidas_alternativas="Reconvención Art. 154 COGEP",
        ),
    )
    _, report = ComplianceGuard.validate_and_sanitize(strategy, bundle, regimen_procesal="COIP")
    assert len(report.violaciones_regimen_procesal) >= 1
    assert report.cumple_ecuador_exclusivo is False


def test_tavily_url_and_noise_filters():
    assert is_clean_official_url("https://www.corteconstitucional.gob.ec/sentencia-106-20-in-24/") is True
    assert is_clean_official_url("https://derechoecuador.com/category/transito/") is False
    assert is_clean_official_url("https://www.asambleanacional.gob.ec/category/noticias/") is False
    cleaned = clean_legal_text("Escuchar artículo <b>Art. 57</b> LOTTTSV Compartir en Facebook")
    assert "Escuchar" not in cleaned
    assert "Art. 57 LOTTTSV" in cleaned


def test_no_silent_fallback_when_gemini_key_is_configured(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GEMINI_API_KEY", "clave_invalida_de_prueba")
    get_settings.cache_clear()
    try:
        client = TestClient(app)
        resp = client.post(
            "/api/v1/casos/diagnosticar",
            json={
                "materia_id": "transito",
                "relato_hechos": "Conductor detenido en Quito por presunto transporte comercial sin permiso de operaciones.",
                "canton": "Quito",
            },
        )
        assert resp.status_code in (400, 502)
        body = resp.json()
        assert "error_llm" in body
        assert "capa_3_diagnostico" == body["stage"]
    finally:
        monkeypatch.setenv("LLM_PROVIDER", "fallback")
        get_settings.cache_clear()
