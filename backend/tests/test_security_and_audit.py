from __future__ import annotations

import asyncio
from io import BytesIO

from docx import Document
from docx.enum.text import WD_COLOR_INDEX
from docx.oxml.ns import qn
from docx.shared import Cm
from fastapi.testclient import TestClient
from pydantic import BaseModel
import pymupdf
import pytest
from sqlalchemy import text

from app.core.config import get_settings
from app.core.security import is_safe_public_http_url, sanitize_header_filename, sanitize_sensitive_text
from app.core.telemetry import CaseTelemetry
from app.db.init_db import init_db
from app.db.models import SessionLocal, engine
from app.main import app
from app.schemas.quick_consult import QuickConsultRequest
from app.schemas.strategy import (
    BloqueAccionado,
    ComplianceReport,
    JurisprudenciaCitable,
    NormaCitable,
    PasoProcedimental,
    RefinementItem,
    StrategyPayload,
    StrategyResponse,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.services import gemini_client, search_client
from app.services.auto_cache_service import AutoCacheService
from app.services.case_dossier_analyzer import CaseDossierAnalyzer
from app.services.document_processor import (
    build_preservative_legal_digest,
    split_legal_text_into_chunks,
)
from app.services.docx_exporter import build_strategy_docx
from app.services.gemini_client import GeminiExecutionError, generate_structured_with_gemini
from app.services.jurisprudence_judge import GeminiRulingEvaluatorClient
from app.services.live_jurisprudence_fetcher import (
    CascadingJurisprudenceSearch,
    RawRulingCandidate,
)
from app.services.live_norm_researcher import LiveNormResearcher
from app.services.pleading_docx_exporter import build_pleading_docx
from app.services.quick_consult_service import QuickConsultService
from app.services.search_client import ExternalSearchError, tavily_search_with_retry


@pytest.fixture(autouse=True)
def reset_settings_and_cooldowns():
    yield
    gemini_client._MODEL_COOLDOWN_UNTIL.clear()
    get_settings.cache_clear()


def _make_valid_pdf_bytes(text_body: str) -> bytes:
    pdf_doc = pymupdf.open()
    page = pdf_doc.new_page()
    page.insert_text((72, 72), text_body)
    data = pdf_doc.tobytes()
    pdf_doc.close()
    return data


def test_app_access_pin_middleware_protects_api_v1_and_respects_open_mode(monkeypatch):
    client = TestClient(app)

    monkeypatch.setenv("APP_ACCESS_PIN", "948271")
    get_settings.cache_clear()

    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["pin_protected"] is True

    no_pin = client.get("/api/v1/materias")
    assert no_pin.status_code == 401

    wrong_pin = client.get("/api/v1/materias", headers={"X-App-Pin": "000000"})
    assert wrong_pin.status_code == 401

    valid_pin = client.get("/api/v1/materias", headers={"X-App-Pin": "948271"})
    assert valid_pin.status_code == 200

    monkeypatch.setenv("APP_ACCESS_PIN", "")
    get_settings.cache_clear()
    open_resp = client.get("/api/v1/materias")
    assert open_resp.status_code == 200


def test_allowed_origins_env_and_secret_scrubbing_and_ssrf_and_filenames(monkeypatch):
    monkeypatch.setenv(
        "ALLOWED_ORIGINS",
        "http://localhost:3000, https://abogado-ecuador.vercel.app/, https://legal-ec.netlify.app",
    )
    monkeypatch.setenv("CORS_ORIGINS", "")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSySecretDemoKey1234567890abcd")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-SecretDemoToken987654321")
    monkeypatch.setenv("APP_ACCESS_PIN", "778899")
    get_settings.cache_clear()

    settings = get_settings()
    assert settings.allowed_origins_list == [
        "http://localhost:3000",
        "https://abogado-ecuador.vercel.app",
        "https://legal-ec.netlify.app",
    ]
    assert settings.sync_database_url.startswith("sqlite://")

    raw_err = (
        "Failed connecting postgresql://user:SuperSecretPass@db.host/app "
        "with key AIzaSySecretDemoKey1234567890abcd & tvly-SecretDemoToken987654321 "
        "Bearer my-secret-jwt-token-xyz pin=778899"
    )
    scrubbed = sanitize_sensitive_text(raw_err)
    assert "AIzaSySecretDemoKey1234567890abcd" not in scrubbed
    assert "tvly-SecretDemoToken987654321" not in scrubbed
    assert "SuperSecretPass" not in scrubbed
    assert "my-secret-jwt-token-xyz" not in scrubbed
    assert "778899" not in scrubbed

    assert sanitize_header_filename("../../etc/passwd\r\nSet-Cookie: evil") == "passwdSet-Cookie__evil"

    assert is_safe_public_http_url("https://portal.corteconstitucional.gob.ec/doc.pdf") is True
    assert is_safe_public_http_url("http://127.0.0.1:8000/internal") is False
    assert is_safe_public_http_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_public_http_url("http://10.0.1.5/admin") is False
    assert is_safe_public_http_url("file:///etc/passwd") is False


def test_upload_magic_bytes_and_path_traversal_rejection():
    client = TestClient(app)
    draft = client.post(
        "/api/v1/casos/borrador",
        json={
            "materia_id": "transito",
            "canton": "Quito",
            "relato_hechos": "Impugnación de citación por radar con presuntas inconsistencias técnicas en la calibración.",
        },
    )
    assert draft.status_code == 200
    case_id = draft.json()["case_id"]

    # Path traversal en case_id rechazado con 400
    bad_route = client.get("/api/v1/casos/.._.._etc/documentos")
    assert bad_route.status_code == 400

    # Archivo .pdf falso conteniendo HTML (sin magic bytes %PDF-) debe ser rechazado
    fake_pdf = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("boleta_trampa.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
        data={"origen": "CONTRAPARTE", "categoria_documental": "BOLETA_O_PARTE"},
    )
    assert fake_pdf.status_code == 400

    # Archivo .png falso debe ser rechazado
    fake_png = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("foto.png", b"MZ\x90\x00not_a_png", "image/png")},
        data={"origen": "PROPIO", "categoria_documental": "PRUEBA_DOCUMENTAL"},
    )
    assert fake_png.status_code == 400

    # PDF auténtico con path traversal en filename se sanea a basename seguro sin salir del directorio
    valid_pdf_bytes = _make_valid_pdf_bytes(
        "BOLETA DE CITACION No. 172026001. Comparece Juan Perez CC 1712345678 el 14/02/2026 en Quito."
    )
    valid_upload = client.post(
        f"/api/v1/casos/{case_id}/documentos",
        files={"file": ("../../../etc/boleta_legitima.pdf", valid_pdf_bytes, "application/pdf")},
        data={"origen": "PROPIO", "categoria_documental": "BOLETA_O_PARTE"},
    )
    assert valid_upload.status_code == 200
    doc_out = valid_upload.json()["documento"]
    assert ".." not in doc_out["nombre_archivo"]
    assert "/" not in doc_out["nombre_archivo"]
    assert doc_out["nombre_archivo"] == "boleta_legitima.pdf"

    del_resp = client.delete(f"/api/v1/casos/{case_id}/documentos/{doc_out['id']}")
    assert del_resp.status_code == 200


async def _dummy_norm_detection_coro():
    from app.services.quick_consult_service import _NormDetectionSchema

    return _NormDetectionSchema(
        materia_detectada="Derecho de Tránsito Ecuador",
        tipo_consulta="SANCION_O_ESCALA",
        articulos_y_leyes=["Art. 385 COIP"],
        queries_tavily=["Art 385 COIP embriaguez reforma Ecuador"],
    )


@pytest.mark.anyio
async def test_no_silent_fallbacks_and_exponential_backoff_retries(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("SEARCH_PROVIDER", "auto")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyFakeLiveKeyForRetryTests12345")
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-FakeLiveKeyForRetryTests67890")
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "3")
    monkeypatch.setenv("SEARCH_MAX_RETRIES", "3")
    get_settings.cache_clear()

    async def fast_sleep(_delay: float) -> None:
        return None

    monkeypatch.setattr(search_client.asyncio, "sleep", fast_sleep)
    monkeypatch.setattr(gemini_client.asyncio, "sleep", fast_sleep)

    # 1) Tavily retry recovery on 429 after 2 transient failures
    attempts_ok = {"count": 0}

    class FakeTavilyRecover:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        def search(self, **kwargs):
            attempts_ok["count"] += 1
            if attempts_ok["count"] < 3:
                raise RuntimeError("429 Too Many Requests")
            return {"results": [{"url": "https://www.asambleanacional.gob.ec/ley.pdf", "title": "COIP", "content": "Art. 385"}]}

    monkeypatch.setattr(search_client, "TavilyClient", FakeTavilyRecover)
    res_ok = await tavily_search_with_retry(stage="test_recover", query="COIP Art 385 Ecuador")
    assert attempts_ok["count"] == 3
    assert len(res_ok) == 1

    # 2) LiveNormResearcher must raise ExternalSearchError instead of silent fallback when all queries fail
    attempts_fail = {"count": 0}

    class FakeTavilyAlways503:
        def __init__(self, api_key: str) -> None:
            self.api_key = api_key

        def search(self, **kwargs):
            attempts_fail["count"] += 1
            raise RuntimeError("503 Service Unavailable using tvly-FakeLiveKeyForRetryTests67890")

    monkeypatch.setattr(search_client, "TavilyClient", FakeTavilyAlways503)
    db = SessionLocal()
    try:
        researcher = LiveNormResearcher()
        with pytest.raises(ExternalSearchError) as exc_info:
            await researcher.research_norms(
                materia_id="transito",
                problema_juridico="Conducción en estado de embriaguez Art. 385 COIP",
                cache_service=AutoCacheService(db),
                telemetry=CaseTelemetry(),
                articulos_clave=["Art. 385 COIP"],
            )
        assert "tvly-FakeLiveKeyForRetryTests67890" not in exc_info.value.message
        assert attempts_fail["count"] >= 3

        # 3) CascadingJurisprudenceSearch must raise ExternalSearchError when live Tavily fails
        fetcher = CascadingJurisprudenceSearch()
        with pytest.raises(ExternalSearchError):
            await fetcher._run_queries_parallel(
                queries=["Art 385 COIP transito sentencia"],
                nivel="NIVEL_1_ANALOGIA_DIRECTA",
                telemetry=CaseTelemetry(),
                seen_urls=set(),
            )

        # 4) QuickConsultService must raise ExternalSearchError when live Tavily fails
        import app.services.quick_consult_service as qc_mod

        async def fake_qc_gemini(**kwargs):
            return await _dummy_norm_detection_coro(), "gemini-3.5-flash-lite"

        monkeypatch.setattr(qc_mod, "generate_structured_with_gemini", fake_qc_gemini)
        qc_svc = QuickConsultService()
        with pytest.raises(ExternalSearchError):
            await qc_svc.ask(db=db, payload=QuickConsultRequest(pregunta="Cuál es la sanción por embriaguez en el COIP?"))
    finally:
        db.close()

    # 5) JurisprudenceJudge must raise GeminiExecutionError instead of deterministic fallback when LLM returns empty/fails
    judge = GeminiRulingEvaluatorClient()

    async def fake_empty_batch(*args, **kwargs):
        return None

    monkeypatch.setattr(judge, "_call_gemini_judge_batch", fake_empty_batch)
    with pytest.raises(GeminiExecutionError):
        await judge.evaluate_level_candidates(
            candidates=[
                RawRulingCandidate(
                    organo="CCE",
                    numero_sentencia="Sentencia No. 1158-17-EP/21",
                    fecha_sentencia="2021",
                    url_oficial="https://esacc.corteconstitucional.gob.ec/test.pdf",
                    texto_fuente="La garantía de la motivación requiere enunciar normas jurídicas aplicables. " * 6,
                )
            ],
            problema_juridico="Garantía de motivación",
            postura="ACCIONADO",
            telemetry=CaseTelemetry(),
        )

    # 6) Gemini client retry + close lifecycle + secret scrubbing
    class DummyResp:
        def __init__(self, text_val: str):
            self.text = text_val

    class DummySchema(BaseModel):
        resumen: str

    call_state = {"calls": 0, "closed_sync": 0, "closed_async": 0}

    class FakeModels:
        async def generate_content(self, **kwargs):
            call_state["calls"] += 1
            if call_state["calls"] < 3:
                raise RuntimeError("503 Service Unavailable for key AIzaSyFakeLiveKeyForRetryTests12345")
            return DummyResp('{"resumen": "Recuperado tras reintentos"}')

    class FakeAio:
        def __init__(self):
            self.models = FakeModels()

        async def aclose(self):
            call_state["closed_async"] += 1

    class FakeGenaiClient:
        def __init__(self, **kwargs):
            self.aio = FakeAio()

        def close(self):
            call_state["closed_sync"] += 1

    monkeypatch.setattr(gemini_client.genai, "Client", FakeGenaiClient)
    parsed, used_model = await generate_structured_with_gemini(
        stage="test_retry",
        system_instruction="Eres asistente jurídico.",
        prompt="Resume",
        schema_cls=DummySchema,
        preferred_model="gemini-3.5-flash-lite",
        telemetry=CaseTelemetry(),
    )
    assert parsed is not None and parsed.resumen == "Recuperado tras reintentos"
    assert call_state["calls"] == 3
    assert call_state["closed_async"] == 1
    assert call_state["closed_sync"] == 1
    assert used_model == "gemini-3.5-flash-lite"


def test_route_stage_timeout_returns_504_cleanly(monkeypatch):
    monkeypatch.setenv("STAGE_TIMEOUT_SECONDS", "0.05")
    get_settings.cache_clear()
    client = TestClient(app)

    from app.api.v1.routes import cases as cases_route

    async def slow_diagnosis(*args, **kwargs):
        await asyncio.sleep(0.5)
        raise AssertionError("Should have timed out")

    monkeypatch.setattr(cases_route.diagnosis_engine, "generate_diagnosis", slow_diagnosis)
    resp = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "constitucional",
            "canton": "Quito",
            "relato_hechos": "Desvinculación de servidor público sin motivación mediante acto administrativo impugnado.",
        },
    )
    assert resp.status_code == 504
    body = resp.json()
    assert body["error_timeout"] is True
    assert body["stage"] == "capa_3_diagnostico"


def test_sqlite_wal_and_heavy_document_chunking_and_init_db_idempotence():
    with engine.connect() as conn:
        if conn.dialect.name == "sqlite":
            jm = conn.execute(text("PRAGMA journal_mode;")).scalar()
            bt = conn.execute(text("PRAGMA busy_timeout;")).scalar()
            assert str(jm).lower() == "wal"
            assert int(bt) == 15000

    init_db()

    filler_a = ("Antecedente procesal ordinario sin hechos nuevos relevantes. " * 260).strip()
    filler_b = ("Certificación foliada complementaria de archivo administrativo. " * 260).strip()
    heavy_text = (
        "COMPARECE María Fernanda López Portocarrero con cédula 1712345678 dentro de la causa 17203-2025-00881.\n\n"
        + filler_a
        + "\n\nHECHO MEDULAR: El 14 de marzo de 2026 se liquidó USD $45,890.00 en la pretensión principal por incumplimiento.\n\n"
        + filler_b
        + "\n\nRESUELVE: PRIMERO.- Aceptar parcialmente la pretensión por USD $45,890.00 y notificar a casillero 1452."
    )
    assert len(heavy_text) > 30000

    chunks = split_legal_text_into_chunks(heavy_text, chunk_size=9000, overlap=600)
    assert len(chunks) >= 3
    digest = build_preservative_legal_digest(heavy_text, threshold=10000, budget=6000)
    assert len(digest) <= 6200
    assert "1712345678" in digest
    assert "$45,890.00" in digest or "14 de marzo de 2026" in digest
    assert "RESUELVE:" in digest


@pytest.mark.anyio
async def test_dossier_analyzer_chunks_heavy_document_in_live_mode(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyHeavyChunkTest1234567890")
    get_settings.cache_clear()

    from app.schemas.documents import EntidadesExtraidas, ExtractedDocumentProfile

    chunk_prompts = []

    async def fake_gemini(**kwargs):
        chunk_prompts.append(kwargs["prompt"])
        idx = len(chunk_prompts)
        return (
            ExtractedDocumentProfile(
                resumen_probatorio=f"Resumen bloque {idx}",
                entidades_extraidas=EntidadesExtraidas(
                    personas=[f"Persona Bloque {idx}"],
                    fechas=[f"2026-0{idx}-10"],
                    montos=[f"USD ${idx * 1000}.00"],
                ),
                hechos_verificables=[f"Hecho verificado bloque {idx}"],
                citas_literales_relevantes=[f"Cita relevante bloque {idx}"],
            ),
            "gemini-3.5-flash-lite",
        )

    import app.services.case_dossier_analyzer as analyzer_mod

    monkeypatch.setattr(analyzer_mod, "generate_structured_with_gemini", fake_gemini)

    heavy_doc = ("Contenido extenso de expediente judicial número 17203-2025-00881. " * 700).strip()
    assert len(heavy_doc) > 25000

    analyzer = CaseDossierAnalyzer()
    profile = await analyzer.extract_document_profile(
        materia_id="constitucional",
        nombre_archivo="expediente_pesado.pdf",
        origen="PROPIO",
        categoria_documental="PRUEBA_DOCUMENTAL",
        nota_abogado="Revisar anexos y parte resolutiva",
        texto_extraido=heavy_doc,
        relato_usuario="Acción de protección",
        telemetry=CaseTelemetry(),
    )
    assert len(chunk_prompts) >= 2
    assert "Persona Bloque 1" in profile.entidades_extraidas.personas
    assert f"Persona Bloque {len(chunk_prompts)}" in profile.entidades_extraidas.personas
    assert "Resumen bloque 1" in profile.resumen_probatorio


def test_docx_audit_zero_raw_markdown_a4_times_new_roman_and_repeating_headers():
    md_sample = """# Borrador de Impugnación

**SEÑOR JUEZ DE LA UNIDAD JUDICIAL DE TRÁNSITO DE QUITO**

CAUSA No. **[COMPLETAR: NÚMERO DE PROCESO]**

Yo, **JUAN CARLOS PÉREZ**, amparado en el `Art. 644 COIP` y la *presunción de inocencia*, expongo:

## I. Fundamentos Fácticos y Jurídicos

> "La motivación constituye garantía esencial conforme [Sentencia CCE 1158-17-EP/21](https://portal.corteconstitucional.gob.ec/1158.pdf)."

- **Prueba documental 1:** Boleta N.° [COMPLETAR: NÚMERO DE BOLETA]
- **Prueba documental 2:** Certificado de calibración del cinemómetro

1. Se declare el estado de inocencia del compareciente.
2. Se ordene el levantamiento de medidas sobre el vehículo.

| Rubro Analizado | Sustento Legal | Monto / Valor |
| --- | --- | --- |
| Multa impugnada | Art. 386 COIP | USD 470.00 |
| Costas | COGEP | USD 0.00 |

**Compareciente:** Juan Carlos Pérez
**Abogado Patrocinador:** Abg. Ana Paredes — Matrícula [COMPLETAR: MATRÍCULA]
"""
    raw_pleading = build_pleading_docx(markdown_text=md_sample)
    p_doc = Document(BytesIO(raw_pleading))

    sec = p_doc.sections[0]
    assert round(sec.page_width.cm, 1) == 21.0
    assert round(sec.page_height.cm, 1) == 29.7
    assert round(sec.left_margin.cm, 1) == 3.0
    assert round(sec.top_margin.cm, 1) == 2.5
    assert round(sec.bottom_margin.cm, 1) == 2.5
    assert round(sec.right_margin.cm, 1) == 2.5

    assert p_doc.styles["Normal"].font.name == "Times New Roman"

    all_texts = [p.text for p in p_doc.paragraphs]
    yellow_texts = []
    blockquote_found = False

    for p in p_doc.paragraphs:
        if p.paragraph_format.left_indent and p.paragraph_format.left_indent >= Cm(0.9):
            if "1158-17-EP/21" in p.text:
                blockquote_found = True
        for r in p.runs:
            if r.text.strip():
                assert r.font.name in (None, "Times New Roman")
            if r.font.highlight_color == WD_COLOR_INDEX.YELLOW:
                yellow_texts.append(r.text)

    assert blockquote_found is True
    assert any("[COMPLETAR: NÚMERO DE PROCESO]" in y for y in yellow_texts)
    assert any("[COMPLETAR: NÚMERO DE BOLETA]" in y for y in yellow_texts)

    assert len(p_doc.tables) >= 2
    data_table = p_doc.tables[0]
    hdr_trPr = data_table.rows[0]._tr.trPr
    assert hdr_trPr is not None and hdr_trPr.find(qn("w:tblHeader")) is not None

    for tbl in p_doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                all_texts.append(cell.text)
                for p in cell.paragraphs:
                    for r in p.runs:
                        if r.font.highlight_color == WD_COLOR_INDEX.YELLOW:
                            yellow_texts.append(r.text)

    combined_text = "\n".join(all_texts)
    for forbidden_md in ("**", "###", "## ", "`", "> ", "| ---"):
        assert forbidden_md not in combined_text, f"Se filtró sintaxis Markdown cruda: {forbidden_md}"
    assert "[COMPLETAR: MATRÍCULA]" in "".join(yellow_texts)

    strat = StrategyResponse(
        case_id="test-audit-docx-001",
        materia_id="transito",
        materia_nombre="Derecho de Tránsito y Contravenciones",
        canton="Quito",
        postura="ACCIONADO",
        problema_juridico="Impugnación de citación bajo **Art. 386 COIP** y garantía de `debido proceso`.",
        investigacion=VerifiedLegalResearchBundle(materia_id="transito"),
        estrategia=StrategyPayload(
            resumen_estrategico="Estrategia basada en *tipicidad estricta* y **carga probatoria estatal**.\n\n- Verificar calibración.\n- Impugnar notificación.",
            teoria_del_caso=TeoriaDelCaso(
                factico="El día **14/02/2026** se emitió boleta sin notificación previa.",
                juridico="Aplicación del `Art. 76 num. 7 lit. l)` de la Constitución.",
                probatorio="Boleta física adjunta y oficio al **GAD / AMT**.",
            ),
            normativa_citable=[
                NormaCitable(
                    cuerpo_normativo="COIP",
                    articulo="Art. 386",
                    aplicacion_al_caso="Exige **contraprestación económica** comprobada.",
                    fuente_url="https://www.funcionjudicial.gob.ec/coip.pdf",
                )
            ],
            jurisprudencia_citable=[
                JurisprudenciaCitable(
                    organo="CCE",
                    numero_sentencia="Sentencia No. 1158-17-EP/21",
                    clasificacion="FAVORABLE",
                    ratio_decidendi="Toda decisión requiere **motivación suficiente**.",
                    aplicacion_estrategica="Ataca la ausencia de fundamentación fáctica en el parte.",
                    url_oficial="https://esacc.corteconstitucional.gob.ec/1158.pdf",
                    extracto_literal_verificado="La garantía de la motivación exige enunciar normas y explicar la pertinencia de su aplicación a los antecedentes de hecho.",
                    ubicacion_extracto="Párr. 61",
                )
            ],
            bloque_accionado=BloqueAccionado(
                excepciones_previas=["**Incompetencia** territorial verificable"],
                nulidades_procesales=["Falta de `motivación` en acto administrativo"],
                defensa_de_fondo="No concurre el elemento normativo de *transporte comercial*.",
                ataque_prueba_motivacion=["Cadena de custodia incompleta en video"],
                neutralizacion_precedentes_adversos=["Distinción fáctica en transporte particular"],
                reconvencion_o_salidas_alternativas="Ratificación de inocencia y devolución vehicular.",
            ),
        ),
        compliance_report=ComplianceReport(cumple_ecuador_exclusivo=True, regimen_procesal="COIP"),
        refinamientos=[
            RefinementItem(
                id="ref-1",
                pregunta="¿Cómo solicitar el oficio de calibración?",
                tipo_detectado="PROCEDIMENTAL",
                respuesta_juridica="Mediante escrito dirigido al **Juez de Tránsito** solicitando auxilio judicial.",
                pasos_procedimentales=[
                    PasoProcedimental(
                        paso=1,
                        accion="Ingresar escrito por ventanilla SATJE",
                        autoridad_o_ventanilla="Unidad Judicial de Tránsito",
                        fundamento_legal="Art. 644 COIP",
                    )
                ],
                compliance_checks=[],
            )
        ],
        telemetria={},
    )

    raw_strategy_docx = build_strategy_docx(strat)
    s_doc = Document(BytesIO(raw_strategy_docx))
    s_sec = s_doc.sections[0]
    assert round(s_sec.page_width.cm, 1) == 21.0
    assert round(s_sec.page_height.cm, 1) == 29.7
    assert round(s_sec.left_margin.cm, 1) == 3.0
    assert s_doc.styles["Normal"].font.name == "Times New Roman"

    assert len(s_doc.tables) >= 3
    for tbl in s_doc.tables:
        trPr = tbl.rows[0]._tr.trPr
        assert trPr is not None and trPr.find(qn("w:tblHeader")) is not None

    s_all_text = "\n".join(
        [p.text for p in s_doc.paragraphs]
        + [c.text for t in s_doc.tables for r in t.rows for c in r.cells]
    )
    for forbidden_md in ("**", "###", "## ", "`", "> "):
        assert forbidden_md not in s_all_text, f"Sintaxis Markdown filtrada en dictamen DOCX: {forbidden_md}"
    assert "motivación exige enunciar normas" in s_all_text
    assert "Extracto literal verificado (Párr. 61)" in s_all_text
