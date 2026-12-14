from datetime import timedelta
from typing import List, Optional
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import JurisprudenciaCache, NormativaCache, utc_now
from app.domain.ruling_guards import is_blacklisted_ruling
from app.schemas.strategy import NormativaVerificada, SentenciaVerificada


class AutoCacheService:
    """Administra el caché inteligente con caducidad temporal (TTL de 15 días)."""

    def __init__(self, db: Session, ttl_days: Optional[int] = None) -> None:
        self.db = db
        self.ttl_days = ttl_days if ttl_days is not None else get_settings().CACHE_TTL_DAYS

    def get_normativa_by_materia(self, materia_id: str) -> List[NormativaVerificada]:
        now = utc_now()
        rows = (
            self.db.query(NormativaCache)
            .filter(
                NormativaCache.materia_id == materia_id,
                NormativaCache.expira_en > now,
            )
            .order_by(NormativaCache.fecha_verificacion.desc())
            .all()
        )
        return [
            NormativaVerificada(
                cuerpo_normativo=row.cuerpo_normativo,
                articulo=row.articulo,
                contenido_verificado=row.contenido_verificado,
                estado_vigencia=row.estado_vigencia,
                reforma_detectada=row.reforma_detectada or "",
                fuente_url=row.fuente_url,
                desde_cache=True,
            )
            for row in rows
        ]

    def upsert_normativa(self, materia_id: str, items: List[NormativaVerificada]) -> None:
        now = utc_now()
        expira_en = now + timedelta(days=self.ttl_days)
        for item in items:
            cache_key = f"{materia_id}::{item.cuerpo_normativo}::{item.articulo}".lower()[:250]
            existing = (
                self.db.query(NormativaCache)
                .filter(NormativaCache.cache_key == cache_key)
                .first()
            )
            if existing:
                existing.contenido_verificado = item.contenido_verificado
                existing.estado_vigencia = item.estado_vigencia
                existing.reforma_detectada = item.reforma_detectada
                existing.fuente_url = item.fuente_url
                existing.fecha_verificacion = now
                existing.expira_en = expira_en
            else:
                self.db.add(
                    NormativaCache(
                        cache_key=cache_key,
                        materia_id=materia_id,
                        cuerpo_normativo=item.cuerpo_normativo,
                        articulo=item.articulo,
                        contenido_verificado=item.contenido_verificado,
                        estado_vigencia=item.estado_vigencia,
                        reforma_detectada=item.reforma_detectada,
                        fuente_url=item.fuente_url,
                        fecha_verificacion=now,
                        expira_en=expira_en,
                    )
                )
        self.db.commit()

    def get_jurisprudencia_by_materia(self, materia_id: str) -> List[SentenciaVerificada]:
        now = utc_now()
        rows = (
            self.db.query(JurisprudenciaCache)
            .filter(
                JurisprudenciaCache.materia_id == materia_id,
                JurisprudenciaCache.expira_en > now,
            )
            .order_by(JurisprudenciaCache.relevancia_score.desc())
            .all()
        )
        results: List[SentenciaVerificada] = []
        for row in rows:
            extracto = getattr(row, "extracto_literal_verificado", "") or ""
            blocked, _ = is_blacklisted_ruling(
                row.numero_sentencia,
                f"{row.ratio_decidendi} {row.resumen_factico} {extracto}",
                row.url_oficial,
            )
            if blocked:
                continue
            if len(extracto.strip()) < 250 and len((row.ratio_decidendi or "").strip()) < 250:
                continue
            clasif = row.clasificacion if row.clasificacion in ("FAVORABLE", "ADVERSO_CRITICO") else "FAVORABLE"
            results.append(
                SentenciaVerificada(
                    organo=row.organo,
                    numero_sentencia=row.numero_sentencia,
                    fecha_sentencia=row.fecha_sentencia or "",
                    url_oficial=row.url_oficial,
                    ratio_decidendi=row.ratio_decidendi,
                    resumen_factico=row.resumen_factico,
                    clasificacion=clasif,  # type: ignore[arg-type]
                    relevancia_score=float(row.relevancia_score),
                    fuente_tipo=row.fuente_tipo or "PDF_OFICIAL",
                    desde_cache=True,
                    nivel_busqueda_origen=getattr(row, "nivel_busqueda_origen", "") or None,
                    nivel_vinculacion=getattr(row, "nivel_vinculacion", "") or None,
                    extracto_literal_verificado=extracto,
                    ubicacion_extracto=getattr(row, "ubicacion_extracto", "") or "",
                    como_citar_en_escrito=getattr(row, "como_citar_en_escrito", "") or "",
                )
            )
        return results

    def upsert_jurisprudencia(self, materia_id: str, items: List[SentenciaVerificada]) -> None:
        now = utc_now()
        expira_en = now + timedelta(days=self.ttl_days)
        for item in items:
            blocked, _ = is_blacklisted_ruling(
                item.numero_sentencia,
                f"{item.ratio_decidendi} {item.resumen_factico} {item.extracto_literal_verificado}",
                item.url_oficial,
            )
            if blocked:
                continue
            cache_key = f"{materia_id}::{item.organo}::{item.numero_sentencia}".lower()[:250]
            existing = (
                self.db.query(JurisprudenciaCache)
                .filter(JurisprudenciaCache.cache_key == cache_key)
                .first()
            )
            if existing:
                existing.fecha_sentencia = item.fecha_sentencia
                existing.url_oficial = item.url_oficial
                existing.ratio_decidendi = item.ratio_decidendi
                existing.resumen_factico = item.resumen_factico
                existing.clasificacion = item.clasificacion
                existing.relevancia_score = item.relevancia_score
                existing.fuente_tipo = item.fuente_tipo
                existing.nivel_busqueda_origen = item.nivel_busqueda_origen or ""
                existing.nivel_vinculacion = item.nivel_vinculacion or ""
                existing.extracto_literal_verificado = item.extracto_literal_verificado or ""
                existing.ubicacion_extracto = item.ubicacion_extracto or ""
                existing.como_citar_en_escrito = item.como_citar_en_escrito or ""
                existing.fecha_verificacion = now
                existing.expira_en = expira_en
            else:
                self.db.add(
                    JurisprudenciaCache(
                        cache_key=cache_key,
                        materia_id=materia_id,
                        organo=item.organo,
                        numero_sentencia=item.numero_sentencia,
                        fecha_sentencia=item.fecha_sentencia,
                        url_oficial=item.url_oficial,
                        ratio_decidendi=item.ratio_decidendi,
                        resumen_factico=item.resumen_factico,
                        clasificacion=item.clasificacion,
                        relevancia_score=item.relevancia_score,
                        fuente_tipo=item.fuente_tipo,
                        nivel_busqueda_origen=item.nivel_busqueda_origen or "",
                        nivel_vinculacion=item.nivel_vinculacion or "",
                        extracto_literal_verificado=item.extracto_literal_verificado or "",
                        ubicacion_extracto=item.ubicacion_extracto or "",
                        como_citar_en_escrito=item.como_citar_en_escrito or "",
                        fecha_verificacion=now,
                        expira_en=expira_en,
                    )
                )
        self.db.commit()
