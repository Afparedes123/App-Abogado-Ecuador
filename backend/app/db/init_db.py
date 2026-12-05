from pathlib import Path
from sqlalchemy import inspect, text
from app.db.models import Base, engine


STORAGE_NORMATIVA_DIR = Path(__file__).resolve().parents[2] / "storage" / "normativa_pdfs"


def init_db() -> None:
    STORAGE_NORMATIVA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    # Migración segura para bases existentes que aún no tienen columnas nuevas
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        if "casos_usuarios" in tables:
            cols = {c["name"] for c in inspector.get_columns("casos_usuarios")}
            with engine.begin() as conn:
                if "refinamientos_json" not in cols:
                    conn.execute(
                        text("ALTER TABLE casos_usuarios ADD COLUMN refinamientos_json TEXT NOT NULL DEFAULT ''")
                    )
                if "cruce_expediente_json" not in cols:
                    conn.execute(
                        text("ALTER TABLE casos_usuarios ADD COLUMN cruce_expediente_json TEXT NOT NULL DEFAULT ''")
                    )
                if "dossier_consolidado_json" not in cols:
                    conn.execute(
                        text("ALTER TABLE casos_usuarios ADD COLUMN dossier_consolidado_json TEXT NOT NULL DEFAULT ''")
                    )
        if "normativa_pdf_cache" in tables:
            cols_pdf = {c["name"] for c in inspector.get_columns("normativa_pdf_cache")}
            with engine.begin() as conn:
                if "alerta_reforma_json" not in cols_pdf:
                    conn.execute(
                        text("ALTER TABLE normativa_pdf_cache ADD COLUMN alerta_reforma_json TEXT NOT NULL DEFAULT ''")
                    )
                if "fecha_ultima_reforma_pdf" not in cols_pdf:
                    conn.execute(
                        text("ALTER TABLE normativa_pdf_cache ADD COLUMN fecha_ultima_reforma_pdf DATE NULL")
                    )
                if "reformas_posteriores_json" not in cols_pdf:
                    conn.execute(
                        text("ALTER TABLE normativa_pdf_cache ADD COLUMN reformas_posteriores_json TEXT NOT NULL DEFAULT '[]'")
                    )
    except Exception:
        pass


if __name__ == "__main__":
    init_db()
    print("Base de datos inicializada correctamente (incluyendo normativa_pdf_cache).")
