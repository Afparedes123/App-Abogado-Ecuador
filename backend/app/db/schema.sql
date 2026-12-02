-- Esquema de base de datos para App Abogado Ecuador
-- Compatible con SQLite local y PostgreSQL (+ pgvector en producción)

CREATE TABLE IF NOT EXISTS normativa_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cache_key TEXT NOT NULL UNIQUE,
    materia_id TEXT NOT NULL,
    cuerpo_normativo TEXT NOT NULL,
    articulo TEXT NOT NULL,
    contenido_verificado TEXT NOT NULL,
    estado_vigencia TEXT NOT NULL DEFAULT 'VIGENTE',
    reforma_detectada TEXT DEFAULT '',
    fuente_url TEXT NOT NULL,
    fecha_verificacion TIMESTAMP NOT NULL,
    expira_en TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_normativa_cache_key ON normativa_cache(cache_key);
CREATE INDEX IF NOT EXISTS idx_normativa_materia ON normativa_cache(materia_id);

CREATE TABLE IF NOT EXISTS jurisprudencia_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cache_key TEXT NOT NULL UNIQUE,
    materia_id TEXT NOT NULL,
    organo TEXT NOT NULL,
    numero_sentencia TEXT NOT NULL,
    fecha_sentencia TEXT DEFAULT '',
    url_oficial TEXT NOT NULL,
    ratio_decidendi TEXT NOT NULL,
    resumen_factico TEXT NOT NULL,
    clasificacion TEXT NOT NULL DEFAULT 'FAVORABLE',
    relevancia_score REAL NOT NULL DEFAULT 0.0,
    fuente_tipo TEXT NOT NULL DEFAULT 'PDF_OFICIAL',
    fecha_verificacion TIMESTAMP NOT NULL,
    expira_en TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_juris_cache_key ON jurisprudencia_cache(cache_key);
CREATE INDEX IF NOT EXISTS idx_juris_materia ON jurisprudencia_cache(materia_id);

CREATE TABLE IF NOT EXISTS casos_usuarios (
    id TEXT PRIMARY KEY,
    materia_id TEXT NOT NULL,
    canton TEXT DEFAULT '',
    relato_original TEXT NOT NULL,
    fechas_clave TEXT DEFAULT '',
    documentos_disponibles TEXT DEFAULT '',
    diagnostico_json TEXT NOT NULL,
    problema_juridico_editado TEXT DEFAULT '',
    postura TEXT DEFAULT '',
    investigacion_json TEXT DEFAULT '',
    estrategia_json TEXT DEFAULT '',
    refinamientos_json TEXT DEFAULT '',
    telemetria_json TEXT DEFAULT '',
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);
