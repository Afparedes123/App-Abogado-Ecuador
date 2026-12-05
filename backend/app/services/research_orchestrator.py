from __future__ import annotations

import asyncio
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.telemetry import CaseTelemetry
from app.schemas.research import CascadingSearchMetadata, VerifiedPrecedent
from app.schemas.strategy import SentenciaVerificada, VerifiedLegalResearchBundle
from app.services.auto_cache_service import AutoCacheService
from app.services.jurisprudence_judge import GeminiRulingEvaluatorClient, LevelEvaluationResult
from app.services.live_jurisprudence_fetcher import CascadingJurisprudenceSearch, RawRulingCandidate
from app.services.live_norm_researcher import LiveNormResearcher


class ResearchOrchestrator:
    """Ejecuta en paralelo Capa 4A (Normativa) y Capa 4B/4C/12 (Jurisprudencia en Cascada)."""

    def __init__(
        self,
        fetcher: Optional[CascadingJurisprudenceSearch] = None,
        judge: Optional[GeminiRulingEvaluatorClient] = None,
        norm_researcher: Optional[LiveNormResearcher] = None,
    ) -> None:
        self.norm_researcher = norm_researcher or LiveNormResearcher()
        self.jurisprudence_fetcher = fetcher or CascadingJurisprudenceSearch()
        self.jurisprudence_judge = judge or GeminiRulingEvaluatorClient()

    async def execute(
        self,
        db: Session,
        materia_id: str,
        problema_juridico: str,
        postura: str,
        telemetry: CaseTelemetry,
        articulos_clave: Optional[List[str]] = None,
        terminos_busqueda_normativa: Optional[List[str]] = None,
        terminos_busqueda_jurisprudencia: Optional[List[str]] = None,
        relato_hechos: str = "",
        dossier_consolidado: Optional[dict] = None,
        dossier_summary: str = "",
    ) -> VerifiedLegalResearchBundle:
        cache = AutoCacheService(db)

        async def run_norms():
            with telemetry.track_stage("capa_4a_normativa_vigente"):
                return await self.norm_researcher.research_norms(
                    materia_id=materia_id,
                    problema_juridico=problema_juridico,
                    cache_service=cache,
                    telemetry=telemetry,
                    articulos_clave=articulos_clave,
                    terminos_busqueda=terminos_busqueda_normativa,
                )

        async def run_jurisprudence_cascading():
            all_favs: List[SentenciaVerificada] = []
            all_advs: List[SentenciaVerificada] = []
            all_precs: List[VerifiedPrecedent] = []
            seen_ids: set = set()
            seen_urls: set = set()

            queries_ejecutadas: List[str] = []
            niveles_activados: List[str] = []
            nivel_donde_se_encontraron: Dict[str, int] = {}
            candidatos_totales = 0
            descartados_total = 0
            literal_failures_total = 0

            def _accumulate(nivel_name: str, eval_res: LevelEvaluationResult) -> int:
                nonlocal descartados_total, literal_failures_total
                descartados_total += eval_res.descartados_count
                literal_failures_total += eval_res.fallo_verificacion_literal
                added = 0

                prec_by_id = {p.identificador.strip().lower(): p for p in eval_res.precedentes}
                for sent in eval_res.favorables + eval_res.adversas:
                    key = sent.numero_sentencia.strip().lower()
                    if not key or key in seen_ids:
                        continue
                    seen_ids.add(key)
                    added += 1
                    if sent.clasificacion == "ADVERSO_CRITICO":
                        all_advs.append(sent)
                    else:
                        all_favs.append(sent)
                    if key in prec_by_id:
                        all_precs.append(prec_by_id[key])

                # Por si algún precedente vino sin SentenciaVerificada paralela
                for prec in eval_res.precedentes:
                    key = prec.identificador.strip().lower()
                    if key and key not in seen_ids:
                        seen_ids.add(key)
                        all_precs.append(prec)
                        added += 1

                if added > 0:
                    nivel_donde_se_encontraron[nivel_name] = (
                        nivel_donde_se_encontraron.get(nivel_name, 0) + added
                    )
                return added

            with telemetry.track_stage("capa_4b_jurisprudencia_cascada"):
                # --- NIVEL 1: Búsqueda Quirúrgica (Analogía Fáctica Directa) ---
                niveles_activados.append("NIVEL_1_ANALOGIA_DIRECTA")
                q_n1, influencia_docs = self.jurisprudence_fetcher.build_level_1_queries(
                    materia_id=materia_id,
                    problema_juridico=problema_juridico,
                    relato_hechos=relato_hechos,
                    articulos_clave=articulos_clave,
                    terminos_busqueda=terminos_busqueda_jurisprudencia,
                    dossier_consolidado=dossier_consolidado,
                    dossier_summary=dossier_summary,
                )
                queries_ejecutadas.extend(q_n1)
                cands_n1 = await self.jurisprudence_fetcher.search_level(
                    "NIVEL_1_ANALOGIA_DIRECTA", q_n1, telemetry=telemetry, seen_urls=seen_urls
                )
                candidatos_totales += len(cands_n1)
                if cands_n1:
                    eval_n1 = await self.jurisprudence_judge.evaluate_level_candidates(
                        candidates=cands_n1,
                        problema_juridico=problema_juridico,
                        postura=postura,
                        telemetry=telemetry,
                        relato_hechos=relato_hechos,
                        dossier_summary=dossier_summary,
                        nivel_busqueda="NIVEL_1_ANALOGIA_DIRECTA",
                    )
                    _accumulate("NIVEL_1_ANALOGIA_DIRECTA", eval_n1)

                # --- NIVEL 2: Relajación Conceptual y Procesal (si < 2 precedentes útiles) ---
                if len(all_precs) < 2:
                    niveles_activados.append("NIVEL_2_INSTITUCION_JURIDICA")
                    q_n2 = self.jurisprudence_fetcher.build_level_2_queries(
                        materia_id=materia_id,
                        problema_juridico=problema_juridico,
                        articulos_clave=articulos_clave,
                        dossier_consolidado=dossier_consolidado,
                        dossier_summary=dossier_summary,
                    )
                    queries_ejecutadas.extend(q_n2)
                    cands_n2 = await self.jurisprudence_fetcher.search_level(
                        "NIVEL_2_INSTITUCION_JURIDICA", q_n2, telemetry=telemetry, seen_urls=seen_urls
                    )
                    candidatos_totales += len(cands_n2)
                    if cands_n2:
                        eval_n2 = await self.jurisprudence_judge.evaluate_level_candidates(
                            candidates=cands_n2,
                            problema_juridico=problema_juridico,
                            postura=postura,
                            telemetry=telemetry,
                            relato_hechos=relato_hechos,
                            dossier_summary=dossier_summary,
                            nivel_busqueda="NIVEL_2_INSTITUCION_JURIDICA",
                        )
                        _accumulate("NIVEL_2_INSTITUCION_JURIDICA", eval_n2)

                # --- NIVEL 3: Salvavidas de Precedentes Vinculantes Transversales (si < 3) ---
                if len(all_precs) < 3:
                    niveles_activados.append("NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL")
                    q_n3_live = self.jurisprudence_fetcher._build_level_3_live_queries(
                        materia_id=materia_id, problema_juridico=problema_juridico
                    )
                    queries_ejecutadas.extend(q_n3_live)

                    cands_n3_live: List[RawRulingCandidate] = await self.jurisprudence_fetcher.search_level(
                        "NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
                        q_n3_live,
                        telemetry=telemetry,
                        seen_urls=seen_urls,
                    )
                    cands_n3_local = self.jurisprudence_fetcher.get_level_3_candidates(
                        db=db, materia_id=materia_id, seen_ids=set(seen_ids)
                    )
                    cands_n3 = (cands_n3_live + cands_n3_local)[:5]
                    candidatos_totales += len(cands_n3)
                    if cands_n3:
                        eval_n3 = await self.jurisprudence_judge.evaluate_level_candidates(
                            candidates=cands_n3,
                            problema_juridico=problema_juridico,
                            postura=postura,
                            telemetry=telemetry,
                            relato_hechos=relato_hechos,
                            dossier_summary=dossier_summary,
                            nivel_busqueda="NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL",
                        )
                        _accumulate("NIVEL_3_PRECEDENTE_VINCULANTE_TRANSVERSAL", eval_n3)

                # Cachear sentencias recién verificadas preservando extracto literal completo >= 250 chars
                to_cache: List[SentenciaVerificada] = []
                for sent in (all_favs + all_advs):
                    if not sent.desde_cache:
                        cached_copy = sent.model_copy(
                            update={
                                "ratio_decidendi": sent.extracto_literal_verificado or sent.ratio_decidendi
                            }
                        )
                        to_cache.append(cached_copy)
                    else:
                        telemetry.cache_hits += 1
                if to_cache:
                    cache.upsert_jurisprudencia(materia_id, to_cache)

            meta = CascadingSearchMetadata(
                queries_ejecutadas=queries_ejecutadas,
                niveles_activados=niveles_activados,
                nivel_donde_se_encontraron=nivel_donde_se_encontraron,
                candidatos_totales=candidatos_totales,
                candidatos_aprobados=len(all_precs),
                candidatos_descartados=descartados_total,
                fallo_verificacion_literal=literal_failures_total,
                influencia_documentos_adjuntos=influencia_docs,
            )
            return all_favs, all_advs, descartados_total, all_precs, meta

        norms, juris_res = await asyncio.gather(run_norms(), run_jurisprudence_cascading())
        favs, advs, discarded, precedentes, meta = juris_res

        return VerifiedLegalResearchBundle(
            materia_id=materia_id,
            normativa_verificada=norms,
            sentencias_favorables=favs,
            sentencias_adversas_criticas=advs,
            sentencias_descartadas_count=discarded,
            precedentes_verificados=precedentes,
            resumen_busqueda_cascada=meta,
        )
