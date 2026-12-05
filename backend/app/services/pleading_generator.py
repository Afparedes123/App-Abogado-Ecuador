import json
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    COIP_FORBIDDEN_COGEP_PATTERNS,
    DEROGATED_LAWS_BLACKLIST,
    FOREIGN_LAW_PATTERNS,
    get_matter_or_default,
)
from app.domain.pleading_templates import PleadingTemplate, TEMPLATES_BY_ID
from app.schemas.pleadings import (
    DatosPartesYAbogado,
    GeneratedPleadingStructure,
    PleadingGenerateRequest,
    PleadingSection,
)
from app.schemas.strategy import VerifiedLegalResearchBundle
from app.services.gemini_client import generate_structured_with_gemini


PLACEHOLDER_REGEX = re.compile(r"\[COMPLETAR:[^\]]+\]")


def extract_placeholders(text: str) -> List[str]:
    found = PLACEHOLDER_REGEX.findall(text or "")
    return list(dict.fromkeys(found))


def structure_to_markdown(struct: GeneratedPleadingStructure) -> str:
    lines: List[str] = []
    lines.append(f"# {struct.titulo_documento}")
    lines.append("")
    lines.append(f"**{struct.encabezado_autoridad.upper()}**")
    if struct.referencia_causa.strip():
        lines.append(f"\n**{struct.referencia_causa.strip()}**")
    lines.append("")
    lines.append(struct.compareciente_introduccion.strip())
    lines.append("")

    for sec in struct.secciones:
        heading = sec.titulo.strip()
        if not heading.upper().startswith(sec.numero_romano.upper()):
            heading = f"{sec.numero_romano}. {heading}"
        lines.append(f"## {heading}")
        lines.append("")
        for p in sec.parrafos:
            if p.strip():
                lines.append(p.strip())
                lines.append("")
        for idx, item in enumerate(sec.items_numerados, start=1):
            clean_item = re.sub(r"^\d+[.)]\s*", "", item.strip())
            lines.append(f"{idx}. {clean_item}")
        if sec.items_numerados:
            lines.append("")

    lines.append("## PETICIÓN CONCRETA")
    lines.append("")
    for idx, pet in enumerate(struct.peticiones_concretas, start=1):
        clean_pet = re.sub(r"^\d+[.)]\s*", "", pet.strip())
        lines.append(f"{idx}. {clean_pet}")
    lines.append("")

    if struct.anexos:
        lines.append("## ANEXOS")
        lines.append("")
        for idx, anx in enumerate(struct.anexos, start=1):
            lines.append(f"{idx}. {anx.strip()}")
        lines.append("")

    lines.append("## NOTIFICACIONES Y AUTORIZACIÓN")
    lines.append("")
    lines.append(struct.bloque_notificaciones.strip())
    lines.append("")
    lines.append("---")
    lines.append(f"**Compareciente:** {struct.firma_compareciente}")
    lines.append("")
    lines.append(f"**Abogado Patrocinador:** {struct.firma_abogado}")
    return "\n".join(lines).strip()


def _audit_pleading_compliance(
    markdown_text: str,
    tipo_escrito: str,
    regimen_procesal: str,
) -> Dict[str, Any]:
    low = markdown_text.lower()
    derogadas = [d for d in DEROGATED_LAWS_BLACKLIST if d.lower() in low]
    extranjeras = [f for f in FOREIGN_LAW_PATTERNS if f.lower() in low]
    violaciones_regimen: List[str] = []

    is_coip_escrito = tipo_escrito in (
        "DENUNCIA_FISCALIA_COIP",
        "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
        "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
    ) or regimen_procesal == "COIP"

    if is_coip_escrito:
        for pat in COIP_FORBIDDEN_COGEP_PATTERNS:
            if pat.lower() in low:
                violaciones_regimen.append(pat)

    return {
        "cumple_ecuador_exclusivo": not derogadas and not extranjeras and not violaciones_regimen,
        "regimen_procesal": regimen_procesal,
        "normas_derogadas_bloqueadas": derogadas,
        "normas_extranjeras_bloqueadas": extranjeras,
        "violaciones_regimen_procesal": violaciones_regimen,
    }


def _collect_verified_entities(docs_rows: List[dict]) -> Dict[str, List[str]]:
    merged: Dict[str, List[str]] = {
        "personas": [],
        "cedulas_ruc": [],
        "fechas_exactas": [],
        "montos": [],
        "numeros_juicio_satje": [],
        "noticias_del_delito": [],
        "numeros_boleta": [],
        "direcciones": [],
        "placas": [],
        "folios": [],
    }
    for d in docs_rows:
        ent = d.get("entidades_extraidas") or {}
        for k in merged:
            for val in ent.get(k, []) or []:
                if val not in merged[k]:
                    merged[k].append(val)
    return merged


def _build_annex_list(docs_rows: List[dict]) -> List[str]:
    if not docs_rows:
        return ["[COMPLETAR: ADJUNTAR COPIA DE CÉDULA Y DOCUMENTOS HABILITANTES / PRUEBA DOCUMENTAL]"]
    annexes: List[str] = []
    for idx, d in enumerate(docs_rows, start=1):
        resumen = (d.get("resumen_probatorio") or "").strip()
        annexes.append(
            f"ANEXO {idx}: {d['nombre_archivo']} [{d['origen']} | {d['categoria_documental']}]"
            + (f" — {resumen[:220]}" if resumen else "")
        )
    return annexes


class PleadingGenerator:
    """Capa 9: Motor Generador de Escritos Procesales con integridad forense."""

    @property
    def settings(self):
        return get_settings()

    async def generate_pleading(
        self,
        *,
        materia_id: str,
        canton: str,
        postura: str,
        relato_hechos: str,
        fechas_clave: str,
        problema_juridico: str,
        diagnostico: Dict[str, Any],
        bundle: VerifiedLegalResearchBundle,
        estrategia: Dict[str, Any],
        refinamientos: List[Dict[str, Any]],
        docs_rows: List[dict],
        cruce_expediente: Optional[Dict[str, Any]],
        dossier_consolidado: Optional[Dict[str, Any]] = None,
        request: PleadingGenerateRequest,
        telemetry: CaseTelemetry,
    ) -> Tuple[GeneratedPleadingStructure, str, List[str], Dict[str, Any], str]:
        matter = get_matter_or_default(materia_id)
        tpl = TEMPLATES_BY_ID[request.tipo_escrito]
        raw_datos = request.datos_partes_y_abogado or DatosPartesYAbogado()
        verified_entities = _collect_verified_entities(docs_rows)
        datos, extra_dossier = self._resolve_datos_from_dossier(
            raw_datos=raw_datos,
            dossier_consolidado=dossier_consolidado,
            verified_entities=verified_entities,
            postura=postura,
            tipo_escrito=request.tipo_escrito,
        )
        annexes = self._build_enriched_annexes(docs_rows, dossier_consolidado)

        if self.settings.use_live_llm:
            struct, model_used = await self._call_gemini_pleading(
                matter_nombre=matter.nombre,
                regimen_procesal=matter.regimen_procesal,
                prohibiciones=matter.prohibiciones_regimen,
                canton=extra_dossier.get("canton") or canton,
                postura=postura,
                relato_hechos=relato_hechos,
                fechas_clave=fechas_clave,
                problema_juridico=problema_juridico,
                diagnostico=diagnostico,
                bundle=bundle,
                estrategia=estrategia,
                refinamientos=refinamientos,
                docs_rows=docs_rows,
                cruce_expediente=cruce_expediente,
                dossier_consolidado=dossier_consolidado,
                extra_dossier=extra_dossier,
                verified_entities=verified_entities,
                annexes=annexes,
                datos=datos,
                tpl=tpl,
                instrucciones=request.instrucciones_adicionales,
                telemetry=telemetry,
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
        else:
            struct = self._deterministic_pleading(
                matter_nombre=matter.nombre,
                regimen_procesal=matter.regimen_procesal,
                canton=extra_dossier.get("canton") or canton,
                postura=postura,
                relato_hechos=relato_hechos,
                fechas_clave=fechas_clave,
                problema_juridico=problema_juridico,
                bundle=bundle,
                estrategia=estrategia,
                refinamientos=refinamientos,
                docs_rows=docs_rows,
                cruce_expediente=cruce_expediente,
                dossier_consolidado=dossier_consolidado,
                extra_dossier=extra_dossier,
                verified_entities=verified_entities,
                annexes=annexes,
                datos=datos,
                tpl=tpl,
                instrucciones=request.instrucciones_adicionales,
            )
            model_used = "deterministic_fallback"
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = model_used

        # Garantizar anexos reales de Capa 8 / Capa 11
        if not struct.anexos or (docs_rows and len(struct.anexos) < len(annexes)):
            struct.anexos = annexes

        # Regla anti-placeholder innecesario: reemplazar cualquier [COMPLETAR: ...] cuyo dato ya conste en Capa 11 o formulario
        struct = self._sanitize_unnecessary_placeholders(struct, datos, extra_dossier)

        markdown = structure_to_markdown(struct)
        placeholders = extract_placeholders(markdown)
        compliance = _audit_pleading_compliance(
            markdown, tipo_escrito=request.tipo_escrito, regimen_procesal=matter.regimen_procesal
        )
        return struct, markdown, placeholders, compliance, model_used

    def _resolve_datos_from_dossier(
        self,
        *,
        raw_datos: DatosPartesYAbogado,
        dossier_consolidado: Optional[Dict[str, Any]],
        verified_entities: Dict[str, List[str]],
        postura: str,
        tipo_escrito: str,
    ) -> Tuple[DatosPartesYAbogado, Dict[str, str]]:
        dc = dossier_consolidado or {}
        actor = dc.get("datos_accionante_o_actor") or {}
        demandado = dc.get("datos_accionado_o_demandado") or {}
        proceso = dc.get("datos_proceso") or {}

        # En contestaciones/impugnaciones donde el compareciente es ACCIONADO, tomar actor/demandado según fuente real
        is_defensive_pleading = tipo_escrito in (
            "CONTESTACION_DEMANDA_COGEP",
            "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
        ) or postura == "ACCIONADO"

        # Priorizar compareciente propio
        comp_src = actor
        contra_src = demandado
        if is_defensive_pleading and not actor.get("nombres_completos") and demandado.get("nombres_completos"):
            comp_src = demandado
            contra_src = actor

        def _pick(*vals: Optional[str]) -> str:
            for v in vals:
                if isinstance(v, str) and v.strip():
                    return v.strip()
            return ""

        merged = DatosPartesYAbogado(
            nombre_compareciente=_pick(
                raw_datos.nombre_compareciente,
                comp_src.get("nombres_completos"),
                (verified_entities.get("personas") or [None])[0],
            ),
            cedula_compareciente=_pick(
                raw_datos.cedula_compareciente,
                comp_src.get("cedula_o_ruc"),
                (verified_entities.get("cedulas_ruc") or [None])[0],
            ),
            domicilio_compareciente=_pick(
                raw_datos.domicilio_compareciente,
                comp_src.get("direccion_domicilio"),
                (verified_entities.get("direcciones") or [None])[0],
            ),
            correo_compareciente=_pick(
                raw_datos.correo_compareciente,
                comp_src.get("correo_electronico"),
            ),
            nombre_contraparte=_pick(
                raw_datos.nombre_contraparte,
                contra_src.get("nombres_completos"),
            ),
            cedula_ruc_contraparte=_pick(
                raw_datos.cedula_ruc_contraparte,
                contra_src.get("cedula_o_ruc"),
            ),
            direccion_citacion_contraparte=_pick(
                raw_datos.direccion_citacion_contraparte,
                contra_src.get("lugar_citacion_o_notificacion"),
                contra_src.get("direccion_domicilio"),
            ),
            numero_proceso_satje=_pick(
                raw_datos.numero_proceso_satje,
                proceso.get("numero_proceso_satje"),
                (verified_entities.get("numeros_juicio_satje") or [None])[0],
            ),
            numero_ndd=_pick(
                raw_datos.numero_ndd,
                proceso.get("numero_ndd_fiscalia"),
                (verified_entities.get("noticias_del_delito") or [None])[0],
            ),
            numero_boleta=_pick(
                raw_datos.numero_boleta,
                proceso.get("numero_boleta_o_acto"),
                (verified_entities.get("numeros_boleta") or [None])[0],
            ),
            fecha_boleta=_pick(
                raw_datos.fecha_boleta,
                (verified_entities.get("fechas_exactas") or [None])[0],
            ),
            cuantia=_pick(
                raw_datos.cuantia,
                proceso.get("cuantia_estimada"),
                (verified_entities.get("montos") or [None])[0],
            ),
            nombre_abogado=_pick(raw_datos.nombre_abogado),
            matricula_abogado=_pick(raw_datos.matricula_abogado),
            casillero_judicial=_pick(raw_datos.casillero_judicial),
            correo_abogado=_pick(raw_datos.correo_abogado),
        )

        extra = {
            "estado_civil": _pick(comp_src.get("estado_civil")),
            "edad_o_fecha_nacimiento": _pick(comp_src.get("edad_o_fecha_nacimiento")),
            "profesion_ocupacion": _pick(comp_src.get("profesion_ocupacion")),
            "telefono": _pick(comp_src.get("telefono")),
            "calidad_comparecencia": _pick(comp_src.get("calidad_comparecencia")),
            "representante_legal_contraparte": _pick(contra_src.get("representante_legal")),
            "unidad_judicial": _pick(proceso.get("unidad_judicial_o_fiscalia")),
            "juez_o_fiscal": _pick(proceso.get("juez_o_fiscal")),
            "canton": _pick(proceso.get("canton")),
            "provincia": _pick(proceso.get("provincia")),
        }
        return merged, extra

    def _build_enriched_annexes(
        self,
        docs_rows: List[dict],
        dossier_consolidado: Optional[Dict[str, Any]],
    ) -> List[str]:
        catalogo = (dossier_consolidado or {}).get("catalogo_pruebas_y_anexos") or []
        if catalogo:
            return [
                f"ANEXO {item.get('numero_anexo', idx)}: {item.get('nombre_archivo', '')} "
                f"[{item.get('origen', 'PROPIO')} | {item.get('tipo_prueba', 'Documental')}] — "
                f"Acredita: {item.get('que_prueba_especificamente', '')} "
                f"({item.get('fundamento_admisibilidad', '')})"
                for idx, item in enumerate(catalogo, start=1)
            ]
        return _build_annex_list(docs_rows)

    def _sanitize_unnecessary_placeholders(
        self,
        struct: GeneratedPleadingStructure,
        datos: DatosPartesYAbogado,
        extra: Dict[str, str],
    ) -> GeneratedPleadingStructure:
        def _replace_text(txt: str) -> str:
            if "[COMPLETAR:" not in txt:
                return txt

            def _repl(match: re.Match) -> str:
                token = match.group(0)
                upper = token.upper()

                # No tocar placeholders que pertenecen a testigos o pericias no suministradas
                if "TESTIGO" in upper or "PERICI" in upper or "EXHIBICI" in upper or "EXCEPCI" in upper:
                    return token

                is_contraparte = any(w in upper for w in ("CONTRAPARTE", "DEMANDAD", "DENUNCIAD"))
                is_abogado = any(w in upper for w in ("ABOGAD", "PATROCINADOR"))

                # 1. Campos de identidad (cédula / RUC)
                if any(w in upper for w in ("CÉDULA", "CEDULA", "RUC")):
                    val = datos.cedula_ruc_contraparte if is_contraparte else datos.cedula_compareciente
                    return val.strip() if val.strip() else token

                # 2. Campos de correo electrónico
                if any(w in upper for w in ("CORREO", "EMAIL")):
                    val = datos.correo_abogado if is_abogado else datos.correo_compareciente
                    return val.strip() if val.strip() else token

                # 3. Campos de dirección / citación
                if any(w in upper for w in ("CITACIÓN", "CITACION", "DIRECCIÓN", "DIRECCION", "DOMICILIO")):
                    val = datos.direccion_citacion_contraparte if is_contraparte else datos.domicilio_compareciente
                    return val.strip() if val.strip() else token

                # 4. Campos del abogado patrocinador
                if "MATRÍCULA" in upper or "MATRICULA" in upper:
                    return datos.matricula_abogado.strip() if datos.matricula_abogado.strip() else token
                if "CASILLERO" in upper:
                    return datos.casillero_judicial.strip() if datos.casillero_judicial.strip() else token
                if is_abogado and "NOMBRE" in upper:
                    return datos.nombre_abogado.strip() if datos.nombre_abogado.strip() else token

                # 5. Campos específicos del compareciente / contraparte (solo si habla de NOMBRE)
                if "NOMBRE" in upper:
                    val = datos.nombre_contraparte if is_contraparte else datos.nombre_compareciente
                    return val.strip() if val.strip() else token

                # 6. Generales adicionales
                if "ESTADO CIVIL" in upper and extra.get("estado_civil", "").strip():
                    return extra["estado_civil"].strip()
                if ("EDAD" in upper or "FECHA DE NACIMIENTO" in upper) and extra.get("edad_o_fecha_nacimiento", "").strip():
                    return extra["edad_o_fecha_nacimiento"].strip()
                if any(w in upper for w in ("PROFESIÓN", "PROFESION", "OCUPACIÓN", "OCUPACION")) and extra.get("profesion_ocupacion", "").strip():
                    return extra["profesion_ocupacion"].strip()
                if any(w in upper for w in ("TELÉFONO", "TELEFONO", "CELULAR")) and extra.get("telefono", "").strip():
                    return extra["telefono"].strip()

                # 7. Datos del proceso / autoridad
                if "SATJE" in upper or "NÚMERO DE PROCESO" in upper or "NUMERO DE PROCESO" in upper:
                    return datos.numero_proceso_satje.strip() if datos.numero_proceso_satje.strip() else token
                if "NDD" in upper or "NOTICIA DEL DELITO" in upper:
                    return datos.numero_ndd.strip() if datos.numero_ndd.strip() else token
                if "BOLETA" in upper and "FECHA" not in upper:
                    return datos.numero_boleta.strip() if datos.numero_boleta.strip() else token
                if "CUANTÍA" in upper or "CUANTIA" in upper:
                    return datos.cuantia.strip() if datos.cuantia.strip() else token
                if any(w in upper for w in ("UNIDAD JUDICIAL", "JUZGADOR", "FISCALÍA", "FISCALIA")) and extra.get("unidad_judicial", "").strip():
                    return extra["unidad_judicial"].strip()
                if ("JUEZ" in upper or "FISCAL" in upper) and extra.get("juez_o_fiscal", "").strip():
                    return extra["juez_o_fiscal"].strip()

                return token

            return PLACEHOLDER_REGEX.sub(_repl, txt)

        new_sections = [
            PleadingSection(
                numero_romano=s.numero_romano,
                titulo=_replace_text(s.titulo),
                parrafos=[_replace_text(p) for p in s.parrafos],
                items_numerados=[_replace_text(it) for it in s.items_numerados],
            )
            for s in struct.secciones
        ]
        return GeneratedPleadingStructure(
            titulo_documento=_replace_text(struct.titulo_documento),
            encabezado_autoridad=_replace_text(struct.encabezado_autoridad),
            referencia_causa=_replace_text(struct.referencia_causa),
            compareciente_introduccion=_replace_text(struct.compareciente_introduccion),
            secciones=new_sections,
            peticiones_concretas=[_replace_text(p) for p in struct.peticiones_concretas],
            anexos=[_replace_text(a) for a in struct.anexos],
            bloque_notificaciones=_replace_text(struct.bloque_notificaciones),
            firma_compareciente=_replace_text(struct.firma_compareciente),
            firma_abogado=_replace_text(struct.firma_abogado),
        )

    async def _call_gemini_pleading(
        self,
        *,
        matter_nombre: str,
        regimen_procesal: str,
        prohibiciones: tuple,
        canton: str,
        postura: str,
        relato_hechos: str,
        fechas_clave: str,
        problema_juridico: str,
        diagnostico: Dict[str, Any],
        bundle: VerifiedLegalResearchBundle,
        estrategia: Dict[str, Any],
        refinamientos: List[Dict[str, Any]],
        docs_rows: List[dict],
        cruce_expediente: Optional[Dict[str, Any]],
        dossier_consolidado: Optional[Dict[str, Any]],
        extra_dossier: Dict[str, str],
        verified_entities: Dict[str, List[str]],
        annexes: List[str],
        datos: DatosPartesYAbogado,
        tpl: PleadingTemplate,
        instrucciones: str,
        telemetry: CaseTelemetry,
    ) -> Tuple[GeneratedPleadingStructure, str]:
        system_instruction = (
            "Eres un Abogado Litigante Senior de la República del Ecuador, experto en técnica de redacción procesal judicial y fiscal "
            "(COGEP, COIP, LOGJCC y COA). Redactas escritos formales listos para presentar en ventanilla o firma electrónica. "
            "REGLA DE INTEGRIDAD Y AUTO-LLENADO (CAPA 11): PROHIBIDO inventar datos ausentes, pero IGUALMENTE PROHIBIDO colocar "
            "[COMPLETAR: ...] para cualquier dato que SÍ conste en la Ficha Consolidada o en los datos suministrados. "
            "Solo usa [COMPLETAR: DESCRIPCIÓN] cuando el campo sea null o vacío tras revisar adjuntos y formulario. "
            f"RÉGIMEN PROCESAL: {regimen_procesal}. {' | '.join(prohibiciones)}"
        )

        norms_verif = [n.model_dump() for n in bundle.normativa_verificada]
        rulings_verif = (
            [p.model_dump() for p in getattr(bundle, "precedentes_verificados", [])]
            if getattr(bundle, "precedentes_verificados", [])
            else [r.model_dump() for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)]
        )

        prompt = f"""
Redacta un escrito procesal completo del tipo: {tpl.tipo_escrito} ({tpl.nombre}).
Fundamento procesal de plantilla: {tpl.fundamento_procesal}
Encabezado base: {tpl.encabezado_tipo}
Secciones obligatorias que DEBES incluir:
{json.dumps(list(tpl.secciones_obligatorias), ensure_ascii=False)}
Reglas específicas de esta plantilla:
{json.dumps(list(tpl.reglas_especificas), ensure_ascii=False)}

DATOS DEL CASO:
- Materia: {matter_nombre} | Cantón: {canton} | Postura: {postura}
- Problema jurídico: {problema_juridico}
- Fechas clave: {fechas_clave or "No especificadas"}
- Relato fáctico íntegro: {relato_hechos}
- Diagnóstico: {json.dumps(diagnostico, ensure_ascii=False)[:2200]}
- Estrategia jurídica (incluyendo afinamientos): {json.dumps(estrategia, ensure_ascii=False)[:3500]}
- Refinamientos previos: {json.dumps([r.get("elemento_defensa_incorporado") for r in refinamientos], ensure_ascii=False)}

FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE DEL EXPEDIENTE (CAPA 11 — OBLIGATORIO AUTO-LLENAR):
{json.dumps(dossier_consolidado or {}, ensure_ascii=False)[:6000]}
Datos complementarios resueltos de generales de ley y autoridad:
{json.dumps(extra_dossier, ensure_ascii=False)}

BÓVEDA DOCUMENTAL (CAPA 8):
- Entidades reales extraídas: {json.dumps(verified_entities, ensure_ascii=False)}
- Matriz contradictoria: {json.dumps(cruce_expediente or {}, ensure_ascii=False)[:2200]}
- Anexos obligatorios enriquecidos: {json.dumps(annexes, ensure_ascii=False)}

DATOS FINALES AUTO-LLENADOS DE PARTES, PROCESO Y ABOGADO (USAR LITERALMENTE; SOLO [COMPLETAR: ...] SI ESTÁ VACÍO):
{json.dumps(datos.model_dump(), ensure_ascii=False)}

INSTRUCCIONES ADICIONALES DEL ABOGADO:
{instrucciones or "Ninguna"}

FUENTES NORMATIVAS Y JURISPRUDENCIALES VERIFICADAS (ÚNICAS SENTENCIAS CITABLES — CON EXTRACTOS LITERALES):
- Normativa: {json.dumps(norms_verif, ensure_ascii=False)[:2800]}
- Jurisprudencia: {json.dumps(rulings_verif, ensure_ascii=False)[:4800]}

REGLAS DE REDACCIÓN:
1. Llena automáticamente generales de ley, número SATJE/NDD/boleta, unidad judicial y cuantía desde los datos resueltos.
2. En la narración de hechos usa la cronología exacta de `linea_tiempo_eventos` con fechas, montos y referencias cruzadas (`Anexo 1`, `Anexo 2`...).
3. En la sección de Anuncio de Prueba / Elementos de Convicción vincula cada documento adjunto de `catalogo_pruebas_y_anexos` con el hecho específico que demuestra y su fundamento de admisibilidad.
4. En los Fundamentos de Derecho, al citar sentencias de CCE/CNJ, reproduce entre comillas su `extracto_literal_verificado`, indicando el identificador oficial y su `ubicacion_extracto` (párrafo o considerando), usando `como_citar_en_escrito` cuando esté disponible.

Devuelve ÚNICAMENTE JSON válido con esta estructura:
{{
  "titulo_documento": "...",
  "encabezado_autoridad": "SEÑOR/A ...",
  "referencia_causa": "CAUSA N.° ... / NDD N.° ... / BOLETA N.° ... (si aplica)",
  "compareciente_introduccion": "...",
  "secciones": [
    {{
      "numero_romano": "I",
      "titulo": "...",
      "parrafos": ["..."],
      "items_numerados": ["..."]
    }}
  ],
  "peticiones_concretas": ["..."],
  "anexos": {json.dumps(annexes, ensure_ascii=False)},
  "bloque_notificaciones": "...",
  "firma_compareciente": "...",
  "firma_abogado": "..."
}}
"""
        return await generate_structured_with_gemini(
            stage="capa_9_escrito_procesal",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=GeneratedPleadingStructure,
            preferred_model=self.settings.GEMINI_MODEL_REASONING,
            telemetry=telemetry,
            temperature=0.15,
            allow_flash_quota_fallback=True,
        )

    def _deterministic_pleading(
        self,
        *,
        matter_nombre: str,
        regimen_procesal: str,
        canton: str,
        postura: str,
        relato_hechos: str,
        fechas_clave: str,
        problema_juridico: str,
        bundle: VerifiedLegalResearchBundle,
        estrategia: Dict[str, Any],
        refinamientos: List[Dict[str, Any]],
        docs_rows: List[dict],
        cruce_expediente: Optional[Dict[str, Any]],
        dossier_consolidado: Optional[Dict[str, Any]] = None,
        extra_dossier: Optional[Dict[str, str]] = None,
        verified_entities: Dict[str, List[str]],
        annexes: List[str],
        datos: DatosPartesYAbogado,
        tpl: PleadingTemplate,
        instrucciones: str,
    ) -> GeneratedPleadingStructure:
        extra = extra_dossier or {}
        dc = dossier_consolidado or {}

        def _val(user_val: str, entity_list: List[str], placeholder: str) -> str:
            if user_val.strip():
                return user_val.strip()
            if entity_list:
                return entity_list[0]
            return f"[COMPLETAR: {placeholder}]"

        nombre_actor = _val(datos.nombre_compareciente, verified_entities["personas"], "NOMBRE COMPLETO DEL COMPARECIENTE")
        cedula_actor = _val(datos.cedula_compareciente, verified_entities["cedulas_ruc"], "CÉDULA / RUC DEL COMPARECIENTE")
        domicilio_actor = datos.domicilio_compareciente.strip() or "[COMPLETAR: DIRECCIÓN DOMICILIARIA EXACTA]"
        correo_actor = datos.correo_compareciente.strip() or "[COMPLETAR: CORREO ELECTRÓNICO DEL COMPARECIENTE]"
        estado_civil = extra.get("estado_civil", "").strip() or "[COMPLETAR: ESTADO CIVIL]"
        profesion = extra.get("profesion_ocupacion", "").strip() or "[COMPLETAR: PROFESIÓN]"
        edad_nac = extra.get("edad_o_fecha_nacimiento", "").strip()

        nombre_contraparte = datos.nombre_contraparte.strip() or "[COMPLETAR: NOMBRE DE LA CONTRAPARTE / ENTIDAD]"
        cedula_contraparte = datos.cedula_ruc_contraparte.strip() or "[COMPLETAR: CÉDULA O RUC DE LA CONTRAPARTE]"
        citacion_contraparte = datos.direccion_citacion_contraparte.strip() or "[COMPLETAR: DIRECCIÓN EXACTA PARA CITACIÓN / NOTIFICACIÓN]"

        satje = _val(datos.numero_proceso_satje, verified_entities["numeros_juicio_satje"], "NÚMERO DE PROCESO SATJE")
        ndd = _val(datos.numero_ndd, verified_entities["noticias_del_delito"], "NÚMERO DE NOTICIA DEL DELITO (NDD)")
        boleta = _val(datos.numero_boleta, verified_entities["numeros_boleta"], "NÚMERO DE BOLETA DE CITACIÓN")
        fecha_boleta = _val(datos.fecha_boleta, verified_entities["fechas_exactas"], "FECHA Y HORA DE LA CITACIÓN")
        cuantia = _val(datos.cuantia, verified_entities["montos"], "CUANTÍA DEL PROCESO EN USD")
        unidad_judicial = extra.get("unidad_judicial", "").strip()

        nombre_abogado = datos.nombre_abogado.strip() or "[COMPLETAR: NOMBRE DEL ABOGADO PATROCINADOR]"
        matricula = datos.matricula_abogado.strip() or "[COMPLETAR: MATRÍCULA PROFESIONAL / FORO]"
        casillero = datos.casillero_judicial.strip() or "[COMPLETAR: CASILLERO JUDICIAL FÍSICO O ELECTRÓNICO]"
        correo_abogado = datos.correo_abogado.strip() or "[COMPLETAR: CORREO ELECTRÓNICO DEL ABOGADO]"

        norm_lines = [
            f"{n.cuerpo_normativo} ({n.articulo}): {n.contenido_verificado[:240]}"
            for n in bundle.normativa_verificada
        ] or [f"Constitución de la República del Ecuador y normativa vigente aplicable a {matter_nombre}."]

        jur_lines: List[str] = []
        precedentes_c12 = getattr(bundle, "precedentes_verificados", []) or []
        if precedentes_c12:
            for p in precedentes_c12:
                if p.como_citar_en_escrito:
                    jur_lines.append(p.como_citar_en_escrito)
                else:
                    jur_lines.append(
                        f'{p.organo} — {p.identificador} ({p.ubicacion_extracto}) [{p.direccion_estrategica}]: '
                        f'"{p.extracto_literal_verificado}". {p.por_que_sirve_en_este_caso}'
                    )
        else:
            for j in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas):
                ext = getattr(j, "extracto_literal_verificado", "")
                ubic = getattr(j, "ubicacion_extracto", "") or "Ratio decidendi"
                como = getattr(j, "como_citar_en_escrito", "")
                if como:
                    jur_lines.append(como)
                elif ext:
                    jur_lines.append(
                        f'{j.organo} — {j.numero_sentencia} ({ubic}) [{j.clasificacion}]: "{ext}".'
                    )
                else:
                    jur_lines.append(
                        f"{j.organo} — {j.numero_sentencia} [{j.clasificacion}]: {j.ratio_decidendi[:220]}"
                    )

        contradicciones = (cruce_expediente or {}).get("contradicciones_detectadas", [])
        contrad_lines = [
            f"Contradicción verificada entre '{c['archivo_contraparte']}' y '{c['archivo_propio_o_relato']}' ({c['fecha_o_parrafo_referencia']}): {c['afirmacion_contraparte']} vs. {c['dato_verificado_propio']}."
            for c in contradicciones
        ]

        analisis_c11 = dc.get("analisis_tecnico_documental") or {}
        for v in analisis_c11.get("vicios_y_contradicciones_contraparte") or []:
            if v not in contrad_lines:
                contrad_lines.append(v)

        fortalezas_c11 = list(analisis_c11.get("fortalezas_probatorias") or [])
        hoja_c11 = list(analisis_c11.get("hoja_de_ataque_o_defensa_documental") or [])

        ref_lines = [
            r.get("elemento_defensa_incorporado", "")
            for r in refinamientos
            if r.get("elemento_defensa_incorporado")
        ]

        notifs = (
            f"Notificaciones que me correspondan las recibiré en el casillero judicial/electrónico {casillero} "
            f"y en los correos electrónicos {correo_abogado} y {correo_actor}. "
            f"Autorizo expresamente al/la abogado/a {nombre_abogado}, con matrícula profesional N.° {matricula}, "
            "para que con su sola firma suscriba cuantos escritos fueren necesarios en defensa de mis derechos."
        )
        firma_comp = f"{nombre_actor}\nC.C.: {cedula_actor}"
        firma_abg = f"Abg. {nombre_abogado}\nMatrícula N.° {matricula}"

        hechos_list = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", relato_hechos.strip())
            if len(s.strip()) > 8
        ] or [relato_hechos.strip()]

        eventos_c11 = dc.get("linea_tiempo_eventos") or []
        anexo_num_by_file = {
            item.get("nombre_archivo"): item.get("numero_anexo", idx)
            for idx, item in enumerate(dc.get("catalogo_pruebas_y_anexos") or [], start=1)
        }
        if eventos_c11:
            for ev in eventos_c11:
                doc_name = ev.get("documento_respaldo", "")
                num_anx = anexo_num_by_file.get(doc_name)
                ref_anx = f"Anexo {num_anx} ({doc_name})" if num_anx else doc_name
                hora_txt = f" a las {ev['hora']}" if ev.get("hora") else ""
                hechos_list.append(
                    f"[{ev.get('fecha_exacta', '')}{hora_txt}] {ev.get('hecho_verificado', '')} (Respaldo: {ref_anx})."
                )
        elif docs_rows:
            hechos_list.append(
                "Hechos documentados en expediente: "
                + "; ".join(f"{d['nombre_archivo']} ({d['resumen_probatorio']})" for d in docs_rows)
            )
        if contrad_lines:
            hechos_list.extend(contrad_lines)

        tipo = tpl.tipo_escrito

        if tipo == "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP":
            encabezado = (
                f"SEÑOR/A JUEZ/A DE LA {unidad_judicial.upper()}"
                if unidad_judicial
                else f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL DE CONTRAVENCIONES DE TRÁNSITO DEL CANTÓN {canton.upper()}"
            )
            referencia = f"IMPUGNACIÓN DE BOLETA DE CITACIÓN N.° {boleta} (ART. 644 COIP)"
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía N.° {cedula_actor}, "
                f"domiciliado en {domicilio_actor}, con correo electrónico {correo_actor}, ante su Autoridad comparezco "
                "y presento formal IMPUGNACIÓN DE CONTRAVENCION DE TRÁNSITO al tenor del Art. 644 del Código Orgánico Integral Penal (COIP):"
            )
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="COMPARECENCIA Y GENERALES DE LEY DEL IMPUGNANTE",
                    parrafos=[f"Compareciente: {nombre_actor}, C.C. {cedula_actor}, domicilio {domicilio_actor}, correo {correo_actor}."],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="IDENTIFICACIÓN DE LA BOLETA Y OPORTUNIDAD DENTRO DEL TÉRMINO DE 3 DÍAS (ART. 644 COIP)",
                    parrafos=[
                        f"Impugno la Boleta de Citación N.° {boleta}, emitida en fecha {fecha_boleta} ({fechas_clave or '[COMPLETAR: HORA EXACTA DE NOTIFICACIÓN]'}), "
                        "encontrándome dentro del término perentorio de tres (3) días hábiles previsto en el Art. 644 del COIP."
                    ],
                ),
                PleadingSection(
                    numero_romano="III",
                    titulo="RELATO FÁCTICO Y CONTRADICCIONES DEL PARTE POLICIAL / BOLETA",
                    parrafos=["Los hechos reales ocurridos y las contradicciones verificadas son los siguientes:"],
                    items_numerados=hechos_list,
                ),
                PleadingSection(
                    numero_romano="IV",
                    titulo="FUNDAMENTACIÓN JURÍDICA: ATIPICIDAD, LEGALIDAD ESTRICTA, PRESUNCIÓN DE INOCENCIA Y JURISPRUDENCIA CCE",
                    parrafos=[
                        f"Problema jurídico central: {problema_juridico}",
                        estrategia.get("bloque_accionado", {}).get("defensa_de_fondo", "")
                        or "Se alega atipicidad estricta (Art. 25 COIP, Art. 76.3 CRE) y presunción de inocencia (Art. 76.2 CRE, Arts. 5.3 y 5.4 COIP).",
                        *fortalezas_c11[:3],
                        *norm_lines,
                        *jur_lines,
                        *ref_lines,
                    ],
                ),
                PleadingSection(
                    numero_romano="V",
                    titulo="ANUNCIO PROBATORIO PARA AUDIENCIA ÚNICA",
                    parrafos=["Al amparo de los Arts. 453, 455, 501, 502 y 644 del COIP anuncio los siguientes medios de prueba:"],
                    items_numerados=[
                        *(annexes if docs_rows else ["Copia de boleta de citación y parte policial informativo."]),
                        *hoja_c11[:3],
                        "Testimonio presencial del pasajero entrevistado por el agente en el operativo ([COMPLETAR: NOMBRE Y CÉDULA DEL TESTIGO]).",
                        "Exhibición e incorporación de comprobantes directos de combustible/peaje y personería jurídica de la fundación.",
                    ],
                ),
            ]
            peticiones = [
                f"Se señale día y hora para la audiencia única oral y contradictoria conforme al Art. 644 del COIP.",
                f"En sentencia se ratifique mi estado constitucional de inocencia (Art. 76.2 CRE) por atipicidad (Art. 25 COIP y Art. 57 LOTTTSV), dejando sin efecto la boleta N.° {boleta}, la multa y reducción de puntos.",
                "Se disponga el levantamiento inmediato de la retención vehicular y se gire el correspondiente oficio de devolución al Centro de Retención Vehicular sin cobro de valores derivados de una retención improcedente (Sentencia CCE 106-20-IN/24).",
            ]

        elif tipo == "DENUNCIA_FISCALIA_COIP":
            encabezado = (
                f"SEÑOR/A FISCAL DE LA {unidad_judicial.upper()}"
                if unidad_judicial
                else f"SEÑOR/A FISCAL PROVINCIAL / FISCAL DE TURNO DE LA FISCALÍA GENERAL DEL ESTADO DEL CANTÓN {canton.upper()}"
            )
            referencia = "DENUNCIA PENAL FORMAL (ARTS. 421 Y 430 COIP)"
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía N.° {cedula_actor}, "
                f"domiciliado en {domicilio_actor}, correo {correo_actor}, comparezco y presento formal DENUNCIA PENAL "
                "conforme a los Arts. 421 y 430 del Código Orgánico Integral Penal (COIP):"
            )
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="GENERALES DE LEY DEL DENUNCIANTE (ART. 430 COIP)",
                    parrafos=[f"Denunciante: {nombre_actor}, C.C. {cedula_actor}, domicilio {domicilio_actor}."],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="RELACIÓN CIRCUNSTANCIADA, CLARA Y PRECISA DE LA PRESUNTA INFRACCIÓN",
                    parrafos=[f"Fecha y lugar de los hechos: {fechas_clave or '[COMPLETAR: FECHA Y HORA EXACTA]'}, cantón {canton}."],
                    items_numerados=hechos_list,
                ),
                PleadingSection(
                    numero_romano="III",
                    titulo="IDENTIFICACIÓN DE PRESUNTOS AUTORES, CÓMPLICES O PERSONAS INDETERMINADAS",
                    parrafos=[f"Se dirige la denuncia en contra de {nombre_contraparte}, C.C./RUC {cedula_contraparte}, domicilio/ubicación {citacion_contraparte}, y demás personas que resultaren responsables en la investigación."],
                ),
                PleadingSection(
                    numero_romano="IV",
                    titulo="ADECUACIÓN TÍPICA PRELIMINAR EN EL COIP Y DERECHOS VULNERADOS",
                    parrafos=[f"Problema jurídico / tipicidad preliminar: {problema_juridico}", *fortalezas_c11[:3], *norm_lines, *jur_lines],
                ),
                PleadingSection(
                    numero_romano="V",
                    titulo="ELEMENTOS DE CONVICCIÓN E INDICIOS DOCUMENTALES",
                    parrafos=["Adjunto como elementos iniciales de convicción los siguientes documentos e indicios:"],
                    items_numerados=annexes,
                ),
            ]
            peticiones = [
                "Se reconozca firma y rúbrica de la presente denuncia (Art. 430 COIP) y se dé inicio a la Investigación Previa (Art. 580 COIP).",
                "Se recepte la versión libre y sin juramento del denunciante y de los testigos presenciales ([COMPLETAR: NOMBRES Y CÉDULAS DE TESTIGOS]).",
                "Se practiquen pericias técnicas (criminalística / informática forense / médico-legal según corresponda), reconocimiento del lugar de los hechos y preservación urgente de evidencias y cámaras.",
                "Se giren los oficios pertinentes a las entidades públicas y privadas correspondientes.",
            ]

        elif tipo == "DEMANDA_COGEP":
            encabezado = (
                f"SEÑOR/A JUEZ/A DE LA {unidad_judicial.upper()}"
                if unidad_judicial
                else f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {canton.upper()}"
            )
            referencia = f"DEMANDA — {matter_nombre.upper()}"
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía / RUC N.° {cedula_actor}, "
                f"de estado civil {estado_civil}, de profesión/ocupación {profesion}, "
                f"domiciliado en {domicilio_actor}, con correo electrónico {correo_actor}, comparezco y presento "
                "formal DEMANDA cumpliendo todos los requisitos del Art. 142 del Código Orgánico General de Procesos (COGEP):"
            )
            edad_txt = f", edad/nacimiento {edad_nac}" if edad_nac else ""
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="DESIGNACIÓN DE LA O DEL JUZGADOR (ART. 142.1 COGEP)",
                    parrafos=[encabezado],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="GENERALES DE LEY DEL ACTOR Y DOMICILIO JUDICIAL / ELECTRÓNICO (ART. 142.2 Y 142.3 COGEP)",
                    parrafos=[f"Actor: {nombre_actor}, C.C./RUC {cedula_actor}, estado civil {estado_civil}{edad_txt}, profesión/ocupación {profesion}, domicilio {domicilio_actor}, correo {correo_actor}, casillero {casillero}."],
                ),
                PleadingSection(
                    numero_romano="III",
                    titulo="IDENTIFICACIÓN Y LUGAR DE CITACIÓN DEL DEMANDADO (ART. 142.4 COGEP)",
                    parrafos=[f"Demandado: {nombre_contraparte}, C.C./RUC {cedula_contraparte}, a quien se citará en {citacion_contraparte}."],
                ),
                PleadingSection(
                    numero_romano="IV",
                    titulo="NARRACIÓN DETALLADA, PORMENORIZADA, CLASIFICADA Y NUMERADA DE LOS HECHOS (ART. 142.5 COGEP)",
                    parrafos=["Los fundamentos fácticos clasificados cronológicamente son:"],
                    items_numerados=hechos_list,
                ),
                PleadingSection(
                    numero_romano="V",
                    titulo="FUNDAMENTOS DE DERECHO Y JURISPRUDENCIA VERIFICADA (ART. 142.6 COGEP)",
                    parrafos=[f"Análisis jurídico: {problema_juridico}", *fortalezas_c11[:3], *norm_lines, *jur_lines, *ref_lines],
                ),
                PleadingSection(
                    numero_romano="VI",
                    titulo="ANUNCIO DE LOS MEDIOS DE PRUEBA (ART. 142.7 Y 142.8 COGEP)",
                    parrafos=["Con fundamento en los Arts. 142.7, 159, 160 y 193-207 del COGEP anuncio con utilidad, pertinencia y conducencia:"],
                    items_numerados=[
                        *annexes,
                        "Prueba Testimonial: Declaración de [COMPLETAR: NOMBRES Y CÉDULAS DE TESTIGOS], quienes declararán sobre los hechos controvertidos.",
                        "Prueba Pericial / Acceso Judicial: [COMPLETAR: SOLICITUD DE PERICIA O EXHIBICIÓN SI APLICA].",
                    ],
                ),
                PleadingSection(
                    numero_romano="VII",
                    titulo="PRETENSIÓN CLARA Y PRECISA (ART. 142.9 COGEP)",
                    parrafos=[
                        estrategia.get("bloque_accionante", {}).get("pretension_tecnica", "")
                        or "Solicito que en sentencia se acepte íntegramente la demanda disponiendo el cumplimiento de la obligación y costas procesales."
                    ],
                ),
                PleadingSection(
                    numero_romano="VIII",
                    titulo="CUANTÍA DEL PROCESO (ART. 142.10 COGEP)",
                    parrafos=[f"La cuantía del proceso se fija en {cuantia} (Art. 144 COGEP)."],
                ),
                PleadingSection(
                    numero_romano="IX",
                    titulo="ESPECIFICACIÓN DEL PROCEDIMIENTO (ART. 142.11 COGEP)",
                    parrafos=[f"El trámite que corresponde es el procedimiento aplicable en {matter_nombre} conforme al COGEP."],
                ),
            ]
            peticiones = [
                "Se califique la presente demanda por reunir los requisitos del Art. 142 COGEP y se ordene la citación al demandado.",
                "Se tengan por anunciados y admitidos los medios probatorios detallados.",
                "En sentencia se declare con lugar la pretensión principal más intereses, costas y honorarios profesionales.",
            ]

        else:
            # Plantilla adaptada para CONTESTACION_DEMANDA_COGEP, ACCION_DE_PROTECCION_LOGJCC, ESCRITO_FISCALIA_IMPULSO_O_DEFENSA, ESCRITO_UNIDAD_JUDICIAL_TRAMITE
            encabezado = (
                f"SEÑOR/A JUEZ/A DE LA {unidad_judicial.upper()}"
                if unidad_judicial and "FISCALIA" not in tipo
                else tpl.encabezado_tipo.format(CANTON=canton.upper(), SATJE=satje, NDD=ndd)
            )
            referencia = (
                f"NOTICIA DEL DELITO N.° {ndd}"
                if "FISCALIA" in tipo
                else ("" if tipo == "ACCION_DE_PROTECCION_LOGJCC" else f"CAUSA N.° {satje}")
            )
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía N.° {cedula_actor}, "
                f"de estado civil {estado_civil}, profesión/ocupación {profesion}, "
                f"domiciliado en {domicilio_actor}, comparezco ante su Autoridad y expongo:"
            )
            secciones = []
            for idx, sec_title in enumerate(tpl.secciones_obligatorias[:-1], start=1):
                roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"][idx - 1]
                sec_parrafos = [f"En cumplimiento de {sec_title}:"]
                sec_items: List[str] = []
                if "COMPARECENCIA" in sec_title or "GENERALES" in sec_title:
                    sec_parrafos = [
                        f"Compareciente: {nombre_actor}, C.C./RUC {cedula_actor}, estado civil {estado_civil}, "
                        f"profesión {profesion}, domicilio {domicilio_actor}, correo {correo_actor}."
                    ]
                elif "HECHO" in sec_title or "ANTECEDENTES" in sec_title or "ACTO" in sec_title or "PRONUNCIAMIENTO" in sec_title:
                    sec_items = hechos_list
                elif "FUNDAMENT" in sec_title or "DERECHOS" in sec_title or "DEFENSA" in sec_title:
                    sec_parrafos.extend([problema_juridico, *fortalezas_c11[:3], *norm_lines, *jur_lines, *ref_lines])
                elif "JURAMENTO" in sec_title:
                    sec_parrafos = [
                        "Al amparo del Art. 10 numeral 6 de la Ley Orgánica de Garantías Jurisdiccionales y Control Constitucional (LOGJCC), "
                        "DECLARO EXPRESAMENTE BAJO JURAMENTO que no he planteado otra garantía constitucional por los mismos actos u omisiones, "
                        "contra la misma autoridad/persona ni con la misma pretensión."
                    ]
                elif "EXCEPCIONES" in sec_title:
                    sec_items = estrategia.get("bloque_accionado", {}).get("excepciones_previas", []) or [
                        "[COMPLETAR: EXCEPCIÓN PREVIA TAXATIVA DEL ART. 153 COGEP SI APLICA]"
                    ]
                elif "PRUEBA" in sec_title:
                    sec_items = [*annexes, *hoja_c11[:3]]
                secciones.append(
                    PleadingSection(
                        numero_romano=roman,
                        titulo=sec_title,
                        parrafos=sec_parrafos,
                        items_numerados=sec_items,
                    )
                )
            peticiones = [
                f"Se atienda favorablemente lo solicitado conforme a {tpl.fundamento_procesal}.",
                *(["Instrucción adicional aplicada: " + instrucciones] if instrucciones.strip() else []),
            ]

        return GeneratedPleadingStructure(
            titulo_documento=tpl.nombre,
            encabezado_autoridad=encabezado,
            referencia_causa=referencia,
            compareciente_introduccion=intro,
            secciones=secciones,
            peticiones_concretas=peticiones,
            anexos=annexes,
            bloque_notificaciones=notifs,
            firma_compareciente=firma_comp,
            firma_abogado=firma_abg,
        )
