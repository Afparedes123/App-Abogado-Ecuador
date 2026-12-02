import re
from typing import List, Tuple

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import LEGAL_MATTERS, LegalMatter, get_matter_or_default
from app.schemas.diagnosis import DiagnosisPayload, DiagnosisRequest, HechoRelevante
from app.services.gemini_client import generate_structured_with_gemini


class GeminiStructuredGenerator:
    """Motor de Capa 3: extrae hechos cronológicos, problema jurídico, artículos clave y alertas."""

    @property
    def settings(self):
        return get_settings()

    async def generate_diagnosis(
        self,
        request: DiagnosisRequest,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[DiagnosisPayload, str]:
        matter = get_matter_or_default(request.materia_id)

        if self.settings.use_live_llm:
            # Prohibido capturar excepciones en silencio cuando GEMINI_API_KEY está configurada
            payload, model_used = await self._call_gemini(
                request, matter, telemetry, dossier_summary=dossier_summary
            )
            telemetry.provider_mode = "gemini_live"
            telemetry.model_used = model_used
            return payload, f"gemini_live ({model_used})"

        payload = self._deterministic_fallback(
            request, matter, dossier_summary=dossier_summary
        )
        telemetry.provider_mode = "deterministic_fallback"
        telemetry.model_used = "deterministic_fallback"
        return payload, "deterministic_fallback"

    async def _call_gemini(
        self,
        request: DiagnosisRequest,
        matter: LegalMatter,
        telemetry: CaseTelemetry,
        dossier_summary: str = "",
    ) -> Tuple[DiagnosisPayload, str]:
        matters_summary = ", ".join([f"{m.id} ({m.nombre})" for m in LEGAL_MATTERS])

        system_instruction = (
            "Eres un abogado litigante senior especialista exclusivamente en Derecho vigente de la República del Ecuador. "
            "Tu análisis debe ser quirúrgico, fácticamente profundo y procesalmente exacto. "
            "PROHIBIDO usar frases genéricas, recortar el relato o mezclar regímenes procesales (por ejemplo, jamás aplicar COGEP a contravenciones/delitos del COIP). "
            "PROHIBIDO citar leyes derogadas o legislación extranjera."
        )

        dossier_block = (
            f"\nEXPEDIENTE DOCUMENTAL VERIFICADO (CAPA 8 — HECHOS, ENTIDADES Y CONTRADICCIONES):\n{dossier_summary}\n"
            if dossier_summary.strip()
            else ""
        )

        prompt = f"""
Analiza el siguiente caso bajo la materia seleccionada: {matter.nombre} (id: {matter.id}).
RÉGIMEN PROCESAL OBLIGATORIO: {matter.regimen_procesal}
PROHIBICIONES DE RÉGIMEN: {" | ".join(matter.prohibiciones_regimen)}
Normativa permitida: {", ".join(matter.normativa_principal + matter.normativa_supletoria)}.
Vías procedimentales de esta materia: {", ".join(matter.vias_procedimentales)}.
Catálogo válido de materias: {matters_summary}.

DATOS COMPLETOS DEL CASO:
- Cantón: {request.canton}
- Fechas clave: {request.fechas_clave or "No especificadas"}
- Documentos disponibles: {request.documentos_disponibles or "No especificados"}
- Relato fáctico íntegro:
{request.relato_hechos}
{dossier_block}

INSTRUCCIONES QUIRÚRGICAS OBLIGATORIAS:
1. Analiza CADA hecho específico del relato (quién pagó a quién, qué dijo cada testigo o pasajero en entrevista, naturaleza sin fines de lucro o comercial, diferencia entre reposición de gasto operativo y contraprestación económica/lucro, contradicciones del parte policial/boleta/acto).
2. Identifica los artículos exactos de la normativa ecuatoriana aplicable (ej. en transporte comercial sin permiso: Art. 386 inciso tercero num. 1 COIP, Art. 57 LOTTTSV sobre contraprestación económica, Art. 25 COIP tipicidad, Art. 644 COIP impugnación en 3 días, Art. 76.2 y 76.7.l CRE).
3. Redacta `problema_juridico_principal` en formato técnico interrogativo citando los artículos nucleares y los hechos específicos del caso (NUNCA una frase genérica).
4. En `articulos_clave` lista los artículos exactos (ej. ["Art. 386 COIP", "Art. 57 LOTTTSV", "Art. 644 COIP"]).
5. En `terminos_busqueda_normativa` genera 2 a 3 consultas específicas con número de artículo y concepto normativo para buscar en portales .gob.ec (ej. ['"Art. 386" COIP transporte "título habilitante"', '"Art. 57" LOTTTSV "transporte comercial" "contraprestación económica"']).
6. En `terminos_busqueda_jurisprudencia` genera 2 a 3 consultas específicas para CCE y CNJ basadas en el núcleo jurídico exacto (ej. ['"Art. 386" COIP "transporte"', '"tipicidad" "contravención de tránsito"']).
7. Devuelve ÚNICAMENTE un JSON válido con esta estructura exacta:
{{
  "hechos_relevantes": [{{"orden": 1, "fecha_aproximada": "...", "hecho": "...", "relevancia_juridica": "..."}}],
  "problema_juridico_principal": "¿...?",
  "subproblemas_conexos": ["..."],
  "via_procedimental_sugerida": "...",
  "organo_competente_sugerido": "...",
  "alertas_caducidad_prescripcion": ["..."],
  "lagunas_probatorias": ["..."],
  "materia_corresponde": true,
  "materia_sugerida_id": null,
  "justificacion_materia": "...",
  "articulos_clave": ["..."],
  "terminos_busqueda_normativa": ["..."],
  "terminos_busqueda_jurisprudencia": ["..."]
}}
"""
        return await generate_structured_with_gemini(
            stage="capa_3_diagnostico",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=DiagnosisPayload,
            preferred_model=self.settings.GEMINI_MODEL_REASONING,
            telemetry=telemetry,
            temperature=0.15,
            allow_flash_quota_fallback=True,
        )

    def _deterministic_fallback(
        self, request: DiagnosisRequest, matter: LegalMatter, dossier_summary: str = ""
    ) -> DiagnosisPayload:
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", request.relato_hechos.strip())
            if len(s.strip()) > 10
        ]
        if not sentences:
            sentences = [request.relato_hechos.strip()]

        hechos = []
        for idx, sent in enumerate(sentences[:8], start=1):
            fecha_match = re.search(
                r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+\d{4})\b",
                sent,
                re.IGNORECASE,
            )
            fecha_str = (
                fecha_match.group(0)
                if fecha_match
                else (request.fechas_clave if idx == 1 and request.fechas_clave else "Secuencia cronológica")
            )
            hechos.append(
                HechoRelevante(
                    orden=idx,
                    fecha_aproximada=fecha_str,
                    hecho=sent,
                    relevancia_juridica=f"Hecho relevante bajo régimen {matter.regimen_procesal} en materia {matter.nombre} ({request.canton}).",
                )
            )

        text_lower = f"{request.relato_hechos} {request.fechas_clave}".lower()
        best_matter = matter
        best_score = sum(1 for kw in matter.palabras_clave if kw in text_lower)
        for candidate in LEGAL_MATTERS:
            score = sum(1 for kw in candidate.palabras_clave if kw in text_lower)
            if score > best_score + 1:
                best_score = score
                best_matter = candidate

        materia_corresponde = best_matter.id == matter.id
        materia_sugerida_id = None if materia_corresponde else best_matter.id
        justificacion = (
            f"Los hechos descritos se subsumen en {matter.nombre} bajo el régimen procesal {matter.regimen_procesal}."
            if materia_corresponde
            else f"Los hechos presentan mayor conexidad sustantiva con {best_matter.nombre}."
        )

        articulos_clave: List[str] = []
        terminos_norm: List[str] = []
        terminos_juris: List[str] = []
        via_sugerida = matter.vias_procedimentales[0]

        # Detección especializada para Tránsito (Art. 386 COIP / Art. 57 LOTTTSV vs Fotorradar)
        if matter.id == "transito" and any(
            kw in text_lower
            for kw in ("transporte comercial", "permiso de oper", "título habilitante", "furgoneta", "pasajero", "386", "lucro", "diésel", "peaje", "fundación")
        ):
            articulos_clave = [
                "Art. 386 COIP",
                "Art. 57 LOTTTSV",
                "Art. 25 COIP",
                "Art. 644 COIP",
                "Art. 76.2 y 76.7.l CRE",
            ]
            terminos_norm = [
                '"Art. 386" COIP transporte "título habilitante"',
                '"Art. 57" LOTTTSV "transporte comercial" "contraprestación económica"',
            ]
            terminos_juris = [
                '"Art. 386" COIP "transporte"',
                '"tipicidad" "contravención de tránsito" "Corte Constitucional"',
            ]
            problema = (
                f"¿Existe tipicidad bajo el Art. 386 inciso tercero numeral 1 del COIP en concordancia con el Art. 57 de la LOTTTSV "
                f"cuando en {request.canton} un vehículo particular traslada integrantes de una fundación sin fines de lucro aportando únicamente "
                f"gastos operativos directos (combustible y peajes) sin contraprestación económica ni lucro para el propietario, "
                f"confirmado en la propia entrevista levantada por el agente?"
            )
            subproblemas = [
                "¿La reposición directa de gastos operativos (diésel y peajes en estación/peaje) configura 'contraprestación económica' en los términos del Art. 57 LOTTTSV o torna atípica la conducta (Art. 25 COIP)?",
                "¿Cumple la boleta/parte policial con el estándar probatorio más allá de toda duda razonable (Art. 5.3 y 5.4 COIP) y garantía de motivación (Art. 76.7.l CRE) cuando la entrevista del pasajero desvirtúa el cobro de tarifa?",
            ]
        else:
            problema = (
                f"¿Cómo debe resolverse en derecho ecuatoriano bajo el régimen {matter.regimen_procesal} ({matter.nombre}) "
                f"en el cantón {request.canton} la controversia derivada de: {sentences[0]}?"
            )
            subproblemas = [
                f"¿Es idónea la vía procedimental ({via_sugerida}) y la competencia en {request.canton}?",
                f"¿Qué estándar probatorio exige el régimen {matter.regimen_procesal} para acreditar los hechos controvertidos?",
            ]

        alertas = []
        if matter.id == "administrativo":
            alertas.append(
                "Verificar término de caducidad de 90 días para acción subjetiva (Art. 306 num. 1 COGEP) o términos de recursos en sede administrativa (COA)."
            )
        elif matter.id == "laboral":
            alertas.append(
                "Verificar prescripción de acciones laborales de 3 años (Art. 635 CT) y 30 días para trámite de visto bueno (Art. 636 CT)."
            )
        elif matter.id == "transito":
            alertas.append(
                "CRÍTICO: En impugnación de contravenciones de tránsito rige el término perentorio de 3 días desde la notificación de la citación (Art. 644 COIP) bajo procedimiento expedito; además, en Art. 386 COIP verificar retención vehicular de 7 días."
            )
        elif matter.id == "penal_vif":
            alertas.append(
                "Verificar plazos de prescripción de la acción penal (Art. 417 COIP), caducidad de prisión preventiva (Art. 541 COIP) o término de 3 días en impugnación contravencional."
            )
        elif matter.id == "constitucional":
            alertas.append(
                "La Acción de Protección no tiene plazo de caducidad (Art. 88 CRE); la Acción Extraordinaria de Protección tiene término de 20 días (Art. 60 LOGJCC)."
            )
        else:
            alertas.append(
                "Verificar plazos de prescripción extintiva o caducidad aplicables en el Código Civil / COGEP."
            )

        lagunas = []
        if not request.fechas_clave.strip():
            lagunas.append("No se precisaron fechas y horas exactas de la detención/citación o notificación para verificar el término legal aplicable.")
        if not request.documentos_disponibles.strip():
            if matter.regimen_procesal == "COIP":
                lagunas.append(
                    "Recabar copia íntegra de la boleta de citación, parte policial/informativo, acta de entrevista del pasajero, matrícula vehicular, estatutos de la fundación y comprobantes de pago directo de diésel/peajes (Arts. 453-455 COIP)."
                )
            else:
                lagunas.append("Recabar documentos habilitantes y medios probatorios anunciables conforme a la normativa aplicable.")
        else:
            lagunas.append(f"Verificar cadena de custodia, certificación o incorporación procesal válida de: {request.documentos_disponibles}.")

        if dossier_summary.strip():
            subproblemas.append(
                "¿Qué impacto probatorio y contradictorio generan los documentos incorporados en la Bóveda Documental (Capa 8)?"
            )
            justificacion = f"{justificacion} Además, se integró el expediente documental verificado:\n{dossier_summary[:600]}"

        return DiagnosisPayload(
            hechos_relevantes=hechos,
            problema_juridico_principal=problema,
            subproblemas_conexos=subproblemas,
            via_procedimental_sugerida=via_sugerida,
            organo_competente_sugerido=f"{matter.organos_competentes[0]} ({request.canton})",
            alertas_caducidad_prescripcion=alertas,
            lagunas_probatorias=lagunas,
            materia_corresponde=materia_corresponde,
            materia_sugerida_id=materia_sugerida_id,
            justificacion_materia=justificacion,
            articulos_clave=articulos_clave,
            terminos_busqueda_normativa=terminos_norm,
            terminos_busqueda_jurisprudencia=terminos_juris,
        )
