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
        request: PleadingGenerateRequest,
        telemetry: CaseTelemetry,
    ) -> Tuple[GeneratedPleadingStructure, str, List[str], Dict[str, Any], str]:
        matter = get_matter_or_default(materia_id)
        tpl = TEMPLATES_BY_ID[request.tipo_escrito]
        datos = request.datos_partes_y_abogado or DatosPartesYAbogado()
        verified_entities = _collect_verified_entities(docs_rows)
        annexes = _build_annex_list(docs_rows)

        if self.settings.use_live_llm:
            struct, model_used = await self._call_gemini_pleading(
                matter_nombre=matter.nombre,
                regimen_procesal=matter.regimen_procesal,
                prohibiciones=matter.prohibiciones_regimen,
                canton=canton,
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
                canton=canton,
                postura=postura,
                relato_hechos=relato_hechos,
                fechas_clave=fechas_clave,
                problema_juridico=problema_juridico,
                bundle=bundle,
                estrategia=estrategia,
                refinamientos=refinamientos,
                docs_rows=docs_rows,
                cruce_expediente=cruce_expediente,
                verified_entities=verified_entities,
                annexes=annexes,
                datos=datos,
                tpl=tpl,
                instrucciones=request.instrucciones_adicionales,
            )
            model_used = "deterministic_fallback"
            telemetry.provider_mode = "deterministic_fallback"
            telemetry.model_used = model_used

        # Garantizar anexos reales de Capa 8
        if not struct.anexos or (docs_rows and len(struct.anexos) < len(annexes)):
            struct.anexos = annexes

        markdown = structure_to_markdown(struct)
        placeholders = extract_placeholders(markdown)
        compliance = _audit_pleading_compliance(
            markdown, tipo_escrito=request.tipo_escrito, regimen_procesal=matter.regimen_procesal
        )
        return struct, markdown, placeholders, compliance, model_used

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
            "REGLA DE INTEGRIDAD FORENSE ABSOLUTA: PROHIBIDO inventar cédulas, nombres, domicilios, números SATJE, NDD, boletas o sentencias. "
            "Todo dato requerido por la ley que no conste en los datos suministrados o en la Bóveda Documental DEBE ir marcado exactamente "
            "entre corchetes y mayúsculas así: [COMPLETAR: DESCRIPCIÓN DEL DATO]. "
            f"RÉGIMEN PROCESAL: {regimen_procesal}. {' | '.join(prohibiciones)}"
        )

        norms_verif = [n.model_dump() for n in bundle.normativa_verificada]
        rulings_verif = [r.model_dump() for r in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)]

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
- Diagnóstico: {json.dumps(diagnostico, ensure_ascii=False)[:2500]}
- Estrategia jurídica (incluyendo afinamientos): {json.dumps(estrategia, ensure_ascii=False)[:4000]}
- Refinamientos previos: {json.dumps([r.get("elemento_defensa_incorporado") for r in refinamientos], ensure_ascii=False)}

BÓVEDA DOCUMENTAL (CAPA 8):
- Entidades reales extraídas: {json.dumps(verified_entities, ensure_ascii=False)}
- Documentos reales y resúmenes: {json.dumps([{k: d[k] for k in ("nombre_archivo", "origen", "categoria_documental", "resumen_probatorio")} for d in docs_rows], ensure_ascii=False)}
- Matriz contradictoria: {json.dumps(cruce_expediente or {}, ensure_ascii=False)[:2500]}
- Anexos obligatorios: {json.dumps(annexes, ensure_ascii=False)}

DATOS DE PARTES Y ABOGADO PROPORCIONADOS POR EL USUARIO (lo vacío DEBE ir como [COMPLETAR: ...]):
{json.dumps(datos.model_dump(), ensure_ascii=False)}

INSTRUCCIONES ADICIONALES DEL ABOGADO:
{instrucciones or "Ninguna"}

FUENTES NORMATIVAS Y JURISPRUDENCIALES VERIFICADAS (ÚNICAS SENTENCIAS CITABLES):
- Normativa: {json.dumps(norms_verif, ensure_ascii=False)[:3000]}
- Jurisprudencia: {json.dumps(rulings_verif, ensure_ascii=False)[:2500]}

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
        verified_entities: Dict[str, List[str]],
        annexes: List[str],
        datos: DatosPartesYAbogado,
        tpl: PleadingTemplate,
        instrucciones: str,
    ) -> GeneratedPleadingStructure:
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

        nombre_contraparte = datos.nombre_contraparte.strip() or "[COMPLETAR: NOMBRE DE LA CONTRAPARTE / ENTIDAD]"
        cedula_contraparte = datos.cedula_ruc_contraparte.strip() or "[COMPLETAR: CÉDULA O RUC DE LA CONTRAPARTE]"
        citacion_contraparte = datos.direccion_citacion_contraparte.strip() or "[COMPLETAR: DIRECCIÓN EXACTA PARA CITACIÓN / NOTIFICACIÓN]"

        satje = _val(datos.numero_proceso_satje, verified_entities["numeros_juicio_satje"], "NÚMERO DE PROCESO SATJE")
        ndd = _val(datos.numero_ndd, verified_entities["noticias_del_delito"], "NÚMERO DE NOTICIA DEL DELITO (NDD)")
        boleta = _val(datos.numero_boleta, verified_entities["numeros_boleta"], "NÚMERO DE BOLETA DE CITACIÓN")
        fecha_boleta = _val(datos.fecha_boleta, verified_entities["fechas_exactas"], "FECHA Y HORA DE LA CITACIÓN")
        cuantia = _val(datos.cuantia, verified_entities["montos"], "CUANTÍA DEL PROCESO EN USD")

        nombre_abogado = datos.nombre_abogado.strip() or "[COMPLETAR: NOMBRE DEL ABOGADO PATROCINADOR]"
        matricula = datos.matricula_abogado.strip() or "[COMPLETAR: MATRÍCULA PROFESIONAL / FORO]"
        casillero = datos.casillero_judicial.strip() or "[COMPLETAR: CASILLERO JUDICIAL FÍSICO O ELECTRÓNICO]"
        correo_abogado = datos.correo_abogado.strip() or "[COMPLETAR: CORREO ELECTRÓNICO DEL ABOGADO]"

        norm_lines = [
            f"{n.cuerpo_normativo} ({n.articulo}): {n.contenido_verificado[:240]}"
            for n in bundle.normativa_verificada
        ] or [f"Constitución de la República del Ecuador y normativa vigente aplicable a {matter_nombre}."]

        jur_lines = [
            f"{j.organo} — {j.numero_sentencia} [{j.clasificacion}]: {j.ratio_decidendi[:220]}"
            for j in (bundle.sentencias_favorables + bundle.sentencias_adversas_criticas)
        ]

        contradicciones = (cruce_expediente or {}).get("contradicciones_detectadas", [])
        contrad_lines = [
            f"Contradicción verificada entre '{c['archivo_contraparte']}' y '{c['archivo_propio_o_relato']}' ({c['fecha_o_parrafo_referencia']}): {c['afirmacion_contraparte']} vs. {c['dato_verificado_propio']}."
            for c in contradicciones
        ]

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
        if docs_rows:
            hechos_list.append(
                "Hechos documentados en expediente: "
                + "; ".join(f"{d['nombre_archivo']} ({d['resumen_probatorio']})" for d in docs_rows)
            )
        if contrad_lines:
            hechos_list.extend(contrad_lines)

        tipo = tpl.tipo_escrito

        if tipo == "IMPUGNACION_CONTRAVENCION_TRANSITO_COIP":
            encabezado = f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL DE CONTRAVENCIONES DE TRÁNSITO DEL CANTÓN {canton.upper()}"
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
            encabezado = f"SEÑOR/A FISCAL PROVINCIAL / FISCAL DE TURNO DE LA FISCALÍA GENERAL DEL ESTADO DEL CANTÓN {canton.upper()}"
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
                    parrafos=[f"Problema jurídico / tipicidad preliminar: {problema_juridico}", *norm_lines, *jur_lines],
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
            encabezado = f"SEÑOR/A JUEZ/A DE LA UNIDAD JUDICIAL COMPETENTE DEL CANTÓN {canton.upper()}"
            referencia = f"DEMANDA — {matter_nombre.upper()}"
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía / RUC N.° {cedula_actor}, "
                f"domiciliado en {domicilio_actor}, con correo electrónico {correo_actor}, comparezco y presento "
                "formal DEMANDA cumpliendo todos los requisitos del Art. 142 del Código Orgánico General de Procesos (COGEP):"
            )
            secciones = [
                PleadingSection(
                    numero_romano="I",
                    titulo="DESIGNACIÓN DE LA O DEL JUZGADOR (ART. 142.1 COGEP)",
                    parrafos=[encabezado],
                ),
                PleadingSection(
                    numero_romano="II",
                    titulo="GENERALES DE LEY DEL ACTOR Y DOMICILIO JUDICIAL / ELECTRÓNICO (ART. 142.2 Y 142.3 COGEP)",
                    parrafos=[f"Actor: {nombre_actor}, C.C./RUC {cedula_actor}, estado civil [COMPLETAR: ESTADO CIVIL], profesión/ocupación [COMPLETAR: PROFESIÓN], domicilio {domicilio_actor}, correo {correo_actor}, casillero {casillero}."],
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
                    parrafos=[f"Análisis jurídico: {problema_juridico}", *norm_lines, *jur_lines, *ref_lines],
                ),
                PleadingSection(
                    numero_romano="VI",
                    titulo="ANUNCIO DE LOS MEDIOS DE PRUEBA (ART. 142.7 Y 142.8 COGEP)",
                    parrafos=["Con fundamento en los Arts. 142.7, 159 y 160 del COGEP anuncio:"],
                    items_numerados=[
                        f"Prueba Documental: {'; '.join(annexes)}.",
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
            encabezado = tpl.encabezado_tipo.format(CANTON=canton.upper(), SATJE=satje, NDD=ndd)
            referencia = (
                f"NOTICIA DEL DELITO N.° {ndd}"
                if "FISCALIA" in tipo
                else ("" if tipo == "ACCION_DE_PROTECCION_LOGJCC" else f"CAUSA N.° {satje}")
            )
            intro = (
                f"Yo, {nombre_actor}, portador de la cédula de ciudadanía N.° {cedula_actor}, "
                f"domiciliado en {domicilio_actor}, comparezco ante su Autoridad y expongo:"
            )
            secciones = []
            for idx, sec_title in enumerate(tpl.secciones_obligatorias[:-1], start=1):
                roman = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX"][idx - 1]
                sec_parrafos = [f"En cumplimiento de {sec_title}:"]
                sec_items: List[str] = []
                if "HECHO" in sec_title or "ANTECEDENTES" in sec_title or "ACTO" in sec_title:
                    sec_items = hechos_list
                elif "FUNDAMENT" in sec_title or "DERECHOS" in sec_title or "DEFENSA" in sec_title:
                    sec_parrafos.extend([problema_juridico, *norm_lines, *jur_lines, *ref_lines])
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
                    sec_items = annexes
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
