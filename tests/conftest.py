import sys
import os
from pathlib import Path

import pytest

os.environ.setdefault("ADMIN_API_KEYS", "admin-change-me")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import db as db_module
from app.config import get_settings


@pytest.fixture(autouse=True)
def isolated_database(tmp_path):
    original_url = os.environ.get("DATABASE_URL") or get_settings().database_url
    test_db_path = tmp_path / "test.db"
    test_database_url = f"sqlite:///{test_db_path}"

    db_module.configure_database(test_database_url)
    db_module.initialize_database(db_module.Base.metadata)
    try:
        yield
    finally:
        engine = db_module.get_engine()
        engine.dispose()
        db_module.configure_database(original_url or get_settings().database_url)
