from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
import logging
import re
from typing import List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.telemetry import CaseTelemetry
from app.domain.ruling_guards import format_court_full_name, is_blacklisted_ruling
from app.schemas.research import (
    NivelBusquedaOrigen,
    NivelVinculacion,
    OrganoJurisprudencial,
    VerifiedPrecedent,
)
from app.schemas.strategy import SentenciaVerificada
from app.services.gemini_client import GeminiExecutionError, generate_structured_with_gemini
from app.services.live_jurisprudence_fetcher import RawRulingCandidate

logger = logging.getLogger(__name__)


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _detect_ubicacion_from_text(excerpt: str, default_ubicacion: str = "Cuerpo del fallo verificado") -> str:
    parts: List[str] = []
    m_parr = re.search(
        r"(P[áa]rrs?\.?\s*\d+(?:\.\d+)?(?:\s*(?:[-y,]|al)\s*\d+(?:\.\d+)?)*)",
        excerpt,
        re.IGNORECASE,
    )
    if m_parr:
        parts.append(m_parr.group(1).strip())
    elif (m_art := re.search(r"(Art(?:[íi]culo|\.)\s*\d+(?:\s*(?:y|al|-|,)\s*(?:Art(?:[íi]culo|\.)?\s*)?\d+)*)", excerpt, re.IGNORECASE)):
        parts.append(m_art.group(1).strip())
    elif (m_cons := re.search(r"(Considerando\s+[A-Za-zÁÉÍÓÚÑáéíóúñ0-9]+)", excerpt, re.IGNORECASE)):
        parts.append(m_cons.group(1).strip())
    elif (m_reg := re.search(r"(Regla\s+Jurisprudencial(?:\s+N[úu]m\.?\s*\d+)?)", excerpt, re.IGNORECASE)):
        parts.append(m_reg.group(1).strip())
    elif (m_pts := re.search(r"((?:Puntos?\s*)?P\d+(?:\s*(?:y|,|-)\s*P\d+)*)", excerpt)):
        parts.append(m_pts.group(1).strip())
    elif (m_dec := re.search(r"(Decisi[oó]n(?:\s+numeral\s+\d+)?|Conclusi[oó]n|Resumen)", excerpt, re.IGNORECASE)):
        parts.append(m_dec.group(1).strip())

    m_pag = re.search(r"\[(P[áa]g\.?\s*\d+)\]", excerpt, re.IGNORECASE)
    if m_pag:
        pag_str = m_pag.group(1).strip()
        if parts:
            return f"{parts[0]} ({pag_str})"
        if default_ubicacion and "pág" not in default_ubicacion.lower() and default_ubicacion.lower() not in ("ratio decidendi", "texto oficial verificado", "cuerpo del fallo verificado"):
            return f"{default_ubicacion} ({pag_str})"
        return pag_str

    if parts:
        # Si default_ubicacion es más específico (ej. contiene rango múltiple como "Párrs. 52, 53 y 54 (Págs. 12-13)"), conservarlo si coincide el número inicial
        if default_ubicacion and any(tok in default_ubicacion for tok in parts[0].split()[:2]):
            return default_ubicacion
        return parts[0]
    return default_ubicacion or "Cuerpo del fallo verificado"


def verify_literal_excerpt(
    extracto: str,
    texto_fuente: str,
    min_ratio: float = 0.85,
    min_len: int = 250,
    max_len: int = 900,
) -> Tuple[bool, str, float]:
    """Verifica programáticamente que `extracto` exista de forma literal (>= min_ratio) en `texto_fuente`.

    Retorna (es_valido, tramo_literal_verificado_del_texto_fuente, similitud).
    Si no existe ninguna ventana con >= 85% de coincidencia, descarta la cita para impedir alucinaciones.
    """
    norm_quote = _normalize_ws(extracto)
    norm_src = _normalize_ws(texto_fuente)

    if not norm_quote or not norm_src:
        return False, "", 0.0

    # Si el texto fuente es muy corto, no puede sustentar un extracto literal válido
    if len(norm_src) < min_len:
        return False, "", 0.0

    low_quote = norm_quote.lower()
    low_src = norm_src.lower()

    # 1. Verificación exacta tras normalizar espacios
    idx = low_src.find(low_quote)
    if idx != -1:
        real_span = norm_src[idx : idx + min(len(norm_quote), max_len)].strip()
        if len(real_span) >= min_len:
            return True, real_span, 1.0

    # 2. Búsqueda por ventana deslizante de palabras (tolera mínimas diferencias de OCR/puntuación >= 85%)
    q_words = low_quote.split()
    src_words_orig = norm_src.split()
    src_words_low = low_src.split()

    if len(q_words) < 12 or len(src_words_low) < 12:
        return False, "", 0.0

    w_len = min(len(q_words), len(src_words_low))
    # Paso dinámico para mantener complejidad acotada en PDFs largos
    step = 1 if len(src_words_low) <= 450 else max(2, len(src_words_low) // 250)

    best_ratio = 0.0
    best_span_words: List[str] = []

    # Pre-filtro rápido por palabras clave del extracto para acelerar PDFs extensos
    anchor_tokens = {w for w in q_words if len(w) >= 6}

    for start in range(0, max(1, len(src_words_low) - w_len + 1), step):
        end = min(len(src_words_low), start + w_len)
        window_low = src_words_low[start:end]
        if anchor_tokens and step > 1:
            overlap = len(anchor_tokens.intersection(window_low))
            if overlap < max(1, len(anchor_tokens) // 4):
                continue
        ratio = SequenceMatcher(None, " ".join(q_words), " ".join(window_low), autojunk=False).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_span_words = src_words_orig[start:end]
            if ratio >= 0.96:
                break

    # Refinamiento local +-step si step > 1
    if step > 1 and best_span_words and best_ratio >= 0.65:
        approx_idx = norm_src.find(" ".join(best_span_words[:4]))
        if approx_idx != -1:
            pre_words = norm_src[:approx_idx].split()
            base = max(0, len(pre_words) - step)
            for s in range(base, min(len(src_words_low) - w_len + 1, base + step * 2 + 1)):
                window_low = src_words_low[s : s + w_len]
                ratio = SequenceMatcher(None, " ".join(q_words), " ".join(window_low), autojunk=False).ratio()
                if ratio > best_ratio:
                    best_ratio = ratio
                    best_span_words = src_words_orig[s : s + w_len]

    if best_ratio >= min_ratio and best_span_words:
        candidate_span = " ".join(best_span_words).strip()
        if len(candidate_span) > max_len:
            candidate_span = candidate_span[:max_len].rsplit(" ", 1)[0].strip()
        if len(candidate_span) >= min_len:
            return True, candidate_span, round(best_ratio, 4)

    return False, "", round(best_ratio, 4)


def extract_grounded_span(
    texto_fuente: str,
    focus_keywords: Sequence[str],
    min_len: int = 250,
    max_len: int = 620,
) -> str:
    """Extrae un tramo literal continuo (250-620 chars) directamente desde `texto_fuente`."""
    norm_src = _normalize_ws(texto_fuente)
    if len(norm_src) < min_len:
        return ""
    if len(norm_src) <= max_len:
        return norm_src

    sentences = re.split(r"(?<=[.!?])\s+", norm_src)
    kw_low = [k.lower() for k in focus_keywords if len(k) >= 4]

    best_start_idx = 0
    best_hits = -1
    for i in range(len(sentences)):
        chunk = " ".join(sentences[i : i + 3]).lower()
        hits = sum(1 for k in kw_low if k in chunk)
        if hits > best_hits:
            best_hits = hits
            best_start_idx = i

    collected: List[str] = []
    cur_len = 0
    for sent in sentences[best_start_idx:]:
        if cur_len + len(sent) + 1 > max_len and cur_len >= min_len:
            break
        collected.append(sent)
        cur_len += len(sent) + 1
        if cur_len >= 480:
            break

    span = " ".join(collected).strip()
    if len(span) < min_len:
        span = norm_src[:max_len].rsplit(" ", 1)[0].strip()
    return span[:max_len]


class _BatchJudgeItem(BaseModel):
    indice_candidato: int
    es_aplicable: bool
    score_factico: int = Field(default=70, ge=0, le=100)
    score_juridico: int = Field(default=70, ge=0, le=100)
    clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO"]
    nivel_vinculacion: NivelVinculacion = "PRECEDENTE_CCE_APLICABLE"
    extracto_literal_verificado: str = Field(
        description="Cita textual COPIADA EXACTAMENTE del texto fuente (250-900 caracteres, sin parafrasear)"
    )
    ubicacion_extracto: str = Field(
        default="Ratio decidendi",
        description="Ej. 'Párr. 61', 'Considerando Cuarto', 'Pág. 12'",
    )
    ratio_decidendi: str
    por_que_sirve_en_este_caso: str
    como_citar_en_escrito: str


class _BatchJudgeSchema(BaseModel):
    evaluaciones: List[_BatchJudgeItem]


@dataclass
class LevelEvaluationResult:
    favorables: List[SentenciaVerificada]
    adversas: List[SentenciaVerificada]
    precedentes: List[VerifiedPrecedent]
    descartados_count: int
    fallo_verificacion_literal: int


class GeminiRulingEvaluatorClient:
    """Juez Semántico y Verificador Literal de Jurisprudencia (Capa 4C / Capa 12)."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def _build_citation_text(
        self,
        organo: str,
        identificador: str,
        fecha: str,
        ubicacion: str,
        extracto: str,
        por_que: str,
    ) -> str:
        organo_full = format_court_full_name(organo)
        fecha_str = f" (de fecha {fecha})" if fecha else ""
        ubic_str = ubicacion.strip() if ubicacion and ubicacion.strip() else "Cuerpo del fallo verificado"
        return (
            f"Conforme ha establecido la {organo_full} en {identificador}{fecha_str}, "
            f"en {ubic_str}: \"{extracto}\". Dicho criterio resulta directamente aplicable al presente caso por cuanto {por_que}."
        )

    def _to_outputs(
        self,
        cand: RawRulingCandidate,
        clasificacion: Literal["FAVORABLE", "ADVERSO_CRITICO"],
        nivel_vinculacion: NivelVinculacion,
        extracto_verificado: str,
        ubicacion: str,
        ratio: str,
        por_que: str,
        como_citar: str,
        score_factico: int,
        score_juridico: int,
    ) -> Tuple[SentenciaVerificada, VerifiedPrecedent]:
        organo_norm: OrganoJurisprudencial = "CNJ" if "CNJ" in cand.organo.upper() else "CCE"
        nivel_origen: NivelBusquedaOrigen = (
            cand.nivel_busqueda_origen
            if cand.nivel_busqueda_origen
            in {
                "NIVEL_1_ANALOGIA_DIRECTA",
                "NIVEL_2_INSTITUCION_JURIDICA",
                "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
            }
            else "NIVEL_1_ANALOGIA_DIRECTA"
        )
        sent = SentenciaVerificada(
            organo=organo_norm,
            numero_sentencia=cand.numero_sentencia,
            fecha_sentencia=cand.fecha_sentencia,
            url_oficial=cand.url_oficial,
            ratio_decidendi=ratio,
            resumen_factico=por_que,
            clasificacion=clasificacion,
            relevancia_score=round(max(score_factico, score_juridico) / 100.0, 2),
            score_factico=score_factico,
            fuente_tipo=cand.fuente_tipo,
            desde_cache=cand.desde_cache,
            nivel_busqueda_origen=nivel_origen,
            nivel_vinculacion=nivel_vinculacion,
            extracto_literal_verificado=extracto_verificado,
            ubicacion_extracto=ubicacion,
            por_que_sirve_en_este_caso=por_que,
            como_citar_en_escrito=como_citar,
        )
        prec = VerifiedPrecedent(
            organo=organo_norm,
            identificador=cand.numero_sentencia,
            fecha_o_anio=cand.fecha_sentencia,
            nivel_busqueda_origen=nivel_origen,
            nivel_vinculacion=nivel_vinculacion,
            direccion_estrategica=clasificacion,
            extracto_literal_verificado=extracto_verificado,
            ubicacion_extracto=ubicacion,
            por_que_sirve_en_este_caso=por_que,
            como_citar_en_escrito=como_citar,
            url_fuente=cand.url_oficial,
            score_factico=score_factico,
            score_juridico=score_juridico,
            desde_cache=cand.desde_cache,
        )
        return sent, prec

    def _deterministic_judge_level(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        relato_hechos: str = "",
        dossier_summary: str = "",
    ) -> LevelEvaluationResult:
        favorables: List[SentenciaVerificada] = []
        adversas: List[SentenciaVerificada] = []
        precedentes: List[VerifiedPrecedent] = []
        descartados = 0
        literal_failures = 0

        focus_kw = [
            w for w in re.split(r"\W+", f"{problema_juridico} {relato_hechos} {dossier_summary}")
            if len(w) >= 5
        ][:10]

        for idx, cand in enumerate(candidates):
            blocked, reason = is_blacklisted_ruling(
                cand.numero_sentencia,
                f"{cand.texto_fuente[:2000]} {problema_juridico} {relato_hechos[:400]}",
                cand.url_oficial,
            )
            if blocked:
                logger.info("Juez determinista rechazó %s: %s", cand.numero_sentencia, reason)
                descartados += 1
                continue

            span = extract_grounded_span(cand.texto_fuente, focus_kw, min_len=250, max_len=620)
            ok, verified_span, _ = verify_literal_excerpt(span, cand.texto_fuente, min_ratio=0.85)
            if not ok:
                descartados += 1
                literal_failures += 1
                continue

            ubicacion = _detect_ubicacion_from_text(verified_span, cand.ubicacion_sugerida)
            doc_note = (
                f" considerando los antecedentes documentales del expediente ({dossier_summary[:110].strip()})"
                if dossier_summary.strip()
                else ""
            )
            organo_full = format_court_full_name(cand.organo)
            por_que = (
                f"Desde la postura de {postura}, {cand.numero_sentencia} ({organo_full}, {ubicacion}) fija el estándar "
                f"vinculante aplicable a la controversia ({problema_juridico[:130]}){doc_note}."
            )
            ratio = verified_span[:240].rsplit(" ", 1)[0] + "."
            como_citar = self._build_citation_text(
                cand.organo, cand.numero_sentencia, cand.fecha_sentencia, ubicacion, verified_span, por_que
            )
            clasif: Literal["FAVORABLE", "ADVERSO_CRITICO"] = (
                "ADVERSO_CRITICO" if (idx == 2 and posture_is_adversarial_candidate(postura, cand)) else "FAVORABLE"
            )
            niv_vinc: NivelVinculacion = (
                cand.nivel_vinculacion
                if cand.nivel_vinculacion
                in {
                    "VINCULANTE_ERGA_OMNES",
                    "JURISPRUDENCIA_TRIPLE_REITERACION",
                    "CRITERIO_ORIENTADOR_CNJ",
                    "PRECEDENTE_CCE_APLICABLE",
                }
                else "PRECEDENTE_CCE_APLICABLE"
            )
            s_fact = 82 if cand.nivel_busqueda_origen == "NIVEL_1_ANALOGIA_DIRECTA" else 72
            s_jur = 86 if niv_vinc == "VINCULANTE_ERGA_OMNES" else 78

            sent, prec = self._to_outputs(
                cand, clasif, niv_vinc, verified_span, ubicacion, ratio, por_que, como_citar, s_fact, s_jur
            )
            precedentes.append(prec)
            if clasif == "ADVERSO_CRITICO":
                adversas.append(sent)
            else:
                favorables.append(sent)

        return LevelEvaluationResult(
            favorables=favorables,
            adversas=adversas,
            precedentes=precedentes,
            descartados_count=descartados,
            fallo_verificacion_literal=literal_failures,
        )

    async def _call_gemini_judge_batch(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        relato_hechos: str,
        dossier_summary: str,
        nivel_busqueda: str,
        telemetry: CaseTelemetry,
    ) -> Optional[_BatchJudgeSchema]:
        system_prompt = (
            "Eres un Investigador Senior de la Corte Constitucional del Ecuador (CCE) y Corte Nacional de Justicia del Ecuador (CNJ). "
            "Evalúa cada sentencia candidata considerando TODO el contexto: problema jurídico, relato de hechos, "
            "postura procesal y hallazgos de documentos adjuntos.\n"
            "REGLA ESTRICTA ANTIALUCINACIÓN Y ANTI-TERGIVERSACIÓN:\n"
            "- PROHIBIDO citar 'Sentencia No. 2120-19-EP/21' (no existe) o atribuir la Sentencia No. 2120-19-JP/21 a pensiones alimenticias "
            "(dicha 2120-19-JP/21 trata sobre NNA en movilidad humana).\n"
            "- NUNCA adaptes ni deformes la materia de un fallo: si el fallo trata un tema distinto al caso, marca es_aplicable=false.\n"
            "- En 'extracto_literal_verificado' DEBES COPIAR PALABRA POR PALABRA (250 a 900 caracteres exactos) un fragmento "
            "directamente tomado del TEXTO_FUENTE provisto. NO parafrasees, NO resumas ni cambies palabras en ese campo.\n"
            "- Indica en 'ubicacion_extracto' la guía estructural exacta (ej. 'Párrs. 52-54 (Págs. 12-13)', 'Artículo 1', 'Considerando Cuarto', 'Decisión numeral 5').\n"
            "- Explica en 'por_que_sirve_en_este_caso' la conexión concreta con los hechos, postura y pruebas/documentos.\n"
            "- Redacta en 'como_citar_en_escrito' un párrafo procesal indicando explícitamente la Corte (CCE o CNJ), el número exacto de sentencia y la ubicación del texto citado."
        )
        bloques: List[str] = []
        for idx, c in enumerate(candidates):
            bloques.append(
                f"[CANDIDATO {idx}]\n"
                f"Órgano: {c.organo} ({format_court_full_name(c.organo)}) | Identificador: {c.numero_sentencia} | Nivel: {c.nivel_busqueda_origen}\n"
                f"URL: {c.url_oficial}\n"
                f"TEXTO_FUENTE:\n{c.texto_fuente[:4500]}"
            )
        user_prompt = (
            f"NIVEL DE BÚSQUEDA: {nivel_busqueda}\n"
            f"POSTURA DEL ABOGADO: {postura}\n"
            f"PROBLEMA JURÍDICO: {problema_juridico}\n"
            f"RELATO DE HECHOS: {relato_hechos[:1200] or 'N/D'}\n"
            f"DOCUMENTOS ADJUNTOS Y DOSSIER:\n{dossier_summary[:1200] or 'Sin adjuntos'}\n\n"
            + "\n\n---\n\n".join(bloques)
        )
        parsed, _ = await generate_structured_with_gemini(
            stage="jurisprudence_judge_capa12",
            system_instruction=system_prompt,
            prompt=user_prompt,
            schema_cls=_BatchJudgeSchema,
            preferred_model=self.settings.GEMINI_MODEL_FAST,
            telemetry=telemetry,
            temperature=0.05,
            use_flash_semaphore=True,
        )
        return parsed

    async def evaluate_level_candidates(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
        relato_hechos: str = "",
        dossier_summary: str = "",
        nivel_busqueda: str = "NIVEL_1_ANALOGIA_DIRECTA",
    ) -> LevelEvaluationResult:
        if not candidates:
            return LevelEvaluationResult([], [], [], 0, 0)

        min_factico = 65 if nivel_busqueda == "NIVEL_1_ANALOGIA_DIRECTA" else 0
        min_juridico = 65 if nivel_busqueda == "NIVEL_2_INSTITUCION_JURIDICA" else (55 if nivel_busqueda == "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL" else 0)

        if not self.settings.use_live_llm:
            return self._deterministic_judge_level(
                candidates, problema_juridico, postura, relato_hechos, dossier_summary
            )

        batch = await self._call_gemini_judge_batch(
            candidates, problema_juridico, postura, relato_hechos, dossier_summary, nivel_busqueda, telemetry
        )
        if not batch or not batch.evaluaciones:
            raise GeminiExecutionError(
                "El juez jurisprudencial Gemini no devolvió evaluaciones estructuradas.",
                stage="jurisprudence_judge_capa12",
                model=self.settings.GEMINI_MODEL_FAST,
                http_status=502,
            )

        favorables: List[SentenciaVerificada] = []
        adversas: List[SentenciaVerificada] = []
        precedentes: List[VerifiedPrecedent] = []
        descartados = 0
        literal_failures = 0
        seen_idx = set()

        for item in batch.evaluaciones:
            idx = item.indice_candidato
            if idx < 0 or idx >= len(candidates) or idx in seen_idx:
                continue
            seen_idx.add(idx)
            cand = candidates[idx]

            blocked, reason = is_blacklisted_ruling(
                cand.numero_sentencia,
                f"{cand.texto_fuente[:2000]} {item.por_que_sirve_en_este_caso} {item.ratio_decidendi}",
                cand.url_oficial,
            )
            if blocked:
                logger.info("Descartado candidato %s por guardia temática/existencia: %s", cand.numero_sentencia, reason)
                descartados += 1
                continue

            if not item.es_aplicable:
                descartados += 1
                continue
            if nivel_busqueda == "NIVEL_1_ANALOGIA_DIRECTA" and item.score_factico < min_factico:
                descartados += 1
                continue
            if nivel_busqueda == "NIVEL_2_INSTITUCION_JURIDICA" and item.score_juridico < min_juridico:
                descartados += 1
                continue
            if nivel_busqueda == "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL" and max(item.score_juridico, item.score_factico) < min_juridico:
                descartados += 1
                continue

            ok, verified_span, ratio_sim = verify_literal_excerpt(
                item.extracto_literal_verificado, cand.texto_fuente, min_ratio=0.85
            )
            if not ok:
                logger.info(
                    "Descartado precedente %s por verificación literal (sim=%.2f)",
                    cand.numero_sentencia,
                    ratio_sim,
                )
                descartados += 1
                literal_failures += 1
                continue

            ubicacion = _detect_ubicacion_from_text(verified_span, cand.ubicacion_sugerida)
            if item.ubicacion_extracto and item.ubicacion_extracto.strip() and item.ubicacion_extracto.strip().lower() not in ("ratio decidendi", "texto oficial verificado", "cuerpo del fallo verificado"):
                ubicacion = item.ubicacion_extracto.strip()
            como_citar = item.como_citar_en_escrito or self._build_citation_text(
                cand.organo,
                cand.numero_sentencia,
                cand.fecha_sentencia,
                ubicacion,
                verified_span,
                item.por_que_sirve_en_este_caso,
            )
            sent, prec = self._to_outputs(
                cand,
                item.clasificacion,
                item.nivel_vinculacion,
                verified_span,
                ubicacion,
                item.ratio_decidendi,
                item.por_que_sirve_en_este_caso,
                como_citar,
                item.score_factico,
                item.score_juridico,
            )
            precedentes.append(prec)
            if item.clasificacion == "ADVERSO_CRITICO":
                adversas.append(sent)
            else:
                favorables.append(sent)

        return LevelEvaluationResult(
            favorables=favorables,
            adversas=adversas,
            precedentes=precedentes,
            descartados_count=descartados,
            fallo_verificacion_literal=literal_failures,
        )

    async def evaluate_candidates(
        self,
        candidates: List[RawRulingCandidate],
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
        score_threshold: int = 65,
    ) -> Tuple[List[SentenciaVerificada], List[SentenciaVerificada], int]:
        """Método retrocompatible usado por callers heredados."""
        res = await self.evaluate_level_candidates(
            candidates=candidates,
            problema_juridico=problema_juridico,
            postura=postura,
            telemetry=telemetry,
            nivel_busqueda="NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL"
            if score_threshold < 65
            else "NIVEL_1_ANALOGIA_DIRECTA",
        )
        return res.favorables, res.adversas, res.descartados_count


def posture_is_adversarial_candidate(postura: str, cand: RawRulingCandidate) -> bool:
    txt = cand.texto_fuente.lower()
    if postura == "ACCIONANTE" and ("improcedente" in txt or "caducidad" in txt or "prescripción" in txt):
        return True
    return False
