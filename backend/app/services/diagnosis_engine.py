import json
import re
from typing import Tuple
import httpx

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.legal_catalog import LEGAL_MATTERS, LegalMatter, get_matter_or_default
from app.schemas.diagnosis import DiagnosisPayload, DiagnosisRequest, HechoRelevante


class GeminiStructuredGenerator:
    """Motor de Capa 3: extrae hechos cronológicos, problema jurídico, vía y alertas."""

    def __init__(self) -> None:
        self.settings = get_settings()

    async def generate_diagnosis(
        self, request: DiagnosisRequest, telemetry: CaseTelemetry
    ) -> Tuple[DiagnosisPayload, str]:
        matter = get_matter_or_default(request.materia_id)

        if self.settings.use_live_llm:
            try:
                payload = await self._call_gemini(request, matter, telemetry)
                telemetry.provider_mode = "gemini_live"
                return payload, "gemini_live"
            except Exception:
                # Respaldo automático determinista si falla la red o cuota de API
                pass

        payload = self._deterministic_fallback(request, matter)
        telemetry.provider_mode = "deterministic_fallback"
        return payload, "deterministic_fallback"

    async def _call_gemini(
        self, request: DiagnosisRequest, matter: LegalMatter, telemetry: CaseTelemetry
    ) -> DiagnosisPayload:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.settings.GEMINI_MODEL}:generateContent?key={self.settings.GEMINI_API_KEY}"
        )
        matters_summary = ", ".join([f"{m.id} ({m.nombre})" for m in LEGAL_MATTERS])
        prompt = f"""
Eres un abogado litigante senior especialista exclusivamente en Derecho de la República del Ecuador.
Analiza el siguiente relato fáctico bajo la materia seleccionada: {matter.nombre} (id: {matter.id}).
Normativa permitida en esta materia: {", ".join(matter.normativa_principal + matter.normativa_supletoria)}.
Vías procedimentales de esta materia: {", ".join(matter.vias_procedimentales)}.
Catálogo válido de materias: {matters_summary}.

DATOS DEL CASO:
- Cantón: {request.canton}
- Fechas clave: {request.fechas_clave or "No especificadas"}
- Documentos disponibles: {request.documentos_disponibles or "No especificados"}
- Relato fáctico: {request.relato_hechos}

REGLAS ESTRICTAS:
1. Opera EXCLUSIVAMENTE con derecho vigente ecuatoriano (CRE, COGEP, COIP, CT, CC, COA, LOGJCC, etc.). Prohibido citar leyes derogadas (ej. Código de Procedimiento Civil) o leyes extranjeras.
2. Ordena los hechos jurídicamente relevantes cronológicamente.
3. Redacta el problema_juridico_principal en formato técnico interrogativo jurídico.
4. Evalúa si la materia seleccionada corresponde realmente al caso (materia_corresponde). Si corresponde otra del catálogo, indícalo en materia_sugerida_id.
5. Devuelve ÚNICAMENTE un JSON válido con esta estructura exacta:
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
  "justificacion_materia": "..."
}}
"""
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.15,
                "responseMimeType": "application/json",
            },
        }
        async with httpx.AsyncClient(timeout=45.0) as client:
            resp = await client.post(url, json=body)
            resp.raise_for_status()
            data = resp.json()

        usage = data.get("usageMetadata", {})
        telemetry.add_tokens(
            prompt=usage.get("promptTokenCount", 0),
            completion=usage.get("candidatesTokenCount", 0),
        )
        raw_text = data["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(raw_text)
        return DiagnosisPayload.model_validate(parsed)

    def _deterministic_fallback(
        self, request: DiagnosisRequest, matter: LegalMatter
    ) -> DiagnosisPayload:
        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", request.relato_hechos.strip())
            if len(s.strip()) > 10
        ]
        if not sentences:
            sentences = [request.relato_hechos.strip()]

        hechos = []
        for idx, sent in enumerate(sentences[:6], start=1):
            fecha_match = re.search(
                r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|octubre|noviembre|diciembre)\s+de\s+\d{4})\b",
                sent,
                re.IGNORECASE,
            )
            fecha_str = fecha_match.group(0) if fecha_match else (request.fechas_clave[:40] if idx == 1 and request.fechas_clave else "Secuencia cronológica")
            hechos.append(
                HechoRelevante(
                    orden=idx,
                    fecha_aproximada=fecha_str,
                    hecho=sent,
                    relevancia_juridica=f"Elemento fáctico relevante para determinar la procedencia en materia {matter.nombre} ante la jurisdicción de {request.canton}.",
                )
            )

        # Detectar si otra materia encaja mejor por palabras clave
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
            f"Los hechos descritos se subsumen adecuadamente en la rama de {matter.nombre} conforme a {', '.join(matter.normativa_principal[:2])}."
            if materia_corresponde
            else f"Aunque seleccionaste {matter.nombre}, los hechos presentan mayor conexidad sustantiva con {best_matter.nombre}."
        )

        # Alertas de caducidad / prescripción por materia
        alertas = []
        if matter.id == "administrativo":
            alertas.append(
                "Verificar término de caducidad de 90 días para la acción subjetiva o de plena jurisdicción (Art. 306 num. 1 COGEP) desde la notificación del acto administrativo."
            )
        elif matter.id == "laboral":
            alertas.append(
                "Verificar prescripción de acciones laborales de 3 años desde la terminación de la relación laboral (Art. 635 del Código del Trabajo) y 30 días para trámite de visto bueno (Art. 636 CT)."
            )
        elif matter.id == "transito":
            alertas.append(
                "CRÍTICO: En impugnación de contravenciones de tránsito rige el término perentorio de 3 días desde la notificación de la citación (Art. 644 COIP)."
            )
        elif matter.id == "constitucional":
            alertas.append(
                "La Acción de Protección no tiene plazo de caducidad, pero la inmediatez fortalece la demostración de gravedad y daño; si se trata de Acción Extraordinaria de Protección rige el término de 20 días (Art. 60 LOGJCC)."
            )
        else:
            alertas.append(
                "Verificar plazos de prescripción extintiva de la acción o caducidad aplicables en el Código Civil / COGEP según la fecha de exigibilidad de la obligación."
            )

        lagunas = []
        if not request.fechas_clave.strip():
            lagunas.append("No se precisaron fechas exactas de notificación, suscripción o hecho generador para el cómputo de términos.")
        if not request.documentos_disponibles.strip():
            lagunas.append("No se detallan documentos habilitantes ni medios probatorios documentales o testimoniales anunciables conforme al Art. 142 num. 7 COGEP.")
        else:
            lagunas.append(f"Confirmar autenticidad, certificación o materialización notarial (Art. 202 COGEP) de: {request.documentos_disponibles}.")

        problema = (
            f"¿Procede tutelar la pretensión derivada de los hechos relatados en materia {matter.nombre} "
            f"en el cantón {request.canton}, conforme a la {matter.normativa_principal[0]} y el ordenamiento jurídico ecuatoriano vigente?"
        )

        subproblemas = [
            f"¿Cuál es la vía procedimental idónea ({matter.vias_procedimentales[0]}) y la competencia territorial en {request.canton}?",
            "¿Qué estándar probatorio y carga de la prueba exige la normativa ecuatoriana vigente para acreditar los hechos controvertidos?",
        ]

        return DiagnosisPayload(
            hechos_relevantes=hechos,
            problema_juridico_principal=problema,
            subproblemas_conexos=subproblemas,
            via_procedimental_sugerida=matter.vias_procedimentales[0],
            organo_competente_sugerido=f"{matter.organos_competentes[0]} ({request.canton})",
            alertas_caducidad_prescripcion=alertas,
            lagunas_probatorias=lagunas,
            materia_corresponde=materia_corresponde,
            materia_sugerida_id=materia_sugerida_id,
            justificacion_materia=justificacion,
        )
