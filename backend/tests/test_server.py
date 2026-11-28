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
