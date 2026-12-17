"""Tests for /vault routes backed by SQLite NoteStore."""
import asyncio

import pytest

from routers.vault import (
    NoteDeleteRequest,
    NoteUpdateRequest,
    WingRenameRequest,
    delete_note,
    rename_wing,
    update_note,
)
from services.note_store import NoteStore


@pytest.fixture
def seeded_note(temp_vault, mock_openai):
    note = NoteStore.create_note(
        "u1",
        note_id="n1",
        title="Titel",
        content="Body",
        tags=["t"],
        collection="old-wing",
    )
    return note


def _payload(uid="u1"):
    return {"sub": uid, "email": f"{uid}@test.de"}


def test_update_note_updates_fields_and_clears_wing(seeded_note):
    req = NoteUpdateRequest(
        file_path=seeded_note["file_path"],
        title="Neu",
        folder="projects",
        wing="",
    )
    result = asyncio.run(update_note(req, _payload()))
    assert result["file_path"] == "01-Projects/n1.md"
    assert result["note"]["title"] == "Neu"
    assert result["note"]["folder"] == "projects"
    assert result["note"]["collection"] == ""


def test_delete_note_removes_from_store(seeded_note):
    req = NoteDeleteRequest(file_path=seeded_note["file_path"])
    asyncio.run(delete_note(req, _payload()))
    assert NoteStore.get_note("u1", "n1") is None


def test_delete_note_is_user_isolated(seeded_note):
    from fastapi import HTTPException

    req = NoteDeleteRequest(note_id="n1")
    with pytest.raises(HTTPException) as exc:
        asyncio.run(delete_note(req, _payload("u2")))
    assert exc.value.status_code == 404
    assert NoteStore.get_note("u1", "n1") is not None


def test_rename_wing_updates_matching_notes(seeded_note):
    req = WingRenameRequest(old_wing="old-wing", new_wing="New Wing")
    result = asyncio.run(rename_wing(req, _payload()))
    assert result["updated"] == 1
    assert result["new_wing"] == "new-wing"
    assert NoteStore.get_note("u1", "n1")["collection"] == "new-wing"


def test_rename_wing_returns_zero_when_unmatched(seeded_note):
    req = WingRenameRequest(old_wing="nonexistent", new_wing="X")
    result = asyncio.run(rename_wing(req, _payload()))
    assert result["updated"] == 0
