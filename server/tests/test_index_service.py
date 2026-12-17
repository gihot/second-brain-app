"""Tests for SQLite-backed IndexService (embeddings, related notes, model switch)."""
import numpy as np
import pytest

from services.index_service import IndexService
from services.note_store import NoteStore


@pytest.fixture
def index(temp_vault, mock_openai):
    return IndexService.for_user("u1")


def _seed(note_id, title="T", content="body", tags=None, user_id="u1"):
    return NoteStore.create_note(
        user_id,
        note_id=note_id,
        title=title,
        content=content,
        tags=tags or [],
    )


def test_index_note_stores_vector(index):
    note = _seed("n1")
    index.index_note(note)
    blob = NoteStore.get_embedding_vector("u1", "n1", index._model)
    assert blob is not None
    vec = np.frombuffer(blob, dtype=np.float32).tolist()
    assert vec == [1.0, 0.0, 0.0, 0.0, 0.0]


def test_index_note_skips_when_hash_unchanged(index):
    note = _seed("n1", content="same")
    index.index_note(note)
    h1 = NoteStore.get_embedding_meta("u1", "n1", index._model)
    index.index_note(note)
    h2 = NoteStore.get_embedding_meta("u1", "n1", index._model)
    assert h1 == h2


def test_hash_is_deterministic(index):
    h1 = IndexService._hash("Titel", "Inhalt", ["a", "b"])
    h2 = IndexService._hash("Titel", "Inhalt", ["a", "b"])
    h3 = IndexService._hash("Titel", "Anders", ["a", "b"])
    assert h1 == h2
    assert h1 != h3


def test_related_notes_excludes_self(index):
    for nid in ("n1", "n2", "n3"):
        index.index_note(_seed(nid))
    related = index.related_notes("n1", limit=5)
    ids = {r["note_id"] for r in related}
    assert "n1" not in ids
    assert ids == {"n2", "n3"}


def test_related_notes_returns_similarity_and_title(index):
    index.index_note(_seed("n1", title="First"))
    index.index_note(_seed("n2", title="Second"))
    related = index.related_notes("n1", limit=5)
    assert len(related) == 1
    assert related[0]["title"] == "Second"
    assert isinstance(related[0]["similarity"], float)


def test_index_survives_restart_reload(index):
    index.index_note(_seed("n1"))
    index.index_note(_seed("n2"))
    IndexService._instances.clear()
    reloaded = IndexService.for_user("u1")
    assert NoteStore.get_embedding_vector("u1", "n1", reloaded._model) is not None
    assert NoteStore.get_embedding_vector("u1", "n2", reloaded._model) is not None


def test_remove_note_drops_entry(index):
    index.index_note(_seed("n1"))
    assert NoteStore.get_embedding_vector("u1", "n1", index._model) is not None
    index.remove_note("00-Inbox/n1.md")
    assert NoteStore.get_embedding_vector("u1", "n1", index._model) is None


def test_semantic_search_returns_file_paths(index):
    index.index_note(_seed("n1"))
    index.index_note(_seed("n2"))
    paths = index.semantic_search("query", limit=5)
    assert all(p.endswith(".md") for p in paths)
    assert len(paths) == 2


def test_model_switch_does_not_mix_dimensions(temp_vault, mock_openai, monkeypatch):
    """Switching embedding models isolates vectors by model name (no numpy crash)."""
    from config import Settings, get_settings

    idx1 = IndexService.for_user("u1")
    idx1.index_note(_seed("n1", title="Old Model"))
    assert len(idx1.semantic_search_ids("query", 5)) == 1

    monkeypatch.setattr(Settings, "embedding_model", "local-nomic-768", raising=False)
    get_settings.cache_clear()
    IndexService._instances.clear()

    idx2 = IndexService.for_user("u1")
    # Old model vectors are ignored cleanly, zero crash
    assert idx2.semantic_search_ids("query", 5) == []


def test_disabled_index_is_noop(temp_vault, monkeypatch):
    from config import Settings, get_settings

    monkeypatch.setattr(Settings, "openai_api_key", "", raising=False)
    get_settings.cache_clear()
    IndexService._instances.clear()

    svc = IndexService.for_user("u1")
    assert svc.enabled is False
    svc.index_note(_seed("n1"))
    assert svc.related_notes("n1", limit=5) == []
    kw = [{"file_path": "00-Inbox/n1.md", "id": "n1"}]
    result = svc.hybrid_search("q", kw, limit=5)
    assert len(result) == 1
    assert "score" in result[0]
