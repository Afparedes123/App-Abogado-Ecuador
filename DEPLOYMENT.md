# Guía de Despliegue a Producción — App Abogado Ecuador

Esta guía describe cómo desplegar el monorepo en **Railway** (Backend + Frontend + PostgreSQL) o combinando **Railway / Render + Vercel**.

---

## Opción 1: Despliegue completo en Railway (Recomendado)

El repositorio incluye `backend/railway.json` y `frontend/railway.json` listos para que Railway detecte los comandos automáticamente.

### Paso 1 — Crear proyecto en Railway
1. Entra a [railway.app/new](https://railway.app/new) e inicia sesión con tu cuenta de GitHub.
2. Selecciona **Deploy from GitHub repo** y elige `Afparedes123/App-Abogado-Ecuador`.

### Paso 2 — Servicio Backend (`backend`)
1. En el servicio recién creado, abre **Settings → Source → Root Directory** y escribe: `backend`.
2. (Opcional recomendado) Agrega un servicio **PostgreSQL** en el mismo proyecto (`+ New → Database → PostgreSQL`) y en el backend referencia su variable `DATABASE_URL=${{Postgres.DATABASE_URL}}` (si no agregas PostgreSQL, usará SQLite local automáticamente).
3. En **Variables** del servicio `backend`, añade:
   - `GEMINI_API_KEY`: tu clave de Google Gemini API (si la dejas vacía, usará modo determinista de respaldo).
   - `TAVILY_API_KEY`: tu clave de Tavily Search API.
   - `LLM_PROVIDER`: `auto`
   - `SEARCH_PROVIDER`: `auto`
   - `CORS_ORIGINS`: URL pública del frontend (ej. `https://app-abogado-frontend.up.railway.app`).
4. En **Settings → Networking → Generate Domain**, genera el dominio público del backend (ej. `https://app-abogado-backend.up.railway.app`).
5. Verifica que `https://<tu-backend>/health` devuelva `{"status": "ok"}`.

### Paso 3 — Servicio Frontend (`frontend`)
1. En el mismo proyecto de Railway, haz clic en **+ New → GitHub Repo** y vuelve a elegir `Afparedes123/App-Abogado-Ecuador`.
2. En **Settings → Source → Root Directory** escribe: `frontend`.
3. En **Variables** del servicio `frontend`, añade:
   - `NEXT_PUBLIC_API_BASE_URL`: la URL pública del backend generada en el paso anterior (sin barra final, ej. `https://app-abogado-backend.up.railway.app`).
4. En **Settings → Networking → Generate Domain**, genera el dominio público del frontend.
5. **Importante:** copia el dominio del frontend y actualiza `CORS_ORIGINS` en el servicio `backend` con esa URL exacta (Railway redeployará el backend con el CORS habilitado).

---

## Opción 2: Backend en la nube + Frontend en Vercel + PostgreSQL externo

1. **Base de datos (Supabase / Neon / RDS PostgreSQL):**
   ```sql
   CREATE EXTENSION IF NOT EXISTS vector;
   ```
   ```bash
   DATABASE_URL="postgresql+psycopg2://USER:PASSWORD@HOST:5432/DB_NAME" python -m app.db.init_db
   ```
2. **Frontend en Vercel:** importar `Afparedes123/App-Abogado-Ecuador`, configurar **Root Directory** como `frontend` y definir `NEXT_PUBLIC_API_BASE_URL=https://<tu-backend>`.

---

## Seguridad y Buenas Prácticas

- Nunca subir `backend/.env`, `frontend/.env.local` ni archivos `*.db` al repositorio.
- Rotar periódicamente `GEMINI_API_KEY` y `TAVILY_API_KEY`.
- Monitorear la telemetría de latencia y consumo de tokens expuesta en la pestaña **Auditoría y Telemetría** de cada caso.
