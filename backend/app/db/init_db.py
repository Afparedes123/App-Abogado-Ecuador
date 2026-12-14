import logging
from pathlib import Path
from typing import Dict, Tuple

from sqlalchemy import inspect, text

from app.db.models import Base, engine
from app.domain.ruling_guards import LEGACY_POISONED_URLS

logger = logging.getLogger("app.db.init_db")

STORAGE_NORMATIVA_DIR = Path(__file__).resolve().parents[2] / "storage" / "normativa_pdfs"
STORAGE_CASES_DIR = Path(__file__).resolve().parents[2] / "storage" / "cases"

# Columnas aditivas seguras para bases existentes sin borrar datos previos
_ADDITIVE_MIGRATIONS: Dict[str, Tuple[Tuple[str, str, str], ...]] = {
    "casos_usuarios": (
        ("canton", "TEXT NOT NULL DEFAULT ''", "VARCHAR(128) NOT NULL DEFAULT ''"),
        ("fechas_clave", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("documentos_disponibles", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("problema_juridico_editado", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("postura", "TEXT NOT NULL DEFAULT ''", "VARCHAR(32) NOT NULL DEFAULT ''"),
        ("investigacion_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("estrategia_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("refinamientos_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("cruce_expediente_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("dossier_consolidado_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("telemetria_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
    ),
    "caso_documentos": (
        ("nota_abogado", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("metodo_extraccion", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("texto_extraido", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("entidades_extraidas_json", "TEXT NOT NULL DEFAULT '{}'", "TEXT NOT NULL DEFAULT '{}'"),
        ("auditoria_adversaria_json", "TEXT NOT NULL DEFAULT '{}'", "TEXT NOT NULL DEFAULT '{}'"),
        ("resumen_probatorio", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
    ),
    "caso_escritos": (
        ("placeholders_pendientes_json", "TEXT NOT NULL DEFAULT '[]'", "TEXT NOT NULL DEFAULT '[]'"),
        ("model_used", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ),
    "normativa_pdf_cache": (
        ("sigla", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("dominio_fuente", "TEXT NOT NULL DEFAULT ''", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ("ultima_reforma_detectada", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("fecha_ultima_reforma_pdf", "DATE NULL", "DATE NULL"),
        ("reformas_posteriores_json", "TEXT NOT NULL DEFAULT '[]'", "TEXT NOT NULL DEFAULT '[]'"),
        ("alerta_reforma_json", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("estado_vigencia", "TEXT NOT NULL DEFAULT 'VIGENTE'", "VARCHAR(128) NOT NULL DEFAULT 'VIGENTE'"),
    ),
    "consultas_rapidas": (
        ("parent_id", "TEXT NULL", "VARCHAR(64) NULL"),
        ("materia_detectada", "TEXT NOT NULL DEFAULT ''", "VARCHAR(128) NOT NULL DEFAULT ''"),
        ("tipo_consulta", "TEXT NOT NULL DEFAULT 'OTRO'", "VARCHAR(64) NOT NULL DEFAULT 'OTRO'"),
        ("verificado_en_vivo", "BOOLEAN NOT NULL DEFAULT 0", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("latencia_ms", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
    ),
    "jurisprudencia_cache": (
        ("nivel_busqueda_origen", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("nivel_vinculacion", "TEXT NOT NULL DEFAULT ''", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("extracto_literal_verificado", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
        ("ubicacion_extracto", "TEXT NOT NULL DEFAULT ''", "VARCHAR(255) NOT NULL DEFAULT ''"),
        ("como_citar_en_escrito", "TEXT NOT NULL DEFAULT ''", "TEXT NOT NULL DEFAULT ''"),
    ),
}


def init_db() -> None:
    STORAGE_NORMATIVA_DIR.mkdir(parents=True, exist_ok=True)
    STORAGE_CASES_DIR.mkdir(parents=True, exist_ok=True)

    dialect_name = engine.dialect.name
    if dialect_name == "sqlite":
        with engine.begin() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL;"))
            conn.execute(text("PRAGMA busy_timeout=15000;"))
            conn.execute(text("PRAGMA synchronous=NORMAL;"))
            conn.execute(text("PRAGMA foreign_keys=ON;"))
    elif dialect_name == "postgresql":
        # Garantizar compatibilidad con PostgreSQL + pgvector cuando el rol tenga permisos de extensión
        try:
            with engine.begin() as conn:
                conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector;"))
        except Exception as exc:
            logger.info("Extensión pgvector omitida o gestionada externamente: %s", exc)

    Base.metadata.create_all(bind=engine)

    # Migración aditiva segura para bases existentes que aún no tienen columnas nuevas
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        for table_name, columns_spec in _ADDITIVE_MIGRATIONS.items():
            if table_name not in tables:
                continue
            existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
            for col_name, sqlite_def, pg_def in columns_spec:
                if col_name not in existing_cols:
                    col_def = sqlite_def if dialect_name == "sqlite" else pg_def
                    with engine.begin() as conn:
                        conn.execute(
                            text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
                        )
    except Exception as exc:
        logger.exception("Error ejecutando migración aditiva de esquema en init_db: %s", exc)
        raise

    # Purga automática de caché jurisprudencial con sentencias erróneas/heredadas o sin extracto literal
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM jurisprudencia_cache "
                    "WHERE LOWER(numero_sentencia) LIKE '%2120-19-ep%' "
                    "OR (COALESCE(extracto_literal_verificado, '') = '' AND LENGTH(COALESCE(ratio_decidendi, '')) < 250)"
                )
            )
            for poisoned in LEGACY_POISONED_URLS:
                conn.execute(
                    text("DELETE FROM jurisprudencia_cache WHERE LOWER(url_oficial) LIKE :pat"),
                    {"pat": f"%{poisoned.lower()}%"},
                )
    except Exception as exc:
        logger.warning("No se pudo ejecutar purga de caché jurisprudencial obsoleta: %s", exc)


if __name__ == "__main__":
    init_db()
    print("Base de datos inicializada correctamente (SQLite WAL / PostgreSQL compatible).")
