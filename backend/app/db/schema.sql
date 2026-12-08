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
    cruce_expediente_json TEXT DEFAULT '',
    dossier_consolidado_json TEXT DEFAULT '',
    telemetria_json TEXT DEFAULT '',
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS caso_documentos (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    nombre_archivo TEXT NOT NULL,
    tipo_mime TEXT NOT NULL,
    ruta_almacenamiento TEXT NOT NULL,
    origen TEXT NOT NULL DEFAULT 'PROPIO',
    categoria_documental TEXT NOT NULL DEFAULT 'OTRO',
    nota_abogado TEXT DEFAULT '',
    metodo_extraccion TEXT DEFAULT '',
    texto_extraido TEXT DEFAULT '',
    entidades_extraidas_json TEXT DEFAULT '{}',
    auditoria_adversaria_json TEXT DEFAULT '{}',
    resumen_probatorio TEXT DEFAULT '',
    created_at TIMESTAMP NOT NULL,
    FOREIGN KEY (case_id) REFERENCES casos_usuarios(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_caso_documentos_case_id ON caso_documentos(case_id);

CREATE TABLE IF NOT EXISTS caso_escritos (
    id TEXT PRIMARY KEY,
    case_id TEXT NOT NULL,
    tipo_escrito TEXT NOT NULL,
    titulo TEXT NOT NULL,
    contenido_markdown TEXT NOT NULL,
    contenido_json TEXT NOT NULL,
    placeholders_pendientes_json TEXT DEFAULT '[]',
    model_used TEXT DEFAULT '',
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL,
    FOREIGN KEY (case_id) REFERENCES casos_usuarios(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_caso_escritos_case_id ON caso_escritos(case_id);

CREATE TABLE IF NOT EXISTS normativa_pdf_cache (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,
    nombre_oficial TEXT NOT NULL,
    sigla TEXT DEFAULT '',
    url_pdf_oficial TEXT NOT NULL,
    dominio_fuente TEXT DEFAULT '',
    ruta_pdf_local TEXT NOT NULL,
    tamano_bytes INTEGER NOT NULL DEFAULT 0,
    total_paginas INTEGER NOT NULL DEFAULT 0,
    ultima_reforma_detectada TEXT DEFAULT '',
    fecha_ultima_reforma_pdf DATE NULL,
    reformas_posteriores_json TEXT DEFAULT '[]',
    alerta_reforma_json TEXT DEFAULT '',
    estado_vigencia TEXT NOT NULL DEFAULT 'VIGENTE',
    verificado_en TIMESTAMP NOT NULL,
    expira_en TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_normativa_pdf_slug ON normativa_pdf_cache(slug);

CREATE TABLE IF NOT EXISTS consultas_rapidas (
    id TEXT PRIMARY KEY,
    parent_id TEXT NULL,
    pregunta TEXT NOT NULL,
    materia_detectada TEXT DEFAULT '',
    tipo_consulta TEXT NOT NULL DEFAULT 'OTRO',
    respuesta_json TEXT NOT NULL,
    verificado_en_vivo BOOLEAN NOT NULL DEFAULT 0,
    latencia_ms INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_consultas_rapidas_parent_id ON consultas_rapidas(parent_id);
