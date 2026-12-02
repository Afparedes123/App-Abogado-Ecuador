import asyncio
from typing import List, Optional
from sqlalchemy.orm import Session

from app.core.telemetry import CaseTelemetry
from app.schemas.strategy import VerifiedLegalResearchBundle
from app.services.auto_cache_service import AutoCacheService
from app.services.jurisprudence_judge import GeminiRulingEvaluatorClient
from app.services.live_jurisprudence_fetcher import LiveJurisprudenceFetcher
from app.services.live_norm_researcher import LiveNormResearcher


class ResearchOrchestrator:
    """Ejecuta en paralelo la búsqueda normativa (4A) y jurisprudencial (4B+4C)."""

    def __init__(self) -> None:
        self.norm_researcher = LiveNormResearcher()
        self.juris_fetcher = LiveJurisprudenceFetcher()
        self.judge = GeminiRulingEvaluatorClient()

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
    ) -> VerifiedLegalResearchBundle:
        cache_service = AutoCacheService(db)

        async def run_norms():
            with telemetry.track_stage("capa_4a_normativa"):
                return await self.norm_researcher.research_norms(
                    materia_id=materia_id,
                    problema_juridico=problema_juridico,
                    cache_service=cache_service,
                    telemetry=telemetry,
                    articulos_clave=articulos_clave,
                    terminos_busqueda=terminos_busqueda_normativa,
                )

        async def run_jurisprudence():
            with telemetry.track_stage("capa_4b_jurisprudencia_fetch"):
                cached_ruling_list, raw_candidates, cache_scope = await self.juris_fetcher.fetch_candidates(
                    materia_id=materia_id,
                    problema_juridico=problema_juridico,
                    cache_service=cache_service,
                    telemetry=telemetry,
                    articulos_clave=articulos_clave,
                    terminos_busqueda=terminos_busqueda_jurisprudencia,
                )
            if cached_ruling_list:
                favorables = [r for r in cached_ruling_list if r.clasificacion == "FAVORABLE"]
                adversos = [r for r in cached_ruling_list if r.clasificacion == "ADVERSO_CRITICO"]
                return favorables, adversos, 0

            with telemetry.track_stage("capa_4c_juez_pertinencia"):
                favorables, adversos, descartadas = await self.judge.evaluate_candidates(
                    candidates=raw_candidates,
                    problema_juridico=problema_juridico,
                    postura=postura,
                    telemetry=telemetry,
                )
            all_verified = favorables + adversos
            if all_verified:
                cache_service.upsert_jurisprudencia(cache_scope, all_verified)
            return favorables, adversos, descartadas

        normativa_verificada, (favorables, adversos, descartadas) = await asyncio.gather(
            run_norms(),
            run_jurisprudence(),
        )

        return VerifiedLegalResearchBundle(
            materia_id=materia_id,
            normativa_verificada=normativa_verificada,
            sentencias_favorables=favorables,
            sentencias_adversas_criticas=adversos,
            sentencias_descartadas_count=descartadas,
        )
