import asyncio
from typing import Dict, List

from app.core.telemetry import CaseTelemetry
from app.db.init_db import init_db
from app.db.models import SessionLocal
from app.schemas.pleadings import PleadingGenerateRequest
from app.schemas.research import VerifiedPrecedent
from app.services.jurisprudence_judge import verify_literal_excerpt
from app.services.live_jurisprudence_fetcher import (
    FALLBACK_RULINGS_BY_MATTER,
    CascadingJurisprudenceSearch,
)
from app.services.pleading_generator import PleadingGenerator
from app.services.research_orchestrator import ResearchOrchestrator


def test_verify_literal_excerpt_accepts_authentic_and_rejects_fabricated():
    texto_oficial = (
        "Párr. 61. Todo acto del poder público, incluidas las boletas contravencionales y sentencias judiciales, "
        "debe observar la garantía de motivación suficiente del artículo 76 numeral 7 literal l de la Constitución. "
        "Párr. 61.1. Existe fundamentación normativa suficiente cuando se enuncian las normas jurídicas aplicables "
        "y se explica su pertinencia a los antecedentes de hecho acreditados en el proceso."
    )

    # 1. Extracto literal exacto (>= 250 chars) debe pasar con ratio 1.0
    extracto_real = texto_oficial[:280]
    ok_real, span_real, ratio_real = verify_literal_excerpt(extracto_real, texto_oficial)
    assert ok_real is True
    assert ratio_real >= 0.99
    assert len(span_real) >= 250

    # 2. Extracto con mínima variación tipográfica/OCR (>85% similitud) debe pasar devolviendo el tramo auténtico
    extracto_ocr = extracto_real.replace("incluidas", "incluídas").replace("artículo", "articulo")
    ok_ocr, span_ocr, ratio_ocr = verify_literal_excerpt(extracto_ocr, texto_oficial)
    assert ok_ocr is True
    assert ratio_ocr >= 0.85
    assert "boletas contravencionales" in span_ocr

    # 3. Cita parafraseada/inventada por alucinación debe ser rechazada
    extracto_inventado = (
        "La Corte Constitucional dispuso que todas las multas de tránsito quedan automáticamente anuladas "
        "cuando el conductor alegue urgencia médica familiar, sin necesidad de audiencia oral ni análisis probatorio "
        "bajo ninguna circunstancia legal aplicable al territorio ecuatoriano."
    )
    ok_fake, span_fake, ratio_fake = verify_literal_excerpt(extracto_inventado, texto_oficial)
    assert ok_fake is False
    assert span_fake == ""
    assert ratio_fake < 0.85


def test_complex_case_triggers_cascade_levels_2_and_3_with_verified_excerpts():
    init_db()
    db = SessionLocal()
    try:
        # Simular buscador donde Nivel 1 NO devuelve coincidencias fácticas directas
        calls: List[str] = []

        def fake_tavily(query: str, domains: List[str], max_results: int) -> List[Dict[str, str]]:
            calls.append(query)
            # Nivel 1: 0 resultados (simula caso complejo muy específico sin analogía exacta)
            return []

        fetcher = CascadingJurisprudenceSearch(tavily_search_fn=fake_tavily)
        orchestrator = ResearchOrchestrator(fetcher=fetcher)
        telemetry = CaseTelemetry()

        bundle = asyncio.run(
            orchestrator.execute(
                db=db,
                materia_id="transito",
                problema_juridico=(
                    "¿Es atípica la contravención del Art. 386 COIP cuando un voluntario traslada "
                    "insumos odontológicos de una fundación cubriendo únicamente peajes y diésel?"
                ),
                postura="ACCIONADO",
                telemetry=telemetry,
                articulos_clave=["Art. 386 COIP", "Art. 57 LOTTTSV"],
                relato_hechos=(
                    "Conductor de furgoneta retenida el 14 de mayo tras trasladar voluntarios de brigada "
                    "médica gratuita sin cobro de pasaje ni contraprestación."
                ),
            )
        )

        meta = bundle.resumen_busqueda_cascada
        assert meta is not None
        assert "NIVEL_1_ANALOGIA_DIRECTA" in meta.niveles_activados
        assert "NIVEL_2_INSTITUCION_JURIDICA" in meta.niveles_activados
        assert "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL" in meta.niveles_activados
        assert len(meta.queries_ejecutadas) >= 4
        assert len(bundle.precedentes_verificados) >= 1

        # Verificar que todos los precedentes devueltos son VerifiedPrecedent reales CCE/CNJ y pasan verificación literal
        source_map = {
            entry["numero_sentencia"]: entry["texto_fuente"]
            for entry in FALLBACK_RULINGS_BY_MATTER["transito"]
        }
        for prec in bundle.precedentes_verificados:
            assert isinstance(prec, VerifiedPrecedent)
            assert prec.organo in {"CCE", "CNJ"}
            assert prec.extracto_literal_verificado
            assert prec.por_que_sirve_en_este_caso
            assert prec.como_citar_en_escrito
            assert prec.identificador in source_map
            ok_lit, _, _ = verify_literal_excerpt(
                prec.extracto_literal_verificado, source_map[prec.identificador]
            )
            assert ok_lit is True
    finally:
        db.close()


def test_cascading_stops_at_level_2_when_live_cnj_and_cce_rulings_found():
    init_db()
    db = SessionLocal()
    try:
        texto_cnj = (
            "Considerando Quinto. Para que proceda la vía ejecutiva prevista en los artículos 347 y 348 del COGEP, "
            "la obligación contenida en el pagaré a la orden debe ser pura, determinada y actualmente exigible. "
            "Cuando exista pago parcial documentado mediante comprobante bancario o alteración de fecha de vencimiento "
            "sin consentimiento del suscriptor, el juzgador debe aceptar la excepción perentoria de pago parcial o nulidad."
        )
        texto_cce = (
            "Párr. 86. La congruencia frente a las partes constituye elemento esencial de la garantía de motivación del "
            "artículo 76 numeral 7 literal l de la Constitución en procesos civiles patrimoniales. Párr. 89. El juez "
            "vulnera la motivación cuando omite pronunciarse sobre comprobantes de abono y excepciones perentorias "
            "deducidas oportunamente al contestar la demanda ejecutiva conforme al artículo 353 del COGEP."
        )

        def fake_tavily(query: str, domains: List[str], max_results: int) -> List[Dict[str, str]]:
            # Nivel 1 (específico) no encuentra; Nivel 2 (boletines/pleno) encuentra 2 sentencias reales
            if "boletin" in query.lower() or "pleno" in query.lower() or "triple" in query.lower():
                return [
                    {
                        "url": "https://www.cortenacional.gob.ec/cnj/images/pdf/resoluciones/2017/17-12-Titulos-ejecutivos.pdf",
                        "title": "Resolución CNJ No. 12-2017 Pagaré a la orden",
                        "content": texto_cnj,
                    },
                    {
                        "url": "https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=1158-17-EP/21",
                        "title": "Sentencia No. 1158-17-EP/21 Motivación congruencia",
                        "content": texto_cce,
                    },
                ]
            return []

        def fake_fetch(url: str) -> str:
            return texto_cnj if "cortenacional" in url else texto_cce

        fetcher = CascadingJurisprudenceSearch(tavily_search_fn=fake_tavily, fetch_text_fn=fake_fetch)
        orchestrator = ResearchOrchestrator(fetcher=fetcher)
        telemetry = CaseTelemetry()

        bundle = asyncio.run(
            orchestrator.execute(
                db=db,
                materia_id="civil_sucesiones",
                problema_juridico="¿Procede excepción de pago parcial frente a pagaré a la orden con abonos?",
                postura="ACCIONADO",
                telemetry=telemetry,
                articulos_clave=["Art. 353 COGEP"],
            )
        )
        meta = bundle.resumen_busqueda_cascada
        assert meta is not None
        assert "NIVEL_1_ANALOGIA_DIRECTA" in meta.niveles_activados
        assert "NIVEL_2_INSTITUCION_JURIDICA" in meta.niveles_activados
        # Nivel 2 aportó precedentes reales antes de llegar a Nivel 3
        assert meta.nivel_donde_se_encontraron.get("NIVEL_2_INSTITUCION_JURIDICA", 0) >= 2
        organos = {p.organo for p in bundle.precedentes_verificados}
        assert "CNJ" in organos
        assert "CCE" in organos
    finally:
        db.close()


def test_attached_documents_influence_queries_and_pleading_quotes_literal_excerpt():
    dossier_consolidado = {
        "controversia_central_detectada": "Nulidad de visto bueno administrativo por caducidad y falta de notificación patronal",
        "datos_proceso": {"tipo_accion_o_infraccion": "Despido intempestivo y visto bueno extemporáneo"},
        "vulnerabilidades_y_contradicciones": ["Boleta sin firma ni fecha cierta de citación al trabajador"],
    }
    fetcher = CascadingJurisprudenceSearch()
    q_n1, influencia = fetcher.build_level_1_queries(
        materia_id="laboral",
        problema_juridico="¿Procede indemnización del Art. 188 Código del Trabajo?",
        articulos_clave=["Art. 188 Código del Trabajo"],
        dossier_consolidado=dossier_consolidado,
        dossier_summary="- acta_visto_bueno.pdf: caducidad de resolución de visto bueno patronal",
    )
    q_n2 = fetcher.build_level_2_queries(
        materia_id="laboral",
        problema_juridico="¿Procede indemnización del Art. 188 Código del Trabajo?",
        articulos_clave=["Art. 188 Código del Trabajo"],
        dossier_consolidado=dossier_consolidado,
    )

    joined_queries = " ".join(q_n1 + q_n2).lower()
    assert len(influencia) >= 1
    assert any(
        term in joined_queries
        for term in ("caducidad", "visto", "bueno", "nulidad", "despido", "notificacion", "notificación")
    )
    # Queries cortas y sin exceso de comillas restrictivas
    for q in q_n1 + q_n2:
        assert '"' not in q
        assert 4 <= len(q.split()) <= 7

    # Verificar también que Capa 9 inserta el extracto literal verificado + ubicación en el escrito
    init_db()
    db = SessionLocal()
    try:
        orchestrator = ResearchOrchestrator(fetcher=fetcher)
        telemetry = CaseTelemetry()
        bundle = asyncio.run(
            orchestrator.execute(
                db=db,
                materia_id="laboral",
                problema_juridico="¿Procede indemnización por despido intempestivo del Art. 188?",
                postura="ACCIONANTE",
                telemetry=telemetry,
                dossier_consolidado=dossier_consolidado,
            )
        )
        pleading_gen = PleadingGenerator()
        req_pleading = PleadingGenerateRequest(tipo_escrito="DEMANDA_COGEP")
        escrito, md, _, _, _ = asyncio.run(
            pleading_gen.generate_pleading(
                materia_id="laboral",
                canton="Quito",
                postura="ACCIONANTE",
                relato_hechos="El empleador impidió el ingreso al trabajador tras trámite caducado de visto bueno.",
                fechas_clave="10/03/2026",
                problema_juridico="¿Procede indemnización por despido intempestivo del Art. 188?",
                diagnostico={},
                bundle=bundle,
                estrategia={},
                refinamientos=[],
                docs_rows=[],
                cruce_expediente=None,
                dossier_consolidado=dossier_consolidado,
                request=req_pleading,
                telemetry=telemetry,
            )
        )
        assert bundle.precedentes_verificados
        first_prec = bundle.precedentes_verificados[0]
        assert first_prec.identificador in md
        assert first_prec.ubicacion_extracto in md
        assert first_prec.extracto_literal_verificado[:80] in md
    finally:
        db.close()
