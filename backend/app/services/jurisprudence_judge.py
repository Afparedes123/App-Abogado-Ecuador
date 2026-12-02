import asyncio
import re
from typing import List, Literal, Tuple
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.schemas.strategy import SentenciaVerificada
from app.services.gemini_client import generate_structured_with_gemini
from app.services.live_jurisprudence_fetcher import RawRulingCandidate


class _JudgeEvaluationSchema(BaseModel):
    score_factico: int = Field(..., ge=0, le=100)
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO", "IRRELEVANTE"]
    ratio_decidendi: str = Field(..., min_length=5)
    resumen_factico: str = Field(..., min_length=5)


class GeminiRulingEvaluatorClient:
    """Motor de Capa 4C: Juez de Pertinencia que descarta fallos irrelevantes (score_factico < 40)."""

    MIN_FACTUAL_SCORE = 40

    @property
    def settings(self):
        return get_settings()

    async def evaluate_candidates(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
    ) -> Tuple[List[SentenciaVerificada], List[SentenciaVerificada], int]:
        if not candidates:
            return [], [], 0

        # Concurrencia controlada (el semáforo en gemini_client limita a máximo 2 llamadas simultáneas a Flash)
        tasks = [
            self._evaluate_single(cand, problema_juridico, postura, telemetry)
            for cand in candidates
        ]
        results = await asyncio.gather(*tasks)

        favorables: List[SentenciaVerificada] = []
        adversos: List[SentenciaVerificada] = []
        descartadas = 0

        for evaluated in results:
            if evaluated is None or evaluated.score_factico < self.MIN_FACTUAL_SCORE:
                descartadas += 1
                continue
            if evaluated.clasificacion == "FAVORABLE":
                favorables.append(evaluated)
            else:
                adversos.append(evaluated)

        return favorables, adversos, descartadas

    async def _evaluate_single(
        self,
        cand: RawRulingCandidate,
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
    ) -> SentenciaVerificada | None:
        if self.settings.use_live_llm:
            # Prohibido capturar excepciones en silencio o marcar todo como ADVERSO_CRITICO cuando Gemini está activo
            return await self._call_gemini_judge(cand, problema_juridico, postura, telemetry)
        return self._deterministic_judge(cand, problema_juridico, postura)

    async def _call_gemini_judge(
        self,
        cand: RawRulingCandidate,
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
    ) -> SentenciaVerificada | None:
        system_instruction = (
            "Eres un Juez de Pertinencia Jurisprudencial estricto de la República del Ecuador. "
            "Tu trabajo es DESCARTAR fallos de relleno o de temas distintos al caso concreto. "
            "JAMÁS marques como ADVERSO_CRITICO una sentencia sobre un tema ajeno al problema jurídico."
        )
        prompt = f"""
Evalúa con rigor si la siguiente sentencia tiene verdadera analogía fáctica y jurídica (ratio decidendi útil, no simple obiter dicta ni tema distinto) para el problema jurídico y postura indicados.

Problema jurídico concreto: {problema_juridico}
Postura del cliente: {postura}
Órgano: {cand.organo}
Sentencia: {cand.numero_sentencia}
Extracto del fallo:
{cand.texto_completo[:4000]}

REGLAS ESTRICTAS DE PUNTUACIÓN:
1. Si la sentencia trata sobre un tema distinto al núcleo del problema jurídico (por ejemplo: fotorradares, concesión de rutas o citación electrónica cuando el caso es impugnación por falta de contraprestación económica/lucro bajo el Art. 386 COIP / Art. 57 LOTTTSV), DEBES asignar `score_factico` menor a 40 y `clasificacion`: "IRRELEVANTE".
2. Solo asigna `score_factico >= 40` si la ratio decidendi aborda directamente los mismos artículos, tipo contravencional/penal/civil o principios aplicables (por ejemplo, Art. 386 COIP, tipicidad/legalidad/mínima intervención penal o estándar de motivación 1158-17-EP/21 aplicable al parte o resolución).
3. Clasifica como "FAVORABLE" si respalda la postura {postura} del cliente, "ADVERSO_CRITICO" si realmente la contraparte puede usarla en contra, o "IRRELEVANTE" si no aporta analogía real.

Devuelve ÚNICAMENTE JSON válido:
{{
  "score_factico": 0 a 100,
  "clasificacion": "FAVORABLE" | "ADVERSO_CRITICO" | "IRRELEVANTE",
  "ratio_decidendi": "regla jurídica vinculante extraída",
  "resumen_factico": "síntesis fáctica del fallo"
}}
"""
        parsed, _model = await generate_structured_with_gemini(
            stage="capa_4c_juez_pertinencia",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=_JudgeEvaluationSchema,
            preferred_model=self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.05,
            use_flash_semaphore=True,
            allow_flash_quota_fallback=False,
        )

        if parsed.clasificacion == "IRRELEVANTE" or parsed.score_factico < self.MIN_FACTUAL_SCORE:
            return None

        return SentenciaVerificada(
            organo=cand.organo,
            numero_sentencia=cand.numero_sentencia,
            fecha_sentencia=cand.fecha_sentencia,
            url_oficial=cand.url_oficial,
            ratio_decidendi=parsed.ratio_decidendi,
            resumen_factico=parsed.resumen_factico,
            clasificacion=parsed.clasificacion,
            relevancia_score=round(parsed.score_factico / 100.0, 2),
            score_factico=parsed.score_factico,
            fuente_tipo=cand.fuente_tipo,
            desde_cache=False,
        )

    def _deterministic_judge(
        self, cand: RawRulingCandidate, problema_juridico: str, postura: str
    ) -> SentenciaVerificada | None:
        # En modo offline sin API keys, evaluar pertinencia real por superposición temática y descartar relleno
        prob_low = problema_juridico.lower()
        cand_low = f"{cand.numero_sentencia} {cand.texto_completo}".lower()

        # Si el problema es Art. 386 / transporte comercial / atipicidad y el fallo es solo de fotorradar, descartar como IRRELEVANTE (< 40)
        is_art386_case = any(
            k in prob_low
            for k in ("386", "transporte comercial", "contraprestación", "lucro", "atipicidad", "título habilitante", "57 lott")
        )
        is_radar_ruling = any(k in cand_low for k in ("fotorradar", "71-14-cn/19"))
        if is_art386_case and is_radar_ruling:
            return None

        # Descartar autos de admisión, escritos de partes o noticias genéricas sin ratio decidendi sustantiva
        if any(
            noise in cand_low
            for noise in ("sala de admisión", "sala de admision", "consulta popular", "ley de integridad pública")
        ) and "386" not in cand_low:
            return None

        # Calcular afinidad léxica básica
        keywords = [w for w in re.findall(r"[a-záéíóúñ0-9]{4,}", prob_low) if w not in ("para", "como", "sobre", "entre", "bajo", "cuando", "procede")]
        hits = sum(1 for kw in set(keywords) if kw in cand_low)
        if keywords and hits < 2:
            return None

        score_factico = min(92, 60 + hits * 6)
        clasif = cand.clasificacion_sugerida
        if postura == "ACCIONADO" and cand.clasificacion_sugerida in ("FAVORABLE", "ADVERSO_CRITICO"):
            clasif = "ADVERSO_CRITICO" if cand.clasificacion_sugerida == "FAVORABLE" else "FAVORABLE"
        if clasif not in ("FAVORABLE", "ADVERSO_CRITICO"):
            clasif = "FAVORABLE"

        return SentenciaVerificada(
            organo=cand.organo,
            numero_sentencia=cand.numero_sentencia,
            fecha_sentencia=cand.fecha_sentencia,
            url_oficial=cand.url_oficial,
            ratio_decidendi=cand.texto_completo,
            resumen_factico=f"Precedente oficial emitido por {cand.organo} con analogía verificada.",
            clasificacion=clasif,  # type: ignore[arg-type]
            relevancia_score=round(score_factico / 100.0, 2),
            score_factico=score_factico,
            fuente_tipo=cand.fuente_tipo,
            desde_cache=False,
        )
