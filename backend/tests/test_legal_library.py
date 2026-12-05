import asyncio
from pathlib import Path
from typing import Any, Dict, List, Tuple

from fastapi.testclient import TestClient
import fitz  # PyMuPDF

from app.db.init_db import init_db
from app.db.models import NormativaPdfCache, SessionLocal
from app.domain.legal_codes_catalog import resolve_code_query
from app.main import app
from app.services.legal_pdf_library_service import (
    LegalPdfLibraryService,
    validate_real_ecuadorian_pdf,
)

client = TestClient(app)


def _make_sample_pdf_bytes(
    title: str,
    lines: List[str],
    pages_count: int = 4,
    header: str = "REPÚBLICA DEL ECUADOR — ASAMBLEA NACIONAL",
) -> bytes:
    doc = fitz.open()
    for i in range(pages_count):
        pg = doc.new_page(width=595, height=842)
        if i == 0:
            pg.insert_text(
                (50, 70),
                f"{header}\n{title}\nÚltima reforma: 10 de enero de 2024",
                fontsize=11,
            )
        else:
            body = lines[i - 1] if (i - 1) < len(lines) else f"Disposición general página {i + 1}."
            pg.insert_text((50, 70), body, fontsize=10.5)
    raw = doc.tobytes()
    doc.close()
    return raw


def test_catalog_autocompletion_aliases_and_derogated_redirect():
    # Catálogo base + búsqueda por alias
    r_cat = client.get("/api/v1/biblioteca/catalogo?q=transito")
    assert r_cat.status_code == 200
    items = r_cat.json()
    assert any(it["slug"] == "lottstv" for it in items)

    # Alias "niñez" -> CONA
    res_cona = resolve_code_query("niñez")
    assert res_cona.slug == "cona"
    assert res_cona.sigla == "CONA"

    # Código Penal (derogado) -> redirige automáticamente al COIP con aviso
    res_penal = resolve_code_query("codigo penal")
    assert res_penal.slug == "coip"
    assert "COIP" in res_penal.aviso_redireccion

    # Búsqueda libre no listada en catálogo
    res_libre = resolve_code_query("Ley Orgánica de Alimentación Escolar Ecuador")
    assert res_libre.es_catalogo is False
    assert res_libre.slug == "ley-organica-de-alimentacion-escolar-ecuador"


def test_strict_pdf_validator_skips_403_html_and_detects_posterior_ro_reform():
    init_db()
    db = SessionLocal()
    try:
        # Limpiar caché previo de cogep-test
        db.query(NormativaPdfCache).filter(NormativaPdfCache.slug == "cogep").delete()
        db.commit()

        fake_html_403 = b"<html><head><title>403 Forbidden</title></head><body>Access Denied</body></html>"
        foreign_pdf = _make_sample_pdf_bytes(
            "Código Nacional de Procedimientos Civiles de Estados Unidos Mexicanos",
            [
                "Diario Oficial de la Federación — Cámara de Diputados.",
                "Artículo 1. Código Nacional de Procedimientos Civiles.",
                "Artículo 2. Disposiciones aplicables en México.",
            ],
            pages_count=4,
            header="ESTADOS UNIDOS MEXICANOS — CONGRESO DE LA UNIÓN",
        )
        valid_cogep_pdf = _make_sample_pdf_bytes(
            "Código Orgánico General de Procesos (COGEP)",
            [
                "Asamblea Nacional del Ecuador — Libro I Normas Generales.",
                "Art. 142.- Contenido de la demanda. La demanda se presentará por escrito en Ecuador.",
                "Art. 153.- Excepciones previas taxativas.",
            ],
            pages_count=4,
        )

        # Verificar que el validador rechaza HTML disfrazado y PDF extranjero
        resolved_cogep = resolve_code_query("COGEP")
        try:
            validate_real_ecuadorian_pdf(fake_html_403, resolved_cogep)
            assert False, "Debió rechazar HTML 403 sin cabecera %PDF-"
        except ValueError as e:
            assert "%PDF-" in str(e)

        try:
            validate_real_ecuadorian_pdf(foreign_pdf, resolved_cogep)
            assert False, "Debió rechazar legislación extranjera"
        except ValueError as e:
            assert "extranjera" in str(e).lower() or "no corresponde" in str(e).lower()

        def fake_tavily(query: str, domains: List[str], max_results: int) -> List[Dict[str, Any]]:
            if list(domains) == ["registroficial.gob.ec"]:
                return [
                    {
                        "url": "https://www.registroficial.gob.ec/reforma-cogep-2025",
                        "title": "Reforma al COGEP Suplemento No. 512",
                        "content": "Ley Reformatoria al COGEP publicada el 20 de marzo de 2025 en Registro Oficial.",
                    }
                ]
            return [
                {
                    "url": "https://www.funcionjudicial.gob.ec/cogep-bloqueado.pdf",
                    "title": "COGEP bloqueado",
                },
                {
                    "url": "https://www.asambleanacional.gob.ec/es/system/files/cogep-vigente.pdf",
                    "title": "Código Orgánico General de Procesos vigente",
                },
            ]

        def fake_download(url: str) -> Tuple[bytes, str]:
            if "bloqueado" in url:
                return fake_html_403, url
            return valid_cogep_pdf, url

        svc = LegalPdfLibraryService(tavily_search_fn=fake_tavily, download_bytes_fn=fake_download)

        # Primera llamada: salta el HTML 403, valida el segundo PDF, guarda en disco y detecta reforma RO 2025
        res1 = asyncio.run(svc.resolve_and_fetch_updated_pdf(db, "COGEP", force_refresh=True))
        assert res1.slug == "cogep"
        assert res1.desde_cache is False
        assert res1.total_paginas == 4
        assert "asambleanacional.gob.ec" in res1.url_pdf_oficial
        assert res1.alerta_reforma_posterior is not None
        assert res1.alerta_reforma_posterior.existe_alerta is True
        assert "20/03/2025" in res1.alerta_reforma_posterior.fecha_reforma_ro

        saved_path = svc.get_local_pdf_path(db, "cogep")
        assert saved_path is not None and saved_path.exists()
        assert saved_path.read_bytes().startswith(b"%PDF-")

        # Segunda llamada dentro del TTL: devuelve desde caché inmediatamente
        res2 = asyncio.run(svc.resolve_and_fetch_updated_pdf(db, "COGEP", force_refresh=False))
        assert res2.desde_cache is True
        assert res2.alerta_reforma_posterior is not None
    finally:
        db.close()


def test_api_biblioteca_resolver_cogep_y_coip_stream_pdf_y_buscar_articulo():
    # Limpiar caché para garantizar flujo completo desde cero vía API REST (modo offline determinista)
    init_db()
    db = SessionLocal()
    try:
        for slug in ("cogep", "coip"):
            row = db.query(NormativaPdfCache).filter(NormativaPdfCache.slug == slug).first()
            if row:
                p = Path(row.ruta_pdf_local)
                if p.exists():
                    p.unlink()
                db.delete(row)
        db.commit()
    finally:
        db.close()

    # 1. Resolver COGEP
    r_cogep = client.post("/api/v1/biblioteca/resolver", json={"query": "COGEP", "force_refresh": False})
    assert r_cogep.status_code == 200
    d_cogep = r_cogep.json()
    assert d_cogep["slug"] == "cogep"
    assert d_cogep["total_paginas"] >= 3
    assert d_cogep["pdf_proxy_url"] == "/api/v1/biblioteca/pdf/cogep"

    # 2. Proxy inline PDF -> HTTP 200 + application/pdf + cabecera %PDF-
    r_pdf_cogep = client.get("/api/v1/biblioteca/pdf/cogep")
    assert r_pdf_cogep.status_code == 200
    assert r_pdf_cogep.headers["content-type"].startswith("application/pdf")
    assert "inline" in r_pdf_cogep.headers.get("content-disposition", "").lower()
    assert r_pdf_cogep.content.startswith(b"%PDF-")

    # Verificar que PyMuPDF abre el stream descargado
    doc_check = fitz.open(stream=r_pdf_cogep.content, filetype="pdf")
    assert doc_check.page_count >= 3
    doc_check.close()

    # 3. Buscar "Art. 142" dentro del COGEP
    r_search = client.get("/api/v1/biblioteca/pdf/cogep/buscar?q=Art.%20142")
    assert r_search.status_code == 200
    d_search = r_search.json()
    assert d_search["total_coincidencias"] >= 1
    assert any(c["pagina"] >= 1 and c["es_definicion_articulo"] for c in d_search["coincidencias"])

    # 4. Descargar como attachment
    r_dl = client.get("/api/v1/biblioteca/pdf/cogep/descargar")
    assert r_dl.status_code == 200
    assert r_dl.headers["content-type"].startswith("application/pdf")
    assert "attachment" in r_dl.headers.get("content-disposition", "").lower()

    # 5. Resolver y validar COIP + buscar "Art. 386"
    r_coip = client.post("/api/v1/biblioteca/resolver", json={"query": "COIP"})
    assert r_coip.status_code == 200
    assert r_coip.json()["slug"] == "coip"

    r_pdf_coip = client.get("/api/v1/biblioteca/pdf/coip")
    assert r_pdf_coip.status_code == 200
    assert r_pdf_coip.headers["content-type"].startswith("application/pdf")
    assert r_pdf_coip.content.startswith(b"%PDF-")

    r_search_coip = client.get("/api/v1/biblioteca/pdf/coip/buscar?q=Art.%20386")
    assert r_search_coip.status_code == 200
    assert r_search_coip.json()["total_coincidencias"] >= 1


def _make_custom_dated_pdf(title: str, reform_line: str, extra_last_page: str = "") -> bytes:
    doc = fitz.open()
    for i in range(4):
        pg = doc.new_page(width=595, height=842)
        if i == 0:
            pg.insert_text(
                (50, 70),
                f"REPÚBLICA DEL ECUADOR — ASAMBLEA NACIONAL\n{title}\n{reform_line}",
                fontsize=11,
            )
        elif i == 3 and extra_last_page:
            pg.insert_text((50, 70), extra_last_page, fontsize=10.5)
        else:
            pg.insert_text(
                (50, 70),
                f"{title} — Art. 385 Conducción en estado de embriaguez en Ecuador.",
                fontsize=10.5,
            )
    raw = doc.tobytes()
    doc.close()
    return raw


def test_tournament_selects_newest_pdf_discards_2019_obsolete_and_runs_cce_ro_radar():
    init_db()
    db = SessionLocal()
    try:
        db.query(NormativaPdfCache).filter(NormativaPdfCache.slug == "coip").delete()
        db.commit()

        pdf_2019 = _make_custom_dated_pdf(
            "Código Orgánico Integral Penal (COIP)",
            "Última modificación: 15 de octubre de 2019",
        )
        pdf_2024 = _make_custom_dated_pdf(
            "Código Orgánico Integral Penal (COIP)",
            "Última reforma: 05 de agosto de 2024",
        )
        pdf_2025_lexis = _make_custom_dated_pdf(
            "Código Orgánico Integral Penal (COIP)",
            "Codificación actualizada",
            extra_last_page="Última modificación: 15-oct-2025 — Registro Oficial Suplemento.",
        )

        def fake_tavily(query: str, domains: List[str], max_results: int) -> List[Dict[str, Any]]:
            # Radar Registro Oficial
            if list(domains) == ["registroficial.gob.ec"]:
                return [
                    {
                        "url": "https://www.registroficial.gob.ec/ley-reformatoria-coip-2026",
                        "title": "Ley Orgánica Reformatoria al COIP (Febrero 2026)",
                        "content": "Reforma publicada en Registro Oficial Suplemento el 12 de febrero de 2026 sobre delitos de tránsito.",
                    },
                    {
                        "url": "https://www.registroficial.gob.ec/reforma-vieja-2024",
                        "title": "Reforma antigua COIP 2024",
                        "content": "Reforma publicada el 01 de mayo de 2024 en Registro Oficial.",
                    },
                ]
            # Radar Sentencias Inconstitucionalidad CCE
            if list(domains) == ["corteconstitucional.gob.ec"]:
                return [
                    {
                        "url": "https://www.corteconstitucional.gob.ec/sentencia-coip-inconstitucionalidad-2026",
                        "title": "Sentencia CCE inconstitucionalidad parcial Art. 386 COIP",
                        "content": "Sentencia de inconstitucionalidad condicional emitida el 18 de abril de 2026 por la Corte Constitucional.",
                    }
                ]
            # Torneo principal: devuelve primero el obsoleto 2019, luego 2024 y finalmente el más reciente 2025
            return [
                {"url": "https://www.funcionjudicial.gob.ec/coip-2019.pdf", "title": "COIP 2019"},
                {"url": "https://www.defensa.gob.ec/coip-2024.pdf", "title": "COIP 2024"},
                {"url": "https://www.asambleanacional.gob.ec/coip-2025-actualizado.pdf", "title": "COIP 2025"},
            ]

        def fake_download(url: str) -> Tuple[bytes, str]:
            if "2019" in url:
                return pdf_2019, url
            if "2024" in url:
                return pdf_2024, url
            return pdf_2025_lexis, url

        svc = LegalPdfLibraryService(tavily_search_fn=fake_tavily, download_bytes_fn=fake_download)
        res = asyncio.run(svc.resolve_and_fetch_updated_pdf(db, "COIP", force_refresh=True))

        # Debe elegir EXCLUSIVAMENTE el PDF más reciente (octubre 2025), descartar el de 2019
        assert res.fecha_ultima_reforma_pdf == "2025-10-15"
        assert "coip-2025-actualizado.pdf" in res.url_pdf_oficial
        assert res.candidatos_evaluados_torneo >= 3
        assert res.candidatos_obsoletos_descartados >= 1

        # Debe incluir SOLO las reformas/sentencias posteriores a 2025-10-15 (RO feb 2026 + CCE abr 2026), excluyendo la de mayo 2024
        assert len(res.reformas_posteriores) == 2
        tipos = {r.tipo for r in res.reformas_posteriores}
        assert "REFORMA_REGISTRO_OFICIAL" in tipos
        assert "SENTENCIA_INCONSTITUCIONALIDAD_CCE" in tipos
        assert all("2024" not in r.fecha_publicacion for r in res.reformas_posteriores)
        assert res.alerta_reforma_posterior is not None
        assert res.alerta_reforma_posterior.existe_alerta is True
    finally:
        db.close()

