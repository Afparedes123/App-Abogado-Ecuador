# App Abogado Ecuador — Motor Jurídico e IA para Litigio Ecuatoriano

Monorepo dividido en **Backend (`Python + FastAPI`)** y **Frontend (`Next.js + TypeScript`)**, diseñado para operar exclusivamente con normativa vigente y jurisprudencia real de la República del Ecuador (Corte Constitucional y Corte Nacional de Justicia) mediante investigación autónoma en tiempo real.

## Estructura del Monorepo

- `iniciar_app.bat`: Lanzador automático para Windows (verifica `.venv`, dependencias, BD, inicia puertos `8000` y `3000` y abre el navegador).
- `DEPLOYMENT.md`: Guía de despliegue a producción (Backend en la nube, Frontend en Vercel y PostgreSQL + `pgvector`).
- `backend/`: Motor jurídico de 5 capas, caché inteligente con TTL de 15 días, filtro anti-alucinaciones (`ComplianceGuard`), exportación `.docx` y suite de QA legal.
- `frontend/`: Interfaz web del abogado con tablero de 8 materias, formulario fáctico, editor de problema jurídico, selector dual **Accionante / Accionado** y visor de dictámenes.

## Inicio Rápido (Linux / macOS)

### Backend
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Opcional: agrega GEMINI_API_KEY y TAVILY_API_KEY en backend/.env
python -m app.db.init_db
uvicorn app.main:app --reload --port 8000
```

### Frontend
```bash
cd frontend
cp .env.local.example .env.local
npm install
npm run dev
```

Abre `http://localhost:3000` en tu navegador. Si no configuras `GEMINI_API_KEY` o `TAVILY_API_KEY`, el sistema opera automáticamente en **modo determinista de respaldo** con normativa y precedentes ecuatorianos verificados para pruebas inmediatas.
