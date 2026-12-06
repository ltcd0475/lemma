"""Public web demo guards (DEMO_MODE=true)."""

from unittest.mock import MagicMock

import fitz
import pytest
from fastapi import HTTPException
from starlette.testclient import TestClient

import api.app as app_module
import api.routes.documents as documents_routes
from api.demo_guard import (
    MAX_UPLOAD_BYTES,
    MAX_UPLOADS_PER_DAY,
    MAX_UPLOADS_PER_USER_PER_DAY,
    UploadQuota,
    is_blocked_route,
    is_demo_active,
)
from api.dependencies import get_learning_app, get_runtime_engine
from config.settings import settings


def _pdf_bytes(pages: int) -> bytes:
    doc = fitz.open()
    for _ in range(pages):
        doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


@pytest.mark.parametrize(
    "method,path,blocked",
    [
        ("PUT", "/api/settings/llm", True),
        ("POST", "/api/settings/llm/keys", True),
        ("DELETE", "/api/settings/llm/keys/gemini/k1", True),
        ("GET", "/api/settings/llm", False),
        ("DELETE", "/api/courses/c1", True),
        ("PATCH", "/api/courses/c1", True),
        ("GET", "/api/courses/c1", False),
        ("POST", "/api/courses/c1/mode/switch", False),
        ("DELETE", "/api/documents/paper.pdf", True),
        ("DELETE", "/api/documents/paper.pdf/session", False),
        ("DELETE", "/api/users/u1", True),
        ("POST", "/api/users/u1/reset", True),
        ("POST", "/api/users", False),
        ("DELETE", "/api/chat/history", False),
    ],
)
def test_blocked_routes(method, path, blocked):
    assert is_blocked_route(method, path) is blocked


def test_upload_quota_rejects_oversized_file():
    with pytest.raises(HTTPException) as err:
        UploadQuota().check_and_count("u1", "notes.md", b"x" * (MAX_UPLOAD_BYTES + 1))
    assert err.value.status_code == 413


def test_upload_quota_rejects_long_pdf():
    with pytest.raises(HTTPException) as err:
        UploadQuota().check_and_count("u1", "book.pdf", _pdf_bytes(31))
    assert err.value.status_code == 413
    UploadQuota().check_and_count("u1", "short.pdf", _pdf_bytes(2))


def test_upload_quota_limits_per_user_and_total():
    quota = UploadQuota()
    for _ in range(MAX_UPLOADS_PER_USER_PER_DAY):
        quota.check_and_count("u1", "a.md", b"# a")
    with pytest.raises(HTTPException) as err:
        quota.check_and_count("u1", "a.md", b"# a")
    assert err.value.status_code == 429

    quota = UploadQuota()
    for i in range(MAX_UPLOADS_PER_DAY):
        quota.check_and_count(f"user_{i}", "a.md", b"# a")
    with pytest.raises(HTTPException) as err:
        quota.check_and_count("someone_new", "a.md", b"# a")
    assert err.value.status_code == 429


@pytest.fixture
def demo_client(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "demo_mode", True)
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>Lemma demo</html>", encoding="utf-8")
    monkeypatch.setattr(app_module, "FRONTEND_DIST", dist)
    monkeypatch.setattr(documents_routes, "upload_quota", UploadQuota())

    engine = MagicMock()
    engine.vector_db.client.get_collections.return_value = []
    session = MagicMock()
    session.__enter__.return_value = session
    session.__exit__.return_value = False
    engine.graph_db.driver.session.return_value = session

    app = app_module.create_app()
    app.dependency_overrides[get_learning_app] = lambda: MagicMock()
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    with TestClient(app) as client:
        yield client, engine


def test_demo_blocks_destructive_routes(demo_client):
    client, _ = demo_client
    assert client.put("/api/settings/llm", json={}).status_code == 403
    assert client.delete("/api/courses/c1").status_code == 403
    assert client.post("/api/users/u1/reset").status_code == 403


def test_demo_serves_frontend_at_root(demo_client):
    client, _ = demo_client
    res = client.get("/")
    assert res.status_code == 200
    assert "Lemma demo" in res.text


def test_demo_health_skips_live_llm_probe(demo_client):
    client, engine = demo_client
    res = client.get("/api/health")
    assert res.status_code == 200
    engine.llm_service.chat_llm.invoke.assert_not_called()
    body = res.json()
    assert body["demo_mode"] is True
    assert body["components"]["llm"]["details"] == "Live probe skipped in demo mode"


def test_demo_ingest_rejects_oversized_upload(demo_client):
    client, _ = demo_client
    res = client.post(
        "/api/ingest",
        files={"file": ("big.md", b"x" * (MAX_UPLOAD_BYTES + 1), "text/markdown")},
    )
    assert res.status_code == 413


def test_demo_auto_activates_for_public_web_hosts(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    for var in ("SPACE_ID", "SPACE_HOST", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID", "RENDER", "FLY_APP_NAME", "K_SERVICE"):
        monkeypatch.delenv(var, raising=False)

    assert is_demo_active({"host": "localhost:8000"}) is False
    assert is_demo_active({"host": "127.0.0.1:8000"}) is False
    assert is_demo_active({"host": "[::1]:8000"}) is False
    assert is_demo_active({"host": "testserver"}) is False

    assert is_demo_active({"host": "lemma-demo.up.railway.app"}) is True
    assert is_demo_active({"x-forwarded-host": "lemma.example.com, proxy.internal"}) is True

    monkeypatch.setenv("SPACE_ID", "minhquang/lemma")
    assert is_demo_active({"host": "localhost:7860"}) is True
    monkeypatch.delenv("SPACE_ID")

    monkeypatch.setenv("RAILWAY_ENVIRONMENT", "production")
    assert is_demo_active({"host": "localhost:8000"}) is True


def test_hf_space_readme_builder_and_url():
    from scripts.deploy_hf_space import build_space_readme, direct_space_url

    out = build_space_readme("# Lemma\n\nBody text", title="Lemma", app_port=7860)
    assert out.startswith("---\n")
    assert "sdk: docker\n" in out
    assert "app_port: 7860\n" in out
    assert "# Lemma\n\nBody text" in out
    assert direct_space_url("MinhQuang0407/lemma_demo") == "https://minhquang0407-lemma-demo.hf.space"


def test_local_fast_embedder_shares_cached_model_instance(monkeypatch):
    from database.structural_db import LocalFastEmbedder

    created = []

    class FakeTextEmbedding:
        def __init__(self, model_name, threads=None):
            created.append((model_name, threads))

    monkeypatch.setattr("database.structural_db.TextEmbedding", FakeTextEmbedding)
    monkeypatch.setenv("FASTEMBED_THREADS", "2")
    e1 = LocalFastEmbedder()
    e2 = LocalFastEmbedder()
    assert e1.model is e2.model
    assert created == [(LocalFastEmbedder.DEFAULT_MODEL, 2)]


def test_public_host_blocks_mutations_even_when_settings_demo_false(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    for var in ("SPACE_ID", "SPACE_HOST", "RAILWAY_ENVIRONMENT", "RAILWAY_PROJECT_ID", "RENDER", "FLY_APP_NAME", "K_SERVICE"):
        monkeypatch.delenv(var, raising=False)

    facade = MagicMock()
    facade.list_users.return_value = [
        {"user_id": "guest_01", "display_name": "Demo Learner"},
        {"user_id": "demo_a1", "display_name": "Guest A1"},
        {"user_id": "demo_b2", "display_name": "Guest B2"},
    ]
    engine = MagicMock()
    engine.vector_db.client.get_collections.return_value = []
    session = MagicMock()
    session.__enter__.return_value = session
    session.__exit__.return_value = False
    engine.graph_db.driver.session.return_value = session

    app = app_module.create_app()
    app.dependency_overrides[get_learning_app] = lambda: facade
    app.dependency_overrides[get_runtime_engine] = lambda: engine
    with TestClient(app) as client:
        # Local testserver stays unlocked
        assert client.delete("/api/courses/c1").status_code != 403
        # Public web host activates demo guards automatically
        res = client.delete("/api/courses/c1", headers={"Host": "lemma.example.com"})
        assert res.status_code == 403
        # Visitor user list hides other demo_* profiles
        users_res = client.get("/api/users?user_id=demo_a1", headers={"Host": "lemma.example.com"})
        assert users_res.status_code == 200
        uids = [u["user_id"] for u in users_res.json()["users"]]
        assert "demo_a1" in uids
        assert "guest_01" in uids
        assert "demo_b2" not in uids
        # Health skips live LLM probe on public host
        health_res = client.get("/api/health", headers={"X-Forwarded-Host": "lemma.example.com"})
        assert health_res.status_code == 200
        assert health_res.json()["demo_mode"] is True
        engine.llm_service.chat_llm.invoke.assert_not_called()


def test_prepare_demo_seed_scrubs_personal_state_and_secrets(tmp_path):
    import json
    from scripts.prepare_demo_seed import build_demo_seed

    src_data = tmp_path / "data"
    src_storage = tmp_path / "storage"
    dst_root = tmp_path / "demo_seed"
    src_data.mkdir()
    (src_storage / "assets" / "paper_a_slug").mkdir(parents=True)
    (src_storage / "assets" / "paper_a_slug" / "page_1.png").write_bytes(b"png")
    (src_data / "llm_settings.json").write_text('{"api_key":"secret"}', encoding="utf-8")
    (src_data / "graph_local.json").write_text(
        json.dumps({
            "version": 1,
            "users": {"guest_01": {"user_id": "guest_01"}, "demo_old": {"user_id": "demo_old"}},
            "concepts": {"c1": {"id": "c1", "source_locators": ["paper_a.pdf::Ch1::Sec1"]}},
            "edges": [{"source": "c1", "target": "c1", "type": "PREREQUISITE_OF"}],
            "tocs": {"paper_a.pdf": {"Ch1": ["Sec1"]}},
            "learned": {"guest_01": ["c1"]},
            "misconceptions": {"guest_01": {"c1": "wrong"}},
            "fsrs": {"guest_01": {}},
            "sessions": {"s1": {}},
            "turns": {"t1": {}},
            "profiles": {"guest_01": {}},
            "handovers": {"h1": {}},
            "bridges": {"b1": {}},
            "courses": {
                "course_demo": {
                    "course_id": "course_demo",
                    "title": "Demo Course",
                    "documents": ["paper_a.pdf"],
                    "project_states": {"guest_01": {"draft": "private"}},
                    "project_state": {"draft": "private"},
                }
            },
        }),
        encoding="utf-8",
    )

    summary = build_demo_seed(
        src_data=src_data,
        src_storage=src_storage,
        dst_root=dst_root,
        course_ids=["course_demo"],
    )
    assert summary["courses"] == ["course_demo"]
    assert not (dst_root / "data" / "llm_settings.json").exists()
    scrubbed = json.loads((dst_root / "data" / "graph_local.json").read_text(encoding="utf-8"))
    assert list(scrubbed["users"].keys()) == ["guest_01"]
    assert scrubbed["turns"] == {}
    assert scrubbed["sessions"] == {}
    assert scrubbed["learned"] == {}
    assert scrubbed["misconceptions"] == {}
    assert scrubbed["courses"]["course_demo"]["project_states"] == {}
    assert "project_state" not in scrubbed["courses"]["course_demo"]
    assert (dst_root / "storage" / "assets" / "paper_a_slug" / "page_1.png").exists()
