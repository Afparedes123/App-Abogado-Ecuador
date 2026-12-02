import os

# Configurar modo determinista para la suite offline de pruebas antes de importar app.main
os.environ["LLM_PROVIDER"] = "fallback"
os.environ["SEARCH_PROVIDER"] = "fallback"

import pytest  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.db.init_db import init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def configure_test_environment():
    get_settings.cache_clear()
    init_db()
