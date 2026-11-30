import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


@pytest.fixture(autouse=True)
def aislado(tmp_path, monkeypatch):
    """Cada prueba corre sin red, con estado y salidas en una carpeta temporal."""
    monkeypatch.setenv("FACTORY_MOCK", "1")
    monkeypatch.setenv("FACTORY_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FACTORY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("FACTORY_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("FACTORY_LOCAL_OUTBOX", str(tmp_path / "bandeja"))
    monkeypatch.setenv("FACTORY_SET", "visual.width=360;visual.height=640;render.fps=15")
    for var in ("GITHUB_TOKEN", "GITHUB_REPOSITORY", "GITHUB_STEP_SUMMARY", "YT_CLIENT_ID",
                "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN", "YOUTUBE_API_KEY", "FACTORY_DISABLED"):
        monkeypatch.delenv(var, raising=False)
    from factory import providers
    providers.reset_breaker()
    yield tmp_path
    providers.reset_breaker()


class FakeResponse:
    def __init__(self, status=200, json_data=None, text="", headers=None, content=b""):
        self.status_code = status
        self._json = json_data
        self.text = text or ("" if json_data is None else str(json_data))
        self.headers = headers or {}
        self.content = content

    def json(self):
        return self._json


@pytest.fixture
def fake_response():
    return FakeResponse
