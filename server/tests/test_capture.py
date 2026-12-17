"""Integration tests for Dual-AI POST /capture (Nemotron 8B + BYOM LLM + NoteStore)."""
import asyncio
import json

import pytest

from routers.capture import CaptureRequest, capture
from services.note_store import NoteStore


def _call_capture(text, note_id=None, user_id="u1"):
    req = CaptureRequest(text=text, note_id=note_id)
    payload = {"sub": user_id, "email": "u1@test.de"}
    return asyncio.run(capture(req, payload))


def test_capture_returns_full_shape(temp_vault, mock_decision, mock_llm, mock_openai):
    resp = _call_capture("ein neuer Gedanke", note_id="n1")
    assert resp.note_id == "n1"
    assert resp.title == "Mock Title"
    assert resp.tags == ["test"]
    assert resp.folder == "inbox"
    assert resp.note_type == "note"
    assert resp.para == "00-Inbox"
    assert resp.file_path.endswith(".md")
    assert isinstance(resp.similar_notes, list)
    assert len(mock_decision.calls) == 1


def test_capture_persists_note_in_note_store(temp_vault, mock_decision, mock_llm, mock_openai):
    resp = _call_capture("merk dir das", note_id="n1")
    stored = NoteStore.get_note("u1", resp.note_id)
    assert stored is not None
    assert stored["content"] == "merk dir das"
    assert NoteStore.get_note("u2", resp.note_id) is None


def test_capture_surfaces_similar_after_second_note(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    _call_capture("erste notiz", note_id="n1")
    resp2 = _call_capture("zweite notiz", note_id="n2")
    assert len(resp2.similar_notes) >= 1
    assert resp2.similar_notes[0].note_id == "n1"


def test_capture_rejects_empty_text(temp_vault, mock_decision, mock_llm, mock_openai):
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _call_capture("   ", note_id="n1")
    assert exc.value.status_code == 422


def test_capture_falls_back_gracefully_when_both_ai_offline(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    mock_decision.handler = lambda state, q: None
    mock_llm.should_fail = True
    resp = _call_capture("Offline Gedanke bleibt erhalten", note_id="n-fallback")
    assert resp.note_id == "n-fallback"
    assert resp.title == "Offline Gedanke bleibt erhalten"
    assert resp.folder == "inbox"
    assert NoteStore.get_note("u1", "n-fallback") is not None


def test_capture_uses_nemotron_decision_with_confidence_gate(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    NoteStore.create_note("u1", note_id="seed", title="Seed", content="x", collection="second-brain")

    # High confidence -> routed directly to projects + existing collection
    mock_decision.handler = lambda state, q: {
        "note_type": {"type": "choice", "choice": "idea", "confidence": 0.94},
        "folder": {"type": "choice", "choice": "projects", "confidence": 0.89},
        "collection": {"type": "choice", "choice": "second-brain", "confidence": 0.91},
        "has_time_reference": {"type": "noul", "noul": 0.05, "confidence": 0.95},
        "needs_enrichment": {"type": "noul", "noul": 0.20, "confidence": 0.80},
    }
    resp = _call_capture("Idee für Nemotron Routing", note_id="n-high")
    assert resp.note_type == "idea"
    assert resp.folder == "projects"
    assert resp.collection == "second-brain"
    # Short note with needs_enrichment=False & no time ref skips BYOM LLM completely!
    assert len(mock_llm.calls) == 0

    # Low folder confidence (< 0.72) -> safely stays in inbox
    mock_decision.handler = lambda state, q: {
        "note_type": {"type": "choice", "choice": "note", "confidence": 0.60},
        "folder": {"type": "choice", "choice": "projects", "confidence": 0.55},
        "collection": {"type": "choice", "choice": "second-brain", "confidence": 0.40},
        "has_time_reference": {"type": "noul", "noul": 0.05, "confidence": 0.95},
        "needs_enrichment": {"type": "noul", "noul": 0.10, "confidence": 0.90},
    }
    resp_low = _call_capture("Unsicherer Gedanke", note_id="n-low")
    assert resp_low.folder == "inbox"
    assert resp_low.collection == ""


def test_capture_triggers_llm_date_parse_when_nemotron_detects_time(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    mock_decision.handler = lambda state, q: {
        "note_type": {"type": "choice", "choice": "reminder", "confidence": 0.96},
        "folder": {"type": "choice", "choice": "friends", "confidence": 0.88},
        "has_time_reference": {"type": "noul", "noul": 0.95, "confidence": 0.95},
        "needs_enrichment": {"type": "noul", "noul": 0.10, "confidence": 0.90},
    }
    mock_llm.json_response = json.dumps(
        {
            "title": "Lisa schreiben",
            "tags": ["lisa", "geburtstag"],
            "remind_at": "2026-12-18T18:00:00",
        }
    )
    req = CaptureRequest(
        text="Heute Abend noch Lisa schreiben",
        note_id="n-time",
        tz_offset_minutes=60,
    )
    resp = asyncio.run(capture(req, {"sub": "u1"}))
    assert resp.note_type == "reminder"
    assert resp.folder == "friends"
    assert resp.title == "Lisa schreiben"
    assert resp.tags == ["lisa", "geburtstag"]
    assert resp.remind_at == "2026-12-18T17:00:00+00:00"
    assert len(mock_llm.calls) == 1


# ── remind_at local→UTC conversion ────────────────────────────────────────────


def test_local_remind_to_utc_subtracts_offset():
    from routers.capture import _local_remind_to_utc

    assert _local_remind_to_utc("2026-05-30T18:00:00", 120) == "2026-05-30T16:00:00+00:00"


def test_local_remind_to_utc_offset_zero_unchanged():
    from routers.capture import _local_remind_to_utc

    assert _local_remind_to_utc("2026-05-30T18:00:00", 0) == "2026-05-30T18:00:00+00:00"


def test_local_remind_to_utc_handles_explicit_tz():
    from routers.capture import _local_remind_to_utc

    assert _local_remind_to_utc("2026-05-30T16:00:00Z", 120) == "2026-05-30T16:00:00+00:00"


def test_local_remind_to_utc_none_and_garbage():
    from routers.capture import _local_remind_to_utc

    assert _local_remind_to_utc(None, 120) is None
    assert _local_remind_to_utc("", 120) is None
    assert _local_remind_to_utc("not a date", 120) is None


def test_local_remind_to_utc_negative_offset():
    from routers.capture import _local_remind_to_utc

    assert _local_remind_to_utc("2026-05-30T18:00:00", -420) == "2026-05-31T01:00:00+00:00"


def test_capture_keeps_explicit_reminder_and_reuses_note_on_retry(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    req = CaptureRequest(
        text="Erinnere mich an den Termin",
        note_id="reminder-1",
        remind_at="2027-01-11T17:00:00+01:00",
    )
    first = asyncio.run(capture(req, {"sub": "u1"}))
    retry = asyncio.run(capture(req, {"sub": "u1"}))

    assert first.remind_at == retry.remind_at == "2027-01-11T16:00:00+00:00"
    assert first.thought_type == retry.thought_type == "reminder"
    assert first.note_type == retry.note_type == "reminder"
    assert first.tags == retry.tags
    assert first.file_path == retry.file_path
    assert len(NoteStore.list_notes("u1")) == 1
