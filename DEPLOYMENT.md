# Guía de Despliegue a Producción — App Abogado Ecuador (Render Web Services)

Esta guía explica cómo desplegar el monorepo en **Render** creando dos **Web Services** (`backend` y `frontend`) desde el mismo repositorio de GitHub `Afparedes123/App-Abogado-Ecuador`.

---

## Opción A: Despliegue automático con Blueprint (`render.yaml`)

El repositorio incluye [render.yaml](render.yaml) en la raíz con ambos Web Services preconfigurados:

1. Entra a [dashboard.render.com](https://dashboard.render.com) → **New +** → **Blueprint**.
2. Conecta el repositorio `Afparedes123/App-Abogado-Ecuador` (rama `main`).
3. Render detectará `render.yaml` y creará:
   - `app-abogado-ecuador-backend` (Python Web Service)
   - `app-abogado-ecuador-frontend` (Node / Next.js Web Service)
4. Completa las variables solicitadas (o ajústalas luego en **Environment** de cada servicio):
   - En el **Backend**: `GEMINI_API_KEY`, `TAVILY_API_KEY` (opcionales para modo en vivo; si se omiten usa modo determinista de respaldo), `DATABASE_URL` (opcional si conectas PostgreSQL; si queda vacío usa SQLite) y `CORS_ORIGINS`.
   - En el **Frontend**: `NEXT_PUBLIC_API_BASE_URL` con la URL `https://<tu-backend>.onrender.com`.

---

## Opción B: Creación manual como Web Services en Render

### 1. Web Service Backend (`backend`)
1. En Render: **New + → Web Service** → selecciona `Afparedes123/App-Abogado-Ecuador`.
2. Configura:
   - **Name:** `app-abogado-ecuador-backend`
   - **Language / Runtime:** `Python 3`
   - **Root Directory:** `backend`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/health`
3. En **Environment Variables**:
   - `LLM_PROVIDER` = `auto`
   - `SEARCH_PROVIDER` = `auto`
   - `GEMINI_API_KEY` = *(tu clave de Google Gemini)*
   - `TAVILY_API_KEY` = *(tu clave de Tavily)*
   - `DATABASE_URL` = *(opcional: Internal Database URL de Render PostgreSQL; si no se define usa SQLite local)*
   - `CORS_ORIGINS` = `https://<tu-frontend>.onrender.com` *(actualizar tras crear el frontend)*
4. Despliega y verifica `https://<tu-backend>.onrender.com/health` → `{"status": "ok"}`.

### 2. Web Service Frontend (`frontend`)
1. En Render: **New + → Web Service** → vuelve a seleccionar `Afparedes123/App-Abogado-Ecuador`.
2. Configura:
   - **Name:** `app-abogado-ecuador-frontend`
   - **Language / Runtime:** `Node`
   - **Root Directory:** `frontend`
   - **Build Command:** `npm install && npm run build`
   - **Start Command:** `npm run start`
3. En **Environment Variables**:
   - `NEXT_PUBLIC_API_BASE_URL` = `https://<tu-backend>.onrender.com` *(sin barra final)*
4. Despliega y obtén la URL pública `https://<tu-frontend>.onrender.com`.
5. Regresa al servicio **Backend** → **Environment** → actualiza `CORS_ORIGINS` con la URL exacta del frontend y guarda para redeployar.

---

## Nota sobre PostgreSQL en Render

Si agregas una base de datos **PostgreSQL** en Render y asignas su `Internal Database URL` a `DATABASE_URL`:
- `backend/app/core/config.py` normaliza automáticamente `postgres://` a `postgresql://` para compatibilidad con SQLAlchemy 2.0.
- `psycopg2-binary` ya está incluido en `backend/requirements.txt`.
- Las tablas (`normativa_cache`, `jurisprudencia_cache`, `casos_usuarios`) se crean automáticamente al iniciar FastAPI.
