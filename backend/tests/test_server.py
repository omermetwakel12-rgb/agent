import json

import pytest
from fastapi.testclient import TestClient

from jarvis.api.server import create_app
from jarvis.state.machine import OperationalState, StateMachine, StateStore


@pytest.fixture()
def client(tmp_path):
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as c:
        yield c


def test_health_and_state(client):
    health = client.get("/health").json()
    assert health["ok"] is True
    assert health["state"] == "standby"
    assert health["tools"] > 5
    state = client.get("/state").json()
    assert state["definition"]["spoken_policy"] == "silent"
    assert "orb" in state


def test_all_states_exposed(client):
    states = client.get("/states").json()
    assert len(states) == 15
    assert states["error"]["speech_required"] is True


def test_illegal_transition_returns_409(client):
    response = client.post("/state/transition", json={"state": "completed"})
    assert response.status_code == 409


def test_transition_returns_event_and_spoken_update(client):
    client.post("/state/transition", json={"state": "wake_detected"})
    client.post("/state/transition", json={"state": "listening"})
    client.post("/state/transition", json={"state": "understanding"})
    client.post("/state/transition", json={"state": "thinking"})
    response = client.post("/state/transition", json={"state": "planning", "payload": {"steps": "research, build"}})
    assert response.status_code == 200
    body = response.json()
    assert body["event"]["state"] == "planning"
    assert body["spoken"]["should_speak"] is True


def test_arabic_voice_plan(client):
    body = {
        "text": "مرحباً جارفيس، ابحث عن أفضل أدوات الذكاء الاصطناعي المفتوحة وقارنها.",
        "language": "ar",
    }
    response = client.post("/voice/plan", json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["detected_language"] == "ar"
    assert data["instruction"]["accent"] == "ar"
    assert data["instruction"]["language"] == "ar"
    assert data["instruction"]["segments"]
    assert data["profiles"]["ar"]["rtl"] is True


def test_british_and_american_plans_differ(client):
    text = "Good evening, I've checked the sources."
    gb = client.post("/voice/plan", json={"text": text, "language": "en-GB"}).json()
    us = client.post("/voice/plan", json={"text": text, "language": "en-US"}).json()
    assert gb["instruction"]["accent"] == "en-GB"
    assert us["instruction"]["accent"] == "en-US"
    assert gb["instruction"]["pauses"][0]["ms"] >= us["instruction"]["pauses"][0]["ms"]


def test_engines_endpoint_exposes_honest_capabilities(client):
    engines = client.get("/voice/engines").json()
    by_name = {e["name"]: e for e in engines}
    assert by_name["piper"]["verified"] is True
    # Verified means audio was actually produced here, not that it is perfect.
    assert by_name["chatterbox"]["verified"] is True
    assert "benchmark" in by_name["chatterbox"]["verified_note"]
    assert by_name["coqui"]["verified"] is False
    assert by_name["piper"]["emotion_control"] == "none"
    assert by_name["chatterbox"]["emotion_control"] == "exaggeration"
    assert by_name["coqui"]["commercial_use"] is False


def test_tools_search_and_detail(client):
    results = client.get("/tools/search", params={"q": "remember memory"}).json()
    assert results
    key = results[0]["key"]
    provider, name = key.split(":")
    detail = client.get(f"/tools/{provider}/{name}").json()
    assert detail["key"] == key
    assert client.get("/tools/nope/missing").status_code == 404


def test_memory_roundtrip(client):
    created = client.post("/memory", json={"text": "user prefers Arabic", "tags": ["user"]}).json()
    assert created["id"] >= 1
    found = client.get("/memory", params={"q": "Arabic"}).json()
    assert found["memories"][0]["text"] == "user prefers Arabic"


def test_events_stream_replays_persisted_history(tmp_path):
    store = StateStore(tmp_path / "state.db")
    machine = StateMachine(store)
    app = create_app(data_dir=tmp_path, machine=machine)
    machine.transition(OperationalState.WAKE_DETECTED, reason="wake")
    machine.transition(OperationalState.LISTENING, reason="capture")
    with TestClient(app) as c:
        with c.stream("GET", "/events", params={"last_event_id": 0, "once": True}) as response:
            assert response.status_code == 200
            lines = [line for line in response.iter_lines() if line]
    payloads = [line for line in lines if line.startswith("data: ")]
    decoded = [json.loads(p.split("data: ", 1)[1]) for p in payloads]
    assert any(d.get("state") == "listening" for d in decoded)


def test_graph_endpoints_index_and_query(client, tmp_path):
    package = tmp_path / "sample" / "pkg"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "core.py").write_text("import json\n\n\ndef helper():\n    return json.dumps({})\n\n\nclass Widget:\n    def build(self):\n        return helper()\n")
    (package / "app.py").write_text("from .core import Widget\n\n\ndef run():\n    return Widget().build()\n")

    empty = client.get("/graph").json()
    assert empty["nodes"] == 0
    assert empty["phi"] == 1.618034

    report = client.post("/graph/index", json={"root": str(tmp_path / "sample"), "include_tests": False})
    assert report.status_code == 200
    body = report.json()
    assert body["nodes"] > 3
    assert body["index"]["files_scanned"] == 3

    query = client.post("/graph/query", json={"origin": "mod:pkg.core", "depth": 2, "limit": 5})
    assert query.status_code == 200
    ranked = query.json()["results"]
    assert ranked and all(entry["score"] > 0 for entry in ranked)
    assert ranked[0]["node"].startswith(("cls:", "fn:", "mod:"))

    missing = client.post("/graph/query", json={"origin": "mod:nope"})
    assert missing.status_code == 404

    bad_root = client.post("/graph/index", json={"root": str(tmp_path / "does-not-exist")})
    assert bad_root.status_code == 400


def test_storage_endpoints_report_offline_state(client):
    stats = client.get("/storage").json()
    assert stats["memories"] == 0
    assert stats["remote"]["available"] is False
    assert abs(stats["decay"]["phi"] - 1.618033988749895) < 1e-5

    sync = client.post("/storage/sync", json={"push": True, "pull": True}).json()
    assert sync["connected"] is False
    assert sync["errors"]
