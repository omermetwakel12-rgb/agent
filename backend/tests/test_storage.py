import json
import time
import zlib

import pytest

from jarvis.core.graph import Graph
from jarvis.storage.persistent_memory import (
    MemoryRecord,
    PersistentMemory,
    compress_text,
    decompress_text,
)
from jarvis.storage.supabase_client import SupabaseClient, SupabaseError, SupabaseUnavailable


class FakeTransport:
    """Records requests and answers from a queue; no sockets involved."""

    def __init__(self, responses=None):
        self.calls = []
        self.responses = list(responses or [])

    def __call__(self, url, method, headers, body, timeout):
        self.calls.append(
            {
                "url": url,
                "method": method,
                "headers": dict(headers),
                "body": json.loads(body.decode("utf-8")) if body else None,
            }
        )
        if self.responses:
            return self.responses.pop(0)
        if method == "GET":
            return 200, b"[]"
        return 201, b"[]"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ("SUPABASE_URL", "SUPABASE_KEY", "SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_ANON_KEY"):
        monkeypatch.delenv(name, raising=False)


def client(transport, url="https://demo.supabase.co", key="service-key"):
    return SupabaseClient(url, key, transport=transport)


# -- compression --------------------------------------------------------------
def test_compression_roundtrip_preserves_arabic():
    text = "تذكر أن المستخدم يفضل الردود بالعربية. JARVIS keeps context."
    payload = compress_text(text)
    assert payload != text
    assert decompress_text(payload) == text
    assert len(payload) < len(text.encode("utf-8")) + 64


def test_rows_never_store_plain_text():
    record = MemoryRecord(checksum="abc", kind="episodic", text="secret plan for tomorrow")
    row = record.to_row()
    assert row["content_encoding"] == "zlib+base64"
    assert "secret plan" not in row["content"]
    assert row["preview"].startswith("secret plan")
    assert MemoryRecord.from_row(row).text == "secret plan for tomorrow"


# -- client -------------------------------------------------------------------
def test_client_reports_missing_configuration():
    ok, why = SupabaseClient("", "").available()
    assert ok is False
    assert "SUPABASE_URL" in why
    with pytest.raises(SupabaseUnavailable):
        SupabaseClient("", "").select("jarvis_memory")


def test_client_builds_postgrest_query_and_headers():
    transport = FakeTransport([(200, b'[{"id": 1}]')])
    rows = client(transport).select(
        "jarvis_memory", filters={"namespace": "default", "kind": "eq.note"}, order="created_at.desc", limit=5
    )
    assert rows == [{"id": 1}]
    call = transport.calls[0]
    assert call["method"] == "GET"
    assert call["url"].startswith("https://demo.supabase.co/rest/v1/jarvis_memory?")
    assert "namespace=eq.default" in call["url"]
    assert "kind=eq.note" in call["url"]
    assert "limit=5" in call["url"]
    assert call["headers"]["apikey"] == "service-key"
    assert call["headers"]["Authorization"] == "Bearer service-key"


def test_upsert_asks_for_merge_duplicates():
    transport = FakeTransport([(201, b"[]")])
    client(transport).upsert("jarvis_memory", [{"checksum": "a"}], on_conflict="namespace,checksum", returning=False)
    call = transport.calls[0]
    assert call["method"] == "POST"
    assert call["headers"]["Prefer"] == "resolution=merge-duplicates,return=minimal"
    assert "on_conflict=namespace,checksum" in call["url"]
    assert call["body"] == [{"checksum": "a"}]


def test_client_raises_typed_error_on_rejection():
    transport = FakeTransport([(403, b'{"message": "row level security"}')])
    with pytest.raises(SupabaseError) as err:
        client(transport).select("jarvis_memory")
    assert err.value.status == 403
    assert "row level security" in str(err.value)


def test_client_maps_network_failure_to_unavailable():
    def boom(*_args, **_kwargs):
        raise SupabaseUnavailable("network error: dns")

    with pytest.raises(SupabaseUnavailable):
        SupabaseClient("https://demo.supabase.co", "k", transport=boom).select("jarvis_memory")


def test_rpc_posts_to_the_function_path():
    transport = FakeTransport([(204, b"")])
    client(transport).rpc("jarvis_record_provider_call", {"p_provider": "groq"})
    assert transport.calls[0]["url"].endswith("/rest/v1/rpc/jarvis_record_provider_call")
    assert transport.calls[0]["body"] == {"p_provider": "groq"}


# -- memory -------------------------------------------------------------------
def test_memory_survives_restart(tmp_path):
    path = tmp_path / "memory.json"
    first = PersistentMemory(path, client=SupabaseClient("", ""))
    first.remember("The user prefers Arabic by default.", kind="preference", importance=0.9)
    first.remember("Project ships on Android.", kind="fact")
    first.flush()

    second = PersistentMemory(path, client=SupabaseClient("", ""))
    assert len(second) == 2
    hits = second.recall("arabic preference")
    assert hits and hits[0].text.startswith("The user prefers Arabic")


def test_duplicate_memory_bumps_hits_instead_of_duplicating(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    memory.remember("same text", kind="note")
    memory.remember("same text", kind="note", tags=("extra",))
    assert len(memory) == 1
    record = memory.all()[0]
    assert record.hits == 1
    assert record.tags == ("extra",)


def test_recall_ranks_recent_and_important_above_stale(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    old = memory.remember("alpha beta", kind="note", importance=0.9)
    old.created_at = time.time() - 90 * 86400
    fresh = memory.remember("alpha beta gamma", kind="note", importance=0.5)
    fresh.created_at = time.time() - 3600
    hits = memory.recall("alpha beta")
    assert hits[0].checksum == fresh.checksum


def test_phi_weight_halves_after_one_tau(tmp_path):
    record = MemoryRecord(checksum="x", kind="note", text="t", importance=1.0)
    now = record.created_at + 168 * 3600
    assert abs(record.phi_weight(now) - 1 / 1.618033988749895) < 1e-6


def test_query_with_no_overlap_returns_nothing(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    memory.remember("completely different words", kind="note")
    assert memory.recall("python packaging") == []


def test_empty_text_is_rejected(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    with pytest.raises(ValueError):
        memory.remember("   ")


def test_graph_survives_restart(tmp_path):
    path = tmp_path / "m.json"
    graph = Graph("default")
    graph.add_edge("mod:a", "mod:b", 1.0, "imports")
    first = PersistentMemory(path, client=SupabaseClient("", ""))
    first.save_graph(graph)

    second = PersistentMemory(path, client=SupabaseClient("", ""))
    restored = second.load_graph()
    assert restored.has_edge("mod:a", "mod:b")
    assert restored.namespace == "default"


def test_sync_offline_reports_and_keeps_data(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    memory.remember("offline note", kind="note")
    report = memory.sync()
    assert report["connected"] is False
    assert report["errors"]
    assert len(memory) == 1


def test_sync_pushes_compressed_rows(tmp_path):
    transport = FakeTransport()
    memory = PersistentMemory(tmp_path / "m.json", client=client(transport))
    memory.remember("push me", kind="note", tags=("sync",))
    report = memory.sync(pull=False, push=True)
    assert report["connected"] is True
    assert report["pushed_memories"] == 1
    post = transport.calls[0]
    assert post["method"] == "POST"
    assert post["url"].startswith("https://demo.supabase.co/rest/v1/jarvis_memory")
    row = post["body"][0]
    assert row["namespace"] == "default"
    assert row["tags"] == ["sync"]
    assert decompress_text(row["content"]) == "push me"
    assert memory.sync(push=True, pull=False)["pushed_memories"] == 0


def test_sync_pushes_graph_nodes_before_edges(tmp_path):
    transport = FakeTransport()
    memory = PersistentMemory(tmp_path / "m.json", client=client(transport))
    graph = Graph("default")
    graph.add_edge("mod:a", "mod:b", 1.0, "imports")
    memory.attach_graph(graph)
    report = memory.sync(pull=False)
    assert report["pushed_nodes"] == 2
    assert report["pushed_edges"] == 1
    urls = [call["url"] for call in transport.calls]
    assert urls[0].startswith("https://demo.supabase.co/rest/v1/jarvis_graph_nodes")
    assert urls[1].startswith("https://demo.supabase.co/rest/v1/jarvis_graph_edges")


def test_sync_pulls_remote_memories(tmp_path):
    remote = MemoryRecord(checksum="remote1", kind="fact", text="remote fact about JARVIS")
    row = remote.to_row()
    row["created_at"] = "2026-11-01T10:00:00Z"
    transport = FakeTransport([(200, json.dumps([row]).encode())])
    memory = PersistentMemory(tmp_path / "m.json", client=client(transport))
    report = memory.sync(push=False, pull=True)
    assert report["pulled_memories"] == 1
    assert memory.get("remote1").text == "remote fact about JARVIS"


def test_sync_survives_server_errors(tmp_path):
    transport = FakeTransport([(500, b'{"message": "boom"}')])
    memory = PersistentMemory(tmp_path / "m.json", client=client(transport))
    memory.remember("still local", kind="note")
    report = memory.sync(push=True, pull=True)
    assert report["connected"] is False
    assert "boom" in " ".join(report["errors"])
    assert len(memory) == 1


def test_pull_graph_returns_empty_when_offline(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    assert len(memory.pull_graph()) == 0


def test_stats_expose_decay_and_remote_state(tmp_path):
    memory = PersistentMemory(tmp_path / "m.json", client=SupabaseClient("", ""))
    memory.remember("x", kind="note")
    stats = memory.stats()
    assert stats["memories"] == 1
    assert stats["kinds"] == {"note": 1}
    assert stats["remote"]["available"] is False
    assert stats["decay"]["one_step"] == pytest.approx(0.618034, abs=1e-5)


def test_corrupt_local_file_is_ignored(tmp_path):
    path = tmp_path / "m.json"
    path.write_text("{not json", encoding="utf-8")
    memory = PersistentMemory(path, client=SupabaseClient("", ""))
    assert len(memory) == 0


def test_corrupt_payload_falls_back_to_preview():
    row = {
        "checksum": "c",
        "kind": "note",
        "content": "bm90LXpsaWI=",
        "content_encoding": "zlib+base64",
        "preview": "fallback text",
    }
    with pytest.raises(zlib.error):
        decompress_text(row["content"])
    assert MemoryRecord.from_row(row).text == "fallback text"
