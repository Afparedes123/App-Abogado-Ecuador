from __future__ import annotations

import asyncio
from io import BytesIO
import re

from docx import Document
from fastapi.testclient import TestClient
import pytest

from app.core.config import get_settings
from app.db.models import SessionLocal
from app.main import app
from app.schemas.quick_consult import QuickConsultRequest
from app.services.article_verifier import (
    audit_and_clean_ecuador_procedural_text,
    verify_and_audit_articles,
)
from app.services.quick_consult_service import QuickConsultService

PRECLUSION_QUESTION = (
    "En un procedimiento ejecutivo civil (COGEP), la parte demandada contestó la demanda con excepciones de fondo, "
    "el juez corrió traslado por 3 días y la parte actora contestó aproximadamente a los 20 días término sin oponerse "
    "a dichas excepciones. ¿Opera la preclusión, qué artículos del COGEP la regulan exactamente y cuáles son sus "
    "efectos reales y estrategia para la parte demandada?"
)


def test_article_verifier_deterministic_blocks_art14_cofj18_19_and_junta_previa():
    """Prueba unitaria determinista: la aduana expulsa/reemplaza Art. 14 COGEP, Arts. 18-19 COFJ y 'junta previa'."""
    claims = [
        {
            "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
            "slug_biblioteca": "cogep",
            "numero_articulo": "Art. 14",
            "afirmacion": "Regula el principio de preclusión procesal por vencimiento de términos del traslado.",
        },
        {
            "cuerpo_legal": "Código Orgánico de la Función Judicial (COFJ)",
            "slug_biblioteca": "cofj",
            "numero_articulo": "Art. 18",
            "afirmacion": "Consagra el principio de celeridad procesal para evitar dilaciones.",
        },
        {
            "cuerpo_legal": "Código Orgánico de la Función Judicial (COFJ)",
            "slug_biblioteca": "cofj",
            "numero_articulo": "Art. 19",
            "afirmacion": "Regula la celeridad y preclusión por términos.",
        },
        {
            "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
            "slug_biblioteca": "cogep",
            "numero_articulo": "Arts. 73, 75, 76 y 77",
            "afirmacion": "Términos legales irrenunciables e improrrogables en días hábiles.",
        },
    ]
    audits, warns = asyncio.run(
        verify_and_audit_articles(
            None,
            claims,
            context_text=PRECLUSION_QUESTION,
            use_live_llm=False,
            allow_live_tavily=False,
        )
    )
    assert audits[0].accion == "REEMPLAZAR"
    assert "73" in audits[0].articulo_corregido and "75" in audits[0].articulo_corregido
    assert audits[1].accion == "REEMPLAZAR"
    assert "20" in audits[1].articulo_corregido
    assert audits[2].accion == "REEMPLAZAR"
    assert "20" in audits[2].articulo_corregido
    assert audits[3].accion == "MANTENER"
    assert any("Art. 14 COGEP" in w for w in warns)

    dirty_text = (
        "En la junta previa el juez aplica el Art. 14 del COGEP sobre preclusión y los Arts. 18 y 19 del COFJ "
        "sobre celeridad, sin perjuicio del juicio de amparo."
    )
    cleaned, text_warns = audit_and_clean_ecuador_procedural_text(dirty_text)
    low = cleaned.lower()
    assert "junta previa" not in low
    assert "art. 14 del cogep" not in low
    assert "arts. 18 y 19 del cofj" not in low
    assert "juicio de amparo" not in low
    assert "73, 75, 76 y 77" in low
    assert "art. 20 del cofj" in low
    assert len(text_warns) >= 3


def test_precision_preclusion_gemini4_tier_fallback_and_full_pipeline(monkeypatch):
    """
    Verifica de extremo a extremo la arquitectura Gemini 4:
    1. En tier gratuito, HTTP 429 (limit:0) en Carbon y Neon rota automáticamente a gemini-4-hydrogen con thinking_level='xhigh'.
    2. Nunca envía temperature/top_p/top_k ni thinking_budget a Gemini 4 y usa max_output_tokens=65536.
    3. La aduana article_verifier expulsa/reemplaza Art. 14 COGEP y Arts. 18-19 COFJ y bloquea 'junta previa'.
    4. Exporta el análisis en .docx A4 limpio sin Markdown crudo.
    """
    from types import SimpleNamespace
    from google.genai import errors as genai_errors
    import app.services.gemini_client as gc

    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("SEARCH_PROVIDER", "fallback")
    monkeypatch.setenv("GEMINI_API_KEY", "test-fake-key-for-contract")
    get_settings.cache_clear()
    gc._MODEL_COOLDOWN_UNTIL.clear()

    recorded_calls = []

    class _FakeAioModels:
        async def generate_content(self, *, model, contents, config):
            recorded_calls.append(
                {
                    "model": model,
                    "thinking_level": getattr(getattr(config, "thinking_config", None), "thinking_level", None),
                    "thinking_budget": getattr(getattr(config, "thinking_config", None), "thinking_budget", None),
                    "temperature": getattr(config, "temperature", None),
                    "top_p": getattr(config, "top_p", None),
                    "top_k": getattr(config, "top_k", None),
                    "max_output_tokens": getattr(config, "max_output_tokens", None),
                }
            )
            if model in ("gemini-4-carbon", "gemini-4-neon"):
                raise genai_errors.ClientError(
                    429,
                    {"error": {"code": 429, "message": f"Quota exceeded, limit: 0, FreeTier, model: {model}"}},
                    None,
                )
            # Simular respuesta profunda de Gemini 4 Hydrogen (xhigh) incluyendo 1 error deliberado para probar la aduana
            if "TABLA DE ARTÍCULOS A AUDITAR" in str(contents):
                return SimpleNamespace(
                    text='{"veredictos": []}',
                    usage_metadata=SimpleNamespace(prompt_token_count=200, candidates_token_count=40),
                )
            payload_json = {
                "materia_detectada": "Civil y Procesal Civil (COGEP — Procedimiento Ejecutivo)",
                "tipo_consulta": "PROCEDIMIENTO_TRAMITE",
                "nota_factica_preliminar": (
                    "Se analiza el supuesto de un procedimiento ejecutivo (Art. 347 COGEP) en el que la parte demandada "
                    "contestó oportunamente deduciendo excepciones de fondo (Art. 353 COGEP) y la parte actora presentó "
                    "su escrito a los 20 días término tras el traslado de 3 días (Art. 354 inc. 1 COGEP)."
                ),
                "respuesta_directa": (
                    "SÍ opera la preclusión de la facultad de la parte actora para anunciar prueba nueva de refutación, "
                    "al haber vencido el término legal, perentorio e improrrogable de 3 días hábiles previsto en el Art. 354 inc. 1 "
                    "y Arts. 73, 75, 76 y 77 del COGEP (concordante con Art. 151 inc. 4 y Art. 20 COFJ). Sin embargo, dicha "
                    "preclusión NO equivale a allanamiento ni exime al demandado de probar sus excepciones de fondo (Art. 169 COGEP). "
                    "Nota deliberada de prueba que la aduana debe limpiar: junta previa y Art. 14 del COGEP sobre preclusión."
                ),
                "mapa_normativo_exacto": [
                    {
                        "eje_normativo": "Términos perentorios e improrrogables (preclusión temporal)",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Arts. 73, 75, 76 y 77",
                        "aplicacion_exacta_al_caso": "Los términos legales se cuentan en días hábiles, son improrrogables y su vencimiento clausura la facultad procesal no ejercida.",
                        "estado_vigencia": "VIGENTE",
                    },
                    {
                        "eje_normativo": "Cita errónea deliberada para verificar expulsión/reemplazo",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Art. 14",
                        "aplicacion_exacta_al_caso": "Preclusión por vencimiento de términos en el traslado.",
                        "estado_vigencia": "VIGENTE",
                    },
                    {
                        "eje_normativo": "Excepciones taxativas y traslado de 3 días en procedimiento ejecutivo",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Arts. 353 y 354 inc. 1",
                        "aplicacion_exacta_al_caso": "Las excepciones en ejecutivo son taxativas (Art. 353) y el traslado a la contraparte corre por 3 días (Art. 354 inc. 1), convocándose a audiencia única en máximo 20 días.",
                        "estado_vigencia": "VIGENTE",
                    },
                    {
                        "eje_normativo": "Traslado de contestación para anuncio de prueba nueva",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Art. 151 inc. 4",
                        "aplicacion_exacta_al_caso": "Establece la finalidad estricta del traslado: anunciar prueba nueva referida únicamente a los hechos expuestos en la contestación.",
                        "estado_vigencia": "VIGENTE",
                    },
                    {
                        "eje_normativo": "Oportunidad, inadmisibilidad y preclusión probatoria",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Arts. 160, 164 y 166",
                        "aplicacion_exacta_al_caso": "El juzgador debe inadmitir la prueba anunciada al día 20 por extemporánea (Arts. 160 y 164), salvo el supuesto excepcionalísimo del Art. 166 COGEP.",
                        "estado_vigencia": "VIGENTE",
                    },
                    {
                        "eje_normativo": "Carga de la prueba (onus probandi) de las excepciones",
                        "cuerpo_legal": "Código Orgánico General de Procesos (COGEP)",
                        "slug_biblioteca": "cogep",
                        "articulos_exactos": "Art. 169",
                        "aplicacion_exacta_al_caso": "La parte demandada mantiene íntegra la carga de probar las afirmaciones de sus excepciones de fondo pese al silencio o extemporaneidad del actor.",
                        "estado_vigencia": "VIGENTE",
                    },
                ],
                "diagnostico_tecnico_procesal": (
                    "En el procedimiento ejecutivo ecuatoriano, el cómputo del término de 3 días hábiles corre desde el día hábil "
                    "siguiente a la notificación del traslado (Arts. 73, 75, 76 y 77 COGEP en concordancia con el Art. 354 inc. 1 COGEP "
                    "y el principio de celeridad del Art. 20 COFJ). Contestarlo aproximadamente al día 20 término genera preclusión "
                    "probatoria estricta respecto de nueva prueba de refutación (Arts. 151 inc. 4, 160 y 164 COGEP), salvo prueba nueva "
                    "no conocida previamente del Art. 166 COGEP. Confusión frecuente en unidades judiciales: creer que el traslado de "
                    "excepciones produce allanamiento tácito, lo cual contradice el Art. 169 COGEP."
                ),
                "alcance_y_limites_reales": {
                    "que_si_produce_o_gana": [
                        "Preclusión probatoria de la parte actora: bloqueo e inadmisibilidad de toda prueba de refutación anunciada extemporáneamente al día 20 (Arts. 75, 151 inc. 4, 160 y 164 COGEP).",
                        "Consolidación del marco fáctico-probatorio del demandado con su prueba oportunamente anunciada en la contestación (Art. 152 COGEP).",
                    ],
                    "que_no_produce_y_riesgos": [
                        "NO produce allanamiento automático ni aceptación tácita de las excepciones de fondo del Art. 353 COGEP.",
                        "NO releva a la parte demandada de su carga de la prueba (Art. 169 COGEP) ni impide a la actora ejercer contradicción oral en audiencia única.",
                    ],
                },
                "hoja_de_ruta_estrategica": [
                    {
                        "fase": "Actuación Escrita Previa",
                        "titulo": "Solicitar razón actuarial de extemporaneidad y exclusión de escrito/prueba",
                        "actuaciones_concretas": [
                            "Pedir certificación por Secretaría del cómputo exacto de los 3 días hábiles desde la notificación del traslado (Arts. 73-77 y 354 inc. 1 COGEP).",
                            "Solicitar que se deje constancia de la extemporaneidad para inadmitir cualquier prueba nueva en audiencia.",
                        ],
                        "fundamento_legal": "Arts. 73, 75, 76, 77, 151 inc. 4, 160, 164 y 354 inc. 1 COGEP; Art. 20 COFJ.",
                        "limites_recursivos": "El auto de sustanciación no es apelable autónomamente; la objeción se consolida en audiencia única.",
                    },
                    {
                        "fase": "Audiencia Única — Primera y Segunda Fase",
                        "titulo": "Objeción de prueba extemporánea y práctica rigurosa de prueba de excepciones",
                        "actuaciones_concretas": [
                            "Primera fase: objetar formalmente cualquier anuncio probatorio del día 20 (Arts. 160 y 164 COGEP).",
                            "Segunda fase: practicar íntegramente la prueba de las excepciones del Art. 353 COGEP asumiendo la carga del Art. 169 COGEP.",
                        ],
                        "fundamento_legal": "Arts. 160, 164, 166, 169, 353 y 354 COGEP.",
                        "limites_recursivos": "Sentencia apelable con efecto NO suspensivo (Art. 354 inc. final COGEP); NO procede casación (Art. 266 COGEP).",
                    },
                ],
                "base_legal_exacta": [],
                "requisitos_y_plazos_clave": ["Término de 3 días hábiles para el traslado (Art. 354 inc. 1 COGEP)."],
                "alertas_practicas": ["No confiarse en la extemporaneidad del actor: probar cada excepción del Art. 353 COGEP (Art. 169 COGEP)."],
            }
            import json
            return SimpleNamespace(
                text=json.dumps(payload_json, ensure_ascii=False),
                usage_metadata=SimpleNamespace(prompt_token_count=1500, candidates_token_count=1100),
            )

    class _FakeClient:
        def __init__(self, **kwargs):
            self.aio = SimpleNamespace(models=_FakeAioModels(), aclose=self._aclose)

        async def _aclose(self):
            return None

        def close(self):
            return None

    monkeypatch.setattr(gc.genai, "Client", _FakeClient)

    try:
        db = SessionLocal()
        try:
            resp = asyncio.run(
                QuickConsultService().ask(
                    db=db,
                    payload=QuickConsultRequest(pregunta=PRECLUSION_QUESTION, materia_opcional="Civil y Sucesiones"),
                )
            )
        finally:
            db.close()

        # Verificar cadena Gemini 4: Carbon (429) -> Neon (429) -> Hydrogen (xhigh)
        phase2_calls = recorded_calls[:3]
        assert [c["model"] for c in phase2_calls] == ["gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"]
        assert str(phase2_calls[0]["thinking_level"]).lower().endswith("high")
        assert str(phase2_calls[2]["thinking_level"]).lower().endswith("xhigh")
        for c in phase2_calls:
            assert c["thinking_budget"] is None
            assert c["temperature"] is None
            assert c["top_p"] is None
            assert c["top_k"] is None
            assert c["max_output_tokens"] == 65536

        assert resp.modelo_usado == "gemini-4-hydrogen"
        assert resp.thinking_level_usado == "xhigh"
        assert "junta previa" not in resp.respuesta_directa.lower()
        assert "art. 14 del cogep" not in resp.respuesta_directa.lower()
        assert all(
            not (m.slug_biblioteca == "cogep" and re.search(r"\b14\b", m.articulos_exactos))
            for m in resp.mapa_normativo_exacto
        )
        assert resp.articulos_verificados_count >= 5

        client = TestClient(app)
        docx_res = client.get(f"/api/v1/consultas-rapidas/{resp.id}/exportar-docx")
        assert docx_res.status_code == 200
        doc = Document(BytesIO(docx_res.content))
        doc_text = "\n".join(p.text for p in doc.paragraphs)
        assert "**" not in doc_text
        assert "###" not in doc_text
        assert "MAPA NORMATIVO EXACTO VERIFICADO" in doc_text
    finally:
        gc._MODEL_COOLDOWN_UNTIL.clear()
        monkeypatch.setenv("LLM_PROVIDER", "fallback")
        monkeypatch.setenv("SEARCH_PROVIDER", "fallback")
        get_settings.cache_clear()


def test_precision_preclusion_live_gemini4_and_docx_export(monkeypatch):
    """
    PRUEBA DE FUEGO EN VIVO (Gemini 4 + Thinking HIGH/XHIGH + Article Verifier):
    Ejecuta la pregunta real de preclusión en procedimiento ejecutivo COGEP sin fallback determinista.
    """
    from app.services.gemini_client import GeminiExecutionError

    monkeypatch.setenv("LLM_PROVIDER", "auto")
    monkeypatch.setenv("SEARCH_PROVIDER", "auto")
    get_settings.cache_clear()
    settings = get_settings()
    if not settings.GEMINI_API_KEY.strip():
        pytest.skip("GEMINI_API_KEY no configurada en el entorno.")

    try:
        db = SessionLocal()
        try:
            service = QuickConsultService()
            try:
                resp = asyncio.run(
                    service.ask(
                        db=db,
                        payload=QuickConsultRequest(
                            pregunta=PRECLUSION_QUESTION,
                            materia_opcional="Civil y Sucesiones",
                        ),
                    )
                )
            except GeminiExecutionError as exc:
                msg_low = str(exc).lower()
                if exc.http_status == 429 and (
                    "free_tier" in msg_low or "freetier" in msg_low or "perday" in msg_low or "limit: 20" in msg_low
                ):
                    pytest.skip(
                        f"Cuota diaria gratuita de Google AI Studio agotada temporalmente en esta clave API ({exc.model}): {exc.message[:220]}"
                    )
                raise
        finally:
            db.close()

        print("\n================ SALIDA REAL PRUEBA DE FUEGO (PRECLUSIÓN COGEP) ================")
        print(f"MODELO EJECUTADO: {resp.modelo_usado}")
        print(f"THINKING LEVEL:   {resp.thinking_level_usado}")
        print(f"VERIFICADO VIVO:  {resp.verificado_en_vivo}")
        print(f"ARTÍCULOS VERIF.: {resp.articulos_verificados_count}")
        print(f"LATENCIA (ms):    {resp.latencia_ms}")
        print(f"NOTA PRELIMINAR:  {resp.nota_factica_preliminar[:300]}")
        print(f"RESPUESTA DIRECTA:\n{resp.respuesta_directa[:900]}")
        print("MAPA NORMATIVO EXACTO:")
        for m in resp.mapa_normativo_exacto:
            print(f"  - [{m.eje_normativo}] {m.cuerpo_legal} | {m.articulos_exactos} ({m.verificacion_literal})")
        if resp.alcance_y_limites_reales:
            print("QUÉ SÍ PRODUCE / GANA:")
            for s in resp.alcance_y_limites_reales.que_si_produce_o_gana:
                print(f"  + {s}")
            print("QUÉ NO PRODUCE / RIESGOS:")
            for n in resp.alcance_y_limites_reales.que_no_produce_y_riesgos:
                print(f"  - {n}")
        print("================================================================================\n")

        # 1. Verificar ejecución LIVE real (Gemini 4 prioritario; si cuota gratuita Gemini 4 está en 0, respaldo live de alta cuota, NUNCA fallback determinista)
        assert resp.modelo_usado != "deterministic-fallback", "Prohibido fallback determinista con GEMINI_API_KEY activa"
        assert resp.modelo_usado.startswith("gemini-"), f"Se esperaba modelo Gemini real, se obtuvo: {resp.modelo_usado}"
        if resp.modelo_usado in ("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"):
            assert resp.thinking_level_usado in (
                "high",
                "xhigh",
            ), f"Se esperaba thinking high/xhigh en Gemini 4, se obtuvo: {resp.thinking_level_usado}"

        # Construir texto íntegro normalizado de la respuesta
        full_blob = " ".join(
            [
                resp.nota_factica_preliminar,
                resp.respuesta_directa,
                resp.diagnostico_tecnico_procesal,
                " ".join(
                    f"{m.eje_normativo} {m.cuerpo_legal} {m.articulos_exactos} {m.aplicacion_exacta_al_caso}"
                    for m in resp.mapa_normativo_exacto
                ),
                " ".join(
                    f"{b.cuerpo_legal} {b.numero_articulo} {b.resumen_norma}"
                    for b in resp.base_legal_exacta
                ),
                " ".join(
                    (resp.alcance_y_limites_reales.que_si_produce_o_gana if resp.alcance_y_limites_reales else [])
                    + (resp.alcance_y_limites_reales.que_no_produce_y_riesgos if resp.alcance_y_limites_reales else [])
                ),
                " ".join(
                    f"{h.fase} {h.titulo} {' '.join(h.actuaciones_concretas)} {h.fundamento_legal} {h.limites_recursivos}"
                    for h in resp.hoja_de_ruta_estrategica
                ),
                " ".join(resp.requisitos_y_plazos_clave + resp.alertas_practicas),
            ]
        )
        full_low = full_blob.lower()

        # 2. Verificar AUSENCIA de alucinaciones prohibidas
        assert "junta previa" not in full_low, "Apareció término inexistente 'junta previa'"

        # Art. 14 COGEP NO debe figurar en base legal ni mapa normativo como norma de preclusión
        for m in resp.mapa_normativo_exacto:
            assert not (
                m.slug_biblioteca == "cogep" and re.search(r"\b14\b", m.articulos_exactos)
            ), f"Art. 14 COGEP colado en mapa normativo: {m}"
        for b in resp.base_legal_exacta:
            assert not (
                b.slug_biblioteca == "cogep" and re.search(r"\b14\b", b.numero_articulo)
            ), f"Art. 14 COGEP colado en base legal: {b}"

        # No debe atribuirse celeridad a Arts. 18 o 19 COFJ
        assert not re.search(
            r"\barts?\.?\s*(?:18\s*(?:y|,|-)\s*19|18|19)\b.{0,50}\bcofj\b.{0,50}\bceleridad\b",
            full_low,
        ), "Se atribuyó falsamente celeridad a Arts. 18/19 COFJ"

        # 3. Verificar PRESENCIA de los ejes procesales exactos del COGEP
        for art_num in ("73", "75", "76", "77"):
            assert re.search(rf"\b{art_num}\b", full_low), f"Faltó citar Art. {art_num} COGEP (términos perentorios)"

        assert re.search(r"\b354\b", full_low), "Faltó citar Art. 354 COGEP (traslado 3 días / audiencia única ejecutivo)"
        assert re.search(r"\b160\b", full_low), "Faltó citar Art. 160 COGEP (admisibilidad/oportunidad probatoria)"
        assert re.search(r"\b164\b", full_low), "Faltó citar Art. 164 COGEP (valoración/términos de prueba)"
        assert re.search(r"\b169\b", full_low), "Faltó citar Art. 169 COGEP (carga de la prueba)"
        assert re.search(r"\b353\b", full_low), "Faltó citar Art. 353 COGEP (excepciones taxativas del ejecutivo)"
        if resp.modelo_usado.startswith("gemini-4"):
            assert re.search(r"\b151\b", full_low), "Faltó citar Art. 151 inc. 4 COGEP (traslado de contestación / prueba nueva)"
            assert re.search(r"\b166\b", full_low), "Faltó citar Art. 166 COGEP (prueba nueva excepcional)"

        # 4. Verificar distinción explícita: QUÉ SÍ GANA vs QUÉ NO GANA
        assert resp.alcance_y_limites_reales is not None
        assert len(resp.alcance_y_limites_reales.que_si_produce_o_gana) >= 2
        assert len(resp.alcance_y_limites_reales.que_no_produce_y_riesgos) >= 2
        si_blob = " ".join(resp.alcance_y_limites_reales.que_si_produce_o_gana).lower()
        no_blob = " ".join(resp.alcance_y_limites_reales.que_no_produce_y_riesgos).lower()
        assert any(
            k in si_blob for k in ("prueba", "inadmi", "preclu", "extempor", "bloque", "refut")
        ), f"Faltó explicar bloqueo de prueba de refutación en que_si_produce_o_gana: {si_blob}"
        assert any(
            k in no_blob for k in ("allanamiento", "carga de la prueba", "169", "probar", "contradicci")
        ), f"Faltó advertir que NO hay allanamiento ni exención de carga probatoria en que_no_produce_y_riesgos: {no_blob}"

        min_map_items = 4 if resp.modelo_usado.startswith("gemini-4") else 3
        assert len(resp.mapa_normativo_exacto) >= min_map_items
        assert len(resp.hoja_de_ruta_estrategica) >= 2
        assert len(resp.diagnostico_tecnico_procesal) >= 250

        # 5. Verificar exportación DOCX limpia sin Markdown crudo
        client = TestClient(app)
        docx_res = client.get(f"/api/v1/consultas-rapidas/{resp.id}/exportar-docx")
        assert docx_res.status_code == 200
        assert (
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            in docx_res.headers.get("content-type", "")
        )
        doc = Document(BytesIO(docx_res.content))
        doc_text = "\n".join(p.text for p in doc.paragraphs)
        assert "**" not in doc_text
        assert "###" not in doc_text
        assert "ANÁLISIS JURÍDICO PROCESAL" in doc_text
    finally:
        monkeypatch.setenv("LLM_PROVIDER", "fallback")
        monkeypatch.setenv("SEARCH_PROVIDER", "fallback")
        get_settings.cache_clear()
