from datetime import timedelta
import os

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.db.init_db import _ADDITIVE_MIGRATIONS
from app.db.models import Base, JurisprudenciaCache, utc_now
from app.domain.legal_catalog import LEGAL_MATTERS, get_matter_or_default
from app.domain.ruling_guards import (
    LEGACY_POISONED_URLS,
    format_court_full_name,
    is_blacklisted_ruling,
)
from app.schemas.quick_consult import QuickConsultRequest
from app.schemas.strategy import (
    AntinomiaYColisionAnalisis,
    BloqueAccionado,
    GuionTacticoAudiencia,
    JurisprudenciaCitable,
    JurisprudenciaRefinamiento,
    NormaCitable,
    PlanEstrategicoAlternativo,
    RefinementRequest,
    SentenciaVerificada,
    StrategyPayload,
    TeoriaDelCaso,
    VerifiedLegalResearchBundle,
)
from app.services.auto_cache_service import AutoCacheService
from app.services.jurisprudence_judge import (
    _detect_ubicacion_from_text,
    extract_grounded_span,
    verify_literal_excerpt,
)
from app.services.live_jurisprudence_fetcher import (
    CascadingJurisprudenceSearch,
    FALLBACK_RULINGS_BY_MATTER,
)
from app.services.quick_consult_service import (
    QuickConsultService,
    _StructuredQuickAnswerSchema,
    _sanitize_ecuador_compliance,
)
from app.services.refinement_engine import RefinementEngine
from app.services.statute_guard import (
    detect_statute_misattributions_and_vague_rulings,
    sanitize_or_annotate_misattributions,
)
from app.services.strategy_engine import ComplianceGuard


def test_fallback_corpus_covers_all_matters_verbatim_and_without_poisoned_entries():
    canonical_ids = {m.id for m in LEGAL_MATTERS}
    assert set(FALLBACK_RULINGS_BY_MATTER.keys()) == canonical_ids

    for matter_id, entries in FALLBACK_RULINGS_BY_MATTER.items():
        assert len(entries) >= 2, f"Faltan precedentes base para {matter_id}"
        for entry in entries:
            num = entry["numero_sentencia"]
            url = entry["url_oficial"]
            txt = entry["texto_fuente"]
            ubic = entry["ubicacion_sugerida"]

            assert "2120-19-ep" not in num.lower()
            for fake in LEGACY_POISONED_URLS:
                assert fake.lower() not in url.lower(), f"URL heredada ficticia en {matter_id}: {url}"
            assert ".gob.ec" in url.lower()
            assert entry["organo"] in ("CCE", "CNJ")
            assert ubic and "ratio decidendi" not in ubic.lower()
            assert len(txt) >= 250

            span = extract_grounded_span(txt, [], min_len=250, max_len=620)
            ok, verified_span, ratio = verify_literal_excerpt(span, txt, min_ratio=0.85)
            assert ok, f"Extracto no verificable en {matter_id} -> {num} (ratio={ratio})"
            detected_loc = _detect_ubicacion_from_text(verified_span, ubic)
            assert detected_loc and detected_loc != "Ratio decidendi"


def test_ruling_guards_blocks_2120_19_ep_and_topic_misattributions():
    blocked_ep, msg_ep = is_blacklisted_ruling(
        "Sentencia No. 2120-19-EP/21",
        "pensiones alimenticias y capacidad económica",
    )
    assert blocked_ep is True
    assert "movilidad humana" in msg_ep.lower()

    blocked_jp_alim, _ = is_blacklisted_ruling(
        "Sentencia No. 2120-19-JP/21",
        "Cálculo de pensión alimenticia y capacidad económica del obligado principal",
    )
    assert blocked_jp_alim is True

    blocked_jp_mov, _ = is_blacklisted_ruling(
        "Sentencia No. 2120-19-JP/21",
        "Derechos de niñas, niños y adolescentes en situación de movilidad humana no acompañados",
    )
    assert blocked_jp_mov is False

    blocked_1617_coa, _ = is_blacklisted_ruling(
        "Sentencia No. 1617-16-EP/21",
        "Caducidad de la potestad sancionadora bajo el Código Orgánico Administrativo COA",
    )
    assert blocked_1617_coa is True

    assert format_court_full_name("CCE") == "Corte Constitucional del Ecuador"
    assert format_court_full_name("CNJ") == "Corte Nacional de Justicia del Ecuador"


def test_statute_guard_and_compliance_guard_block_2120_19_ep_in_alimentos():
    text = (
        "De acuerdo con la Sentencia No. 2120-19-EP/21 de la Corte Constitucional, los alimentos deben "
        "fijarse ponderando la capacidad económica del alimentante."
    )
    findings = detect_statute_misattributions_and_vague_rulings(text)
    codes = {f["code"] for f in findings}
    assert "MISATTRIBUTED_RULING_2120_19" in codes

    cleaned, warns = sanitize_or_annotate_misattributions(text)
    assert any("2120-19" in w for w in warns)
    assert "movilidad humana" in cleaned.lower()
    assert "1357-23-EP/26" in cleaned

    # Verificar que ComplianceGuard rechaza 2120-19-EP/21 incluso si vino en la estrategia
    real_ruling = SentenciaVerificada(
        organo="CCE",
        numero_sentencia="Sentencia No. 1357-23-EP/26",
        fecha_sentencia="2026-02-05",
        url_oficial="https://www.funcionjudicial.gob.ec/resources/pdf/sentencia%20cc%201357-23-EP26.pdf",
        ratio_decidendi="Eficacia temporal del derecho a alimentos desde la presentación de la demanda.",
        resumen_factico="Demanda de alimentos de menor de edad.",
        clasificacion="FAVORABLE",
        relevancia_score=0.9,
        extracto_literal_verificado=FALLBACK_RULINGS_BY_MATTER["familia_ninez"][0]["texto_fuente"],
        ubicacion_extracto="Párrs. 52, 53 y 54 (Págs. 12-13)",
    )
    bundle = VerifiedLegalResearchBundle(
        materia_id="familia_ninez",
        normativa_verificada=[
            NormaCitable(cuerpo_normativo="CONA", articulo="Art. Innumerado 15", aplicacion_al_caso="Tabla"),  # type: ignore[arg-type]
        ] if False else [],
        sentencias_favorables=[real_ruling],
        sentencias_adversas_criticas=[],
    )
    strat = StrategyPayload(
        resumen_estrategico="Estrategia alimentos citando Sentencia No. 2120-19-EP/21.",
        teoria_del_caso=TeoriaDelCaso(
            factico="Hechos reales",
            juridico="Art. Inn. 15 CONA y Sentencia No. 1357-23-EP/26.",
            probatorio="Mecanizado IESS",
        ),
        normativa_citable=[
            NormaCitable(cuerpo_normativo="CONA", articulo="Art. Inn. 15", aplicacion_al_caso="Tabla Mínima")
        ],
        jurisprudencia_citable=[
            JurisprudenciaCitable(
                organo="CCE",
                numero_sentencia="Sentencia No. 2120-19-EP/21",
                clasificacion="FAVORABLE",
                ratio_decidendi="Falsa cita en alimentos",
                aplicacion_estrategica="Cálculo proporcional",
            ),
            JurisprudenciaCitable(
                organo="CCE",
                numero_sentencia="Sentencia No. 1357-23-EP/26",
                clasificacion="FAVORABLE",
                ratio_decidendi="Eficacia desde presentación de demanda",
                aplicacion_estrategica="Seguridad jurídica e interés superior",
            ),
        ],
        bloque_accionado=BloqueAccionado(defensa_de_fondo="Proporcionalidad probada"),
        resolucion_antinomias=AntinomiaYColisionAnalisis(),
        estrategia_dual_planes=PlanEstrategicoAlternativo(),
        estrategia_audiencia=GuionTacticoAudiencia(),
    )
    sanitized, report = ComplianceGuard.validate_and_sanitize(strat, bundle, regimen_procesal="COGEP")
    assert all("2120-19-ep" not in j.numero_sentencia.lower() for j in sanitized.jurisprudencia_citable)
    assert len(sanitized.jurisprudencia_citable) == 1
    assert sanitized.jurisprudencia_citable[0].numero_sentencia == "Sentencia No. 1357-23-EP/26"
    assert sanitized.jurisprudencia_citable[0].ubicacion_extracto == "Párrs. 52, 53 y 54 (Págs. 12-13)"
    assert len(sanitized.jurisprudencia_citable[0].extracto_literal_verificado) >= 250
    assert any("2120-19-EP/21" in b for b in report.sentencias_no_verificadas_bloqueadas)


def test_auto_cache_filters_blacklisted_and_preserves_location_fields(tmp_path):
    db_file = tmp_path / "test_cache.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    assert "jurisprudencia_cache" in _ADDITIVE_MIGRATIONS
    col_names = {c[0] for c in _ADDITIVE_MIGRATIONS["jurisprudencia_cache"]}
    assert {"extracto_literal_verificado", "ubicacion_extracto", "como_citar_en_escrito"} <= col_names

    with SessionLocal() as db:
        now = utc_now()
        exp = now + timedelta(days=10)
        # Inserta fila envenenada y fila legítima
        db.add(
            JurisprudenciaCache(
                cache_key="familia_ninez::cce::2120-19-ep/21",
                materia_id="familia_ninez",
                organo="CCE",
                numero_sentencia="Sentencia No. 2120-19-EP/21",
                fecha_sentencia="2021-09-22",
                url_oficial="https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=2120-19-EP/21",
                ratio_decidendi="Pensión alimenticia errónea",
                resumen_factico="Falso resumen alimentos",
                clasificacion="FAVORABLE",
                relevancia_score=0.9,
                extracto_literal_verificado="Texto corto o falso",
                ubicacion_extracto="Párr. 41-46",
                fecha_verificacion=now,
                expira_en=exp,
            )
        )
        db.commit()

        cache = AutoCacheService(db)
        cache.upsert_jurisprudencia(
            "familia_ninez",
            [
                SentenciaVerificada(
                    organo="CCE",
                    numero_sentencia="Sentencia No. 1357-23-EP/26",
                    fecha_sentencia="2026-02-05",
                    url_oficial="https://www.funcionjudicial.gob.ec/resources/pdf/sentencia%20cc%201357-23-EP26.pdf",
                    ratio_decidendi="Eficacia temporal del derecho a alimentos.",
                    resumen_factico="Caso de alimentos.",
                    clasificacion="FAVORABLE",
                    relevancia_score=0.92,
                    extracto_literal_verificado=FALLBACK_RULINGS_BY_MATTER["familia_ninez"][0]["texto_fuente"],
                    ubicacion_extracto="Párrs. 52, 53 y 54 (Págs. 12-13)",
                    como_citar_en_escrito="CCE, Sentencia No. 1357-23-EP/26, Párrs. 52-54.",
                )
            ],
        )

        rows = cache.get_jurisprudencia_by_materia("familia_ninez")
        assert len(rows) == 1
        assert rows[0].numero_sentencia == "Sentencia No. 1357-23-EP/26"
        assert rows[0].ubicacion_extracto == "Párrs. 52, 53 y 54 (Págs. 12-13)"
        assert len(rows[0].extracto_literal_verificado) >= 250


def test_quick_consult_and_refinement_include_court_location_and_block_2120_19():
    svc = QuickConsultService()
    fake_ans = _StructuredQuickAnswerSchema(
        materia_detectada="Familia y Niñez",
        tipo_consulta="REGIMEN_DERECHOS",
        respuesta_directa="La Sentencia No. 2120-19-EP/21 fija criterios sobre alimentos.",
        jurisprudencia_citada=[
            JurisprudenciaRefinamiento(
                organo="CCE",
                numero_sentencia="Sentencia No. 2120-19-EP/21",
                criterio_aplicable="Falso criterio de capacidad económica",
                url_fuente="https://buscador.corteconstitucional.gob.ec/buscador-externo/principal/ficha?numero=2120-19-EP/21",
            ),
            JurisprudenciaRefinamiento(
                organo="CCE",
                numero_sentencia="Sentencia No. 1357-23-EP/26",
                fecha_sentencia="2026-02-05",
                criterio_aplicable="Eficacia temporal de pensión alimenticia.",
                ubicacion_extracto="Párrs. 52, 53 y 54 (Págs. 12-13)",
                extracto_literal_verificado=FALLBACK_RULINGS_BY_MATTER["familia_ninez"][0]["texto_fuente"],
                url_fuente="https://www.funcionjudicial.gob.ec/resources/pdf/sentencia%20cc%201357-23-EP26.pdf",
            ),
        ],
    )
    sanitized = _sanitize_ecuador_compliance(fake_ans)
    assert len(sanitized.jurisprudencia_citada) == 1
    assert sanitized.jurisprudencia_citada[0].numero_sentencia == "Sentencia No. 1357-23-EP/26"
    assert sanitized.jurisprudencia_citada[0].organo == "Corte Constitucional del Ecuador"
    assert sanitized.jurisprudencia_citada[0].ubicacion_extracto == "Párrs. 52, 53 y 54 (Págs. 12-13)"
    assert any("2120-19" in a for a in sanitized.alertas_exactitud_normativa)

    det_ans = svc._deterministic_answer(
        pregunta="¿Necesito iniciar juicio de alimentos para pedir prohibición de salida o sirve mediación?",
        materia_opcional="familia_ninez",
        parent_context="",
        live_evidence=[],
    )
    assert len(det_ans.jurisprudencia_citada) >= 2
    for jr in det_ans.jurisprudencia_citada:
        assert jr.organo in ("Corte Constitucional del Ecuador", "Corte Nacional de Justicia del Ecuador")
        assert jr.ubicacion_extracto and len(jr.ubicacion_extracto) > 4
        assert jr.extracto_literal_verificado and len(jr.extracto_literal_verificado) >= 200
        assert jr.url_fuente and ".gob.ec" in jr.url_fuente

    ref_eng = RefinementEngine()
    matter = get_matter_or_default("familia_ninez")
    det_ref = ref_eng._deterministic_refinement(
        matter=matter,
        canton="Quito",
        postura="ACCIONANTE",
        relato_hechos="Demanda de alimentos",
        request=RefinementRequest(pregunta="¿Sirve la mediación para prohibición de salida del país?"),
    )
    assert len(det_ref.jurisprudencia_verificada_citada) >= 2
    for jr in det_ref.jurisprudencia_verificada_citada:
        assert jr.ubicacion_extracto
        assert len(jr.extracto_literal_verificado) >= 200
        assert ".pdf" in (jr.url_fuente or "")


def test_level_3_fallback_candidates_return_verified_official_excerpts():
    searcher = CascadingJurisprudenceSearch()
    seen = set()
    for mid in ("familia_ninez", "administrativo", "civil_sucesiones"):
        cands = searcher.get_level_3_candidates(None, mid, seen)
        assert len(cands) >= 2
        for c in cands:
            blocked, _ = is_blacklisted_ruling(c.numero_sentencia, c.texto_fuente, c.url_oficial)
            assert not blocked
            assert c.ubicacion_sugerida and c.ubicacion_sugerida != "Ratio decidendi"
            assert len(c.texto_fuente) >= 250
