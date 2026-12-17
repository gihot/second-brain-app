"""Comprehensive tests for multi-user SQLite NoteStore (CRUD, FTS5, isolation, migration)."""
from services.note_store import NoteStore


def test_create_and_get_roundtrip(temp_vault):
    created = NoteStore.create_note(
        "u1",
        note_id="n1",
        title="GraphQL Vorteile",
        content="Präzises Datenfetching für Mobile Apps",
        tags=["api", "mobile"],
        folder="knowledge",
        note_type="note",
        collection="Tech Stack",
    )
    assert created["id"] == "n1"
    assert created["folder"] == "knowledge"
    assert created["para"] == "03-Resources"
    assert created["collection"] == "tech-stack"
    assert created["wing"] == "tech-stack"
    assert created["status"] == "processed"

    fetched = NoteStore.get_note("u1", "n1")
    assert fetched is not None
    assert fetched["title"] == "GraphQL Vorteile"
    assert fetched["tags"] == ["api", "mobile"]


def test_multi_user_strict_isolation(temp_vault):
    NoteStore.create_note("u1", note_id="same-id", title="Privat U1", content="Geheimnis A")
    NoteStore.create_note("u2", note_id="same-id", title="Privat U2", content="Geheimnis B")

    assert NoteStore.get_note("u1", "same-id")["title"] == "Privat U1"
    assert NoteStore.get_note("u2", "same-id")["title"] == "Privat U2"

    assert len(NoteStore.search("u1", "Geheimnis")) == 1
    assert NoteStore.search("u1", "Geheimnis")[0]["title"] == "Privat U1"
    assert NoteStore.search("u2", "Geheimnis")[0]["title"] == "Privat U2"

    NoteStore.delete_note("u1", "same-id")
    assert NoteStore.get_note("u1", "same-id") is None
    assert NoteStore.get_note("u2", "same-id") is not None


def test_fts5_search_finds_german_tokens_and_updates_on_edit(temp_vault):
    NoteStore.create_note(
        "u1",
        note_id="n1",
        title="Bücher Empfehlungen",
        content="Unbedingt Atomic Habits lesen",
        tags=["lesen"],
    )
    hits = NoteStore.search("u1", "atomic")
    assert len(hits) == 1
    assert hits[0]["id"] == "n1"

    NoteStore.update_note("u1", "n1", content="Stattdessen Deep Work lesen")
    assert NoteStore.search("u1", "atomic") == []
    assert NoteStore.search("u1", "deep")[0]["id"] == "n1"


def test_move_note_updates_folder_and_status(temp_vault):
    NoteStore.create_note("u1", note_id="n1", title="Idee", content="Body", folder="inbox")
    moved = NoteStore.move_note("u1", "n1", "01-Projects", "processed")
    assert moved["folder"] == "projects"
    assert moved["para"] == "01-Projects"
    assert moved["status"] == "processed"


def test_collection_counts_and_rename(temp_vault):
    NoteStore.create_note("u1", note_id="n1", title="A", content="x", collection="Urlaub 2026")
    NoteStore.create_note("u1", note_id="n2", title="B", content="y", collection="Urlaub 2026")
    NoteStore.create_note("u1", note_id="n3", title="C", content="z", collection="Arbeit")

    cols = {c["collection"]: c["count"] for c in NoteStore.get_collections("u1")}
    assert cols == {"urlaub-2026": 2, "arbeit": 1}

    count, new_slug = NoteStore.rename_collection("u1", "urlaub-2026", "Sommerreise")
    assert count == 2
    assert new_slug == "sommerreise"
    cols2 = {c["collection"]: c["count"] for c in NoteStore.get_collections("u1")}
    assert cols2 == {"sommerreise": 2, "arbeit": 1}


def test_identity_stored_in_sqlite_per_user(temp_vault):
    assert NoteStore.get_identity("u1") == ""
    NoteStore.set_identity("u1", "Ich bin Entwickler.")
    assert NoteStore.get_identity("u1") == "Ich bin Entwickler."
    assert NoteStore.get_identity("u2") == ""


def test_legacy_markdown_vault_import_is_idempotent(temp_vault, tmp_path):
    legacy = tmp_path / "old_vault"
    (legacy / "01-Projects").mkdir(parents=True)
    (legacy / "01-Projects" / "launch.md").write_text(
        '---\nid: leg-1\ntitle: App Launch\ntags: ["ios", "mvp"]\n'
        'para: 01-Projects\nhall: event\nthought_type: reminder\n'
        'wing: second-brain\n---\n\nAm Freitag testen',
        encoding="utf-8",
    )
    (legacy / "identity.md").write_text("Kontext über mich", encoding="utf-8")

    first = NoteStore.import_markdown_dir("u1", legacy)
    second = NoteStore.import_markdown_dir("u1", legacy)
    assert first == 1
    assert second == 0

    imported = NoteStore.get_note("u1", "leg-1")
    assert imported is not None
    assert imported["title"] == "App Launch"
    assert imported["folder"] == "projects"
    assert imported["note_type"] == "reminder"
    assert imported["collection"] == "second-brain"
    assert imported["tags"] == ["ios", "mvp"]
    assert NoteStore.get_identity("u1") == "Kontext über mich"
