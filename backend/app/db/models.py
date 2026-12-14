from datetime import datetime, timezone
from typing import Generator

from sqlalchemy import Boolean, Column, Date, DateTime, Float, ForeignKey, Integer, String, Text, create_engine, event
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.core.config import get_settings

settings = get_settings()

_db_url = settings.sync_database_url
_is_sqlite = _db_url.startswith("sqlite")

if _is_sqlite:
    engine = create_engine(
        _db_url,
        connect_args={"check_same_thread": False, "timeout": 15.0},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA busy_timeout=15000;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA foreign_keys=ON;")
        finally:
            cursor.close()
else:
    engine = create_engine(
        _db_url,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=5,
        max_overflow=10,
        future=True,
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
Base = declarative_base()


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class NormativaCache(Base):
    __tablename__ = "normativa_cache"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    cache_key = Column(String(255), unique=True, nullable=False, index=True)
    materia_id = Column(String(64), nullable=False, index=True)
    cuerpo_normativo = Column(String(255), nullable=False)
    articulo = Column(String(128), nullable=False)
    contenido_verificado = Column(Text, nullable=False)
    estado_vigencia = Column(String(64), nullable=False, default="VIGENTE")
    reforma_detectada = Column(Text, nullable=False, default="")
    fuente_url = Column(String(512), nullable=False)
    fecha_verificacion = Column(DateTime, nullable=False, default=utc_now)
    expira_en = Column(DateTime, nullable=False)


class JurisprudenciaCache(Base):
    __tablename__ = "jurisprudencia_cache"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    cache_key = Column(String(255), unique=True, nullable=False, index=True)
    materia_id = Column(String(64), nullable=False, index=True)
    organo = Column(String(128), nullable=False)
    numero_sentencia = Column(String(128), nullable=False)
    fecha_sentencia = Column(String(64), nullable=False, default="")
    url_oficial = Column(String(512), nullable=False)
    ratio_decidendi = Column(Text, nullable=False)
    resumen_factico = Column(Text, nullable=False)
    clasificacion = Column(String(32), nullable=False, default="FAVORABLE")
    relevancia_score = Column(Float, nullable=False, default=0.0)
    fuente_tipo = Column(String(64), nullable=False, default="PDF_OFICIAL")
    nivel_busqueda_origen = Column(String(64), nullable=False, default="")
    nivel_vinculacion = Column(String(64), nullable=False, default="")
    extracto_literal_verificado = Column(Text, nullable=False, default="")
    ubicacion_extracto = Column(String(255), nullable=False, default="")
    como_citar_en_escrito = Column(Text, nullable=False, default="")
    fecha_verificacion = Column(DateTime, nullable=False, default=utc_now)
    expira_en = Column(DateTime, nullable=False)


class CasoUsuario(Base):
    __tablename__ = "casos_usuarios"

    id = Column(String(64), primary_key=True, index=True)
    materia_id = Column(String(64), nullable=False, index=True)
    canton = Column(String(128), nullable=False, default="")
    relato_original = Column(Text, nullable=False)
    fechas_clave = Column(Text, nullable=False, default="")
    documentos_disponibles = Column(Text, nullable=False, default="")
    diagnostico_json = Column(Text, nullable=False)
    problema_juridico_editado = Column(Text, nullable=False, default="")
    postura = Column(String(32), nullable=False, default="")
    investigacion_json = Column(Text, nullable=False, default="")
    estrategia_json = Column(Text, nullable=False, default="")
    refinamientos_json = Column(Text, nullable=False, default="")
    cruce_expediente_json = Column(Text, nullable=False, default="")
    dossier_consolidado_json = Column(Text, nullable=False, default="")
    telemetria_json = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class CasoDocumento(Base):
    __tablename__ = "caso_documentos"

    id = Column(String(64), primary_key=True, index=True)
    case_id = Column(
        String(64),
        ForeignKey("casos_usuarios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    nombre_archivo = Column(String(255), nullable=False)
    tipo_mime = Column(String(128), nullable=False)
    ruta_almacenamiento = Column(String(512), nullable=False)
    origen = Column(String(32), nullable=False, default="PROPIO")
    categoria_documental = Column(String(64), nullable=False, default="OTRO")
    nota_abogado = Column(Text, nullable=False, default="")
    metodo_extraccion = Column(String(64), nullable=False, default="")
    texto_extraido = Column(Text, nullable=False, default="")
    entidades_extraidas_json = Column(Text, nullable=False, default="{}")
    auditoria_adversaria_json = Column(Text, nullable=False, default="{}")
    resumen_probatorio = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now)


class CasoEscrito(Base):
    __tablename__ = "caso_escritos"

    id = Column(String(64), primary_key=True, index=True)
    case_id = Column(
        String(64),
        ForeignKey("casos_usuarios.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tipo_escrito = Column(String(64), nullable=False)
    titulo = Column(String(255), nullable=False)
    contenido_markdown = Column(Text, nullable=False)
    contenido_json = Column(Text, nullable=False)
    placeholders_pendientes_json = Column(Text, nullable=False, default="[]")
    model_used = Column(String(64), nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)


class NormativaPdfCache(Base):
    __tablename__ = "normativa_pdf_cache"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    slug = Column(String(128), unique=True, nullable=False, index=True)
    nombre_oficial = Column(String(255), nullable=False)
    sigla = Column(String(64), nullable=False, default="")
    url_pdf_oficial = Column(String(1024), nullable=False)
    dominio_fuente = Column(String(255), nullable=False, default="")
    ruta_pdf_local = Column(String(512), nullable=False)
    tamano_bytes = Column(Integer, nullable=False, default=0)
    total_paginas = Column(Integer, nullable=False, default=0)
    ultima_reforma_detectada = Column(Text, nullable=False, default="")
    fecha_ultima_reforma_pdf = Column(Date, nullable=True)
    reformas_posteriores_json = Column(Text, nullable=False, default="[]")
    alerta_reforma_json = Column(Text, nullable=False, default="")
    estado_vigencia = Column(String(128), nullable=False, default="VIGENTE")
    verificado_en = Column(DateTime, nullable=False, default=utc_now)
    expira_en = Column(DateTime, nullable=False)


class ConsultaRapida(Base):
    __tablename__ = "consultas_rapidas"

    id = Column(String(64), primary_key=True, index=True)
    parent_id = Column(String(64), nullable=True, index=True)
    pregunta = Column(Text, nullable=False)
    materia_detectada = Column(String(128), nullable=False, default="")
    tipo_consulta = Column(String(64), nullable=False, default="OTRO")
    respuesta_json = Column(Text, nullable=False)
    verificado_en_vivo = Column(Boolean, nullable=False, default=False)
    latencia_ms = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=utc_now)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
