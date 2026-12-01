# Guía de Despliegue a Producción — App Abogado Ecuador

Esta guía describe cómo desplegar el monorepo en producción separando el **Backend (FastAPI)**, el **Frontend (Next.js)** y la **Base de Datos (PostgreSQL + pgvector)**.

---

## 1. Base de Datos (PostgreSQL + pgvector)

Se recomienda utilizar un servicio administrado como **Supabase**, **Neon** o **RDS PostgreSQL** con la extensión `pgvector` habilitada.

1. Crear la base de datos en producción.
2. Habilitar la extensión `pgvector`:
   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   ```
3. Ejecutar el esquema inicial ubicado en `backend/app/db/schema.sql` o inicializar con SQLAlchemy mediante `DATABASE_URL`:
   ```bash
   DATABASE_URL="postgresql+psycopg2://USER:PASSWORD@HOST:5432/DB_NAME" python -m app.db.init_db
   ```

---

## 2. Backend (Python + FastAPI en Render / Railway / Fly.io)

1. **Directorio raíz del servicio:** `backend/`
2. **Comando de build:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Comando de arranque:**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
4. **Variables de entorno requeridas:**
   - `GEMINI_API_KEY`: clave de Google Gemini API.
   - `TAVILY_API_KEY`: clave de Tavily Search API.
   - `DATABASE_URL`: cadena de conexión a PostgreSQL (`postgresql+psycopg2://...`).
   - `LLM_PROVIDER`: `auto` (o `gemini`).
   - `SEARCH_PROVIDER`: `auto` (o `tavily`).
   - `CORS_ORIGINS`: URL del frontend en Vercel (ej. `https://app-abogado-ecuador.vercel.app`).
5. **Verificación:** consultar `GET https://<tu-backend>/health` y confirmar `{"status": "ok"}`.

---

## 3. Frontend (Next.js + TypeScript en Vercel)

1. Importar el repositorio `Afparedes123/App-Abogado-Ecuador` en **Vercel**.
2. Configurar **Root Directory** como `frontend`.
3. Añadir la variable de entorno:
   - `NEXT_PUBLIC_API_BASE_URL=https://<tu-backend>`
4. Desplegar. Vercel ejecutará automáticamente `npm run build` y servirá la aplicación.

---

## 4. Seguridad y Buenas Prácticas

- Nunca subir `backend/.env`, `frontend/.env.local` ni archivos `*.db` al repositorio.
- Rotar periódicamente `GEMINI_API_KEY` y `TAVILY_API_KEY`.
- Monitorear la telemetría de latencia y consumo de tokens expuesta en cada caso para dimensionar cuotas de API.
