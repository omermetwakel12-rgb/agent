"""HTTP surface: auth, limits, validation, envelopes, and a real run."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

fastapi = pytest.importorskip("fastapi", reason="service tests need the 'server' extra")
from fastapi.testclient import TestClient  # noqa: E402

from jarvis.core.nexus import NexusCore  # noqa: E402
from jarvis.service.app import (  # noqa: E402
    MAX_BODY_BYTES,
    RateLimiter,
    Settings,
    TaskLog,
    create_app,
)


def make_client(tmp_path: Path, **overrides) -> TestClient:
    settings = Settings(
        data_dir=tmp_path / "data",
        workspace=tmp_path / "workspace",
        **overrides,
    )
    return TestClient(create_app(settings))


def test_health_and_readiness(tmp_path):
    with make_client(tmp_path) as client:
        health = client.get("/healthz")
        assert health.status_code == 200
        assert health.json()["auth"] == "disabled"
        assert health.headers["x-request-id"]

        ready = client.get("/readyz")
        assert ready.status_code == 200
        assert ready.json()["ready"] is True
        assert ready.json()["checks"]["tools"]["ok"] is True


def test_root_and_meta_describe_the_real_engine(tmp_path):
    with make_client(tmp_path) as client:
        root = client.get("/").json()
        assert "/api/v1/run" in root["endpoints"]

        meta = client.get("/api/v1/meta").json()
        assert meta["locales"] == ["ar", "en"]
        assert meta["engine"]["planner"] == "deterministic"
        assert "workspace.write" in meta["engine"]["step_kinds"]
        assert meta["limits"]["max_body_bytes"] == MAX_BODY_BYTES


def test_run_endpoint_returns_a_verified_result(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post("/api/v1/run", json={"instruction": "create a small project"})
        assert response.status_code == 200
        body = response.json()

        assert body["status"] == "completed"
        assert body["verification"]["status"] == "passed"
        assert body["artifacts"]
        assert response.headers["x-task-id"] == body["task_id"]
        assert (tmp_path / "workspace" / "app.py").is_file()

        fetched = client.get(f"/api/v1/tasks/{body['task_id']}")
        assert fetched.status_code == 200
        assert fetched.json()["task_id"] == body["task_id"]


def test_agent_alias_accepts_a_task_field(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post("/api/v1/agent", json={"task": "remember that ci runs on ubuntu"})
        assert response.status_code == 200
        assert response.json()["intent"] == "remember"

        prompt_form = client.post("/api/v1/run", json={"prompt": "hello there"})
        assert prompt_form.status_code == 200
        assert prompt_form.json()["instruction"] == "hello there"


def test_arabic_instruction_is_answered_in_arabic(tmp_path):
    with make_client(tmp_path) as client:
        body = client.post("/api/v1/run", json={"instruction": "أنشئ لي مشروعاً أولياً"}).json()
        assert body["locale"] == "ar"
        assert "أنجزت المهمة" in body["answer"]


def test_validation_rejects_empty_missing_and_unknown_fields(tmp_path):
    with make_client(tmp_path) as client:
        for payload in ({}, {"instruction": ""}, {"instruction": "x", "bogus": 1}):
            response = client.post("/api/v1/run", json=payload)
            assert response.status_code == 422
            error = response.json()["error"]
            assert error["code"] == "invalid_payload"
            assert error["request_id"]

        too_many = client.post("/api/v1/run", json={"instruction": "x" * 2001})
        assert too_many.status_code == 422
        assert "instruction" in too_many.json()["error"]["message"]


def test_oversized_body_is_refused_before_parsing(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/v1/run",
            content=b"{}",
            headers={"content-length": str(MAX_BODY_BYTES + 1), "content-type": "application/json"},
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "payload_too_large"


def test_bearer_token_is_required_when_configured(tmp_path):
    with make_client(tmp_path, api_token="s3cret") as client:
        assert client.get("/healthz").json()["auth"] == "bearer"
        assert client.post("/api/v1/run", json={"instruction": "hi"}).status_code == 401
        assert (
            client.post(
                "/api/v1/run", json={"instruction": "hi"}, headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )
        ok = client.post(
            "/api/v1/run", json={"instruction": "hi"}, headers={"Authorization": "Bearer s3cret"}
        )
        assert ok.status_code == 200
        assert client.get("/api/v1/tasks/unknown").status_code == 401


def test_rate_limit_returns_429_with_retry_after(tmp_path):
    with make_client(tmp_path, rate_limit_per_minute=1) as client:
        assert client.post("/api/v1/run", json={"instruction": "hi"}).status_code == 200
        blocked = client.post("/api/v1/run", json={"instruction": "hi"})
        assert blocked.status_code == 429
        assert int(blocked.headers["Retry-After"]) >= 1
        assert "rate limit" in blocked.json()["error"]["message"]


def test_unknown_task_is_404_with_envelope(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/v1/tasks/does-not-exist")
        assert response.status_code == 404
        error = response.json()["error"]
        assert set(error) == {"code", "message", "request_id"}
        assert "does-not-exist" in error["message"]


def test_slow_run_times_out_without_leaking_internals(tmp_path):
    class SlowCore(NexusCore):
        def run(self, *args, **kwargs):
            time.sleep(0.4)
            return super().run(*args, **kwargs)

    settings = Settings(
        data_dir=tmp_path / "data",
        workspace=tmp_path / "workspace",
        run_timeout_s=0.05,
    )
    core = SlowCore(memory=None, workspace=tmp_path / "workspace", tools=None)
    with TestClient(create_app(settings, core=core)) as client:
        response = client.post("/api/v1/run", json={"instruction": "hi"})
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "run_timeout"


def test_unhandled_engine_error_becomes_a_clean_500(tmp_path, monkeypatch):
    with make_client(tmp_path) as client:
        def explode(*args, **kwargs):
            raise RuntimeError("secret internals")

        monkeypatch.setattr(NexusCore, "run", explode)
        response = client.post("/api/v1/run", json={"instruction": "hi"})
        assert response.status_code == 500
        assert "secret internals" not in response.text
        assert response.json()["error"]["code"] == "internal_error"


def test_cors_headers_only_for_configured_origins(tmp_path):
    with make_client(tmp_path, allowed_origins=("https://app.example",)) as client:
        response = client.get("/healthz", headers={"Origin": "https://app.example"})
        assert response.headers["access-control-allow-origin"] == "https://app.example"

    with make_client(tmp_path) as client:
        response = client.get("/healthz", headers={"Origin": "https://evil.example"})
        assert "access-control-allow-origin" not in response.headers


def test_forwarded_for_is_ignored_unless_the_proxy_is_trusted(tmp_path):
    with make_client(tmp_path, rate_limit_per_minute=1) as client:
        first = client.post("/api/v1/run", json={"instruction": "hi"}, headers={"X-Forwarded-For": "1.1.1.1"})
        assert first.status_code == 200
        # same socket peer, spoofed header: still the same bucket
        second = client.post("/api/v1/run", json={"instruction": "hi"}, headers={"X-Forwarded-For": "2.2.2.2"})
        assert second.status_code == 429

    with make_client(tmp_path, rate_limit_per_minute=1, trust_proxy=True) as client:
        assert client.post(
            "/api/v1/run", json={"instruction": "hi"}, headers={"X-Forwarded-For": "1.1.1.1"}
        ).status_code == 200
        assert client.post(
            "/api/v1/run", json={"instruction": "hi"}, headers={"X-Forwarded-For": "2.2.2.2"}
        ).status_code == 200


def test_rate_limiter_window_and_retry(tmp_path):
    limiter = RateLimiter(2, window_s=10.0)
    assert limiter.check("a", now=0.0) == (True, 0.0)
    assert limiter.check("a", now=1.0) == (True, 0.0)
    allowed, retry_after = limiter.check("a", now=2.0)
    assert allowed is False
    assert retry_after == pytest.approx(8.0)
    assert limiter.check("a", now=11.0) == (True, 0.0)
    assert limiter.check("b", now=2.0) == (True, 0.0)


def test_task_log_is_bounded():
    log = TaskLog(2)
    for index in range(3):
        log.add(f"t{index}", {"task_id": f"t{index}"})
    assert len(log) == 2
    assert log.get("t0") is None
    assert log.get("t2") == {"task_id": "t2"}


def test_settings_read_the_environment():
    settings = Settings.from_env(
        {
            "JARVIS_API_TOKEN": " tok ",
            "JARVIS_DATA_DIR": "/tmp/data",
            "JARVIS_WORKSPACE": "/tmp/ws",
            "JARVIS_INDEX_ROOT": "/tmp/src",
            "JARVIS_RATE_LIMIT": "7",
            "JARVIS_RUN_TIMEOUT_S": "3.5",
            "JARVIS_MAX_STEPS": "4",
            "JARVIS_ALLOW_PAID": "yes",
            "JARVIS_GRANTED_PERMISSIONS": "fs.read, process.exec",
            "JARVIS_ALLOWED_ORIGINS": "https://a.example, https://b.example",
            "JARVIS_TRUST_PROXY": "true",
        }
    )
    assert settings.api_token == "tok"
    assert settings.data_dir == Path("/tmp/data")
    assert settings.index_root == Path("/tmp/src")
    assert settings.rate_limit_per_minute == 7
    assert settings.run_timeout_s == 3.5
    assert settings.max_steps == 4
    assert settings.allow_paid is True
    assert settings.granted_permissions == ("fs.read", "process.exec")
    assert settings.allowed_origins == ("https://a.example", "https://b.example")
    assert settings.trust_proxy is True

    defaults = Settings.from_env({})
    assert defaults.api_token is None
    assert defaults.rate_limit_per_minute == 30
    assert defaults.granted_permissions == ("fs.read", "fs.write")
    assert defaults.trust_proxy is False
