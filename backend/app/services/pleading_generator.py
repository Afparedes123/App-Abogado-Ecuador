import json
import re
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import (
    COIP_FORBIDDEN_COGEP_PATTERNS,
    DEROGATED_LAWS_BLACKLIST,
    FOREIGN_LAW_PATTERNS,
    get_matter_or_default,
)
from app.domain.pleading_templates import PleadingTemplate, TEMPLATES_BY_ID
from app.domain.ruling_guards import format_court_full_name, is_blacklisted_ruling
from app.schemas.pleadings import (
    DatosPartesYAbogado,
    GeneratedPleadingStructure,
    PleadingEditInstructionRequest,
    PleadingGenerateRequest,
    PleadingSection,
)
from app.schemas.strategy import VerifiedLegalResearchBundle, VulnerabilidadYBlindaje
from app.services.document_processor import (
    HEAVY_DOC_CHUNK_THRESHOLD,
    build_preservative_legal_digest,
)
from app.services.gemini_client import generate_structured_with_gemini
from app.services.statute_guard import (
    format_statute_anchors_for_prompt,
    sanitize_or_annotate_misattributions,
)
from app.services.strategy_engine import (
    _allowed_ruling_code_set,
    _bundle_has_ruling,
    _extract_bundle_reforms_2025_2026,
    audit_and_redact_text_block,
)


PLACEHOLDER_REGEX = re.compile(r"\[COMPLETAR:[^\]]+\]")
_MISSING_SENTINEL_RE = re.compile(r"^(?:n/?d|s/?n|n/?a|no\s+consta|desconocid[oa]|por\s+precisar)$", re.IGNORECASE)


def _clean_non_empty(val: Optional[str]) -> str:
    txt = (val or "").strip()
    if not txt or _MISSING_SENTINEL_RE.match(txt):
        return ""
    return txt


def _build_expediente_document_excerpts(docs_rows: List[dict], *, total_budget: int = 42000) -> str:
    if not docs_rows:
        return "Sin documentos adjuntos en la Bóveda Documental."
    per_doc_budget = max(3500, min(14000, total_budget // max(1, len(docs_rows))))
    blocks: List[str] = []
    for idx, d in enumerate(docs_rows, start=1):
        raw_txt = (d.get("texto_extraido") or "").strip()
        if not raw_txt:
            digest = "(Sin texto plano extraído)"
        elif len(raw_txt) <= per_doc_budget:
            digest = raw_txt
        else:
            digest = build_preservative_legal_digest(
                raw_txt,
                threshold=min(HEAVY_DOC_CHUNK_THRESHOLD, per_doc_budget),
                budget=per_doc_budget,
            )
        blocks.append(
            f"=== DOCUMENTO DEL EXPEDIENTE {idx}: {d.get('nombre_archivo', '')} "
            f"[Origen: {d.get('origen', 'PROPIO')} | Categoría: {d.get('categoria_documental', 'OTRO')}] ===\n"
            f"- Nota del abogado: {d.get('nota_abogado') or 'Ninguna'}\n"
            f"- Resumen probatorio: {d.get('resumen_probatorio') or 'N/A'}\n"
            f"- Entidades clave: {json.dumps(d.get('entidades_extraidas') or {}, ensure_ascii=False)}\n"
            f"- Contenido literal preservado ({len(raw_txt)} chars originales):\n{digest}"
        )
    return "\n\n".join(blocks)


class _PleadingDevilsAdvocateOutput(BaseModel):
    vulnerabilidades_y_blindaje: List[VulnerabilidadYBlindaje] = Field(default_factory=list, min_length=1)
    elementos_formales_omitidos: List[str] = Field(default_factory=list)
    clausula_subsanacion_sugerida: str = Field(default="")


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
    *,
    bundle: Optional[VerifiedLegalResearchBundle] = None,
    placeholders_evitados: Optional[List[str]] = None,
    reformas_aplicadas: Optional[List[str]] = None,
    sentencias_bloqueadas: Optional[List[str]] = None,
    sentencias_verificadas: Optional[List[str]] = None,
) -> Dict[str, Any]:
    derogadas: List[str] = []
    extranjeras: List[str] = []
    violaciones_regimen: List[str] = []
    bloqueadas_rulings: List[str] = list(sentencias_bloqueadas or [])
    verificadas_rulings: List[str] = list(sentencias_verificadas or [])

    is_coip_escrito = tipo_escrito in (
        "DENUNCIA_FISCALIA_COIP",
        "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
        "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
    ) or regimen_procesal == "COIP"
    effective_regime = (
        "COIP"
        if is_coip_escrito
        else ("LOGJCC_CRE" if tipo_escrito == "ACCION_DE_PROTECCION_LOGJCC" else regimen_procesal)
    )

    allowed_codes = _allowed_ruling_code_set(bundle) if bundle is not None else set()
    audit_and_redact_text_block(
        markdown_text or "",
        allowed_codes=allowed_codes,
        regimen_procesal=effective_regime,
        blocked_derogated=derogadas,
        blocked_foreign=extranjeras,
        blocked_rulings=bloqueadas_rulings if bundle is not None else [],
        verified_rulings_used=verificadas_rulings,
        regime_violations=violaciones_regimen,
        redact_unverified_rulings=False,
    )

    for m_chk in re.finditer(r"(2120-19-(?:ep|jp)(?:/\d{2})?|1617-16-ep(?:/\d{2})?|2006-18-ep(?:/\d{2})?)", markdown_text or "", re.IGNORECASE):
        tok = m_chk.group(1)
        blk, _ = is_blacklisted_ruling(tok, markdown_text or "")
        if blk and tok not in bloqueadas_rulings and "Cita corregida" not in (markdown_text or ""):
            bloqueadas_rulings.append(tok)

    low = (markdown_text or "").lower()
    if is_coip_escrito:
        for pat in COIP_FORBIDDEN_COGEP_PATTERNS:
            if pat.lower() in low and pat not in violaciones_regimen:
                violaciones_regimen.append(pat)

    return {
        "cumple_ecuador_exclusivo": (
            not derogadas
            and not extranjeras
            and not violaciones_regimen
            and not bloqueadas_rulings
        ),
        "regimen_procesal": effective_regime,
        "normas_derogadas_bloqueadas": derogadas,
        "normas_extranjeras_bloqueadas": extranjeras,
        "sentencias_no_verificadas_bloqueadas": bloqueadas_rulings,
        "sentencias_citadas_verificadas": verificadas_rulings,
        "violaciones_regimen_procesal": violaciones_regimen,
        "reformas_y_modulaciones_vigentes_aplicadas": list(reformas_aplicadas or []),
        "placeholders_evitados_por_dossier": list(placeholders_evitados or []),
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


def _is_defensive_context(postura: str, tipo_escrito: str) -> bool:
    return tipo_escrito in (
        "CONTESTACION_DEMANDA_COGEP",
        "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
    ) or postura == "ACCIONADO"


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
        from app.domain.pleading_templates import resolve_effective_pleading_type

        effective_tipo = resolve_effective_pleading_type(
            request.tipo_escrito,
            request.instrucciones_adicionales,
            materia_id=matter.id,
        )
        tpl = TEMPLATES_BY_ID[effective_tipo]
        raw_datos = request.datos_partes_y_abogado or DatosPartesYAbogado()
        verified_entities = _collect_verified_entities(docs_rows)
        is_defensive = _is_defensive_context(postura, effective_tipo)
        datos, extra_dossier = self._resolve_datos_from_dossier(
            raw_datos=raw_datos,
            dossier_consolidado=dossier_consolidado,
            verified_entities=verified_entities,
            postura=postura,
            tipo_escrito=effective_tipo,
            relato_hechos=relato_hechos,
            instrucciones=request.instrucciones_adicionales,
            docs_rows=docs_rows,
        )
        annexes = self._build_enriched_annexes(docs_rows, dossier_consolidado)

        if self.settings.use_live_llm:
            struct, model_used = await self._call_gemini_pleading(
                matter_id=matter.id,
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

        if (
            effective_tipo not in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA")
            and (
                not struct.anexos
                or (annexes and not any("[COMPLETAR:" in a for a in annexes) and len(struct.anexos) < len(annexes))
            )
        ):
            struct.anexos = annexes

        # 1. Módulo "Abogado del Diablo": auditar requisitos formales (Art. 142/151 COGEP, Art. 10 LOGJCC, Art. 6 LOPGE, Art. 430/644 COIP) y subsanar omisiones
        struct, vulns_list, auto_fixes = await self.devils_advocate_audit(
            struct=struct,
            tpl=tpl,
            matter_id=matter.id,
            regimen_procesal=matter.regimen_procesal,
            canton=extra_dossier.get("canton") or canton,
            relato_hechos=relato_hechos,
            bundle=bundle,
            dossier_consolidado=dossier_consolidado,
            telemetry=telemetry,
        )

        # 2. Regla anti-placeholder innecesario: reemplazar cualquier [COMPLETAR: ...] cuyo dato ya conste en Capa 11 o adjuntos
        struct, placeholders_evitados = self._sanitize_unnecessary_placeholders(
            struct,
            datos,
            extra_dossier,
            fechas_clave=fechas_clave,
            canton=extra_dossier.get("canton") or canton,
            is_defensive=is_defensive,
            annexes=annexes,
        )

        # 3. Auditoría de coherencia interna (sentencias verificadas, reformas 2025/2026 y separación COIP/COGEP)
        struct, reformas_aplicadas, sent_bloqueadas, sent_verificadas = self._sanitize_pleading_coherence(
            struct=struct,
            bundle=bundle,
            tipo_escrito=effective_tipo,
            regimen_procesal=matter.regimen_procesal,
        )

        struct.vulnerabilidades_y_blindaje = vulns_list
        struct.auto_correcciones_abogado_diablo = auto_fixes

        markdown = structure_to_markdown(struct)
        placeholders = extract_placeholders(markdown)
        compliance = _audit_pleading_compliance(
            markdown,
            tipo_escrito=effective_tipo,
            regimen_procesal=matter.regimen_procesal,
            bundle=bundle,
            placeholders_evitados=placeholders_evitados,
            reformas_aplicadas=reformas_aplicadas,
            sentencias_bloqueadas=sent_bloqueadas,
            sentencias_verificadas=sent_verificadas,
        )
        compliance["vulnerabilidades_y_blindaje"] = vulns_list
        compliance["auto_correcciones_abogado_diablo"] = auto_fixes
        return struct, markdown, placeholders, compliance, model_used

    async def modify_pleading(
        self,
        *,
        current_struct: GeneratedPleadingStructure,
        current_markdown: str,
        tipo_escrito: str,
        materia_id: str,
        canton: str,
        postura: str,
        fechas_clave: str,
        relato_hechos: str = "",
        bundle: VerifiedLegalResearchBundle,
        docs_rows: List[dict],
        dossier_consolidado: Optional[Dict[str, Any]],
        request: PleadingEditInstructionRequest,
        telemetry: CaseTelemetry,
    ) -> Tuple[GeneratedPleadingStructure, str, List[str], Dict[str, Any], str]:
        """Aplica órdenes directas (aumentar, quitar o corregir) sobre cualquier escrito ya generado."""
        matter = get_matter_or_default(materia_id)
        tpl = TEMPLATES_BY_ID[tipo_escrito]
        verified_entities = _collect_verified_entities(docs_rows)
        is_defensive = _is_defensive_context(postura, tipo_escrito)
        datos, extra_dossier = self._resolve_datos_from_dossier(
            raw_datos=DatosPartesYAbogado(),
            dossier_consolidado=dossier_consolidado,
            verified_entities=verified_entities,
            postura=postura,
            tipo_escrito=tipo_escrito,
            relato_hechos=relato_hechos,
            instrucciones=request.instruccion,
            docs_rows=docs_rows,
        )
        annexes = self._build_enriched_annexes(docs_rows, dossier_consolidado)
        base_md = (request.contenido_actual_markdown or current_markdown or structure_to_markdown(current_struct)).strip()

        if self.settings.use_live_llm:
            docs_excerpts = _build_expediente_document_excerpts(docs_rows, total_budget=20000)
            anchors_block = format_statute_anchors_for_prompt(
                f"{matter.nombre} {tpl.nombre} {request.instruccion} {relato_hechos[:600]}", matter.id
            )
            norms_verif = [n.model_dump() for n in bundle.normativa_verificada]
            rulings_verif = (
                [p.model_dump() for p in getattr(bundle, "precedentes_verificados", [])]
                if getattr(bundle, "precedentes_verificados", [])
                else [r.model_dump() for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)]
            )
            sys_edit = (
                "Eres un Abogado Litigante Senior del Ecuador experto en edición quirúrgica y fortalecimiento procesal de escritos. "
                "Recibes un escrito procesal existente y una instrucción directa del abogado para AUMENTAR, QUITAR o CORREGIR información. "
                "REGLAS ESTRICTAS:\n"
                "1. Cumple EXACTAMENTE la orden dada (aumentar con rigor técnico y fáctico lo pedido, suprimir lo indicado o corregir los datos/argumentos señalados).\n"
                "2. MANTÉN INTACTO el resto del escrito que no deba cambiarse (encabezado, estructura, hechos no modificados, pruebas, citas y firma).\n"
                "3. PROHIBIDO usar 'N/D', inventar datos o devolver [COMPLETAR: ...] para datos que SÍ consten en el escrito, en los documentos adjuntos, en el relato o en `datos` / `dossier_consolidado`.\n"
                "4. Respeta rigor exacto del régimen procesal "
                f"({matter.regimen_procesal}): {' | '.join(matter.prohibiciones_regimen)}. "
                "Jamás cambies la naturaleza de un artículo (ej. Art. 332 COGEP = Procedimiento Sumario) ni cites sentencias no verificadas."
            )
            prompt_edit = f"""
TIPO DE ESCRITO: {tpl.tipo_escrito} ({tpl.nombre}) | MODO DE EDICIÓN: {request.modo_edicion}
ORDEN DEL ABOGADO A EJECUTAR:
"{request.instruccion}"

ESCRITO ACTUAL EN TEXTO / MARKDOWN:
{base_md[:18000]}

ESTRUCTURA JSON PREVIA DEL ESCRITO:
{current_struct.model_dump_json()[:8000]}

DATOS VERIFICADOS DEL EXPEDIENTE (RESPETAR Y AUTO-LLENAR):
- Datos resueltos: {json.dumps(datos.model_dump(), ensure_ascii=False)}
- Datos adicionales: {json.dumps(extra_dossier, ensure_ascii=False)}
- Relato base del cliente: {relato_hechos[:3500] or 'Ver escrito'}
- Anexos: {json.dumps(annexes, ensure_ascii=False)}
- Documentos adjuntos del expediente:
{docs_excerpts}
{anchors_block}
- Normativa verificada: {json.dumps(norms_verif, ensure_ascii=False)[:3500]}
- Jurisprudencia verificada: {json.dumps(rulings_verif, ensure_ascii=False)[:4500]}

Devuelve ÚNICAMENTE JSON válido conforme al esquema `GeneratedPleadingStructure` con la orden aplicada.
"""
            struct, model_used = await generate_structured_with_gemini(
                stage="capa_9_edicion_escrito",
                system_instruction=sys_edit,
                prompt=prompt_edit,
                schema_cls=GeneratedPleadingStructure,
                preferred_model=getattr(self.settings, "GEMINI_PRIMARY_MODEL", None) or self.settings.GEMINI_MODEL_REASONING,
                telemetry=telemetry,
                thinking_level=getattr(self.settings, "GEMINI_THINKING_LEVEL", "high"),
                deep_reasoning=True,
                timeout_seconds=max(getattr(self.settings, "GEMINI_TIMEOUT_SECONDS", 90.0), 90.0),
                max_output_tokens=getattr(self.settings, "GEMINI_MAX_OUTPUT_TOKENS", 65536),
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
        else:
            effective_struct = self._sync_manual_markdown_into_struct(current_struct, base_md)
            struct = self._deterministic_modify_structure(
                current_struct=effective_struct,
                instruccion=request.instruccion,
                modo_edicion=request.modo_edicion,
            )
            model_used = "deterministic_fallback"
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = model_used

        struct, placeholders_evitados = self._sanitize_unnecessary_placeholders(
            struct,
            datos,
            extra_dossier,
            fechas_clave=fechas_clave,
            canton=extra_dossier.get("canton") or canton,
            is_defensive=is_defensive,
            annexes=annexes,
        )
        struct, reformas_aplicadas, sent_bloqueadas, sent_verificadas = self._sanitize_pleading_coherence(
            struct=struct,
            bundle=bundle,
            tipo_escrito=tipo_escrito,
            regimen_procesal=matter.regimen_procesal,
        )
        struct.vulnerabilidades_y_blindaje = current_struct.vulnerabilidades_y_blindaje
        prev_fixes = list(current_struct.auto_correcciones_abogado_diablo or [])
        edit_note = f"Edición aplicada ({request.modo_edicion}): {request.instruccion.strip()[:140]}"
        if edit_note not in prev_fixes:
            prev_fixes.append(edit_note)
        struct.auto_correcciones_abogado_diablo = prev_fixes

        markdown = structure_to_markdown(struct)
        placeholders = extract_placeholders(markdown)
        compliance = _audit_pleading_compliance(
            markdown,
            tipo_escrito=tipo_escrito,
            regimen_procesal=matter.regimen_procesal,
            bundle=bundle,
            placeholders_evitados=placeholders_evitados,
            reformas_aplicadas=reformas_aplicadas,
            sentencias_bloqueadas=sent_bloqueadas,
            sentencias_verificadas=sent_verificadas,
        )
        compliance["vulnerabilidades_y_blindaje"] = struct.vulnerabilidades_y_blindaje
        compliance["auto_correcciones_abogado_diablo"] = struct.auto_correcciones_abogado_diablo
        return struct, markdown, placeholders, compliance, model_used

    def _sync_manual_markdown_into_struct(
        self,
        current_struct: GeneratedPleadingStructure,
        base_md: str,
    ) -> GeneratedPleadingStructure:
        """Conserva ediciones manuales hechas en el editor Markdown antes de ejecutar una orden determinista."""
        synced = current_struct.model_copy(deep=True)
        saved_md = structure_to_markdown(current_struct).strip()
        candidate_md = (base_md or "").strip()
        if not candidate_md or candidate_md == saved_md:
            return synced

        saved_lines_set = {ln.strip() for ln in saved_md.splitlines() if ln.strip()}
        new_manual_lines = [
            ln.strip()
            for ln in candidate_md.splitlines()
            if ln.strip()
            and ln.strip() not in saved_lines_set
            and not ln.strip().startswith("---")
            and not ln.strip().startswith("#")
        ]
        if new_manual_lines:
            if synced.secciones:
                synced.secciones[-1].parrafos.extend(new_manual_lines)
            else:
                synced.bloque_notificaciones = (synced.bloque_notificaciones + "\n\n" + "\n".join(new_manual_lines)).strip()
        return synced

    def _deterministic_modify_structure(
        self,
        *,
        current_struct: GeneratedPleadingStructure,
        instruccion: str,
        modo_edicion: str,
    ) -> GeneratedPleadingStructure:
        updated = current_struct.model_copy(deep=True)
        instr = instruccion.strip()
        instr_low = instr.lower()

        detected_mode = modo_edicion
        if detected_mode == "AUTO":
            if any(k in instr_low for k in ("quita", "elimina", "suprime", "borra", "retira", "remueve")):
                detected_mode = "QUITAR"
            elif any(k in instr_low for k in ("corrige", "corregir", "cambia", "cambiar", "reemplaza", "modifica", "rectifica", "actualiza", "sustituye")):
                detected_mode = "CORREGIR"
            else:
                detected_mode = "AUMENTAR"

        if detected_mode == "QUITAR":
            m_clean = re.sub(
                r"^(?:quita|quitar|elimina|eliminar|suprime|suprimir|borra|borrar|retira|retirar|remueve|remover)(?:\s+(?:el|la|los|las|toda\s+referencia\s+a|mención\s+a))?\s*",
                "",
                instr,
                flags=re.IGNORECASE,
            ).strip(" .\"'«»“”")
            target_tokens = [
                tok.lower()
                for tok in re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ0-9]{4,}", m_clean)
                if tok.lower() not in {"sobre", "donde", "escrito", "seccion", "sección", "parrafo", "párrafo", "punto", "parte"}
            ]
            phrase_low = m_clean.lower()

            def _should_keep(txt: str) -> bool:
                low = txt.lower()
                if phrase_low and len(phrase_low) >= 5 and phrase_low in low:
                    return False
                if target_tokens and all(tok in low for tok in target_tokens[:3]):
                    return False
                return True

            kept_sections: List[PleadingSection] = []
            for sec in updated.secciones:
                if not _should_keep(sec.titulo):
                    continue
                sec.parrafos = [p for p in sec.parrafos if _should_keep(p)]
                sec.items_numerados = [it for it in sec.items_numerados if _should_keep(it)]
                if sec.parrafos or sec.items_numerados:
                    kept_sections.append(sec)
            if kept_sections:
                updated.secciones = kept_sections
            updated.peticiones_concretas = [p for p in updated.peticiones_concretas if _should_keep(p)] or updated.peticiones_concretas
            updated.anexos = [a for a in updated.anexos if _should_keep(a)]
            return updated

        if detected_mode == "CORREGIR":
            # Soportar patrones explícitos (imperativo o infinitivo): "cambiar/corrige X por Y"
            m_swap = re.search(
                r"(?:corrige|corregir|cambia|cambiar|reemplaza|reemplazar|rectifica|rectificar|actualiza|actualizar|sustituye|sustituir|modifica|modificar)\s+(.+?)\s+(?:por|a|con|hacia)\s+(.+?)\.?\s*$",
                instr,
                flags=re.IGNORECASE,
            )
            if m_swap:
                old_v = m_swap.group(1).strip().strip("\"'«»“”")
                new_v = m_swap.group(2).strip().strip("\"'«»“”")
                if old_v and len(old_v) >= 2:
                    rx = re.compile(re.escape(old_v), re.IGNORECASE)
                    joined_preview = structure_to_markdown(updated)
                    if not rx.search(joined_preview):
                        stripped_old = re.sub(
                            r"^(?:el|la|los|las|dato|fecha|monto|valor|nombre|correo|cédula|cedula)\s+",
                            "",
                            old_v,
                            flags=re.IGNORECASE,
                        ).strip("\"'«»“” ")
                        if stripped_old and len(stripped_old) >= 2:
                            rx = re.compile(re.escape(stripped_old), re.IGNORECASE)
                    updated.titulo_documento = rx.sub(new_v, updated.titulo_documento)
                    updated.encabezado_autoridad = rx.sub(new_v, updated.encabezado_autoridad)
                    updated.referencia_causa = rx.sub(new_v, updated.referencia_causa)
                    updated.compareciente_introduccion = rx.sub(new_v, updated.compareciente_introduccion)
                    updated.bloque_notificaciones = rx.sub(new_v, updated.bloque_notificaciones)
                    for sec in updated.secciones:
                        sec.parrafos = [rx.sub(new_v, p) for p in sec.parrafos]
                        sec.items_numerados = [rx.sub(new_v, it) for it in sec.items_numerados]
                    updated.peticiones_concretas = [rx.sub(new_v, p) for p in updated.peticiones_concretas]
                    updated.anexos = [rx.sub(new_v, a) for a in updated.anexos]
                    return updated

            # Si no tiene sintaxis A->B, incorpora nota de rectificación en la sección pertinente
            target_sec = next(
                (s for s in updated.secciones if any(w in s.titulo.upper() for w in ("HECHO", "FUNDAMENT", "COMPARECENCIA"))),
                updated.secciones[0],
            )
            target_sec.parrafos.append(f"Rectificación expresa: {instr}")
            return updated

        # Modo AUMENTAR
        clean_add = re.sub(
            r"^(?:aumenta|aumentar|agrega|agregar|añade|añadir|incorpora|incorporar|incluye|incluir|adiciona|adicionar)(?:\s+(?:que|un|una|el|la|lo\s+siguiente))?\s*:?\s*",
            "",
            instr,
            flags=re.IGNORECASE,
        ).strip() or instr

        if any(k in instr_low for k in ("peticion", "petición", "solicito", "pretension", "pretensión")):
            updated.peticiones_concretas.append(clean_add)
        elif any(k in instr_low for k in ("anexo", "prueba", "documento", "testigo", "pericia")):
            target_sec = next(
                (s for s in updated.secciones if "PRUEBA" in s.titulo.upper() or "CONVICCI" in s.titulo.upper()),
                updated.secciones[-1],
            )
            target_sec.items_numerados.append(clean_add)
        elif any(k in instr_low for k in ("excepcion", "excepción", "nulidad", "caducidad", "prescripcion", "prescripción")):
            target_sec = next(
                (s for s in updated.secciones if "EXCEPCION" in s.titulo.upper() or "FUNDAMENT" in s.titulo.upper() or "DEFENSA" in s.titulo.upper()),
                updated.secciones[-1],
            )
            target_sec.items_numerados.append(clean_add)
        else:
            target_sec = next(
                (s for s in updated.secciones if "FUNDAMENT" in s.titulo.upper() or "DEFENSA" in s.titulo.upper() or "DERECHO" in s.titulo.upper()),
                updated.secciones[-1],
            )
            target_sec.parrafos.append(clean_add)
        return updated

    def _resolve_datos_from_dossier(
        self,
        *,
        raw_datos: DatosPartesYAbogado,
        dossier_consolidado: Optional[Dict[str, Any]],
        verified_entities: Dict[str, List[str]],
        postura: str,
        tipo_escrito: str,
        relato_hechos: str = "",
        instrucciones: str = "",
        docs_rows: Optional[List[dict]] = None,
    ) -> Tuple[DatosPartesYAbogado, Dict[str, str]]:
        dc = dossier_consolidado or {}
        actor = dc.get("datos_accionante_o_actor") or {}
        demandado = dc.get("datos_accionado_o_demandado") or {}
        proceso = dc.get("datos_proceso") or {}

        def _has_personal_data(src: Dict[str, Any]) -> bool:
            return any(
                isinstance(src.get(k), str) and bool(_clean_non_empty(src.get(k)))
                for k in (
                    "nombres_completos",
                    "cedula_o_ruc",
                    "correo_electronico",
                    "direccion_domicilio",
                    "lugar_citacion_o_notificacion",
                )
            )

        def _non_empty_count(src: Dict[str, Any]) -> int:
            return sum(
                1
                for v in src.values()
                if isinstance(v, str) and bool(_clean_non_empty(v))
            )

        def _looks_like_public_transit_entity(src: Dict[str, Any]) -> bool:
            name = _clean_non_empty(src.get("nombres_completos")).upper()
            return any(
                tok in name
                for tok in ("AMT", "CTE", "AGENTE", "POLICIA", "POLICÍA", "TRANSITO", "TRÁNSITO", "MUNICIPIO", "GAD")
            )

        is_defensive_pleading = _is_defensive_context(postura, tipo_escrito)
        has_demandado = _has_personal_data(demandado)
        has_actor = _has_personal_data(actor)

        # En contestaciones/defensas bilaterales (CONTESTACION_DEMANDA_COGEP, defensa penal/civil),
        # el compareciente ES el demandado/accionado y la contraparte ES el actor/accionante.
        # En IMPUGNACION_CONTRAVENCION_TRANSITO_COIP la contraparte es la autoridad de tránsito y el
        # conductor impugnante puede haber sido llenado en actor o extraído en demandado (o en ambos).
        if tipo_escrito == "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP":
            actor_name = _clean_non_empty(actor.get("nombres_completos")).lower()
            demandado_name = _clean_non_empty(demandado.get("nombres_completos")).lower()
            actor_cc = _clean_non_empty(actor.get("cedula_o_ruc"))
            demandado_cc = _clean_non_empty(demandado.get("cedula_o_ruc"))
            same_driver = (
                bool(actor_cc and demandado_cc and actor_cc == demandado_cc)
                or (
                    bool(actor_name and demandado_name)
                    and (actor_name in demandado_name or demandado_name in actor_name)
                )
            )
            if same_driver or (has_actor and not _looks_like_public_transit_entity(actor) and _non_empty_count(actor) >= _non_empty_count(demandado)):
                merged_driver: Dict[str, Any] = dict(demandado)
                for k, v in actor.items():
                    cleaned_v = _clean_non_empty(v) if isinstance(v, str) else ""
                    if cleaned_v:
                        merged_driver[k] = cleaned_v
                comp_src = merged_driver
                contra_src = demandado if (not same_driver and _looks_like_public_transit_entity(demandado)) else {}
            elif has_demandado:
                comp_src = demandado
                contra_src = actor if _looks_like_public_transit_entity(actor) else {}
            else:
                comp_src = actor
                contra_src = demandado
        elif is_defensive_pleading and has_demandado:
            comp_src = demandado
            contra_src = actor
        else:
            comp_src = actor
            contra_src = demandado

        def _pick(*vals: Optional[str]) -> str:
            for v in vals:
                if isinstance(v, str):
                    clean_v = _clean_non_empty(v)
                    if clean_v:
                        return clean_v
            return ""

        def _prefer_role_if_stale(raw_val: Optional[str], dossier_role_val: Optional[str], opposite_role_val: Optional[str]) -> str:
            raw_clean = _clean_non_empty(raw_val)
            dossier_clean = _clean_non_empty(dossier_role_val)
            opposite_clean = _clean_non_empty(opposite_role_val)
            if (
                is_defensive_pleading
                and has_demandado
                and dossier_clean
                and raw_clean
                and opposite_clean
                and raw_clean.lower() == opposite_clean.lower()
                and raw_clean.lower() != dossier_clean.lower()
            ):
                # Evita que un raw_datos obsoleto/invertido del frontend sustituya al Accionado por el Actor
                return dossier_clean
            return _pick(raw_clean, dossier_clean)

        own_parts = [instrucciones or "", relato_hechos or ""]
        all_parts = [instrucciones or "", relato_hechos or ""]
        for d in docs_rows or []:
            txt_doc = d.get("texto_extraido") or ""
            if txt_doc:
                all_parts.append(txt_doc[:12000])
                if d.get("origen") == "PROPIO":
                    own_parts.append(txt_doc[:12000])
        raw_corpus = "\n".join(p for p in all_parts if p.strip())
        own_corpus = "\n".join(p for p in own_parts if p.strip())

        def _corpus_match(pattern: str, *, source: Optional[str] = None) -> str:
            text_src = raw_corpus if source is None else source
            if not text_src:
                return ""
            m = re.search(pattern, text_src, re.IGNORECASE | re.MULTILINE)
            if not m:
                return ""
            return _clean_non_empty(m.group(1).strip(" .,:;\t\r\n"))

        contra_cc = _prefer_role_if_stale(
            raw_datos.cedula_ruc_contraparte,
            contra_src.get("cedula_o_ruc"),
            comp_src.get("cedula_o_ruc"),
        )
        if contra_cc:
            contra_cc = contra_cc.replace("-", "")
        contra_correo = _pick(contra_src.get("correo_electronico"))

        fallback_satje = _corpus_match(r"(?:Juicio|Proceso|Causa|Nro\.?|SATJE)\s*(?:Nro\.?|N[°ºo.]*)?\s*:?\s*(\d{5}-\d{4}-\d{4,6})")
        fallback_unidad = _corpus_match(r"(Unidad\s+Judicial[^\n;.-]{6,180}|Fiscal[ií]a[^\n;.-]{6,180}|Tribunal\s+Distrital[^\n;.-]{6,180})")
        fallback_juez = _corpus_match(r"(?:Atn\.?\s*|Juez(?:/a)?(?:\s+Ponente)?\s*:?\s*)((?:Dr\.|Dra\.|Abg\.|Mgs\.)\s*[A-ZÁÉÍÓÚÑ][^\n;)]{4,70})")
        fallback_cuantia = _corpus_match(r"(?:Cuant[ií]a|pensi[oó]n(?:\s+alimenticia)?\s+(?:mensual\s+)?de)\s*:?\s*((?:USD|\$)\s*\$?\s*\d+(?:[.,]\d{3})*(?:[.,]\d{1,2})?)")
        fallback_domicilio = _corpus_match(
            r"(?:domiciliad[oa]\s+en\s+|Direcci[oó]n(?:\s+domiciliaria)?\s*:\s*|Domicilio\s*:\s*)([^\n.;]{8,160})"
        ) or _corpus_match(r"((?:Parroquia|Barrio|Sector)\s+[^\n;]{10,150})")
        fallback_telefono = _corpus_match(
            r"(?:Tel[eé]fono|Celular|Telf\.?|M[oó]vil)\s*:?\s*((?:\+?593|09|02|04|07)[\d\s-]{6,14})"
        ) or _corpus_match(r"\b((?:\+593[-\s]?9\d{8}|09\d{2}[-\s]?\d{3}[-\s]?\d{3}|09\d{8}))\b")
        fallback_placa = _pick(
            (verified_entities.get("placas") or [None])[0],
            _corpus_match(r"(?:placa\s*(?:N[°ºo.]*|:)?\s*|veh[ií]culo[^\n]{0,30}?)([A-Z]{2,3}[-\s]?\d{3,4})"),
        )
        # Datos del abogado patrocinador SOLO desde formulario, instrucciones, relato o documentos PROPIOS (jamás del abogado actor en demanda CONTRAPARTE)
        fallback_abg = _corpus_match(r"\bAbg\.\s+([A-ZÁÉÍÓÚÑ][A-Za-zÁÉÍÓÚÑáéíóúñ.\s]{5,65})", source=own_corpus)
        fallback_mat = _corpus_match(r"Mat(?:r[ií]cula)?\.?\s*(?:Prof(?:esional)?\.?)?\s*(?:Nro\.?|N[°ºo.]*)?\s*:?\s*(\d{2}-\d{4}-\d{1,5})", source=own_corpus)
        fallback_casillero = _corpus_match(r"casillero\s+(?:judicial\s+)?(?:electr[oó]nico\s+)?([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\d{3,8})", source=own_corpus)

        comp_cc = _pick(
            _prefer_role_if_stale(
                raw_datos.cedula_compareciente,
                comp_src.get("cedula_o_ruc"),
                contra_src.get("cedula_o_ruc"),
            ),
            (verified_entities.get("cedulas_ruc") or [None])[0],
        )
        if comp_cc:
            comp_cc = comp_cc.replace("-", "")
        if not comp_cc and raw_corpus:
            all_cc_candidates = [f"{a}{b}" for a, b in re.findall(r"\b(\d{9})-(\d)\b", raw_corpus)] + re.findall(r"\b\d{10}\b", raw_corpus)
            for cand_cc in all_cc_candidates:
                if cand_cc != contra_cc:
                    comp_cc = cand_cc
                    break

        comp_correo = _prefer_role_if_stale(
            raw_datos.correo_compareciente,
            comp_src.get("correo_electronico"),
            contra_src.get("correo_electronico"),
        )
        if not comp_correo and raw_corpus:
            for cand_em in re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw_corpus):
                if cand_em.lower() != contra_correo.lower() and cand_em.lower() != fallback_casillero.lower():
                    comp_correo = cand_em
                    break

        merged = DatosPartesYAbogado(
            nombre_compareciente=_pick(
                _prefer_role_if_stale(
                    raw_datos.nombre_compareciente,
                    comp_src.get("nombres_completos"),
                    contra_src.get("nombres_completos"),
                ),
                (verified_entities.get("personas") or [None])[0],
            ),
            cedula_compareciente=comp_cc,
            domicilio_compareciente=_pick(
                _prefer_role_if_stale(
                    raw_datos.domicilio_compareciente,
                    comp_src.get("direccion_domicilio") or comp_src.get("lugar_citacion_o_notificacion"),
                    contra_src.get("direccion_domicilio") or contra_src.get("lugar_citacion_o_notificacion"),
                ),
                comp_src.get("lugar_citacion_o_notificacion"),
                fallback_domicilio,
                (verified_entities.get("direcciones") or [None])[0],
            ),
            correo_compareciente=comp_correo,
            nombre_contraparte=_prefer_role_if_stale(
                raw_datos.nombre_contraparte,
                contra_src.get("nombres_completos"),
                comp_src.get("nombres_completos"),
            ),
            cedula_ruc_contraparte=contra_cc,
            direccion_citacion_contraparte=_pick(
                _prefer_role_if_stale(
                    raw_datos.direccion_citacion_contraparte,
                    contra_src.get("lugar_citacion_o_notificacion") or contra_src.get("direccion_domicilio"),
                    comp_src.get("lugar_citacion_o_notificacion") or comp_src.get("direccion_domicilio"),
                ),
                contra_src.get("direccion_domicilio"),
            ),
            numero_proceso_satje=_pick(
                raw_datos.numero_proceso_satje,
                proceso.get("numero_proceso_satje"),
                (verified_entities.get("numeros_juicio_satje") or [None])[0],
                fallback_satje,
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
                fallback_cuantia,
                (verified_entities.get("montos") or [None])[0],
            ),
            nombre_abogado=_pick(raw_datos.nombre_abogado, fallback_abg),
            matricula_abogado=_pick(raw_datos.matricula_abogado, fallback_mat),
            casillero_judicial=_pick(raw_datos.casillero_judicial, fallback_casillero),
            correo_abogado=_pick(raw_datos.correo_abogado, fallback_casillero if "@" in fallback_casillero else ""),
        )

        extra = {
            "estado_civil": _pick(comp_src.get("estado_civil")),
            "edad_o_fecha_nacimiento": _pick(comp_src.get("edad_o_fecha_nacimiento")),
            "profesion_ocupacion": _pick(comp_src.get("profesion_ocupacion")),
            "telefono": _pick(comp_src.get("telefono"), fallback_telefono),
            "placa_vehiculo": fallback_placa,
            "calidad_comparecencia": _pick(comp_src.get("calidad_comparecencia")),
            "correo_contraparte": contra_correo,
            "telefono_contraparte": _pick(contra_src.get("telefono")),
            "estado_civil_contraparte": _pick(contra_src.get("estado_civil")),
            "profesion_contraparte": _pick(contra_src.get("profesion_ocupacion")),
            "representante_legal_contraparte": _pick(contra_src.get("representante_legal"), comp_src.get("representante_legal")),
            "unidad_judicial": _pick(proceso.get("unidad_judicial_o_fiscalia"), fallback_unidad),
            "juez_o_fiscal": _pick(proceso.get("juez_o_fiscal"), fallback_juez),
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
        *,
        fechas_clave: str = "",
        canton: str = "",
        is_defensive: bool = False,
        annexes: Optional[List[str]] = None,
    ) -> Tuple[GeneratedPleadingStructure, List[str]]:
        placeholders_evitados: List[str] = []
        annex_list = [a for a in (annexes or []) if a.strip() and "[COMPLETAR:" not in a]
        has_real_annexes = len(annex_list) > 0

        def _record_avoided(token: str, replacement: str) -> str:
            placeholders_evitados.append(f"{token} -> {replacement[:60]}")
            return replacement

        def _replace_text(txt: str) -> str:
            working = txt
            if re.search(r"\bN/D\b", working):
                if datos.cedula_compareciente.strip():
                    working = re.sub(
                        r"(c[eé]dula(?:\s+de\s+ciudadan[ií]a)?(?:\s*/\s*RUC)?(?:\s+N\.?°?)?\s*)(?:N/D\b)",
                        rf"\g<1>{datos.cedula_compareciente.strip()}",
                        working,
                        flags=re.IGNORECASE,
                    )
                else:
                    working = re.sub(
                        r"(c[eé]dula(?:\s+de\s+ciudadan[ií]a)?(?:\s*/\s*RUC)?(?:\s+N\.?°?)?\s*)(?:N/D\b)",
                        r"\g<1>[COMPLETAR: CÉDULA / RUC DEL COMPARECIENTE]",
                        working,
                        flags=re.IGNORECASE,
                    )
                if datos.correo_compareciente.strip():
                    working = re.sub(
                        r"(correo(?:\s+electr[oó]nico)?\s*)(?:N/D\b)",
                        rf"\g<1>{datos.correo_compareciente.strip()}",
                        working,
                        flags=re.IGNORECASE,
                    )
                if datos.domicilio_compareciente.strip():
                    working = re.sub(
                        r"(domicili[oa](?:\s+en)?\s*)(?:N/D\b)",
                        rf"\g<1>{datos.domicilio_compareciente.strip()}",
                        working,
                        flags=re.IGNORECASE,
                    )
                working = re.sub(r"\bN/D\b", "[COMPLETAR: DATO FALTANTE DEL EXPEDIENTE]", working)

            if "[COMPLETAR:" not in working:
                return working

            def _repl(match: re.Match) -> str:
                token = match.group(0)
                upper = token.upper()

                # Preservar placeholders estructurales de diligencias futuras o excepciones si no aplica reemplazo automático
                if any(k in upper for k in ("TESTIGO", "PERICI", "EXHIBICI", "EXCEPCI")):
                    return token

                mentions_abogado = any(
                    w in upper
                    for w in (
                        "ABOGAD",
                        "PATROCINADOR",
                        "FORO DE ABOGAD",
                        "MATRÍCULA FORENSE",
                        "MATRICULA FORENSE",
                        "MATRÍCULA PROFESIONAL",
                        "MATRICULA PROFESIONAL",
                        "DEFENSOR",
                        "DEFENSA TÉCNICA",
                        "DEFENSA TECNICA",
                        "CASILLERO",
                    )
                )

                # Si menciona documentos probatorios o habilitantes (copia, certificado, matrícula vehicular, sentencia, historia laboral, etc.)
                # y YA existen anexos reales cargados, resolverlos apuntando al anexo real más cercano del expediente.
                # NUNCA capturar campos propios del abogado patrocinador (nombre, matrícula profesional/forense, casillero, correo del abogado).
                _is_vehicle_doc = any(
                    v in upper for v in ("VEHÍC", "VEHIC", "VOLQUETA", "AUTOMOTOR", "COPIA DE MATRÍCULA", "COPIA DE MATRICULA")
                )
                _doc_exhibit_kw = (
                    "ADJUNTAR",
                    "COPIA",
                    "CERTIFICADO",
                    "SENTENCIA",
                    "HISTORIA LABORAL",
                    "MECANIZADO",
                    "PAPELETA",
                    "DOCUMENTOS HABILITANTES",
                    "PRUEBA DOCUMENTAL",
                    "CONTRATO",
                    "FACTURA",
                    "ACTA",
                    "ESCRITURA",
                    "COMPROBANTE",
                    "MATRÍCULA DEL VEH",
                    "MATRICULA DEL VEH",
                    "MATRÍCULA VEHIC",
                    "MATRICULA VEHIC",
                )
                if not mentions_abogado and (any(k in upper for k in _doc_exhibit_kw) or _is_vehicle_doc):
                    if has_real_annexes:
                        tokens_q = [
                            w
                            for w in re.findall(r"[A-ZÁÉÍÓÚÑ0-9]{4,}", upper)
                            if w not in {"COMPLETAR", "COPIA", "CERTIFICADA", "CERTIFICADO", "DEL", "PARA", "CON", "POR", "ACCIONADO", "ACTOR"}
                        ]
                        best_annex = annex_list[0].split("—")[0].strip()
                        best_score = -1
                        for anx in annex_list:
                            anx_up = anx.upper()
                            sc = sum(1 for tok in tokens_q if tok in anx_up)
                            if sc > best_score:
                                best_score = sc
                                best_annex = anx.split("—")[0].strip()
                        if best_score > 0:
                            return _record_avoided(token, f"Documento incorporado en el expediente ({best_annex})")
                        summary_annexes = "; ".join(a.split("—")[0].strip() for a in annex_list[:4])
                        return _record_avoided(token, f"Documentación incorporada en el expediente ({summary_annexes})")
                    return token

                mentions_actor = any(w in upper for w in ("ACTOR", "ACCIONANTE", "DEMANDANTE", "DENUNCIANTE"))
                mentions_demandado = any(
                    w in upper for w in ("DEMANDAD", "ACCIONAD", "DENUNCIAD", "CONTESTANTE", "IMPUTAD")
                )
                mentions_contraparte_word = "CONTRAPARTE" in upper

                if is_defensive:
                    # En contestación/impugnación: DEMANDADO/ACCIONADO == compareciente; ACTOR/ACCIONANTE/CONTRAPARTE == contraparte
                    is_contraparte = mentions_actor or (mentions_contraparte_word and not mentions_demandado)
                else:
                    is_contraparte = mentions_demandado or mentions_contraparte_word

                # 1. Campos de identidad (cédula / RUC)
                if any(w in upper for w in ("CÉDULA", "CEDULA", "RUC", "NUI")):
                    val = datos.cedula_ruc_contraparte if is_contraparte else datos.cedula_compareciente
                    return _record_avoided(token, val.strip()) if val.strip() else token

                # 2. Campos de correo electrónico
                if any(w in upper for w in ("CORREO", "EMAIL")):
                    if mentions_abogado:
                        val = datos.correo_abogado
                    elif is_contraparte:
                        val = extra.get("correo_contraparte", "")
                    else:
                        val = datos.correo_compareciente
                    return _record_avoided(token, val.strip()) if val.strip() else token

                # 3. Campos de dirección / citación / domicilio / barrio / calles / parroquia
                if any(
                    w in upper
                    for w in (
                        "CITACIÓN",
                        "CITACION",
                        "DIRECCIÓN",
                        "DIRECCION",
                        "DOMICILIO",
                        "BARRIO",
                        "CALLES",
                        "CALLE",
                        "PARROQUIA",
                        "SECTOR",
                        "RESIDENCIA",
                        "UBICACIÓN",
                        "UBICACION",
                    )
                ):
                    val = datos.direccion_citacion_contraparte if is_contraparte else datos.domicilio_compareciente
                    return _record_avoided(token, val.strip()) if val.strip() else token

                # 4. Campos del abogado patrocinador
                if ("MATRÍCULA" in upper or "MATRICULA" in upper) and not _is_vehicle_doc:
                    return _record_avoided(token, datos.matricula_abogado.strip()) if datos.matricula_abogado.strip() else token
                if "CASILLERO" in upper:
                    return _record_avoided(token, datos.casillero_judicial.strip()) if datos.casillero_judicial.strip() else token
                if mentions_abogado and "NOMBRE" in upper:
                    return _record_avoided(token, datos.nombre_abogado.strip()) if datos.nombre_abogado.strip() else token

                # 5. Campos de nombre
                if "NOMBRE" in upper:
                    val = datos.nombre_contraparte if is_contraparte else datos.nombre_compareciente
                    return _record_avoided(token, val.strip()) if val.strip() else token

                # 6. Generales adicionales, teléfono, placa vehicular y representante legal
                if "ESTADO CIVIL" in upper:
                    val = extra.get("estado_civil_contraparte", "") if is_contraparte else extra.get("estado_civil", "")
                    if val.strip():
                        return _record_avoided(token, val.strip())
                if "EDAD" in upper or "FECHA DE NACIMIENTO" in upper:
                    if not is_contraparte and extra.get("edad_o_fecha_nacimiento", "").strip():
                        return _record_avoided(token, extra["edad_o_fecha_nacimiento"].strip())
                if any(w in upper for w in ("PROFESIÓN", "PROFESION", "OCUPACIÓN", "OCUPACION")):
                    val = extra.get("profesion_contraparte", "") if is_contraparte else extra.get("profesion_ocupacion", "")
                    if val.strip():
                        return _record_avoided(token, val.strip())
                if any(w in upper for w in ("TELÉFONO", "TELEFONO", "CELULAR", "MÓVIL", "MOVIL")):
                    val = extra.get("telefono_contraparte", "") if is_contraparte else extra.get("telefono", "")
                    if val.strip():
                        return _record_avoided(token, val.strip())
                if "PLACA" in upper and extra.get("placa_vehiculo", "").strip():
                    return _record_avoided(token, extra["placa_vehiculo"].strip())
                if "REPRESENTANTE LEGAL" in upper and extra.get("representante_legal_contraparte", "").strip():
                    return _record_avoided(token, extra["representante_legal_contraparte"].strip())

                # 7. Datos del proceso / autoridad / fechas / territorio
                if any(w in upper for w in ("SATJE", "NÚMERO DE PROCESO", "NUMERO DE PROCESO", "NÚMERO DE JUICIO", "NUMERO DE JUICIO", "CAUSA")):
                    return _record_avoided(token, datos.numero_proceso_satje.strip()) if datos.numero_proceso_satje.strip() else token
                if "NDD" in upper or "NOTICIA DEL DELITO" in upper:
                    return _record_avoided(token, datos.numero_ndd.strip()) if datos.numero_ndd.strip() else token
                if ("BOLETA" in upper or "ACTO IMPUGNADO" in upper) and "FECHA" not in upper:
                    return _record_avoided(token, datos.numero_boleta.strip()) if datos.numero_boleta.strip() else token
                if any(w in upper for w in ("FECHA DE LA CITACIÓN", "FECHA Y HORA", "FECHA DEL ACTO", "FECHA BOLETA")):
                    f_val = datos.fecha_boleta.strip() or fechas_clave.strip()
                    return _record_avoided(token, f_val) if f_val else token
                if "CUANTÍA" in upper or "CUANTIA" in upper:
                    return _record_avoided(token, datos.cuantia.strip()) if datos.cuantia.strip() else token
                if ("CANTÓN" in upper or "CANTON" in upper) and (extra.get("canton") or canton).strip():
                    return _record_avoided(token, (extra.get("canton") or canton).strip())
                if "PROVINCIA" in upper and extra.get("provincia", "").strip():
                    return _record_avoided(token, extra["provincia"].strip())
                if any(w in upper for w in ("UNIDAD JUDICIAL", "JUZGADOR", "FISCALÍA", "FISCALIA")) and extra.get("unidad_judicial", "").strip():
                    return _record_avoided(token, extra["unidad_judicial"].strip())
                if ("JUEZ" in upper or "FISCAL" in upper) and extra.get("juez_o_fiscal", "").strip():
                    return _record_avoided(token, extra["juez_o_fiscal"].strip())

                return token

            return PLACEHOLDER_REGEX.sub(_repl, working)

        new_sections = [
            PleadingSection(
                numero_romano=s.numero_romano,
                titulo=_replace_text(s.titulo),
                parrafos=[_replace_text(p) for p in s.parrafos],
                items_numerados=[_replace_text(it) for it in s.items_numerados],
            )
            for s in struct.secciones
        ]
        cleaned_struct = GeneratedPleadingStructure(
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
            vulnerabilidades_y_blindaje=struct.vulnerabilidades_y_blindaje,
            auto_correcciones_abogado_diablo=struct.auto_correcciones_abogado_diablo,
        )
        return cleaned_struct, list(dict.fromkeys(placeholders_evitados))

    async def devils_advocate_audit(
        self,
        *,
        struct: GeneratedPleadingStructure,
        tpl: PleadingTemplate,
        matter_id: str,
        regimen_procesal: str,
        canton: str,
        relato_hechos: str,
        bundle: VerifiedLegalResearchBundle,
        dossier_consolidado: Optional[Dict[str, Any]],
        telemetry: CaseTelemetry,
    ) -> Tuple[GeneratedPleadingStructure, List[Dict[str, Any]], List[str]]:
        """Módulo Abogado del Diablo para Escritos: detecta omisiones formales y blindaje procesal, corrigiéndolas antes de entregar."""
        auto_fixes: List[str] = []
        vulns: List[Dict[str, Any]] = []
        tipo = tpl.tipo_escrito

        combined_md = structure_to_markdown(struct).lower()
        relato_low = (relato_hechos or "").lower()
        dc_text = json.dumps(dossier_consolidado or {}, ensure_ascii=False).lower()
        all_context_low = f"{combined_md}\n{relato_low}\n{dc_text}"

        def _next_roman() -> str:
            romans = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII"]
            used = len(struct.secciones)
            return romans[used] if used < len(romans) else str(used + 1)

        # --- Auditoría Formal y Adversarial Determinista por Tipo de Escrito ---
        if tipo == "ACCION_DE_PROTECCION_LOGJCC":
            if "juramento" not in combined_md or "10" not in combined_md:
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="DECLARACIÓN EXPRESA BAJO JURAMENTO (ART. 10 NUM. 6 LOGJCC)",
                        parrafos=[
                            "En cumplimiento obligatorio del Art. 10 numeral 6 de la Ley Orgánica de Garantías Jurisdiccionales "
                            "y Control Constitucional (LOGJCC), DECLARO EXPRESAMENTE BAJO JURAMENTO que no he planteado otra garantía "
                            "constitucional por los mismos actos u omisiones, contra la misma autoridad o persona y con la misma pretensión."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 10.6 LOGJCC): Se añadió declaración expresa bajo juramento omitida.")
            if "procuradur" not in combined_md and "pge" not in combined_md:
                struct.bloque_notificaciones = (
                    f"{struct.bloque_notificaciones.strip()}\n\n"
                    "CITACIÓN / NOTIFICACIÓN OBLIGATORIA A LA PROCURADURÍA GENERAL DEL ESTADO (Art. 6 LOPGE): "
                    "Al accionarse en contra de una entidad u organismo del sector público, solicito se cuente y notifique "
                    "expresamente al señor Procurador General del Estado o Director Regional respectivo en el casillero judicial "
                    "o correo institucional de la Procuraduría General del Estado en esta jurisdicción."
                ).strip()
                auto_fixes.append("Abogado del Diablo (Art. 6 LOPGE): Se incorporó citación/notificación obligatoria a la Procuraduría General del Estado.")
            if "42" not in combined_md or ("mera legalidad" not in combined_md and "adecuado y eficaz" not in combined_md):
                pjo_txt = (
                    " conforme la regla jurisprudencial vinculante de la Sentencia CCE No. 001-16-PJO-CC"
                    if _bundle_has_ruling(bundle, "001-16-PJO-CC")
                    else ""
                )
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="DIMENSIÓN CONSTITUCIONAL Y SUPERACIÓN DE MERA LEGALIDAD (ARTS. 40 Y 42 LOGJCC)",
                        parrafos=[
                            f"La presente acción no versa sobre asuntos de mera legalidad (Art. 42 num. 1 y 4 LOGJCC){pjo_txt}: "
                            "se impugna la vulneración directa e inmediata al núcleo esencial de derechos constitucionales (Art. 76.7 CRE), "
                            "demostrando que la vía contencioso-administrativa ordinaria resulta inadecuada e ineficaz para tutelar de forma oportuna e integral el derecho vulnerado."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 42 LOGJCC): Se blindó la argumentación contra causal de mera legalidad.")

            vulns.extend(
                [
                    {
                        "ataque_probable_contraparte_o_juez": "Alegación de improcedencia por mera legalidad o caducidad encubierta del Art. 306 COGEP (Art. 42 num. 1 y 4 LOGJCC).",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Acreditar violación directa del derecho a la defensa/motivación y exigir carga probatoria estatal bajo Art. 16 LOGJCC.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Nulidad o suspensión de audiencia por omisión de notificación a la Procuraduría General del Estado (Art. 6 LOPGE) o declaración juramentada (Art. 10.6 LOGJCC).",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Se verificó e inyectó la notificación expresa a la PGE y el juramento del Art. 10.6 LOGJCC en el escrito final.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Desestimación por falta de reparación integral cuantificada o ausencia de medidas concretas bajo Art. 18 LOGJCC.",
                        "gravedad": "MEDIA",
                        "como_blindarse_desde_ahora": "Precisar en la audiencia la restitución al cargo/situación anterior y reparación económica inmaterial/material.",
                    },
                ]
            )

        elif tipo == "DEMANDA_COGEP":
            is_public_target = bool(
                re.search(
                    r"(?:\b(?:ministerio|municipio|gad|gads|iess|sri)\b|entidad\s+p[úu]blica|instituci[oó]n\s+p[úu]blica|servidor(?:a)?\s+p[úu]blico)",
                    all_context_low,
                    re.IGNORECASE,
                )
            )
            has_succession_litis = any(w in all_context_low for w in ("hereder", "sucesi", "comprador", "tercero", "poder falso", "poder falsificado", "escritura"))
            if "cuant" not in combined_md:
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="CUANTÍA Y PROCEDIMIENTO (ART. 142 NUM. 10 Y 11 COGEP)",
                        parrafos=[
                            "En cumplimiento de los numerales 10 y 11 del Art. 142 del COGEP, la cuantía se determina conforme al Art. 144 COGEP "
                            "([COMPLETAR: CUANTÍA EN USD O INDETERMINADA SEGÚN NATURALEZA]) y el trámite aplicable corresponde al procedimiento previsto en el COGEP."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 142.10-11 COGEP): Se añadió sección obligatoria de Cuantía y Especificación de Procedimiento.")
            if is_public_target and "procuradur" not in combined_md:
                struct.bloque_notificaciones = (
                    f"{struct.bloque_notificaciones.strip()}\n\n"
                    "CITACIÓN OBLIGATORIA A LA PROCURADURÍA GENERAL DEL ESTADO (Art. 6 LOPGE): "
                    "Al intervenir una entidad del sector público, cítese/cuéntese con el Procurador General del Estado en su despacho/casillero."
                ).strip()
                auto_fixes.append("Abogado del Diablo (Art. 6 LOPGE): Se añadió citación obligatoria a la Procuraduría General del Estado.")
            if has_succession_litis and ("litisconsorcio" not in combined_md or "comprador" not in combined_md):
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="INTEGRACIÓN DE LITISCONSORCIO NECESARIO Y ANOTACIÓN REGISTRAL (ARTS. 51 Y 146 COGEP)",
                        parrafos=[
                            "A fin de evitar nulidad procesal por falta de legítimo contradictor (Art. 51 y Art. 153 num. 3 COGEP), la presente demanda se dirige "
                            "conjuntamente contra el coheredero enajenante, el tercero comprador adquirente cuyo título se impugna y los demás coherederos conocidos; "
                            "solicitando además con la calificación la inscripción de la demanda en el Registro de la Propiedad (Art. 146 inc. 5 COGEP) y "
                            "la citación de prevención al Notario Público interviniente."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 51 COGEP): Se integró cláusula obligatoria de litisconsorcio necesario pasivo con tercero comprador y anotación registral Art. 146 COGEP.")

            vulns.extend(
                [
                    {
                        "ataque_probable_contraparte_o_juez": "Auto de inadmisión (Art. 146 COGEP) o excepción previa por omisión de requisitos del Art. 142 COGEP o falta de documentos habilitantes (Art. 143 COGEP).",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Verificar todos los numerales 1..12 del Art. 142 COGEP, cuantía Art. 144 COGEP y copias certificadas/posesión efectiva antes de ingresar en SATJE.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Excepción de falta de legitimación o litisconsorcio necesario incompleto (Art. 153 num. 3 COGEP) al omitir al comprador tercero, cónyuge o PGE.",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Asegurar que consten todos los demandados obligatorios en el acápite III (Citación) y solicitar inscripción preventiva de la demanda.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Objeción de prueba documental en audiencia preliminar (Art. 160 COGEP) por documentos simples o falta de pericia/acceso judicial.",
                        "gravedad": "MEDIA",
                        "como_blindarse_desde_ahora": "Anunciar pericia grafológica/contable o solicitud motivada de acceso judicial desde el libelo inicial (Art. 142.8 COGEP).",
                    },
                ]
            )

        elif tipo == "CONTESTACION_DEMANDA_COGEP":
            if "151" not in combined_md or "autenticidad" not in combined_md:
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="PRONUNCIAMIENTO EXPRESO SOBRE PRETENSIONES, HECHOS Y AUTENTICIDAD (ART. 151 COGEP)",
                        parrafos=[
                            "En cumplimiento estricto del Art. 151 del COGEP, niego pura, simple y categóricamente todos los fundamentos de hecho y pretensiones "
                            "no acreditados de la demanda, y objeto expresamente la autenticidad, valor probatorio y eficacia de los documentos simples adjuntos por la parte actora."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 151 COGEP): Se añadió pronunciamiento expreso sobre hechos, pretensiones y autenticidad documental.")
            vulns.append(
                {
                    "ataque_probable_contraparte_o_juez": "Admisión tácita de hechos o documentos de la contraparte si falta negativa pormenorizada (Art. 151 inc. 2 COGEP).",
                    "gravedad": "ALTA",
                    "como_blindarse_desde_ahora": "Asegurar que cada hecho de la demanda quede expresamente admitido o negado con sustento documental en el escrito.",
                }
            )

        elif tipo == "DENUNCIA_FISCALIA_COIP":
            if "430" not in combined_md or "reconoc" not in combined_md:
                struct.peticiones_concretas.insert(
                    0,
                    "Se señale día y hora para el reconocimiento de firma y rúbrica conforme al Art. 430 del COIP y se dé inicio a la Investigación Previa (Art. 580 COIP).",
                )
                auto_fixes.append("Abogado del Diablo (Art. 430 COIP): Se aseguró petición expresa de reconocimiento de firma y rúbrica.")
            vulns.append(
                {
                    "ataque_probable_contraparte_o_juez": "Archivo de investigación por falta de tipicidad o insuficiencia de indicios iniciales (Art. 586 COIP) al carecer de diligencias precisas.",
                    "gravedad": "ALTA",
                    "como_blindarse_desde_ahora": "Enumerar diligencias concretas (pericia documentológica/informática, versiones, oficios a notarías/bancos y cadena de custodia).",
                }
            )

        elif tipo == "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP":
            if "644" not in combined_md or "3 días" not in combined_md and "tres (3) días" not in combined_md:
                struct.peticiones_concretas.insert(
                    0,
                    "Se admita la presente impugnación interpuesta dentro del término fatal de tres (3) días hábiles conforme al Art. 644 del COIP.",
                )
                auto_fixes.append("Abogado del Diablo (Art. 644 COIP): Se reforzó oportunidad dentro del término perentorio de 3 días.")
            if ("celular" in all_context_low or "foto" in all_context_low or "orden judicial" in all_context_low) and "454" not in combined_md:
                struct.secciones.append(
                    PleadingSection(
                        numero_romano=_next_roman(),
                        titulo="EXCLUSIÓN CONSTITUCIONAL DE PRUEBA ILÍCITA (ART. 76.4 CRE / ARTS. 454.6 Y 476 COIP)",
                        parrafos=[
                            "Al amparo de los Arts. 66 numerales 20 y 21, 76 numeral 4 de la Constitución y Arts. 454 numeral 6 y 476 del COIP, "
                            "solicito la exclusión probatoria absoluta de toda fotografía, captura o dato obtenido del teléfono celular del conductor sin orden previa de juez competente."
                        ],
                    )
                )
                auto_fixes.append("Abogado del Diablo (Art. 76.4 CRE / Art. 454.6 COIP): Se añadió sección de exclusión de evidencia tomada del celular sin orden judicial.")
            vulns.extend(
                [
                    {
                        "ataque_probable_contraparte_o_juez": "Inadmisibilidad por vencimiento del término de 3 días hábiles (Art. 644 COIP).",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Presentar hoy mismo en ventanilla SATJE con boleta de citación y fecha/hora de notificación.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Valoración del parte/fotos del agente si no se objeta ilicitud probatoria (Art. 76.4 CRE / Art. 454.6 COIP).",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Invocar atipicidad (Art. 25 COIP + Art. 57 LOTTTSV), exclusión de evidencia del celular y duda razonable (Art. 5.3 COIP).",
                    },
                ]
            )

        elif tipo in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA"):
            vulns.extend(
                [
                    {
                        "ataque_probable_contraparte_o_juez": "Providencia de archivo temporal o negativa del impulso si el número de causa SATJE/NDD o la fase procesal previa (citación/traslado) no consta cumplida en autos.",
                        "gravedad": "ALTA",
                        "como_blindarse_desde_ahora": "Verificar en el SATJE o expediente que las notificaciones y términos previos hayan fenecido y que el número de proceso coincida exactamente.",
                    },
                    {
                        "ataque_probable_contraparte_o_juez": "Observación por falta de concreción en el petitorio o cita de norma ajena al régimen procesal de la causa.",
                        "gravedad": "MEDIA",
                        "como_blindarse_desde_ahora": "Mantener un petitorio breve, directo y ejecutable fundado exclusivamente en las normas del régimen procesal aplicable.",
                    },
                ]
            )

        # --- Pase LLM adversarial en vivo si GEMINI_API_KEY está activa ---
        if self.settings.use_live_llm:
            if tipo in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA"):
                sys_adv = (
                    "Eres un juez estricto y secretario judicial experimentado del Ecuador. "
                    "Revisa este ESCRITO DE TRÁMITE / IMPULSO / SOLICITUD PUNTUAL buscando hasta 3 vulnerabilidades reales "
                    "(número de causa SATJE/NDD, claridad y ejecutabilidad del pedido concreto, vigencia y pertinencia normativa al régimen de la causa, "
                    "o constancia procesal de que corresponde el paso solicitado). "
                    "PROHIBIDO exigir ni sugerir cláusulas de Demanda inicial (Art. 142 COGEP), Contestación a la Demanda (Art. 151 COGEP), "
                    "Excepciones Previas ni Anuncio Probatorio completo porque NO es una demanda ni una contestación."
                )
            else:
                sys_adv = (
                    "Eres el abogado contrario más incisivo y el juez más estricto del Ecuador. "
                    "Revisa este borrador de escrito procesal buscando las 3 vulnerabilidades más graves de forma (Art. 142/151 COGEP, "
                    "Art. 10 LOGJCC, Art. 6 LOPGE, Art. 430/644 COIP) o fondo y devuelve vulnerabilidades + cláusula de subsanación si falta algún requisito."
                )
            usr_adv = (
                f"Tipo de escrito: {tipo} | Régimen: {regimen_procesal} | Cantón: {canton}\n"
                f"Hechos: {relato_hechos[:1200]}\n"
                f"Borrador actual:\n{structure_to_markdown(struct)[:5500]}"
            )
            adv_model = (
                getattr(self.settings, "GEMINI_EXTRACTION_MODEL", "gemini-3.5-flash-lite")
                if tipo in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA")
                else (getattr(self.settings, "GEMINI_FAST_HIGH_MODEL", None) or self.settings.GEMINI_MODEL_FAST)
            )
            adv_parsed, _ = await generate_structured_with_gemini(
                stage="capa_9_devils_advocate",
                system_instruction=sys_adv,
                prompt=usr_adv,
                schema_cls=_PleadingDevilsAdvocateOutput,
                preferred_model=adv_model,
                telemetry=telemetry,
                thinking_level="high",
                use_flash_semaphore=True,
                max_output_tokens=16384,
            )
            if adv_parsed.vulnerabilidades_y_blindaje:
                vulns = [v.model_dump() for v in adv_parsed.vulnerabilidades_y_blindaje[:4]]
            if (
                tipo not in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA")
                and adv_parsed.elementos_formales_omitidos
                and adv_parsed.clausula_subsanacion_sugerida.strip()
            ):
                clause = adv_parsed.clausula_subsanacion_sugerida.strip()
                clause_up = clause.upper()
                # Prohibido inyectar petitorios duplicados ("POR LO EXPUESTO, SOLICITO... PRIMERO:") ni bloques sin tildes en el cuerpo
                looks_like_duplicate_petition = any(
                    marker in clause_up
                    for marker in (
                        "POR LO EXPUESTO",
                        "SOLICITO A SU AUTORIDAD",
                        "PETICIÓN CONCRETA",
                        "PETICION CONCRETA",
                        "PRIMERO:",
                        "SEGUNDO:",
                    )
                )
                looks_accentless = bool(
                    re.search(r"\b(?:preclusion|termino|articulo|senalar|unica|juridica|ejecucion)\b", clause, re.IGNORECASE)
                )
                if not looks_like_duplicate_petition and not looks_accentless:
                    target_sec = next(
                        (
                            s
                            for s in struct.secciones
                            if any(
                                w in s.titulo.upper()
                                for w in ("SANEAMIENTO", "EXCEPCION", "FUNDAMENT", "REQUISIT")
                            )
                        ),
                        struct.secciones[-1] if struct.secciones else None,
                    )
                    if target_sec is not None:
                        if clause not in "\n".join(target_sec.parrafos):
                            target_sec.parrafos.append(clause)
                    else:
                        struct.bloque_notificaciones = f"{struct.bloque_notificaciones}\n\n{clause}".strip()
                    auto_fixes.extend(
                        f"Abogado del Diablo (LLM): {om}" for om in adv_parsed.elementos_formales_omitidos[:4]
                    )

        # Depurar secciones duplicadas de petición/notificación o párrafos huérfanos terminados en ':'
        cleaned_sections: List[PleadingSection] = []
        romans_seq = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII"]
        for sec in struct.secciones:
            title_up = sec.titulo.upper()
            non_empty_paras = [p.strip() for p in sec.parrafos if p.strip()]
            non_empty_items = [it.strip() for it in sec.items_numerados if it.strip()]
            # Si es una sección residual de "PRETENSIÓN ... NOTIFICACIONES Y FIRMAS" que solo tiene intro terminada en ':' o sin contenido real, omitirla porque ya existen PETICIÓN CONCRETA / ANEXOS / NOTIFICACIONES
            if (
                any(k in title_up for k in ("PRETENSIÓN DE LA CONTESTACIÓN", "NOTIFICACIONES Y FIRMA"))
                and not non_empty_items
                and (not non_empty_paras or (len(non_empty_paras) == 1 and non_empty_paras[0].endswith(":")))
            ):
                continue
            if non_empty_paras and non_empty_paras[-1].endswith(":") and not non_empty_items and len(non_empty_paras) == 1:
                # Convertir dos puntos colgantes en punto final limpio si no hay lista adjunta
                non_empty_paras[-1] = non_empty_paras[-1].rstrip(":") + "."
            if non_empty_paras or non_empty_items:
                idx_r = len(cleaned_sections)
                sec.numero_romano = romans_seq[idx_r] if idx_r < len(romans_seq) else str(idx_r + 1)
                sec.parrafos = non_empty_paras
                sec.items_numerados = non_empty_items
                cleaned_sections.append(sec)
        if cleaned_sections:
            struct.secciones = cleaned_sections

        if tipo in (
            "DENUNCIA_FISCALIA_COIP",
            "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
            "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
        ):
            _cogep_leak_rx = re.compile(
                r"\bArts?\.?\s*(?:107|142|143|144|151|152|153|154|160|202|289|292|332|347)\b(?:\s*(?:del|y|num\.?)\s*[\dA-Za-z.]+){0,3}\s*COGEP\b",
                re.IGNORECASE,
            )

            def _scrub_cogep_for_coip(txt: str) -> str:
                res = _cogep_leak_rx.sub("disposición procesal civil ordinaria separada", txt)
                for pat in COIP_FORBIDDEN_COGEP_PATTERNS:
                    if pat.lower() in res.lower():
                        res = re.sub(re.escape(pat), "normativa procesal ordinaria ajena al régimen penal", res, flags=re.IGNORECASE)
                return res

            scrubbed_any = False
            for sec in struct.secciones:
                for i, p in enumerate(sec.parrafos):
                    clean_p = _scrub_cogep_for_coip(p)
                    if clean_p != p:
                        scrubbed_any = True
                        sec.parrafos[i] = clean_p
                for i, it in enumerate(sec.items_numerados):
                    clean_it = _scrub_cogep_for_coip(it)
                    if clean_it != it:
                        scrubbed_any = True
                        sec.items_numerados[i] = clean_it
            if scrubbed_any:
                auto_fixes.append(
                    "Abogado del Diablo (Separación estricta COIP↔COGEP): Se depuraron artículos procesales del COGEP filtrados desde antecedentes civiles."
                )

        return struct, vulns, auto_fixes

    def _sanitize_pleading_coherence(
        self,
        *,
        struct: GeneratedPleadingStructure,
        bundle: VerifiedLegalResearchBundle,
        tipo_escrito: str,
        regimen_procesal: str,
    ) -> Tuple[GeneratedPleadingStructure, List[str], List[str], List[str]]:
        """Asegura cero sentencias inventadas, separación COIP↔COGEP y reflejo obligatorio de reformas 2025/2026."""
        is_coip_escrito = tipo_escrito in (
            "DENUNCIA_FISCALIA_COIP",
            "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
            "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP",
        ) or regimen_procesal == "COIP"
        effective_regime = (
            "COIP"
            if is_coip_escrito
            else ("LOGJCC_CRE" if tipo_escrito == "ACCION_DE_PROTECCION_LOGJCC" else regimen_procesal)
        )

        allowed_codes = _allowed_ruling_code_set(bundle)
        blocked_derogated: List[str] = []
        blocked_foreign: List[str] = []
        blocked_rulings: List[str] = []
        verified_rulings_used: List[str] = []
        regime_violations: List[str] = []

        def _audit_txt(val: str) -> str:
            from app.services.article_verifier import audit_and_clean_ecuador_procedural_text

            step1 = audit_and_redact_text_block(
                val,
                allowed_codes=allowed_codes,
                regimen_procesal=effective_regime,
                blocked_derogated=blocked_derogated,
                blocked_foreign=blocked_foreign,
                blocked_rulings=blocked_rulings,
                verified_rulings_used=verified_rulings_used,
                regime_violations=regime_violations,
                redact_unverified_rulings=True,
            )
            step2, _statute_warnings = audit_and_clean_ecuador_procedural_text(
                step1, allowed_ruling_codes=allowed_codes
            )
            # Reemplazar expresiones antitécnicas impropias ante un juez ecuatoriano
            step2 = re.sub(
                r"\bsea\s+ignorado\s+en\s+sus\s+efectos(?:\s+de\s+traslado)?\b",
                "se deje expresa constancia de su extemporaneidad y de la preclusión procesal operada",
                step2,
                flags=re.IGNORECASE,
            )
            return step2

        for sec in struct.secciones:
            sec.titulo = _audit_txt(sec.titulo)
            sec.parrafos = [_audit_txt(p) for p in sec.parrafos]
            sec.items_numerados = [_audit_txt(it) for it in sec.items_numerados]

        struct.compareciente_introduccion = _audit_txt(struct.compareciente_introduccion)
        struct.peticiones_concretas = [_audit_txt(p) for p in struct.peticiones_concretas]
        struct.bloque_notificaciones = _audit_txt(struct.bloque_notificaciones)

        # Limpiar etiquetas técnicas internas ([PROPIO | PRUEBA_DOCUMENTAL]) o re-anexado innecesario en escritos de mero trámite
        if tipo_escrito in ("ESCRITO_UNIDAD_JUDICIAL_TRAMITE", "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA") and struct.anexos:
            cleaned_anx: List[str] = []
            for anx in struct.anexos:
                # Si el modelo copió ciegamente la cadena interna del catálogo ([PROPIO | ...]) de autos ya constantes en el expediente, omitirla
                if re.search(r"\[(?:PROPIO|CONTRAPARTE|TERCERO)\s*\|", anx, re.IGNORECASE):
                    continue
                cleaned_anx.append(anx.strip())
            struct.anexos = cleaned_anx

        # Inyectar cualquier reforma 2025/2026 o modulación CCE detectada en Capa 4A/13 que no conste en Fundamentos
        reforms = _extract_bundle_reforms_2025_2026(bundle)
        reformas_aplicadas: List[str] = []
        if reforms:
            full_low = structure_to_markdown(struct).lower()
            _stop_kw = {"reforma", "vigente", "modulado", "modulada", "sentencia", "registro", "oficial", "ecuador", "sobre"}
            notes_to_inject: List[str] = []
            for ref in reforms:
                firma = ref["firma"]
                detalle = ref["detalle"]
                reformas_aplicadas.append(f"{firma}: {detalle}")
                tokens = [
                    w.lower()
                    for w in re.findall(r"[A-Za-z0-9/-]{4,}", ref["keywords"])
                    if w.lower() not in _stop_kw
                ]
                has_year_req = [t for t in tokens if t in ("2025", "2026")]
                meaningful_hits = sum(1 for tok in tokens[:6] if tok in full_low)
                is_reflected = (
                    meaningful_hits >= min(2, max(1, len(tokens)))
                    and (not has_year_req or any(y in full_low for y in has_year_req))
                )
                if detalle and not is_reflected:
                    notes_to_inject.append(f"{firma}: {detalle}")
            if notes_to_inject:
                target_sec = next(
                    (s for s in struct.secciones if "FUNDAMENT" in s.titulo.upper() or "DERECHO" in s.titulo.upper()),
                    struct.secciones[-1],
                )
                target_sec.parrafos.append(
                    "VIGENCIA NORMATIVA ACTUALIZADA Y MODULACIÓN CONSTITUCIONAL (CAPA 4A / CAPA 13): "
                    + " | ".join(notes_to_inject)
                )

        return struct, reformas_aplicadas, blocked_rulings, verified_rulings_used

    async def _call_gemini_pleading(
        self,
        *,
        matter_id: str = "",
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
            "Eres un Abogado Litigante Senior de Casación en la República del Ecuador, experto en redacción procesal judicial y fiscal "
            "(COGEP, COIP, LOGJCC, CONA, Código Civil, CT, LOTTTSV y COA). Redactas escritos formales sobrios, quirúrgicos, "
            "persuasivos y listos para presentación inmediata en ventanilla o firma electrónica judicial.\n"
            "ESTÁNDAR DE EXCELENCIA FORENSE Y RIGOR LITIGANTE (CERO ERRORES PROCESALES):\n"
            "1. LECTURA LITERAL DE PROVIDENCIAS Y ESCRITOS DEL EXPEDIENTE: Antes de redactar, analiza minuciosamente el texto íntegro "
            "de cada documento subido en `DOCUMENTOS ÍNTEGROS DEL EXPEDIENTE`. Distingue con rigor técnico entre **auto de sustanciación** "
            "(Art. 88 inc. 3 COGEP: providencia de mero trámite) y **auto interlocutorio** (Art. 88 inc. 2 COGEP: resuelve cuestiones "
            "procesales de validez o derechos). Reproduce con exactitud **fecha, hora exacta (`11h41`, `11h57`, `18h57`) y cada numeral "
            "dispositivo (`PRIMERO`, `SEGUNDO`, etc.)** de las providencias sin tergiversarlos jamás (por ejemplo, si el numeral PRIMERO "
            "solo tuvo por citados a los demandados y difirió atender la contestación al vencimiento del Art. 351 COGEP, JAMÁS afirmes que "
            "ya se tuvo por contestada la demanda; pide primero razón actuarial y calificación).\n"
            "2. EXTRACCIÓN TOTAL Y AUDITORÍA DE DETALLES CRÍTICOS: Incorpora literalmente nombres propios (demandados/codemandados, "
            "hijos/menores con fecha de nacimiento y edad, Juez/Fiscal `Atn.`), fechas y horas exactas, montos (`USD ...`), fojas, "
            "matrículas/servicio de bienes, contenido exacto de los escritos contrarios (qué pidieron y qué omitieron) y cualquier **error "
            "material o tipográfico** detectado en actas de sorteo, carátulas o correos/casilleros electrónicos (incluyendo un **`OTRO SÍ.-`** "
            "expreso de ratificación/corrección de casillero o pedido de saneamiento cuando detectes un error tipográfico en escritos previos).\n"
            "3. SECUENCIA LÓGICA ESCALONADA Y PROSA FORENSE ECUATORIANA: Redacta en español jurídico impecable, con tildes y ortografía "
            "perfectas. Ordena `peticiones_concretas` en secuencia procesal lógica y directamente ejecutable por el juzgador. PROHIBIDO usar "
            "expresiones antitécnicas (como pedir que un escrito 'sea ignorado'), PROHIBIDO escribir 'N/D', PROHIBIDO copiar etiquetas "
            "internas del sistema (`[PROPIO | PRUEBA_DOCUMENTAL]`) o nombres crudos de archivos PDF con guiones bajos en la prosa judicial, "
            "y PROHIBIDO usar `[COMPLETAR: ...]` para cualquier dato que conste en el expediente.\n"
            f"4. RÉGIMEN PROCESAL ESTRICTO ({regimen_procesal}): {' | '.join(prohibiciones)}. Precisión absoluta en artículos, incisos "
            "y numerales (ej. distinguir término judicial de traslado vs. Art. 151 inc. 4 COGEP de 10 días para nueva prueba vs. Art. 351 "
            "COGEP de 15 días en ejecutivo vs. Art. 354 inc. 1 COGEP convocatoria a audiencia única en máximo 20 días; Art. 20 COFJ celeridad). "
            "Cero alucinación de sentencias: PROHIBIDO citar 'Sentencia No. 2120-19-EP/21' o atribuir '2120-19-JP/21' a alimentos. "
            "Cada vez que invoques jurisprudencia, cita ÚNICAMENTE fallos de `JURISPRUDENCIA VERIFICADA` con Corte, número, ubicación "
            "exacta (`Párr. ...`) y extracto literal verificado."
        )

        norms_verif = [n.model_dump() for n in bundle.normativa_verificada]
        rulings_verif = (
            [p.model_dump() for p in getattr(bundle, "precedentes_verificados", [])]
            if getattr(bundle, "precedentes_verificados", [])
            else [r.model_dump() for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)]
        )
        docs_excerpts = _build_expediente_document_excerpts(docs_rows, total_budget=42000)

        anchors_block = format_statute_anchors_for_prompt(
            f"{matter_nombre} {tpl.nombre} {instrucciones} {problema_juridico} {relato_hechos[:1200]} {docs_excerpts[:3500]}",
            matter_id,
            max_anchors=16,
        )

        is_defensive = _is_defensive_context(postura, tpl.tipo_escrito)
        rol_compareciente_txt = (
            f"ATENCIÓN ROL PROCESAL ({tpl.tipo_escrito}): Quien comparece y suscribe este escrito es el DEMANDADO/ACCIONADO "
            f"({datos.nombre_compareciente or '[verificar en documentos]'}, "
            f"C.C. {datos.cedula_compareciente or '[verificar en documentos o usar COMPLEMENTAR]'}, "
            f"correo {datos.correo_compareciente or '[verificar en documentos]'}, "
            f"domicilio {datos.domicilio_compareciente or '[verificar en documentos]'}), "
            f"frente al actor/accionante ({datos.nombre_contraparte or '[ver actor en documentos]'}). NO inviertas los roles. "
            f"Si en el expediente existen codemandados que comparecen juntos (ej. cónyuges), inclúyelos a TODOS."
            if is_defensive
            else f"ROL PROCESAL: Quien comparece es el ACCIONANTE/ACTOR ({datos.nombre_compareciente or '[ver documentos]'}, "
                 f"C.C. {datos.cedula_compareciente or '[ver documentos]'}) frente a {datos.nombre_contraparte or '[ver contraparte]'}."
        )

        is_tramite_or_impulso = tpl.tipo_escrito in (
            "ESCRITO_UNIDAD_JUDICIAL_TRAMITE",
            "ESCRITO_FISCALIA_IMPULSO_O_DEFENSA",
        )
        if is_tramite_or_impulso:
            reglas_bloque = """REGLAS OBLIGATORIAS PARA ESCRITO DE TRÁMITE / IMPULSO / SOLICITUD DE AUDIENCIA / PRECLUSIÓN (ESTÁNDAR LITIGANTE SENIOR):
1. OBEDIENCIA ESTRICTA A LA ORDEN DEL ABOGADO (`INSTRUCCIONES DIRECTAS`): Redacta ÚNICA Y EXCLUSIVAMENTE el escrito procesal puntual solicitado por el abogado (ej. Solicitud de Declaratoria de Preclusión y Señalamiento de Día y Hora para Audiencia Única, Razón Actuarial, Impulso Procesal, Desglose, Copias Certificadas o Recurso).
2. PROHIBIDO CONVERTIRLO EN CONTESTACIÓN O DEMANDA: Este proceso YA está en curso. TERMINANTEMENTE PROHIBIDO redactar una "Contestación a la Demanda", "Demanda Inicial", "Pronunciamiento sobre los hechos de la demanda (Art. 151 COGEP)", "Excepciones Previas (Art. 153 COGEP)", "Anuncio de Prueba de Descargo (Art. 152 COGEP)" ni "Reconvención (Art. 154 COGEP)". El `titulo_documento` debe reflejar únicamente el pedido puntual.
3. COMPARECENCIA DIRECTA SIN RELLENO BUROCRÁTICO: Como el/los patrocinado(s) YA constan compareciendo en autos, NO crees una sección separada repitiendo cédulas, domicilios ni resúmenes del pagaré o cuantía irrelevantes para el impulso. Identifica brevemente a todos los comparecientes (incluyendo codemandados), el número de juicio y la contraparte en `compareciente_introduccion` (estilo: "NOMBRES, dentro del procedimiento ... signado con el No. ..., que sigue ..., ante usted respetuosamente comparecemos, exponemos y solicitamos:").
4. ESTRUCTURA FORENSE SOBRIA EN 2 SECCIONES DE CUERPO + PETICIÓN ESCALONADA:
   - Sección I (`ANTECEDENTES PROCESALES`): enumeración cronológica numerada (1, 2, 3, 4) estrictamente basada en las piezas del expediente:
     * Fecha y hora exacta de presentación de nuestra contestación/oposición y excepciones (Art. 353 COGEP si es ejecutivo).
     * Naturaleza exacta de la última providencia (**auto de sustanciación** Art. 88 inc. 3 COGEP vs. auto interlocutorio), fecha y hora exacta, y resumen fiel de **cada numeral dispositivo** (`a) En el numeral PRIMERO...`, `b) En el numeral SEGUNDO...`), señalando con precisión si la atención/calificación de la contestación quedó diferida al vencimiento del término de 15 días del Art. 351 COGEP.
     * Cómputo claro del vencimiento del término de contestación (ej. 15 días del Art. 351 COGEP) y del vencimiento del término judicial de traslado (ej. 3 días) y del término legal del Art. 151 inc. 4 COGEP (10 días).
     * Qué presentó exactamente la contraparte y en qué fecha/hora exacta (ej. "Recién el 26 de noviembre de 2026 a las 18h57 ingresó un escrito limitándose a pedir un oficio a la ANT y razón actuarial, sin pronunciarse ni anunciar prueba nueva frente a las excepciones").
   - Sección II (`FUNDAMENTACIÓN JURÍDICA`): artículos exactos con inciso/numeral sin distorsionar ninguno:
     * **Arts. 75, 76 y 77 COGEP** (términos legales irrenunciables e improrrogables; términos judiciales perentorios y vinculantes).
     * **Art. 151 inc. 4 y Art. 164 COGEP** (preclusión definitiva de la oportunidad del actor para pronunciarse sobre excepciones y anunciar prueba nueva).
     * **Arts. 351, 353 y 354 inc. 1 COGEP** (en ejecutivo: vencido el término de 15 días y formulada oposición fundamentada, calificar la contestación y convocar a Audiencia Única en el término máximo de 20 días; NUNCA atribuir el término judicial de 3 días al Art. 354 inc. 1 como si fuera un término del actor).
     * **Arts. 75, 82 y 169 CRE** y **Art. 20 COFJ** (tutela judicial efectiva, seguridad jurídica y principio de celeridad).
5. PETICIÓN CONCRETA EN SECUENCIA PROCESAL LÓGICA (1, 2, 3, 4):
   - Primero: Razón actuarial de Secretaría sobre vencimiento de términos previos (ej. Art. 351 COGEP y oportunidad de nuestra contestación).
   - Segundo (si quedó diferido en auto previo): Que en cumplimiento del numeral respectivo del auto previo, se atienda y califique de clara, precisa y completa nuestra contestación, oposición, excepciones y anuncio probatorio.
   - Tercero: Que se declare precluido el término judicial conferido y cualquier oportunidad del Art. 151 inc. 4 COGEP, dejando expresa constancia de que el escrito extemporáneo de la contraparte no contiene oposición ni anuncio probatorio frente a las excepciones (NUNCA escribir "sea ignorado").
   - Cuarto: Que en estricta aplicación del Art. 354 inc. 1 COGEP (o norma de la vía aplicable) se señale de manera inmediata día y hora para la AUDIENCIA ÚNICA, en la cual deberá resolverse nuestra oposición y el levantamiento de medidas cautelares si constan solicitadas en autos.
6. `OTRO SÍ.-` Y CERO ANEXOS REDUNDANTES:
   - Si en los documentos subidos detectas un error tipográfico en el casillero o correo electrónico de un escrito previo, incluye expresamente un **`OTRO SÍ.-`** al inicio de `bloque_notificaciones` ratificando y corrigiendo el casillero electrónico oficial para asegurar la recepción de la convocatoria a audiencia.
   - Deja `"anexos": []` salvo que el abogado haya ordenado explícitamente adjuntar un documento NUEVO que aún no obre en el proceso. PROHIBIDO listar como anexos providencias del propio juez o escritos que ya obran en autos, y PROHIBIDO copiar etiquetas `[PROPIO | PRUEBA_DOCUMENTAL]` o nombres crudos de archivo."""
            anexos_json_hint = "[]"
            anexos_context_line = (
                "- Piezas ya existentes en autos (SOLO REFERENCIA para citar fecha/hora/contenido; NO volver a listarlas en `anexos` salvo prueba nueva): "
                + json.dumps(annexes, ensure_ascii=False)
            )
        else:
            reglas_bloque = """REGLAS OBLIGATORIAS DE TÉCNICA JURÍDICA Y COMPLETITUD (ESTÁNDAR LITIGANTE SENIOR):
1. ENCABEZADO Y COMPARECENCIA EXACTA: Consigna el órgano jurisdiccional/fiscal completo (incluyendo parroquia, sede y `Atn. Dr./Dra. ...` si consta en documentos), `referencia_causa` con el número exacto SATJE / NDD / Boleta, la vía y el término procesal aplicable (ej. término de 10 días del Art. 333 num. 3 COGEP en sumario de niñez/alimentos; 15 días Art. 351 COGEP en ejecutivo), y TODAS las generales de ley reales disponibles en documentos/dossier (incluyendo codemandados si los hubiere, edad, estado civil, cédula, ocupación, parroquia/barrio/calles exactas, correo).
2. PRONUNCIAMIENTO FÁCTICO ANALÍTICO POR SUB-TÓPICOS (ej. `1.1`, `1.2`, `1.3`): Desarrolla cada bloque fáctico con precisión cronológica y documental: fechas y horas exactas, nombres completos (menores con fecha de nacimiento/edad, ex cónyuge, etc.), montos precisos pretendidos (`USD ...`), errores de digitación en Acta de Sorteo o carátula, contenido literal de providencias previas (distinguiendo auto de sustanciación vs. interlocutorio, Art. 88 COGEP), fechas de emisión y fojas de certificados (IESS/SRI), régimen patrimonial de bienes (sociedad conyugal vs. liquidación pendiente) y clasificación de vehículos (`servicio PARTICULAR` sin habilitación comercial). Distingue tácticamente los puntos donde existe allanamiento o buena fe procesal de los puntos de oposición fundada.
3. EXCEPCIONES PREVIAS Y SANEAMIENTO INTELIGENTE: Analiza conforme al Art. 153 COGEP (en COGEP) o Art. 353 COGEP (en ejecutivo). Si no deduces excepciones dilatorias, dilo expresamente por lealtad procesal y solicita en fase de saneamiento (Arts. 294 y 333.4 COGEP) la rectificación de cualquier error material en carátula/acta de sorteo.
4. FUNDAMENTOS DE DERECHO POR JERARQUÍA NORMATIVA (Art. 425 CRE): Organiza claramente por cuerpos legales (Constitución -> Código/Ley Especial Orgánica aplicable -> Código Sustantivo -> Código Procesal -> Jurisprudencia CCE/CNJ verificada reproduciendo entre comillas su `extracto_literal_verificado` y párrafo exacto), aplicando CADA artículo e inciso/numeral a los hechos concretos del cliente.
5. ANUNCIO PROBATORIO CON OBJETO, PERTINENCIA, CONDUCENCIA Y UTILIDAD (Arts. 152, 159 y 160 COGEP / Arts. 454-456 COIP): Enumera por categorías (Documental, Pericial/Oficios y Testimonial/Declaración de Parte). En CADA medio probatorio indica expresamente su **Objeto y Pertinencia** explicando qué hecho exacto acredita (ej. fojas, fecha de emisión, falta de aportaciones desde ..., carácter particular del vehículo, gratuidad de examen pericial).
6. PRETENSIONES CONCRETAS ESCALONADAS Y BIFURCADAS (Plan A y Plan B): En `peticiones_concretas` formula solicitudes completas, numeradas en secuencia lógica y directamente ejecutables (admisión + pruebas + escenario principal absolutorio/negativo vs. escenario subsidiario mínimo en Derecho + negativa/levantamiento de medidas cautelares improcedentes). Si detectas un error tipográfico en correo/casillero previo, añade un **`OTRO SÍ.-`** en `bloque_notificaciones`.
7. LIMPIEZA FORENSE Y CERO PLACEHOLDERS INNECESARIOS: Prohibido usar la cadena literal 'N/D'. Prohibido crear secciones finales redundantes terminadas en ':' o repetir `PETICIÓN CONCRETA`, `ANEXOS` y `NOTIFICACIONES` dentro de `secciones`. En la prosa del escrito redacta descripciones jurídicas limpias de los documentos (NO pegues etiquetas internas `[PROPIO | PRUEBA_DOCUMENTAL]`). PROHIBIDO encerrar documentos ya subidos dentro de `[COMPLETAR: COPIA DE ...]`: reserva `[COMPLETAR: ...]` ÚNICAMENTE para credenciales del abogado patrocinador si no constan o testigos cuyos nombres no hayan sido proporcionados."""
            anexos_json_hint = json.dumps(annexes, ensure_ascii=False)
            anexos_context_line = f"- Anexos obligatorios enriquecidos: {json.dumps(annexes, ensure_ascii=False)}"

        prompt = f"""
Redacta un escrito procesal DE MÁXIMA CALIDAD LITIGANTE del tipo: {tpl.tipo_escrito} ({tpl.nombre}).
Fundamento procesal de plantilla: {tpl.fundamento_procesal}
Encabezado base: {tpl.encabezado_tipo}
Secciones obligatorias del cuerpo que DEBES desarrollar (sin duplicar PETICIÓN CONCRETA, ANEXOS ni NOTIFICACIONES dentro de `secciones`):
{json.dumps(list(tpl.secciones_obligatorias), ensure_ascii=False)}
Reglas específicas de esta plantilla:
{json.dumps(list(tpl.reglas_especificas), ensure_ascii=False)}

DATOS DEL CASO:
- Materia: {matter_nombre} | Cantón: {canton} | Postura: {postura}
- {rol_compareciente_txt}
- Problema jurídico: {problema_juridico}
- Fechas clave: {fechas_clave or "Ver documentos"}
- Relato fáctico íntegro del cliente: {relato_hechos}
- Diagnóstico jurídico y auditoría de plazos/trampas: {json.dumps(diagnostico, ensure_ascii=False)[:6000]}
- Estrategia jurídica integral (Plan A, Plan B, antinomias, audiencia y vulnerabilidades): {json.dumps(estrategia, ensure_ascii=False)[:8500]}
- Refinamientos estratégicos incorporados: {json.dumps([r.get("elemento_defensa_incorporado") for r in refinamientos], ensure_ascii=False)}

FICHA CONSOLIDADA Y ANÁLISIS TÉCNICO-FORENSE (CAPA 11 — OBLIGATORIO AUTO-LLENAR):
{json.dumps(dossier_consolidado or {}, ensure_ascii=False)[:12000]}
Datos complementarios resueltos de generales de ley y autoridad:
{json.dumps(extra_dossier, ensure_ascii=False)}

DOCUMENTOS ÍNTEGROS / EXTRACTOS PRESERVADOS DE LA BÓVEDA DOCUMENTAL (CAPA 8 — LEER DETALLES LITERALES AQUÍ):
{docs_excerpts}

RESUMEN DE ENTIDADES Y CONTRADICCIONES (CAPA 8):
- Entidades extraídas: {json.dumps(verified_entities, ensure_ascii=False)}
- Matriz contradictoria: {json.dumps(cruce_expediente or {}, ensure_ascii=False)[:4000]}
{anexos_context_line}

DATOS FINALES AUTO-LLENADOS DE PARTES, PROCESO Y ABOGADO (USAR LITERALMENTE; BUSCAR EN DOCUMENTOS ANTES DE USAR [COMPLETAR: ...]):
{json.dumps(datos.model_dump(), ensure_ascii=False)}

INSTRUCCIONES DIRECTAS DEL ABOGADO PARA ESTE ESCRITO (PRIORIDAD MÁXIMA):
{instrucciones or "Ninguna"}

{anchors_block}

FUENTES NORMATIVAS Y JURISPRUDENCIALES VERIFICADAS (ÚNICAS SENTENCIAS CITABLES — CON EXTRACTOS LITERALES):
- Normativa: {json.dumps(norms_verif, ensure_ascii=False)[:4500]}
- Jurisprudencia: {json.dumps(rulings_verif, ensure_ascii=False)[:6500]}

{reglas_bloque}

Devuelve ÚNICAMENTE JSON válido con esta estructura:
{{
  "titulo_documento": "...",
  "encabezado_autoridad": "SEÑOR/A ...",
  "referencia_causa": "JUICIO N.° ... / CAUSA N.° ... / NDD N.° ... (según corresponda)",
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
  "anexos": {anexos_json_hint},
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
            preferred_model=getattr(self.settings, "GEMINI_PRIMARY_MODEL", None) or self.settings.GEMINI_MODEL_REASONING,
            telemetry=telemetry,
            thinking_level=getattr(self.settings, "GEMINI_THINKING_LEVEL", "high"),
            deep_reasoning=True,
            timeout_seconds=max(getattr(self.settings, "GEMINI_TIMEOUT_SECONDS", 90.0), 90.0),
            max_output_tokens=getattr(self.settings, "GEMINI_MAX_OUTPUT_TOKENS", 65536),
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
                    organo_full = format_court_full_name(p.organo)
                    fecha_txt = f" ({p.fecha_o_anio})" if getattr(p, "fecha_o_anio", "") else ""
                    jur_lines.append(
                        f'{organo_full} — {p.identificador}{fecha_txt} ({p.ubicacion_extracto}) [{p.direccion_estrategica}]: '
                        f'"{p.extracto_literal_verificado}". {p.por_que_sirve_en_este_caso}'
                    )
        else:
            for j in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas):
                organo_full = format_court_full_name(j.organo)
                ext = getattr(j, "extracto_literal_verificado", "")
                ubic = getattr(j, "ubicacion_extracto", "") or "Cuerpo del fallo verificado"
                como = getattr(j, "como_citar_en_escrito", "")
                if como:
                    jur_lines.append(como)
                elif ext:
                    jur_lines.append(
                        f'{organo_full} — {j.numero_sentencia} ({ubic}) [{j.clasificacion}]: "{ext}".'
                    )
                else:
                    jur_lines.append(
                        f"{organo_full} — {j.numero_sentencia} ({ubic}) [{j.clasificacion}]: {j.ratio_decidendi[:220]}"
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
            s106_suffix = " (Sentencia CCE 106-20-IN/24)" if _bundle_has_ruling(bundle, "106-20-IN/24") else ""
            peticiones = [
                f"Se señale día y hora para la audiencia única oral y contradictoria conforme al Art. 644 del COIP.",
                f"En sentencia se ratifique mi estado constitucional de inocencia (Art. 76.2 CRE) por atipicidad (Art. 25 COIP y Art. 57 LOTTTSV), dejando sin efecto la boleta N.° {boleta}, la multa y reducción de puntos.",
                f"Se disponga el levantamiento inmediato de la retención vehicular y se gire el correspondiente oficio de devolución al Centro de Retención Vehicular sin cobro de valores derivados de una retención improcedente{s106_suffix}.",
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

        elif tipo == "CONTESTACION_DEMANDA_COGEP":
            juez_txt = f"\n(Atn. {extra['juez_o_fiscal']})" if extra.get("juez_o_fiscal") else ""
            encabezado = (
                f"SEÑOR/A JUEZ/A DE LA {unidad_judicial.upper()}{juez_txt}"
                if unidad_judicial
                else f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {canton.upper()}{juez_txt}"
            )
            is_sumario_ninez = any(
                k in f"{matter_nombre} {problema_juridico} {relato_hechos}".lower()
                for k in ("alimentos", "niñez", "familia", "paternidad", "tenencia", "visitas", "sumario")
            )
            via_txt = (
                "en el procedimiento sumario dentro del término legal previsto en el Art. 333 numeral 3 del COGEP"
                if is_sumario_ninez
                else "cumpliendo oportunamente los requisitos previstos en los Arts. 151 y 152 del COGEP"
            )
            referencia = f"JUICIO N.° {satje} — CONTESTACIÓN A LA DEMANDA"
            tel_txt = f", teléfono {extra.get('telefono')}" if extra.get("telefono") else ""
            edad_intro = f" ({edad_nac})" if edad_nac else ""
            ec_txt = f", de estado civil {extra['estado_civil']}" if extra.get("estado_civil") else ""
            prof_txt = f", ocupación {extra['profesion_ocupacion']}" if extra.get("profesion_ocupacion") else ""
            intro = (
                f"Yo, {nombre_actor}, ecuatoriano/a, mayor de edad{edad_intro}, portador/a de la cédula de ciudadanía / RUC N.° {cedula_actor}"
                f"{ec_txt}{prof_txt}, domiciliado/a en {domicilio_actor}{tel_txt}, con correo electrónico {correo_actor}, "
                f"dentro de la causa N.° {satje} instaurada en mi contra por {nombre_contraparte} (C.C./RUC {cedula_contraparte}), "
                f"comparezco ante su Autoridad, {via_txt}, y presento formal CONTESTACIÓN A LA DEMANDA:"
            )
            excepciones_list = (
                list(estrategia.get("bloque_accionado", {}).get("excepciones_previas") or [])
                or ["Con lealtad procesal, no deduzco excepciones previas meramente dilatorias (Art. 153 COGEP), solicitando sin perjuicio de ello el saneamiento procesal oportuno en Audiencia (Art. 294 / Art. 333.4 COGEP) frente a cualquier error material de sorteo o cuantía."]
            )
            defensa_fondo = (
                (estrategia.get("bloque_accionado") or {}).get("defensa_de_fondo")
                or f"Niego pura, simple y categóricamente todos los fundamentos de hecho y pretensiones económicas desproporcionadas no acreditadas por {nombre_contraparte}, objetando expresamente la autenticidad y eficacia probatoria de documentos simples (Art. 151 COGEP)."
            )
            dual_planes = estrategia.get("estrategia_dual_planes") or {}
            plan_a = dual_planes.get("plan_a_estrategia_principal") or ""
            plan_b = dual_planes.get("plan_b_estrategia_subsidiaria") or ""
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="IDENTIFICACIÓN DE LA CAUSA Y GENERALES DE LEY DEL DEMANDADO (ART. 151 COGEP)",
                    parrafos=[
                        f"Causa N.° {satje} | Unidad Judicial: {unidad_judicial or canton} | Cuantía fijada en la demanda: {cuantia}.",
                        f"Compareciente (Demandado/Accionado): {nombre_actor}, C.C./RUC {cedula_actor}, domicilio {domicilio_actor}, correo electrónico {correo_actor}.",
                        f"Parte Actora: {nombre_contraparte}, C.C./RUC {cedula_contraparte}.",
                    ],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="PRONUNCIAMIENTO EXPRESO SOBRE PRETENSIONES, HECHOS Y AUTENTICIDAD DOCUMENTAL (ART. 151 COGEP)",
                    parrafos=[
                        defensa_fondo,
                        f"Controversia jurídica central: {problema_juridico}",
                    ],
                    items_numerados=hechos_list,
                ),
                PleadingSection(
                    numero_romano="III",
                    titulo="EXCEPCIONES PREVIAS Y SANEAMIENTO PROCESAL EN AUDIENCIA (ARTS. 153 Y 294 COGEP)",
                    parrafos=["De conformidad con los Arts. 153, 294 y 333.4 del COGEP, formulo el siguiente pronunciamiento de saneamiento:"],
                    items_numerados=excepciones_list,
                ),
                PleadingSection(
                    numero_romano="IV",
                    titulo="FUNDAMENTOS DE DERECHO, DEFENSA DE FONDO Y JURISPRUDENCIA",
                    parrafos=[*fortalezas_c11[:3], *norm_lines, *jur_lines, *ref_lines],
                ),
                PleadingSection(
                    numero_romano="V",
                    titulo="ANUNCIO Y ACOMPAÑAMIENTO DE MEDIOS PROBATORIOS CON OBJETO Y PERTINENCIA (ARTS. 152, 159 Y 160 COGEP)",
                    parrafos=[
                        "Al amparo de los Arts. 152, 159, 160, 162 y 164 del COGEP anuncio y acompaño con precisión de objeto, pertinencia, conducencia y utilidad los medios probatorios de descargo:"
                    ],
                    items_numerados=[*annexes, *hoja_c11[:3]],
                ),
            ]
            peticiones = [
                f"Tener por contestada oportunamente la demanda dentro del proceso N.° {satje} y admitir íntegramente la prueba documental, pericial y testimonial anunciada (Arts. 151, 152 y 160 COGEP).",
                plan_a or f"Plan Principal (Plan A): Desechar por improcedentes las pretensiones excesivas o no acreditadas de {nombre_contraparte}.",
                plan_b or "Plan Subsidiario (Plan B): En el evento de declararse obligación, fijarla estrictamente acorde a la capacidad económica objetivamente acreditada y parámetros legales vigentes.",
                *(["Instrucción adicional aplicada: " + instrucciones] if instrucciones.strip() else []),
            ]

        elif tipo == "ESCRITO_UNIDAD_JUDICIAL_TRAMITE":
            inst_clean = (instrucciones or "").strip()
            inst_low = inst_clean.lower()
            is_coip = "COIP" in (regimen_procesal or "").upper()
            is_logjcc = "LOGJCC" in (regimen_procesal or "").upper()
            asks_hearing = any(
                k in inst_low
                for k in (
                    "dia y hora",
                    "día y hora",
                    "audiencia",
                    "audeincia",
                    "convocatoria",
                )
            )
            asks_preclusion = "preclusi" in inst_low
            asks_razon = "razon actuarial" in inst_low or "razón actuarial" in inst_low or "siente raz" in inst_low

            if asks_hearing and asks_preclusion:
                doc_title = "SOLICITUD DE DECLARATORIA DE PRECLUSIÓN Y SEÑALAMIENTO DE DÍA Y HORA PARA AUDIENCIA"
            elif asks_hearing:
                doc_title = "SOLICITUD DE SEÑALAMIENTO DE DÍA Y HORA PARA AUDIENCIA"
            elif asks_preclusion:
                doc_title = "SOLICITUD DE DECLARATORIA DE PRECLUSIÓN Y PROSECUCIÓN DE LA CAUSA"
            elif asks_razon:
                doc_title = "SOLICITUD DE RAZÓN ACTUARIAL E IMPULSO PROCESAL"
            else:
                doc_title = "ESCRITO DE IMPULSO PROCESAL Y SOLICITUD DE TRÁMITE"

            encabezado = (
                f"SEÑOR/A JUEZ/A DE LA {unidad_judicial.upper()}"
                if unidad_judicial
                else f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {canton.upper()}"
            )
            referencia = f"CAUSA N.° {satje}"
            calidad = "parte demandada / accionada" if _is_defensive_context(postura, tipo) else "parte actora / accionante"
            intro = (
                f"{nombre_actor}, portador/a de la cédula de ciudadanía/RUC N.° {cedula_actor}, "
                f"compareciendo por mis propios derechos en calidad de {calidad} dentro de la causa N.° {satje}, "
                f"seguida conjuntamente con {nombre_contraparte}, ante su Autoridad respetuosamente comparezco y solicito:"
            )

            if is_coip:
                norm_tramite = (
                    "Art. 75, Art. 76 numeral 7, Art. 82 y Art. 169 de la Constitución de la República del Ecuador; "
                    "Art. 20 del Código Orgánico de la Función Judicial (principio de celeridad); y "
                    "Arts. 560, 563 y 644 del COIP respecto a la oralidad y convocatoria oportuna a audiencia."
                )
            elif is_logjcc:
                norm_tramite = (
                    "Art. 75, Art. 82 y Art. 86 numeral 2 literales a) y b) de la Constitución de la República del Ecuador; "
                    "Art. 20 del Código Orgánico de la Función Judicial; y Arts. 4, 8 y 13 de la LOGJCC sobre celeridad y señalamiento inmediato de audiencia pública."
                )
            else:
                norm_tramite = (
                    "Arts. 75, 82 y 169 de la Constitución de la República del Ecuador (tutela judicial efectiva, seguridad jurídica y celeridad); "
                    "Art. 20 del Código Orgánico de la Función Judicial (principio de celeridad); y "
                    "Arts. 75, 76, 77, 151 inciso cuarto, 164, 351, 353 y 354 inciso primero del Código Orgánico General de Procesos (COGEP), según la vía aplicable."
                )

            objeto_desc = (
                "Encontrándose fenecidos los términos legales y judiciales previos dentro de la presente causa, "
                "corresponde sentar razón actuarial de su vencimiento, dar el trámite pendiente a los escritos oportunamente presentados "
                "y señalar de manera inmediata DÍA Y HORA para que tenga lugar la Audiencia correspondiente."
                if asks_hearing
                else (
                    f"Comparezco dentro de la causa N.° {satje} con el objeto puntual de requerir lo siguiente: "
                    f"{inst_clean or 'impulso procesal y prosecución inmediata del trámite correspondiente al estado de la causa'}."
                )
            )
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="ANTECEDENTES PROCESALES",
                    parrafos=[
                        objeto_desc,
                        *(
                            [f"Pedido procesal específico atendido: {inst_clean}."]
                            if inst_clean and not asks_hearing
                            else []
                        ),
                    ],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="FUNDAMENTACIÓN JURÍDICA",
                    parrafos=[
                        f"Sustento constitucional y legal aplicable: {norm_tramite}",
                        *norm_lines[:2],
                    ],
                ),
            ]
            peticiones = []
            if asks_preclusion:
                peticiones.append(
                    "Que por Secretaría se siente razón del vencimiento de los términos conferidos y se declare precluida la facultad procesal extemporánea de la contraparte conforme a los Arts. 75, 76, 77, 151 inciso cuarto y 164 del COGEP."
                )
            if asks_hearing:
                peticiones.append(
                    f"Que se sirva señalar de manera inmediata DÍA Y HORA dentro del término de ley para la realización de la Audiencia correspondiente dentro de la causa N.° {satje}, disponiendo su notificación oportuna a todas las partes procesales."
                )
            elif asks_razon:
                peticiones.append(
                    f"Que el/la Actuario/a de esta Unidad Judicial siente razón actuarial del estado actual de los términos y notificaciones dentro de la causa N.° {satje}."
                )
            else:
                peticiones.append(
                    f"Que se sirva proveer favorablemente el presente escrito de trámite e impulsar de inmediato la prosecución de la causa N.° {satje}: {inst_clean or 'conforme corresponda al estado procesal'}."
                )
            doc_anexos: List[str] = []

            return GeneratedPleadingStructure(
                titulo_documento=doc_title,
                encabezado_autoridad=encabezado,
                referencia_causa=referencia,
                compareciente_introduccion=intro,
                secciones=secciones,
                peticiones_concretas=peticiones,
                anexos=doc_anexos,
                bloque_notificaciones=notifs,
                firma_compareciente=firma_comp,
                firma_abogado=firma_abg,
            )

        else:
            # Plantilla adaptada para ACCION_DE_PROTECCION_LOGJCC y ESCRITO_FISCALIA_IMPULSO_O_DEFENSA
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
            for idx, raw_sec_title in enumerate(tpl.secciones_obligatorias[:-1], start=1):
                roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"][idx - 1]
                sec_title = re.sub(r"^[IVX]+\.\s*", "", raw_sec_title.strip())
                if "001-16-PJO-CC" in sec_title and not _bundle_has_ruling(bundle, "001-16-PJO-CC"):
                    sec_title = sec_title.replace(" / SENTENCIA 001-16-PJO-CC", "").replace("SENTENCIA 001-16-PJO-CC", "").strip()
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
