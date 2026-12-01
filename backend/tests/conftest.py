import pytest
from app.db.init_db import init_db


@pytest.fixture(scope="session", autouse=True)
def ensure_test_database():
    init_db()
