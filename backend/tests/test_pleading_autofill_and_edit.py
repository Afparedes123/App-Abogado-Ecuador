"""
Pruebas automatizadas para:
1. Auto-llenado exacto de CONTESTACION_DEMANDA_COGEP con los datos reales del ACCIONADO
   extraídos en el Dossier Consolidado (incluso cuando existe actor y datos crudos invertidos).
2. Eliminación inteligente de placeholders innecesarios ([COMPLETAR: ...]) de accionado,
   SATJE, correo y adjuntos cuando existen anexos reales cargados.
3. Edición interactiva posterior sobre cualquier tipo de escrito mediante órdenes
   directas (AUMENTAR, QUITAR, CORREGIR), con exportación Word A4 (.docx) válida.
4. Respeto de StatuteGuard y ComplianceGuard en el flujo vivo de modificación con IA.
"""

from __future__ import annotations

import asyncio
from io import BytesIO
from types import SimpleNamespace

from docx import Document as DocxDocument
from fastapi.testclient import TestClient

from app.core.telemetry import CaseTelemetry
from app.main import app
from app.schemas.pleadings import (
    DatosPartesYAbogado,
    GeneratedPleadingStructure,
    PleadingEditInstructionRequest,
    PleadingSection,
)
from app.schemas.strategy import VerifiedLegalResearchBundle
from app.services import gemini_client as gemini_mod
from app.services import pleading_generator as pg_mod
from app.services.pleading_generator import PleadingGenerator, structure_to_markdown

client = TestClient(app)


def _sample_dossier_override() -> dict:
    return {
        "datos_accionante_o_actor": {
            "nombres_completos": "DOMENICA GISSEL ORDOÑEZ GAONA",
            "cedula_o_ruc": "1723141014",
            "estado_civil": "Soltera",
            "profesion_ocupacion": "Comerciante",
            "edad_o_fecha_nacimiento": "28 años",
            "direccion_domicilio": "Sector Guamaní, Quito",
            "correo_electronico": "domenica.ordonez@ejemplo.ec",
            "telefono": "0981112233",
            "calidad_comparecencia": "ACTORA",
        },
        "datos_accionado_o_demandado": {
            "nombres_completos": "JOSE AQUILINO MAYORGA VEGA",
            "cedula_o_ruc": "1711975464",
            "estado_civil": "Divorciado",
            "profesion_ocupacion": "Chofer",
            "edad_o_fecha_nacimiento": "52 años",
            "lugar_citacion_o_notificacion": "S37D OE3-110 Y GUAYANAY ÑAN, QUITO",
            "correo_electronico": "mveintimilla@defensoria.gob.ec",
            "telefono": "0997654321",
        },
        "datos_proceso": {
            "unidad_judicial_o_fiscalia": (
                "UNIDAD JUDICIAL DE FAMILIA, MUJER, NIÑEZ Y ADOLESCENCIA CON SEDE EN LA "
                "PARROQUIA QUITUMBE DEL DISTRITO METROPOLITANO DE QUITO"
            ),
            "numero_proceso_satje": "17981-2026-04465",
            "numero_boleta_o_acto": "5368",
            "cuantia_estimada": "USD 3.600,00",
            "canton": "Quito",
        },
        "catalogo_pruebas_y_anexos": [
            {
                "numero_anexo": 1,
                "origen": "PROPIO",
                "nombre_archivo": "Ce_dula_Jose_Mayorga.pdf",
                "tipo_prueba": "Documental",
                "que_prueba_especificamente": "Copia legible de cédula de ciudadanía del accionado Jose Aquilino Mayorga Vega",
                "fundamento_admisibilidad": "Art. 196 COGEP",
            },
            {
                "numero_anexo": 2,
                "origen": "CONTRAPARTE",
                "nombre_archivo": "demanda.pdf",
                "tipo_prueba": "Documental",
                "que_prueba_especificamente": "Demanda de pensión alimenticia presentada por Domenica Gissel Ordoñez Gaona",
                "fundamento_admisibilidad": "Consta en autos",
            },
            {
                "numero_anexo": 3,
                "origen": "PROPIO",
                "nombre_archivo": "Certificado_IESS_Mayorga.pdf",
                "tipo_prueba": "Documental",
                "que_prueba_especificamente": "Historial laboral y aportes reales del accionado",
                "fundamento_admisibilidad": "Art. 193 COGEP",
            },
        ],
    }


def _mock_settings(use_live: bool = False):
    return SimpleNamespace(
        GEMINI_API_KEY="fake-key-for-mocked-live-test" if use_live else "",
        GEMINI_MODEL_FAST="gemini-flash-latest",
        GEMINI_MODEL_REASONING="gemini-pro-latest",
        GEMINI_TIMEOUT_SECONDS=30.0,
        GEMINI_MAX_RETRIES=2,
        use_live_llm=use_live,
    )


def test_contestacion_demanda_uses_accionado_data_even_when_actor_and_stale_raw_datos_present(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=False))

    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "familia_ninez",
            "canton": "Quito",
            "fechas_clave": "02/04/2026 citación con demanda de alimentos",
            "relato_hechos": (
                "El demandado Jose Aquilino Mayorga Vega fue citado con demanda de alimentos N.° 17981-2026-04465 "
                "presentada por Domenica Gissel Ordoñez Gaona; solicita fijar pensión acorde a su capacidad económica real."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    est = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONADO"})
    assert est.status_code == 200

    # Simula datos crudos invertidos heredados de una sesión previa donde el frontend colocó a la actora como compareciente
    stale_inverted_datos = {
        "nombre_compareciente": "DOMENICA GISSEL ORDOÑEZ GAONA",
        "cedula_compareciente": "1723141014",
        "domicilio_compareciente": "Sector Guamaní, Quito",
        "correo_compareciente": "domenica.ordonez@ejemplo.ec",
        "nombre_contraparte": "",
        "nombre_abogado": "Abg. Mauricio Veintimilla",
        "matricula_abogado": "17-2019-999",
        "correo_abogado": "mveintimilla@defensoria.gob.ec",
    }

    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "CONTESTACION_DEMANDA_COGEP",
            "datos_partes_y_abogado": stale_inverted_datos,
            "dossier_consolidado_override": _sample_dossier_override(),
        },
    )
    assert gen.status_code == 200
    payload = gen.json()
    md = payload["contenido_markdown"]
    placeholders_joined = " | ".join(payload["placeholders_pendientes"]).upper()

    # El compareciente DEBE ser el accionado Jose Aquilino Mayorga Vega, NO la actora
    assert "JOSE AQUILINO MAYORGA VEGA" in md.upper()
    assert "1711975464" in md
    assert "S37D OE3-110" in md.upper()
    assert "MVEINTIMILLA@DEFENSORIA.GOB.EC" in md.upper()
    assert "17981-2026-04465" in md
    assert "3.600,00" in md
    assert "DOMENICA GISSEL ORDOÑEZ GAONA" in md.upper()
    assert "CE_DULA_JOSE_MAYORGA.PDF" in md.upper()

    # No deben persistir los placeholders que el usuario reportó como falsamente faltantes
    assert "NÚMERO DE PROCESO SATJE" not in placeholders_joined
    assert "CÉDULA DE IDENTIDAD DEL ACCIONADO" not in placeholders_joined
    assert "CORREO ELECTRÓNICO DEL ACCIONADO" not in placeholders_joined
    assert "ADJUNTAR COPIA DE CÉDULA Y DOCUMENTOS HABILITANTES" not in placeholders_joined


def test_sanitize_placeholders_resolves_accionado_and_uploaded_annexes():
    datos = DatosPartesYAbogado(
        nombre_compareciente="JOSE AQUILINO MAYORGA VEGA",
        cedula_compareciente="1711975464",
        domicilio_compareciente="S37D OE3-110 Y GUAYANAY ÑAN, QUITO",
        correo_compareciente="mveintimilla@defensoria.gob.ec",
        nombre_contraparte="DOMENICA GISSEL ORDOÑEZ GAONA",
        cedula_ruc_contraparte="1723141014",
        numero_proceso_satje="17981-2026-04465",
        numero_boleta="5368",
        cuantia="USD 3.600,00",
    )
    struct = GeneratedPleadingStructure(
        titulo_documento="CONTESTACIÓN A LA DEMANDA",
        encabezado_autoridad="SEÑOR/A JUEZ/A DE [COMPLETAR: UNIDAD JUDICIAL]",
        referencia_causa="Causa N.° [COMPLETAR: NÚMERO DE PROCESO SATJE]",
        compareciente_introduccion=(
            "Comparece [COMPLETAR: NOMBRES DEL ACCIONADO] con cédula [COMPLETAR: CÉDULA DE IDENTIDAD DEL ACCIONADO], "
            "correo [COMPLETAR: CORREO ELECTRÓNICO DEL ACCIONADO], domicilio [COMPLETAR: DOMICILIO DEL ACCIONADO]. "
            "Boleta: [COMPLETAR: NÚMERO DE BOLETA O ACTO IMPUGNADO]."
        ),
        secciones=[
            PleadingSection(
                numero_romano="I",
                titulo="PRUEBAS Y DOCUMENTACIÓN",
                parrafos=[
                    "Anexo: [COMPLETAR: ADJUNTAR COPIA DE CÉDULA Y DOCUMENTOS HABILITANTES / PRUEBA DOCUMENTAL].",
                    "Defensa técnica: [COMPLETAR: MATRÍCULA FORENSE DEL ABOGADO].",
                ],
                items_numerados=[],
            )
        ],
        peticiones_concretas=["Aceptar las excepciones propuestas."],
        anexos=["[COMPLETAR: ADJUNTAR COPIA DE CÉDULA Y DOCUMENTOS HABILITANTES / PRUEBA DOCUMENTAL]"],
        bloque_notificaciones="Notificaciones en [COMPLETAR: CORREO ELECTRÓNICO DEL ACCIONADO].",
        firma_compareciente="JOSE AQUILINO MAYORGA VEGA",
        firma_abogado="Abg. Defensa",
    )

    cleaned_struct, avoided = PleadingGenerator()._sanitize_unnecessary_placeholders(
        struct,
        datos,
        {"unidad_judicial": "UNIDAD JUDICIAL DE FAMILIA QUITUMBE"},
        is_defensive=True,
        annexes=[
            "ANEXO 1: Ce_dula_Jose_Mayorga.pdf [PROPIO | Documental] — Acredita: Copia de cédula",
            "ANEXO 2: demanda.pdf [CONTRAPARTE | Documental] — Acredita: Escrito inicial",
        ],
    )
    cleaned = structure_to_markdown(cleaned_struct)

    assert "17981-2026-04465" in cleaned
    assert "JOSE AQUILINO MAYORGA VEGA" in cleaned
    assert "1711975464" in cleaned
    assert "mveintimilla@defensoria.gob.ec" in cleaned
    assert "S37D OE3-110 Y GUAYANAY ÑAN, QUITO" in cleaned
    assert "5368" in cleaned
    assert "Ce_dula_Jose_Mayorga.pdf" in cleaned
    assert "CÉDULA DE IDENTIDAD DEL ACCIONADO" not in cleaned
    assert "CORREO ELECTRÓNICO DEL ACCIONADO" not in cleaned
    assert "NÚMERO DE PROCESO SATJE" not in cleaned
    assert "ADJUNTAR COPIA DE CÉDULA" not in cleaned
    assert len(avoided) >= 4
    # Lo que realmente falta (matrícula del abogado vacía) sí debe conservarse como pendiente
    assert "[COMPLETAR: MATRÍCULA FORENSE DEL ABOGADO]" in cleaned


def test_modify_pleading_endpoint_add_remove_correct_any_type(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=False))

    # Caso Penal / Denuncia Fiscalía para validar que funciona en CUALQUIER tipo de escrito
    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "penal_vif",
            "canton": "Guayaquil",
            "fechas_clave": "10/05/2026",
            "relato_hechos": (
                "Sustracciones reiteradas de mercadería en bodega comercial en Guayaquil captadas por cámaras de seguridad."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "DENUNCIA_FISCALIA_COIP",
            "datos_partes_y_abogado": {
                "nombre_compareciente": "MARÍA BELÉN CEVALLOS RUIZ",
                "cedula_compareciente": "0912345678",
                "canton": "Guayaquil",
                "nombre_abogado": "Abg. Roberto Zambrano",
                "matricula_abogado": "09-2020-321",
            },
        },
    )
    assert gen.status_code == 200
    escrito = gen.json()
    escrito_id = escrito["id"]
    assert "MARÍA BELÉN CEVALLOS RUIZ" in escrito["contenido_markdown"]

    # 1) AUMENTAR
    add_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/{escrito_id}/modificar",
        json={
            "modo_edicion": "AUMENTAR",
            "instruccion": (
                "Agregar solicitud de oficio a la operadora Movistar para preservar registros de antena "
                "y certificar factura N.° 001-002-0000451 por USD 4.250,00."
            ),
        },
    )
    assert add_resp.status_code == 200
    md_after_add = add_resp.json()["contenido_markdown"]
    assert "001-002-0000451" in md_after_add
    assert "4.250,00" in md_after_add
    assert "MARÍA BELÉN CEVALLOS RUIZ" in md_after_add

    # 2) QUITAR
    remove_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/{escrito_id}/modificar",
        json={
            "modo_edicion": "QUITAR",
            "instruccion": "Quitar factura N.° 001-002-0000451 por USD 4.250,00",
        },
    )
    assert remove_resp.status_code == 200
    md_after_remove = remove_resp.json()["contenido_markdown"]
    assert "001-002-0000451" not in md_after_remove

    # 3) CORREGIR respetando cambios manuales no guardados enviados en contenido_actual_markdown
    unsaved_md = md_after_remove + "\n\nNota manual previa: Guayaquil, 12 de mayo de 2026."
    correct_resp = client.post(
        f"/api/v1/casos/{case_id}/escritos/{escrito_id}/modificar",
        json={
            "modo_edicion": "CORREGIR",
            "instruccion": 'Cambiar "12 de mayo de 2026" por "19 de mayo de 2026"',
            "contenido_actual_markdown": unsaved_md,
        },
    )
    assert correct_resp.status_code == 200
    md_after_correct = correct_resp.json()["contenido_markdown"]
    assert "19 de mayo de 2026" in md_after_correct
    assert "12 de mayo de 2026" not in md_after_correct

    # Verificar exportación Word (.docx) sobre el escrito modificado
    docx_resp = client.get(f"/api/v1/casos/{case_id}/escritos/{escrito_id}/exportar-docx")
    assert docx_resp.status_code == 200
    doc = DocxDocument(BytesIO(docx_resp.content))
    full_text = "\n".join(p.text for p in doc.paragraphs)
    assert "19 de mayo de 2026" in full_text
    assert "MARÍA BELÉN CEVALLOS RUIZ" in full_text


def test_modify_pleading_live_llm_mocked_respects_statute_guard(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=True))

    async def _fake_generate_structured_with_gemini(*, schema_cls, prompt, **kwargs):
        assert "ORDEN DEL ABOGADO A EJECUTAR" in prompt
        edited = schema_cls(
            titulo_documento="CONTESTACIÓN A LA DEMANDA — PROCEDIMIENTO SUMARIO",
            encabezado_autoridad="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL DE FAMILIA QUITUMBE",
            referencia_causa="Causa N.° [COMPLETAR: NÚMERO DE PROCESO SATJE]",
            compareciente_introduccion=(
                "JOSE AQUILINO MAYORGA VEGA, con cédula [COMPLETAR: CÉDULA DE IDENTIDAD DEL ACCIONADO], "
                "correo [COMPLETAR: CORREO ELECTRÓNICO DEL ACCIONADO], dentro de la causa N.° [COMPLETAR: NÚMERO DE PROCESO SATJE]."
            ),
            secciones=[
                PleadingSection(
                    numero_romano="I",
                    titulo="FUNDAMENTOS DE HECHO Y DE DERECHO",
                    parrafos=[
                        "1. Se incorpora el certificado bancario N.° 778899 por USD 850,00.",
                        "2. Se sustancia conforme el Art. 332 del COGEP establece el procedimiento ordinario en esta materia.",
                    ],
                    items_numerados=["1. Certificado bancario N.° 778899."],
                )
            ],
            peticiones_concretas=["1. Que se fije pensión acorde a la tabla mínima y capacidad real."],
            anexos=["ANEXO 1: Ce_dula_Jose_Mayorga.pdf [PROPIO | Documental]"],
            bloque_notificaciones="Notificaciones en mveintimilla@defensoria.gob.ec.",
            firma_compareciente="JOSE AQUILINO MAYORGA VEGA",
            firma_abogado="Abg. Defensa",
        )
        return edited, "gemini-mock-edit"

    monkeypatch.setattr(gemini_mod, "generate_structured_with_gemini", _fake_generate_structured_with_gemini)
    monkeypatch.setattr(pg_mod, "generate_structured_with_gemini", _fake_generate_structured_with_gemini, raising=False)

    generator = PleadingGenerator()
    base_struct = GeneratedPleadingStructure(
        titulo_documento="CONTESTACIÓN A LA DEMANDA",
        encabezado_autoridad="SEÑOR/A JUEZ/A DE FAMILIA QUITUMBE",
        referencia_causa="Causa N.° 17981-2026-04465",
        compareciente_introduccion="Comparece JOSE AQUILINO MAYORGA VEGA.",
        secciones=[
            PleadingSection(
                numero_romano="I",
                titulo="HECHOS",
                parrafos=["Texto base previo."],
                items_numerados=[],
            )
        ],
        peticiones_concretas=["Se rechace la demanda."],
        anexos=[],
        bloque_notificaciones="mveintimilla@defensoria.gob.ec",
        firma_compareciente="JOSE AQUILINO MAYORGA VEGA",
        firma_abogado="Abg. Defensa",
    )
    req = PleadingEditInstructionRequest(
        instruccion="Aumentar el certificado bancario N.° 778899 por USD 850,00 y fundamentar vía sumaria",
        modo_edicion="AUMENTAR",
    )

    _, md, placeholders, report, model_used = asyncio.run(
        generator.modify_pleading(
            current_struct=base_struct,
            current_markdown="# CONTESTACIÓN A LA DEMANDA\n\nTexto base previo.",
            tipo_escrito="CONTESTACION_DEMANDA_COGEP",
            materia_id="familia_ninez",
            canton="Quito",
            postura="ACCIONADO",
            fechas_clave="02/04/2026",
            bundle=VerifiedLegalResearchBundle(materia_id="familia_ninez"),
            docs_rows=[],
            dossier_consolidado=_sample_dossier_override(),
            request=req,
            telemetry=CaseTelemetry(),
        )
    )

    assert model_used == "gemini-mock-edit"
    # Los datos reales debieron reemplazar a los placeholders generados por el LLM
    assert "1711975464" in md
    assert "mveintimilla@defensoria.gob.ec" in md
    assert "17981-2026-04465" in md
    assert "778899" in md
    assert not any("CÉDULA DE IDENTIDAD DEL ACCIONADO" in p for p in placeholders)
    # StatuteGuard debe corregir/sanear la falsa atribución de procedimiento ordinario al Art. 332 COGEP
    assert "procedimiento sumario" in md.lower()
    assert report["cumple_ecuador_exclusivo"] is True


def test_call_gemini_pleading_passes_full_doc_excerpts_statute_anchors_max_tokens_and_sanitizes_nd(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=True))

    captured_prompts: dict = {}

    async def _fake_generate_structured_with_gemini(*, stage, schema_cls, prompt, max_output_tokens=None, **kwargs):
        captured_prompts[stage] = {
            "prompt": prompt,
            "max_output_tokens": max_output_tokens,
        }
        if stage == "capa_9_devils_advocate":
            return (
                schema_cls(
                    vulnerabilidades_y_blindaje=[
                        {
                            "ataque_probable_contraparte_o_juez": "Presunción de ingresos por titularidad vehicular sin aclarar gananciales.",
                            "gravedad": "ALTA",
                            "como_blindarse_desde_ahora": "Acreditar matrimonio, divorcio, posesión ex cónyuge y servicio PARTICULAR.",
                        }
                    ],
                    elementos_formales_omitidos=["Falta precisar término de contestación Art. 333.3 COGEP."],
                    clausula_subsanacion_sugerida="Se deja constancia de comparecencia dentro del término de 10 días del Art. 333 num. 3 COGEP.",
                ),
                "gemini-mock-adv",
            )
        return (
            schema_cls(
                titulo_documento="CONTESTACIÓN A LA DEMANDA DE ALIMENTOS CON PRESUNCIÓN DE PATERNIDAD",
                encabezado_autoridad="SEÑOR JUEZ DE LA UNIDAD JUDICIAL DE FAMILIA QUITUMBE (Atn. Dr. Pepe Alonso Granda Herrera)",
                referencia_causa="JUICIO Nro. 17981-2026-04465",
                compareciente_introduccion=(
                    "JOSÉ AQUILINO MAYORGA VEGA, con cédula de ciudadanía N/D, dentro del juicio N.° [COMPLETAR: NÚMERO DE PROCESO SATJE]."
                ),
                secciones=[
                    PleadingSection(
                        numero_romano="I",
                        titulo="COMPARECENCIA Y GENERALES DE LEY DEL DEMANDADO (ART. 151 COGEP)",
                        parrafos=["Comparece con cédula de ciudadanía N/D y correo electrónico [COMPLETAR: CORREO ELECTRÓNICO DEL ACCIONADO]."],
                        items_numerados=[],
                    ),
                    PleadingSection(
                        numero_romano="VIII",
                        titulo="PRETENSIÓN DE LA CONTESTACIÓN, NOTIFICACIONES Y FIRMAS",
                        parrafos=["Por lo expuesto, solicito a su autoridad disponer lo siguiente:"],
                        items_numerados=[],
                    ),
                ],
                peticiones_concretas=[
                    "Ordenar el examen de ADN de manera gratuita ante el MSP (Art. Innumerado 10 CONA).",
                    "De resultar positiva la paternidad, fijar pensión acorde al Nivel 1 sobre 1 SBU.",
                ],
                anexos=["ANEXO 1: historia_iess.pdf [PROPIO | Documental]"],
                bloque_notificaciones="Notificaciones en dualmove.22@gmail.com.",
                firma_compareciente="JOSÉ AQUILINO MAYORGA VEGA",
                firma_abogado="Abg. Andersson F. Paredes Ch.",
            ),
            "gemini-mock-pleading",
        )

    monkeypatch.setattr(gemini_mod, "generate_structured_with_gemini", _fake_generate_structured_with_gemini)
    monkeypatch.setattr(pg_mod, "generate_structured_with_gemini", _fake_generate_structured_with_gemini, raising=False)

    from app.schemas.pleadings import PleadingGenerateRequest

    docs_rows = [
        {
            "id": "doc-1",
            "nombre_archivo": "demanda_alimentos.pdf",
            "origen": "CONTRAPARTE",
            "categoria_documental": "DEMANDA_INICIAL",
            "nota_abogado": "Revisar error del acta de sorteo vs cédula",
            "resumen_probatorio": "Demanda por $300 con error en acta de sorteo",
            "texto_extraido": (
                "UNIDAD JUDICIAL DE FAMILIA, MUJER, NIÑEZ Y ADOLESCENCIA CON SEDE EN LA PARROQUIA QUITUMBE "
                "DEL DISTRITO METROPOLITANO DE QUITO. Atn. Dr. Pepe Alonso Granda Herrera. Juicio Nro. 17981-2026-04465. "
                "Acta de sorteo consta Erika Gissela Ordoñez Gaona cuando la actora es Doménica Gissel Ordoñez Gaona CC 1723141014. "
                "Menores: Santiago José Ordoñez Gaona (nacido el 2 de mayo de 2019, 7 años) y Erika Abygail Ordoñez Gaona "
                "(nacida el 14 de julio de 2022, 4 años). Pretende pensión alimenticia de USD $300,00 mensuales."
            ),
            "entidades_extraidas": {},
        },
        {
            "id": "doc-2",
            "nombre_archivo": "historia_laboral_iess_y_volqueta.pdf",
            "origen": "PROPIO",
            "categoria_documental": "PRUEBA_DOCUMENTAL",
            "nota_abogado": "Matrícula PARTICULAR y sociedad conyugal indivisa",
            "resumen_probatorio": "IESS sin aportaciones desde dic 2018 y matrícula particular de volqueta",
            "texto_extraido": (
                "Historia Laboral del IESS emitida el 23 de noviembre de 2026 (6 fojas): sin aportaciones desde diciembre de 2018. "
                "Matrimonio celebrado el 22 de octubre de 1996 y divorcio el 09 de febrero de 2023. "
                "Volqueta adquirida el 10 de agosto de 2017 de servicio PARTICULAR sin permiso de operación comercial. "
                "Domiciliado en la ciudad de Quito, parroquia Tumbaco, barrio Churuloma, calles Gonzalo Pizarro y Las Minas S/N. "
                "Correo dualmove.22@gmail.com. Abg. Andersson F. Paredes Ch. Mat. Prof. 04-2018-13."
            ),
            "entidades_extraidas": {},
        },
    ]

    gen = PleadingGenerator()
    struct, md, placeholders, compliance, model_used = asyncio.run(
        gen.generate_pleading(
            materia_id="familia_ninez",
            canton="Quito",
            postura="ACCIONADO",
            relato_hechos=(
                "Demanda de alimentos con presunción de paternidad contra José Aquilino Mayorga Vega C.C. 1711975464; "
                "solicito examen de ADN gratuito y oposición a USD $300 porque la volqueta es bien ganancial particular."
            ),
            fechas_clave="09/02/2023 divorcio; 10/08/2017 compra vehículo",
            problema_juridico="¿Cómo contestar demanda de alimentos con presunción de paternidad y probar capacidad real?",
            diagnostico={},
            bundle=VerifiedLegalResearchBundle(materia_id="familia_ninez"),
            estrategia={},
            refinamientos=[],
            docs_rows=docs_rows,
            cruce_expediente=None,
            dossier_consolidado={
                "datos_accionante_o_actor": {"nombres_completos": "DOMÉNICA GISSEL ORDOÑEZ GAONA", "cedula_o_ruc": "1723141014"},
                "datos_accionado_o_demandado": {"nombres_completos": "JOSÉ AQUILINO MAYORGA VEGA", "cedula_o_ruc": "1711975464"},
                "datos_proceso": {"numero_proceso_satje": "17981-2026-04465"},
            },
            request=PleadingGenerateRequest(tipo_escrito="CONTESTACION_DEMANDA_COGEP"),
            telemetry=CaseTelemetry(),
        )
    )

    assert model_used == "gemini-mock-pleading"
    live_call = captured_prompts["capa_9_escrito_procesal"]
    sent_prompt = live_call["prompt"]

    # 1) Se enviaron íntegramente los extractos literales de los documentos PDF y no se truncaron los detalles clave
    assert "Santiago José Ordoñez Gaona" in sent_prompt
    assert "Erika Abygail Ordoñez Gaona" in sent_prompt
    assert "Pepe Alonso Granda Herrera" in sent_prompt
    assert "Erika Gissela Ordoñez Gaona" in sent_prompt
    assert "23 de noviembre de 2026 (6 fojas)" in sent_prompt
    assert "servicio PARTICULAR" in sent_prompt
    assert live_call["max_output_tokens"] >= 65536
    assert "C.C. N/D" not in sent_prompt

    # 2) Se inyectaron anclas legales específicas (CONA ADN gratuidad, Tabla SBU, Sociedad Conyugal CC, Transporte Particular LOTTTSV, Saneamiento)
    assert "Innumerados 9 y 10" in sent_prompt
    assert "Innumerados 15 y 43" in sent_prompt
    assert "Arts. 139, 157 y 189" in sent_prompt
    assert "Arts. 51, 57 y 72" in sent_prompt
    assert "Art. 294" in sent_prompt

    # 3) Post-procesamiento eliminó "N/D", resolvió placeholders con datos reales extraídos y limpió sección vacía terminada en ':'
    assert "N/D" not in md
    assert "1711975464" in md
    assert "17981-2026-04465" in md
    assert "dualmove.22@gmail.com" in md
    assert "PRETENSIÓN DE LA CONTESTACIÓN" not in md
    assert "SUBSANACIÓN DE REQUISITOS FORMALES DE ADMISIBILIDAD" not in md
    assert "Art. 333" in md
    assert compliance["cumple_ecuador_exclusivo"] is True


def test_dossier_consolidator_extracts_long_unidad_with_commas_domicilio_and_juez():
    from app.services.dossier_consolidator import DossierConsolidator

    dc = DossierConsolidator()
    consolidated = dc._deterministic_consolidate(
        materia_id="familia_ninez",
        regimen_procesal="COGEP",
        canton="Quito",
        postura="ACCIONADO",
        relato_usuario="Contestación demanda alimentos",
        fechas_clave="",
        docs_data=[
            {
                "nombre_archivo": "demanda.pdf",
                "origen": "CONTRAPARTE",
                "categoria_documental": "DEMANDA_INICIAL",
                "resumen_probatorio": "Demanda alimentos",
                "texto_extraido": (
                    "UNIDAD JUDICIAL DE FAMILIA, MUJER, NIÑEZ Y ADOLESCENCIA CON SEDE EN LA PARROQUIA QUITUMBE "
                    "DEL DISTRITO METROPOLITANO DE QUITO\n"
                    "(Atn. Dr. Pepe Alonso Granda Herrera)\n"
                    "Juicio Nro. 17981-2026-04465\n"
                    "Demandado: JOSÉ AQUILINO MAYORGA VEGA Cédula: 1711975464, domiciliado en la ciudad de Quito, "
                    "parroquia Tumbaco, barrio Churuloma, calles Gonzalo Pizarro y Las Minas S/N, correo dualmove.22@gmail.com.\n"
                    "Cuantía: USD $300,00"
                ),
                "entidades_extraidas": {"cedulas_ruc": ["1711975464"], "numeros_juicio_satje": ["17981-2026-04465"]},
            }
        ],
        cruce_expediente=None,
    )

    assert "PARROQUIA QUITUMBE" in (consolidated.datos_proceso.unidad_judicial_o_fiscalia or "").upper()
    assert "Pepe Alonso Granda Herrera" in (consolidated.datos_proceso.juez_o_fiscal or "")
    assert "Tumbaco" in (consolidated.datos_accionado_o_demandado.direccion_domicilio or "")
    assert consolidated.datos_proceso.numero_proceso_satje == "17981-2026-04465"
    assert "300" in (consolidated.datos_proceso.cuantia_estimada or "")


def test_mixed_pdf_triggers_ocr_on_scanned_pages():
    import pymupdf
    from app.services.document_processor import _extract_pdf_digital_and_images

    # Crear un PDF multipágina mixto:
    # Página 1 con bastante texto digital (> 400 caracteres para elevar el promedio global > 80)
    # Página 2 escaneada (imagen incrustada y sin texto seleccionable)
    doc = pymupdf.open()
    page1 = doc.new_page()
    long_text = (
        "UNIDAD JUDICIAL DE FAMILIA, MUJER, NIÑEZ Y ADOLESCENCIA CON SEDE EN QUITO. "
        "JUICIO NRO. 17981-2026-04465. ACTOR: DOMENICA ORDOÑEZ. DEMANDADO: JOSE MAYORGA VEGA "
        "CON CÉDULA 171197546-4. "
    ) * 4
    page1.insert_textbox(pymupdf.Rect(40, 40, 550, 750), long_text)

    page2 = doc.new_page()
    # Incrustar una imagen PNG válida en la página 2 (sin capa de texto)
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 200, 100), False)
    pix.clear_with(245)
    page2.insert_image(pymupdf.Rect(50, 50, 250, 150), stream=pix.tobytes("png"))

    pdf_bytes = doc.tobytes()
    doc.close()

    digital_text, page_count, ocr_images, scanned_pages = _extract_pdf_digital_and_images(pdf_bytes)
    assert page_count == 2
    assert "17981-2026-04465" in digital_text
    assert 2 in scanned_pages
    assert 1 not in scanned_pages
    assert len(ocr_images) == 1


def test_resolve_and_sanitize_eliminates_barrio_placa_telefono_hyphen_cedula_and_doc_exhibits(
    monkeypatch,
):
    from app.schemas.pleadings import PleadingGenerateRequest
    from app.services.dossier_consolidator import DossierConsolidator

    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=True))

    async def fake_structured_gemini(*, stage, schema_cls, prompt, max_output_tokens=None, **kwargs):
        if stage == "capa_9_devils_advocate":
            return (
                schema_cls(
                    vulnerabilidades_y_blindaje=[
                        {
                            "ataque_probable_contraparte_o_juez": "Alegación de ingresos por titularidad vehicular.",
                            "gravedad": "ALTA",
                            "como_blindarse_desde_ahora": "Acreditar servicio particular y sociedad conyugal indivisa.",
                        }
                    ],
                    elementos_formales_omitidos=[],
                    clausula_subsanacion_sugerida="",
                ),
                "gemini-mock-adv",
            )
        return (
            schema_cls(
                titulo_documento="CONTESTACIÓN A LA DEMANDA",
                encabezado_autoridad="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL DE FAMILIA DE QUITUMBE",
                referencia_causa="JUICIO N.° [COMPLETAR: NÚMERO DE JUICIO SATJE]",
                compareciente_introduccion=(
                    "JOSÉ AQUILINO MAYORGA VEGA, con cédula [COMPLETAR: CÉDULA], domicilio en "
                    "[COMPLETAR: BARRIO, CALLES Y PARROQUIA], correo [COMPLETAR: CORREO ELECTRÓNICO] "
                    "y teléfono [COMPLETAR: TELÉFONO]."
                ),
                secciones=[
                    PleadingSection(
                        numero_romano="I",
                        titulo="SOBRE EL VEHÍCULO Y PRUEBAS",
                        parrafos=[
                            "Respecto del vehículo volqueta placa [COMPLETAR: PLACA], pertenece a la extinta sociedad conyugal.",
                            "Testigos propuestos: [COMPLETAR: NOMBRE DE TESTIGO 1] y [COMPLETAR: NOMBRE DE TESTIGO 2].",
                        ],
                        items_numerados=[
                            "[COMPLETAR: COPIA CERTIFICADA DE CÉDULA DE CIUDADANÍA DE JOSÉ MAYORGA]",
                            "[COMPLETAR: CERTIFICADO MECANIZADO DE HISTORIA LABORAL DEL IESS]",
                            "[COMPLETAR: COPIA DE MATRÍCULA DEL VEHÍCULO VOLQUETA]",
                            "[COMPLETAR: COPIA DE SENTENCIA DE DIVORCIO DE FEBRERO 2023]",
                        ],
                    )
                ],
                peticiones_concretas=["Aceptar la contestación a la demanda."],
                anexos=[
                    "[COMPLETAR: ADJUNTAR COPIA DE CÉDULA Y DOCUMENTOS HABILITANTES / PRUEBA DOCUMENTAL]"
                ],
                bloque_notificaciones=(
                    "Notificaciones al casillero [COMPLETAR: CASILLERO JUDICIAL] y correo "
                    "[COMPLETAR: CORREO ELECTRÓNICO DEL ABOGADO]."
                ),
                firma_compareciente="JOSÉ AQUILINO MAYORGA VEGA",
                firma_abogado="Abg. [COMPLETAR: NOMBRE DEL ABOGADO] — Mat. [COMPLETAR: MATRÍCULA FORO DE ABOGADOS]",
            ),
            "gemini-mock-pleading",
        )

    monkeypatch.setattr(gemini_mod, "generate_structured_with_gemini", fake_structured_gemini)
    monkeypatch.setattr(pg_mod, "generate_structured_with_gemini", fake_structured_gemini, raising=False)

    docs_rows = [
        {
            "id": "d-1",
            "nombre_archivo": "demanda_quitumbe.pdf",
            "origen": "CONTRAPARTE",
            "categoria_documental": "DEMANDA_RECIBIDA",
            "nota_abogado": "",
            "resumen_probatorio": "Demanda de alimentos Nro. 17981-2026-04465 contra José Aquilino Mayorga Vega",
            "texto_extraido": (
                "UNIDAD JUDICIAL DE FAMILIA, MUJER, NIÑEZ Y ADOLESCENCIA CON SEDE EN LA PARROQUIA QUITUMBE\n"
                "Juicio N.° 17981-2026-04465\n"
                "Actor: DOMÉNICA GISSEL ORDOÑEZ GAONA C.C. 172314101-4\n"
                "Demandado: JOSÉ AQUILINO MAYORGA VEGA Cédula: 171197546-4, divorciado, "
                "domiciliado en Parroquia Tumbaco, Barrio Churuloma, calles Gonzalo Pizarro y Las Minas S/N, "
                "teléfono 0998765432, correo dualmove.22@gmail.com.\n"
                "Nota contraparte: Abg. Rival de la Actora Matrícula 17-2010-123 correo rival@ejemplo.ec."
            ),
            "entidades_extraidas": {
                "cedulas_ruc": ["1723141014", "1711975464"],
                "numeros_juicio_satje": ["17981-2026-04465"],
                "placas": ["PBA-4521"],
            },
        },
        {
            "id": "d-2",
            "nombre_archivo": "cedula_jose_mayorga.pdf",
            "origen": "PROPIO",
            "categoria_documental": "CEDULA_O_HABILITANTE",
            "nota_abogado": "",
            "resumen_probatorio": "Cédula de ciudadanía 171197546-4 de José Aquilino Mayorga Vega",
            "texto_extraido": "REPUBLICA DEL ECUADOR CÉDULA DE CIUDADANÍA Nro. 171197546-4 JOSÉ AQUILINO MAYORGA VEGA",
            "entidades_extraidas": {"cedulas_ruc": ["1711975464"]},
        },
        {
            "id": "d-3",
            "nombre_archivo": "mecanizado_iess_mayorga.pdf",
            "origen": "PROPIO",
            "categoria_documental": "PRUEBA_DOCUMENTAL",
            "nota_abogado": "",
            "resumen_probatorio": "Certificado mecanizado de historia laboral del IESS sin aportes desde 2018",
            "texto_extraido": "IESS HISTORIA LABORAL MECANIZADO Cédula 171197546-4 Teléfono 0998765432 dualmove.22@gmail.com",
            "entidades_extraidas": {"cedulas_ruc": ["1711975464"]},
        },
        {
            "id": "d-4",
            "nombre_archivo": "matricula_volqueta_pba4521.pdf",
            "origen": "PROPIO",
            "categoria_documental": "PRUEBA_DOCUMENTAL",
            "nota_abogado": "",
            "resumen_probatorio": "Matrícula vehicular particular de la volqueta placa PBA-4521",
            "texto_extraido": "ANT MATRÍCULA VEHÍCULO SERVICIO PARTICULAR VOLQUETA PLACA PBA-4521 PROPIETARIO JOSÉ AQUILINO MAYORGA VEGA",
            "entidades_extraidas": {"placas": ["PBA-4521"]},
        },
        {
            "id": "d-5",
            "nombre_archivo": "sentencia_divorcio_2023.pdf",
            "origen": "PROPIO",
            "categoria_documental": "PRUEBA_DOCUMENTAL",
            "nota_abogado": "",
            "resumen_probatorio": "Copia certificada de sentencia de divorcio inscrita en febrero de 2023",
            "texto_extraido": "ACTA Y SENTENCIA DE DIVORCIO DE JOSÉ AQUILINO MAYORGA VEGA DE 09 DE FEBRERO DE 2023",
            "entidades_extraidas": {},
        },
    ]

    dossier_dict = (
        DossierConsolidator()
        ._deterministic_consolidate(
            materia_id="familia_ninez",
            regimen_procesal="COGEP",
            canton="Quito",
            postura="ACCIONADO",
            relato_usuario="Contestación demanda de alimentos Nro. 17981-2026-04465 sin abogado asignado aún.",
            fechas_clave="",
            docs_data=docs_rows,
            cruce_expediente=None,
        )
        .model_dump()
    )

    gen = PleadingGenerator()
    _struct, md, placeholders, _compliance, _model = asyncio.run(
        gen.generate_pleading(
            materia_id="familia_ninez",
            canton="Quito",
            postura="ACCIONADO",
            relato_hechos="Contestar demanda de alimentos con presunción de paternidad.",
            fechas_clave="",
            problema_juridico="Contestación demanda alimentos",
            diagnostico={},
            bundle=VerifiedLegalResearchBundle(materia_id="familia_ninez"),
            estrategia={},
            refinamientos=[],
            docs_rows=docs_rows,
            cruce_expediente=None,
            dossier_consolidado=dossier_dict,
            request=PleadingGenerateRequest(tipo_escrito="CONTESTACION_DEMANDA_COGEP"),
            telemetry=CaseTelemetry(),
        )
    )

    placeholders_text = " | ".join(placeholders).upper()
    for forbidden in (
        "NÚMERO DE JUICIO SATJE",
        "CÉDULA",
        "BARRIO, CALLES Y PARROQUIA",
        "CORREO ELECTRÓNICO]",
        "TELÉFONO",
        "PLACA",
        "COPIA CERTIFICADA DE CÉDULA",
        "CERTIFICADO MECANIZADO DE HISTORIA LABORAL",
        "COPIA DE MATRÍCULA",
        "COPIA DE SENTENCIA",
        "ADJUNTAR COPIA DE CÉDULA",
    ):
        assert forbidden not in placeholders_text, f"Se quedó placeholder indebido: {forbidden} en {placeholders}"

    # Valores reales extraídos sí constan en el documento final
    assert "1711975464" in md
    assert "17981-2026-04465" in md
    assert "Tumbaco" in md
    assert "dualmove.22@gmail.com" in md
    assert "0998765432" in md
    assert "PBA-4521" in md
    # El abogado rival nunca contamina la defensa propia
    assert "rival@ejemplo.ec" not in md
    assert "17-2010-123" not in md

    # ÚNICAMENTE deben quedar pendientes la info del abogado patrocinador y los testigos
    expected_pending = {
        "[COMPLETAR: NOMBRE DE TESTIGO 1]",
        "[COMPLETAR: NOMBRE DE TESTIGO 2]",
        "[COMPLETAR: CASILLERO JUDICIAL]",
        "[COMPLETAR: CORREO ELECTRÓNICO DEL ABOGADO]",
        "[COMPLETAR: NOMBRE DEL ABOGADO]",
        "[COMPLETAR: MATRÍCULA FORO DE ABOGADOS]",
    }
    assert set(placeholders) == expected_pending


def test_rehydrate_restores_uploaded_documents_and_dossier(monkeypatch):
    import uuid
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=False))

    case_id = f"rehid_test_docs_{uuid.uuid4().hex[:8]}"
    rehyd_payload = {
        "case_id": case_id,
        "materia_id": "familia_ninez",
        "canton": "Quito",
        "relato_original": "Contestación de demanda de alimentos en Quitumbe.",
        "fechas_clave": "10/08/2017 compra vehículo",
        "documentos_disponibles": "Cédula, Demanda, IESS",
        "problema_juridico_actual": "Fijación de alimentos conforme capacidad real",
        "postura": "ACCIONADO",
        "dossier_consolidado": _sample_dossier_override(),
        "cruce_expediente": {"hechos_admitidos_o_no_controvertidos": ["Matrimonio disuelto en 2023"]},
        "documentos": [
            {
                "id": f"doc_restore_{uuid.uuid4().hex[:8]}",
                "nombre_archivo": "Ce_dula_Jose_Mayorga.pdf",
                "tipo_mime": "application/pdf",
                "origen": "PROPIO",
                "categoria_documental": "CEDULA_O_HABILITANTE",
                "nota_abogado": "Cédula del compareciente",
                "metodo_extraccion": "hibrido_digital_ocr",
                "texto_extraido": "JOSÉ AQUILINO MAYORGA VEGA C.C. 171197546-4 TELÉFONO 0997654321",
                "entidades_extraidas": {"cedulas_ruc": ["1711975464"]},
                "resumen_probatorio": "Identidad del compareciente",
                "hechos_verificables": ["Cédula 1711975464"],
                "citas_literales_relevantes": [],
            }
        ],
    }

    r_rehyd = client.post("/api/v1/casos/rehidratar", json=rehyd_payload)
    assert r_rehyd.status_code == 200
    rehyd_data = r_rehyd.json()
    assert rehyd_data["restored_docs"] >= 1

    r_docs = client.get(f"/api/v1/casos/{case_id}/documentos")
    assert r_docs.status_code == 200
    docs_json = r_docs.json()
    assert docs_json["total_documentos"] >= 1
    assert any(d["nombre_archivo"] == "Ce_dula_Jose_Mayorga.pdf" for d in docs_json["documentos"])

    r_gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={"tipo_escrito": "CONTESTACION_DEMANDA_COGEP"},
    )
    assert r_gen.status_code == 200
    md = r_gen.json()["contenido_markdown"]
    assert "1711975464" in md
    assert "Ce_dula_Jose_Mayorga.pdf" in md


def test_resolve_effective_pleading_type_routes_hearing_and_avoids_false_positives():
    from app.domain.pleading_templates import resolve_effective_pleading_type

    # Caso exacto reportado por el usuario (con typo "AUDEINCIA" incluido)
    assert (
        resolve_effective_pleading_type(
            "CONTESTACION_DEMANDA_COGEP",
            "GENERA EL ESCRITO SOLICITANDO SE DE DIA Y HORA PARA LA AUDEINCIA",
            "civil_sucesiones",
        )
        == "ESCRITO_UNIDAD_JUDICIAL_TRAMITE"
    )
    assert (
        resolve_effective_pleading_type(
            "DEMANDA_COGEP",
            "Solicito se siente razón actuarial y se declare la preclusión del término de traslado",
            "civil_sucesiones",
        )
        == "ESCRITO_UNIDAD_JUDICIAL_TRAMITE"
    )
    assert (
        resolve_effective_pleading_type(
            "DENUNCIA_FISCALIA_COIP",
            "Escrito de impulso procesal ante Fiscalía para señalar día y hora de versión",
            "penal_vif",
        )
        == "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA"
    )

    # Cero falsos positivos en Contestación / Impugnación legítimas
    assert (
        resolve_effective_pleading_type(
            "CONTESTACION_DEMANDA_COGEP",
            "Incluir solicitud de ADN gratuito en la contestación a la demanda y explicar liquidación de sociedad conyugal",
            "familia_ninez",
        )
        == "CONTESTACION_DEMANDA_COGEP"
    )
    assert (
        resolve_effective_pleading_type(
            "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
            "Solicitar devolución inmediata del vehículo retenido y exclusión de fotos del celular",
            "transito",
        )
        == "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP"
    )


def test_generate_hearing_request_overrides_default_contestacion_dropdown(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=False))

    diag = client.post(
        "/api/v1/casos/diagnosticar",
        json={
            "materia_id": "civil_sucesiones",
            "canton": "Quito",
            "fechas_clave": "05/03/2026 contestación con excepciones; 10/03/2026 traslado por 3 días",
            "relato_hechos": (
                "En procedimiento ejecutivo civil N.° 17230-2026-01122 seguido por Banco Andino contra Carlos Pérez, "
                "ya se contestó la demanda con excepciones de fondo y venció el traslado a la actora; "
                "ahora corresponde solicitar señalamiento de día y hora para la audiencia única."
            ),
        },
    )
    assert diag.status_code == 200
    case_id = diag.json()["case_id"]

    est = client.post(f"/api/v1/casos/{case_id}/estrategia", json={"postura": "ACCIONADO"})
    assert est.status_code == 200

    # El usuario dejó el combo en CONTESTACION_DEMANDA_COGEP pero pidió día y hora de audiencia
    gen = client.post(
        f"/api/v1/casos/{case_id}/escritos/generar",
        json={
            "tipo_escrito": "CONTESTACION_DEMANDA_COGEP",
            "instrucciones_adicionales": "GENERA EL ESCRITO SOLICITANDO SE DE DIA Y HORA PARA LA AUDEINCIA",
        },
    )
    assert gen.status_code == 200
    data = gen.json()
    md_upper = data["contenido_markdown"].upper()

    assert data["tipo_escrito"] == "ESCRITO_UNIDAD_JUDICIAL_TRAMITE"
    assert "SOLICITUD DE SEÑALAMIENTO DE DÍA Y HORA PARA AUDIENCIA" in md_upper
    assert "SEÑALAR" in md_upper and "DÍA Y HORA" in md_upper
    # Prohibido contaminar con estructura de Contestación a la Demanda
    assert "CONTESTACIÓN A LA DEMANDA" not in md_upper
    assert "EXCEPCIONES PREVIAS" not in md_upper
    assert "PRONUNCIAMIENTO EXPRESO SOBRE PRETENSIONES" not in md_upper
    assert "ANUNCIO Y ACOMPAÑAMIENTO DE MEDIOS PROBATORIOS" not in md_upper


def test_live_tramite_prompt_forbids_contestacion_and_devils_advocate_skips_art_151(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=True))

    captured_calls: list[dict] = []

    async def fake_generate_structured_with_gemini(**kwargs):
        captured_calls.append(kwargs)
        stage = kwargs.get("stage", "")
        if stage == "capa_9_devils_advocate":
            return (
                pg_mod._PleadingDevilsAdvocateOutput(
                    vulnerabilidades_y_blindaje=[
                        {
                            "ataque_probable_contraparte_o_juez": "Verificar vencimiento previo de traslado en SATJE.",
                            "gravedad": "MEDIA",
                            "como_blindarse_desde_ahora": "Adjuntar referencia de fecha de notificación del traslado.",
                        }
                    ],
                    elementos_formales_omitidos=[],
                    clausula_subsanacion_sugerida="",
                ),
                "gemini-4-hydrogen",
            )
        return (
            GeneratedPleadingStructure(
                titulo_documento="SOLICITUD DE SEÑALAMIENTO DE DÍA Y HORA PARA AUDIENCIA ÚNICA",
                encabezado_autoridad="SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL CIVIL CON SEDE EN EL CANTÓN QUITO",
                referencia_causa="CAUSA N.° 17230-2026-01122",
                compareciente_introduccion="CARLOS PÉREZ, parte demandada dentro de la causa N.° 17230-2026-01122, comparezco y solicito:",
                secciones=[
                    PleadingSection(
                        numero_romano="I",
                        titulo="OBJETO DEL ESCRITO",
                        parrafos=[
                            "Fenecido el término de traslado previsto en el Art. 354 del COGEP, solicito se señale día y hora para la Audiencia Única."
                        ],
                    )
                ],
                peticiones_concretas=[
                    "Se señale día y hora para la celebración de la Audiencia Única conforme al Art. 354 del COGEP."
                ],
                anexos=[],
                bloque_notificaciones="Notificaciones en el casillero electrónico ya señalado en autos.",
                firma_compareciente="CARLOS PÉREZ",
                firma_abogado="ABG. PATROCINADOR",
            ),
            "gemini-4-hydrogen",
        )

    monkeypatch.setattr(pg_mod, "generate_structured_with_gemini", fake_generate_structured_with_gemini)

    from app.schemas.pleadings import PleadingGenerateRequest

    gen = PleadingGenerator()
    struct, md, _placeholders, _compliance, model_used = asyncio.run(
        gen.generate_pleading(
            materia_id="civil_sucesiones",
            canton="Quito",
            postura="ACCIONADO",
            relato_hechos="Juicio ejecutivo civil N.° 17230-2026-01122; ya se contestó demanda y feneció traslado.",
            fechas_clave="10/03/2026 traslado",
            problema_juridico="Señalamiento de audiencia única en ejecutivo",
            diagnostico={},
            bundle=VerifiedLegalResearchBundle(materia_id="civil_sucesiones"),
            estrategia={},
            refinamientos=[],
            docs_rows=[],
            cruce_expediente={},
            dossier_consolidado={},
            request=PleadingGenerateRequest(
                tipo_escrito="CONTESTACION_DEMANDA_COGEP",
                instrucciones_adicionales="GENERA EL ESCRITO SOLICITANDO SE DE DIA Y HORA PARA LA AUDEINCIA",
            ),
            telemetry=CaseTelemetry(),
        )
    )

    assert model_used == "gemini-4-hydrogen"
    assert "AUDIENCIA" in struct.titulo_documento.upper()
    assert "CONTESTACIÓN A LA DEMANDA" not in md.upper()

    pleading_call = next(c for c in captured_calls if c.get("stage") == "capa_9_escrito_procesal")
    adv_call = next(c for c in captured_calls if c.get("stage") == "capa_9_devils_advocate")

    assert "ESCRITO DE TRÁMITE" in pleading_call["prompt"].upper()
    assert "PROHIBIDO REDACTAR UNA CONTESTACIÓN A LA DEMANDA" in pleading_call["prompt"].upper()
    assert "PROHIBIDO EXIGIR NI SUGERIR CLÁUSULAS DE DEMANDA INICIAL" in adv_call["system_instruction"].upper()
    assert '"anexos": []' in pleading_call["prompt"]


def test_tramite_blocks_devils_advocate_injection_and_cleans_internal_tags(monkeypatch):
    monkeypatch.setattr(pg_mod, "get_settings", lambda: _mock_settings(use_live=True))

    async def fake_generate_structured_with_gemini(**kwargs):
        stage = kwargs.get("stage", "")
        if stage == "capa_9_devils_advocate":
            # Simula el fallo real detectado: el LLM devuelve un bloque POR LO EXPUESTO sin tildes
            return (
                pg_mod._PleadingDevilsAdvocateOutput(
                    vulnerabilidades_y_blindaje=[
                        {
                            "ataque_probable_contraparte_o_juez": "Revisar razón de vencimiento del Art. 351 COGEP.",
                            "gravedad": "ALTA",
                            "como_blindarse_desde_ahora": "Solicitar razón actuarial expresa.",
                        }
                    ],
                    elementos_formales_omitidos=["Falta frase de solicitud"],
                    clausula_subsanacion_sugerida=(
                        "POR LO EXPUESTO, SOLICITO A SU AUTORIDAD: PRIMERO: Declarar la preclusion "
                        "del termino en aplicacion del articulo 75 del COGEP."
                    ),
                ),
                "gemini-4-hydrogen",
            )
        return (
            GeneratedPleadingStructure(
                titulo_documento="SOLICITUD DE DECLARATORIA DE PRECLUSIÓN Y SEÑALAMIENTO DE AUDIENCIA ÚNICA",
                encabezado_autoridad="SEÑOR JUEZ DE LA UNIDAD JUDICIAL CIVIL CON SEDE EN LA PARROQUIA IÑAQUITO",
                referencia_causa="CAUSA N.° 17230-2026-12357",
                compareciente_introduccion="JORGE OSWALDO VARGAS VINUEZA y ADRIANA LUCÍA DÍAZ SOTO comparecemos y solicitamos:",
                secciones=[
                    PleadingSection(
                        numero_romano="I",
                        titulo="ANTECEDENTES PROCESALES",
                        parrafos=["Mediante auto de sustanciación de 23 de octubre de 2026 a las 11h57..."],
                    ),
                    PleadingSection(
                        numero_romano="II",
                        titulo="FUNDAMENTACIÓN JURÍDICA",
                        parrafos=["Conforme los Arts. 75, 76, 77, 151 inc. 4, 164, 351 y 354 inc. 1 del COGEP..."],
                    ),
                ],
                peticiones_concretas=[
                    "Disponer que el escrito extemporáneo sea ignorado en sus efectos de traslado.",
                    "Señalar día y hora para la Audiencia Única conforme Art. 354 inc. 1 del COGEP.",
                ],
                anexos=[
                    "ANEXO 1: 17230202612357_P20.pdf [PROPIO | PRUEBA_DOCUMENTAL] — Auto ya constante en autos."
                ],
                bloque_notificaciones="OTRO SÍ.- Ratificamos casillero electrónico jereleo1008@gmail.com.",
                firma_compareciente="JORGE VARGAS / ADRIANA DÍAZ",
                firma_abogado="Ab. Andersson F. Paredes Ch.",
            ),
            "gemini-4-neon",
        )

    monkeypatch.setattr(pg_mod, "generate_structured_with_gemini", fake_generate_structured_with_gemini)
    from app.schemas.pleadings import PleadingGenerateRequest

    gen = PleadingGenerator()
    struct, md, _placeholders, _compliance, _model = asyncio.run(
        gen.generate_pleading(
            materia_id="civil_sucesiones",
            canton="Quito",
            postura="ACCIONADO",
            relato_hechos="Juicio ejecutivo 17230-2026-12357; auto de sustanciación del 23/10/2026.",
            fechas_clave="21/10/2026 contestación; 23/10/2026 auto; 26/11/2026 escrito contrario",
            problema_juridico="Preclusión y audiencia única en ejecutivo",
            diagnostico={},
            bundle=VerifiedLegalResearchBundle(materia_id="civil_sucesiones"),
            estrategia={},
            refinamientos=[],
            docs_rows=[],
            cruce_expediente={},
            dossier_consolidado={},
            request=PleadingGenerateRequest(
                tipo_escrito="ESCRITO_UNIDAD_JUDICIAL_TRAMITE",
                instrucciones_adicionales="Solicitar razón actuarial, preclusión y día y hora para audiencia única",
            ),
            telemetry=CaseTelemetry(),
        )
    )

    # 1. Prohibido inyectar bloque crudo "POR LO EXPUESTO..." sin tildes en el cuerpo
    assert "POR LO EXPUESTO, SOLICITO A SU AUTORIDAD" not in md
    assert "preclusion" not in md.lower()
    # 2. Frase antitécnica "sea ignorado en sus efectos" depurada automáticamente
    assert "sea ignorado en sus efectos" not in md.lower()
    assert "preclusión procesal operada" in md.lower()
    # 3. Etiquetas internas [PROPIO | PRUEBA_DOCUMENTAL] eliminadas de anexos de trámite
    assert struct.anexos == []
    assert "[PROPIO | PRUEBA_DOCUMENTAL]" not in md




