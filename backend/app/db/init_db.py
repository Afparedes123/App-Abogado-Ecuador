from sqlalchemy import inspect, text
from app.db.models import Base, engine


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    # Migración segura para bases existentes que aún no tienen columnas nuevas
    try:
        inspector = inspect(engine)
        if "casos_usuarios" in inspector.get_table_names():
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
    except Exception:
        pass


if __name__ == "__main__":
    init_db()
    print("Base de datos inicializada correctamente (incluyendo caso_documentos).")
