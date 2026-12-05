from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.routes.cases import router as cases_router
from app.api.v1.routes.catalog import router as catalog_router
from app.api.v1.routes.documents import router as documents_router
from app.api.v1.routes.legal_library import router as legal_library_router
from app.api.v1.routes.pleadings import router as pleadings_router
from app.api.v1.routes.quick_consult import router as quick_consult_router
from app.core.config import get_settings
from app.db.init_db import init_db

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

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"https://.*\.onrender\.com",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(catalog_router)
app.include_router(cases_router)
app.include_router(documents_router)
app.include_router(pleadings_router)
app.include_router(legal_library_router)
app.include_router(quick_consult_router)


@app.get("/health", tags=["Sistema"])
def health_check() -> dict:
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "llm_live": settings.use_live_llm,
        "search_live": settings.use_live_search,
    }
