from app.db.models import Base, engine


def init_db() -> None:
    Base.metadata.create_all(bind=engine)


if __name__ == "__main__":
    init_db()
    print("Base de datos inicializada correctamente (normativa_cache, jurisprudencia_cache, casos_usuarios).")
