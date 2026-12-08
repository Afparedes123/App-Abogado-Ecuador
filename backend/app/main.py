from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1.routes.cases import router as cases_router
from app.api.v1.routes.catalog import router as catalog_router
from app.api.v1.routes.documents import router as documents_router
from app.api.v1.routes.legal_library import router as legal_library_router
from app.api.v1.routes.pleadings import router as pleadings_router
from app.api.v1.routes.quick_consult import router as quick_consult_router
from app.core.config import get_settings
from app.core.security import sanitize_sensitive_text, verify_app_pin
from app.db.init_db import init_db

logger = logging.getLogger("app.main")
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Motor jurídico e IA para litigio exclusivo en la República del Ecuador.",
    lifespan=lifespan,
)

allowed_origins = settings.allowed_origins_list
allow_creds = "*" not in allowed_origins

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=allow_creds,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def app_access_pin_middleware(request: Request, call_next):
    # Proteger únicamente /api/v1/* si APP_ACCESS_PIN está definida en .env (omitiendo preflight OPTIONS)
    if request.method != "OPTIONS" and request.url.path.startswith("/api/v1"):
        live_settings = get_settings()
        expected_pin = (live_settings.APP_ACCESS_PIN or "").strip()
        if expected_pin:
            provided_pin = request.headers.get("X-App-Pin")
            if not verify_app_pin(provided_pin, expected_pin):
                return JSONResponse(
                    status_code=401,
                    content={
                        "detail": "Acceso no autorizado: clave maestra X-App-Pin requerida o inválida."
                    },
                )
    return await call_next(request)


@app.exception_handler(Exception)
async def global_safe_exception_handler(_request: Request, exc: Exception):
    safe_msg = sanitize_sensitive_text(str(exc))
    logger.error("Error no controlado en API: %s", safe_msg)
    return JSONResponse(
        status_code=500,
        content={
            "detail": f"Error interno del servidor: {safe_msg}",
        },
    )


app.include_router(catalog_router)
app.include_router(cases_router)
app.include_router(documents_router)
app.include_router(pleadings_router)
app.include_router(legal_library_router)
app.include_router(quick_consult_router)


@app.get("/health", tags=["Sistema"])
def health_check() -> dict:
    live_settings = get_settings()
    return {
        "status": "ok",
        "app": live_settings.APP_NAME,
        "version": live_settings.APP_VERSION,
        "llm_live": live_settings.use_live_llm,
        "search_live": live_settings.use_live_search,
        "pin_protected": bool(live_settings.APP_ACCESS_PIN.strip()),
    }
