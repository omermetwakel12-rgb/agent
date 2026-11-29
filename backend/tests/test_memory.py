from jarvis.memory.store import MemoryStore


def test_memory_survives_reopen(tmp_path):
    db = tmp_path / "memory.db"
    first = MemoryStore(db)
    first.remember("The user prefers Arabic responses.", kind="preference", tags=("user", "language"), importance=0.9)
    first.remember("Project uses Kotlin and Compose.", kind="fact", tags=("project", "android"))
    assert first.count() == 2
    first.close()

    second = MemoryStore(db)
    assert second.count() == 2
    hits = second.recall("arabic language preference")
    assert hits and hits[0].text.startswith("The user prefers Arabic")
    second.close()


def test_recall_ranks_by_overlap_then_importance(tmp_path):
    store = MemoryStore(tmp_path / "m.db")
    store.remember("alpha beta", importance=0.1)
    store.remember("alpha beta gamma", importance=0.9)
    hits = store.recall("alpha beta gamma")
    assert hits[0].text == "alpha beta gamma"


def test_forget_removes_item(tmp_path):
    store = MemoryStore(tmp_path / "m.db")
    mem = store.remember("temporary")
    assert store.forget(mem.id) is True
    assert store.count() == 0


def test_arabic_memory_is_searchable(tmp_path):
    store = MemoryStore(tmp_path / "m.db")
    store.remember("المستخدم يفضل الردود بالعربية", tags=("لغة",))
    hits = store.recall("العربية")
    assert hits and "العربية" in hits[0].text
