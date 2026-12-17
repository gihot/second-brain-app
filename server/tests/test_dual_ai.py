"""Tests for Milestone 2 Dual-AI Engine (Nemotron 3.5 Decision 8B + Hybrid-BYOM LLM)."""
import asyncio

from routers.agent import AgentRequest, run_agent_auto
from routers.ai_settings import AISettingsUpdateRequest, get_ai_settings, update_ai_settings
from routers.discovery import daily_discovery, _cache as discovery_cache
from routers.inbox import _triage_notes
from routers.resurfacing import today as resurfacing_today
from routers.search import search as search_route
from services.ai_settings_service import AISettingsService
from services.note_store import NoteStore


def test_hybrid_byom_settings_defaults_and_user_overrides(temp_vault):
    # Without user overrides -> falls back to server defaults
    eff = AISettingsService.resolve("u1")
    assert eff.decision_enabled is True
    assert eff.llm_model == "mock-bonsai-8b"

    # User overrides LLM to local Ollama (no API key needed for localhost!)
    view = asyncio.run(
        update_ai_settings(
            AISettingsUpdateRequest(
                llm_base_url="http://localhost:11434/v1",
                llm_api_key="",
                llm_model="bonsai:8b",
            ),
            {"sub": "u1"},
        )
    )
    assert view["llm"]["effective_model"] == "bonsai:8b"
    assert view["llm"]["enabled"] is True
    assert "api_key" not in view["llm"]  # never leaks raw key

    # Other user is unaffected
    view_u2 = asyncio.run(get_ai_settings({"sub": "u2"}))
    assert view_u2["llm"]["effective_model"] == "mock-bonsai-8b"


def test_inbox_triage_uses_nemotron_confidence_gating(temp_vault, mock_decision, mock_llm, mock_openai):
    n_high = NoteStore.create_note("u1", note_id="n1", title="GraphQL", content="API Notiz", folder="inbox")
    n_low = NoteStore.create_note("u1", note_id="n2", title="Unklar", content="hmm", folder="inbox")

    def _handler(state, q):
        if "GraphQL" in state:
            return {
                "folder": {"type": "choice", "choice": "knowledge", "confidence": 0.91},
                "status": {"type": "choice", "choice": "processed", "confidence": 0.95},
            }
        return {
            "folder": {"type": "choice", "choice": "projects", "confidence": 0.52},
            "status": {"type": "choice", "choice": "processed", "confidence": 0.60},
        }

    mock_decision.handler = _handler
    asyncio.run(_triage_notes("u1", [n_high, n_low]))

    assert NoteStore.get_note("u1", "n1")["folder"] == "knowledge"
    assert NoteStore.get_note("u1", "n1")["status"] == "processed"
    # Low confidence stays safely in inbox!
    assert NoteStore.get_note("u1", "n2")["folder"] == "inbox"
    assert len(mock_llm.calls) == 0


def test_chat_auto_router_picks_intent_via_nemotron(temp_vault, mock_decision, mock_llm, mock_openai):
    NoteStore.create_note("u1", note_id="n1", title="Projekt Alpha", content="Start im Mai", folder="projects")

    mock_decision.handler = lambda state, q: {
        "intent": {"type": "choice", "choice": "connections", "confidence": 0.93}
    }
    resp = asyncio.run(
        run_agent_auto(AgentRequest(message="Welche Muster siehst du in meinen Ideen?"), {"sub": "u1"})
    )
    assert resp["intent"] == "connections"
    assert resp["agent"] == "connector"
    assert resp["routed_confidence"] == 0.93
    assert "BYOM" in resp["content"]


def test_resurfacing_filters_stale_errands_and_prefers_contextual_notes(
    temp_vault, mock_decision, mock_openai
):
    # Recent focus note (today)
    NoteStore.create_note("u1", note_id="recent", title="iOS App", content="MLX Bonsai testen")
    # Two old notes (>7 days)
    NoteStore.create_note(
        "u1",
        note_id="old-errand",
        title="Milch kaufen",
        content="Einkaufsliste Rewe",
        created_at="2025-01-01T10:00:00+00:00",
        modified_at="2025-01-01T10:00:00+00:00",
    )
    NoteStore.create_note(
        "u1",
        note_id="old-gem",
        title="Lokale KI Architektur",
        content="1-Bit Modelle auf Mobile",
        created_at="2025-01-02T10:00:00+00:00",
        modified_at="2025-01-02T10:00:00+00:00",
    )

    def _handler(state, q):
        if "Milch kaufen" in state:
            return {
                "relevance": {"type": "score", "score": 0.1, "confidence": 0.9},
                "still_valuable": {"type": "noul", "noul": 0.1, "confidence": 0.95},
            }
        return {
            "relevance": {"type": "score", "score": 0.95, "confidence": 0.95},
            "still_valuable": {"type": "noul", "noul": 0.92, "confidence": 0.92},
        }

    mock_decision.handler = _handler
    res = asyncio.run(resurfacing_today(limit=2, payload={"sub": "u1"}))
    ids = [n["id"] for n in res["notes"]]
    assert ids == ["old-gem"]


def test_search_reranks_candidates_via_nemotron(temp_vault, mock_decision, mock_openai):
    NoteStore.create_note("u1", note_id="n1", title="Kaffee Note", content="Kaffee am Morgen")
    NoteStore.create_note("u1", note_id="n2", title="Kaffee Rezept", content="Kaffee Bohnen Mahlgrad Espresso")

    def _handler(state, q):
        if "Mahlgrad" in state:
            return {"match": {"type": "score", "score": 0.98, "confidence": 0.98}}
        return {"match": {"type": "score", "score": 0.30, "confidence": 0.80}}

    mock_decision.handler = _handler
    res = asyncio.run(
        search_route(q="Kaffee", limit=10, rerank=True, folder=None, collection=None, note_type=None, wing=None, hall=None, payload={"sub": "u1"})
    )
    assert res["results"][0]["id"] == "n2"


def test_daily_discovery_uses_nemotron_pick_and_byom_explanation(
    temp_vault, mock_decision, mock_llm, mock_openai
):
    discovery_cache.clear()
    NoteStore.create_note("u1", note_id="n1", title="Deep Work", content="Fokusblöcke am Morgen")
    NoteStore.create_note("u1", note_id="n2", title="Stoische Routine", content="Ruhiger Start in den Tag")

    mock_decision.handler = lambda state, q: {
        "connection_type": {"type": "choice", "choice": "complementary", "confidence": 0.92},
        "is_surprising": {"type": "noul", "noul": 0.86, "confidence": 0.86},
    }
    mock_llm.text_response = "Beide Notizen stärken deinen ruhigen Morgenfokus."

    res = asyncio.run(daily_discovery({"sub": "u1"}))
    conn = res["connection"]
    assert conn is not None
    assert conn["connection_type"] == "complementary"
    assert "Morgenfokus" in conn["explanation"]
