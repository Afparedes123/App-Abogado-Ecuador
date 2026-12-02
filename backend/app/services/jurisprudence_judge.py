import re
from typing import List, Literal, Tuple
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.schemas.strategy import SentenciaVerificada
from app.services.gemini_client import generate_structured_with_gemini
from app.services.live_jurisprudence_fetcher import RawRulingCandidate


class _BatchJudgeItem(BaseModel):
    indice: int = Field(..., ge=0)
    score_factico: int = Field(..., ge=0, le=100)
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO", "IRRELEVANTE"]
    ratio_decidendi: str = Field(..., min_length=5)
    resumen_factico: str = Field(..., min_length=5)


class _BatchJudgeSchema(BaseModel):
    evaluaciones: List[_BatchJudgeItem]


class GeminiRulingEvaluatorClient:
    """Motor de Capa 4C: Juez de Pertinencia en lote que descarta fallos irrelevantes (score_factico < 40)."""

    MIN_FACTUAL_SCORE = 40
    MAX_CANDIDATES_TO_JUDGE = 5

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

        # Priorizar hasta 5 candidatos para evitar saturar la cuota RPM gratuita
        shortlist = candidates[: self.MAX_CANDIDATES_TO_JUDGE]
        overflow_discarded = max(0, len(candidates) - len(shortlist))

        if self.settings.use_live_llm:
            # Prohibido capturar excepciones en silencio o marcar todo como ADVERSO_CRITICO cuando Gemini está activo
            return await self._call_gemini_judge_batch(
                shortlist, problema_juridico, postura, telemetry, overflow_discarded
            )

        favorables: List[SentenciaVerificada] = []
        adversos: List[SentenciaVerificada] = []
        descartadas = overflow_discarded
        for cand in shortlist:
            evaluated = self._deterministic_judge(cand, problema_juridico, postura)
            if evaluated is None or evaluated.score_factico < self.MIN_FACTUAL_SCORE:
                descartadas += 1
                continue
            if evaluated.clasificacion == "FAVORABLE":
                favorables.append(evaluated)
            else:
                adversos.append(evaluated)
        return favorables, adversos, descartadas

    async def _call_gemini_judge_batch(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
        overflow_discarded: int,
    ) -> Tuple[List[SentenciaVerificada], List[SentenciaVerificada], int]:
        system_instruction = (
            "Eres un Juez de Pertinencia Jurisprudencial estricto de la República del Ecuador. "
            "Tu trabajo es DESCARTAR fallos de relleno, autos de admisión o temas distintos al caso concreto. "
            "JAMÁS marques como ADVERSO_CRITICO una sentencia sobre un tema ajeno al problema jurídico."
        )

        candidates_text = "\n\n".join(
            [
                f"[INDICE {idx}]\nÓrgano: {c.organo}\nTítulo/Sentencia: {c.numero_sentencia}\nURL: {c.url_oficial}\nExtracto:\n{c.texto_completo[:2200]}"
                for idx, c in enumerate(candidates)
            ]
        )

        prompt = f"""
Evalúa en un solo análisis cada una de las {len(candidates)} sentencias candidatas frente al problema jurídico y postura indicados.

Problema jurídico concreto: {problema_juridico}
Postura del cliente: {postura}

CANDIDATOS:
{candidates_text}

REGLAS ESTRICTAS DE PUNTUACIÓN:
1. Si la sentencia trata sobre un tema distinto al núcleo del problema jurídico (ej. fotorradares, concesión de rutas, autos de admisión/sorteo sin fondo o leyes no relacionadas cuando el caso es Art. 386 COIP / Art. 57 LOTTTSV / falta de lucro), DEBES asignar `score_factico` menor a 40 y `clasificacion`: "IRRELEVANTE".
2. Solo asigna `score_factico >= 40` si la ratio decidendi aborda directamente los mismos artículos, tipo contravencional/penal/civil o principios aplicables al caso.
3. Clasifica como "FAVORABLE" si respalda la postura {postura}, "ADVERSO_CRITICO" si realmente la contraparte podría usarla en contra, o "IRRELEVANTE" si no aporta analogía real.

Devuelve ÚNICAMENTE JSON válido:
{{
  "evaluaciones": [
    {{
      "indice": 0,
      "score_factico": 0 a 100,
      "clasificacion": "FAVORABLE" | "ADVERSO_CRITICO" | "IRRELEVANTE",
      "ratio_decidendi": "regla jurídica vinculante extraída",
      "resumen_factico": "síntesis fáctica del fallo"
    }}
  ]
}}
"""
        parsed, _model = await generate_structured_with_gemini(
            stage="capa_4c_juez_pertinencia",
            system_instruction=system_instruction,
            prompt=prompt,
            schema_cls=_BatchJudgeSchema,
            preferred_model=self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.05,
            use_flash_semaphore=True,
        )

        favorables: List[SentenciaVerificada] = []
        adversos: List[SentenciaVerificada] = []
        descartadas = overflow_discarded
        seen_indices = set()

        for ev in parsed.evaluaciones:
            if ev.indice < 0 or ev.indice >= len(candidates) or ev.indice in seen_indices:
                continue
            seen_indices.add(ev.indice)
            if ev.clasificacion == "IRRELEVANTE" or ev.score_factico < self.MIN_FACTUAL_SCORE:
                descartadas += 1
                continue
            cand = candidates[ev.indice]
            item = SentenciaVerificada(
                organo=cand.organo,
                numero_sentencia=cand.numero_sentencia,
                fecha_sentencia=cand.fecha_sentencia,
                url_oficial=cand.url_oficial,
                ratio_decidendi=ev.ratio_decidendi,
                resumen_factico=ev.resumen_factico,
                clasificacion=ev.clasificacion,
                relevancia_score=round(ev.score_factico / 100.0, 2),
                score_factico=ev.score_factico,
                fuente_tipo=cand.fuente_tipo,
                desde_cache=False,
            )
            if item.clasificacion == "FAVORABLE":
                favorables.append(item)
            else:
                adversos.append(item)

        # Cualquier índice omitido cuenta como descartado
        descartadas += max(0, len(candidates) - len(seen_indices))
        return favorables, adversos, descartadas

    def _deterministic_judge(
        self, cand: RawRulingCandidate, problema_juridico: str, postura: str
    ) -> SentenciaVerificada | None:
        prob_low = problema_juridico.lower()
        cand_low = f"{cand.numero_sentencia} {cand.texto_completo}".lower()

        is_art386_case = any(
            k in prob_low
            for k in ("386", "transporte comercial", "contraprestación", "lucro", "atipicidad", "título habilitante", "57 lott")
        )
        is_radar_ruling = any(k in cand_low for k in ("fotorradar", "71-14-cn/19"))
        if is_art386_case and is_radar_ruling:
            return None

        if any(
            noise in cand_low
            for noise in ("sala de admisión", "sala de admision", "consulta popular", "ley de integridad pública")
        ) and "386" not in cand_low:
            return None

        keywords = [
            w
            for w in re.findall(r"[a-záéíóúñ0-9]{4,}", prob_low)
            if w not in ("para", "como", "sobre", "entre", "bajo", "cuando", "procede")
        ]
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
