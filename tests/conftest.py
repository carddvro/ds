import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "sample"))

TOKEN = "test-token-not-a-secret"


@pytest.fixture(scope="session")
def sample_db(tmp_path_factory):
    import make_synthetic
    return make_synthetic.build(tmp_path_factory.mktemp("sample") / "synthetic.db", seed=11)


@pytest.fixture
def project_db(tmp_path):
    return tmp_path / "project.db"


@pytest.fixture
def env_token(monkeypatch):
    monkeypatch.setenv("CW2_API_TOKEN", TOKEN)
    return TOKEN


def make_client(sample_db, project_db, asof=None, token=TOKEN):
    from fastapi.testclient import TestClient

    from api.main import create_app
    from data_source.sqlite_source import SQLiteSource
    app = create_app(SQLiteSource(sample_db, asof), project_db, token_getter=lambda: token)
    return TestClient(app, base_url="http://127.0.0.1:8765")
