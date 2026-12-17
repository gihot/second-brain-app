"""Shared pytest config for Second Brain v2 (NoteStore + DecisionService + Hybrid-BYOM LLM).

Fixtures:
  - `temp_vault`    — fresh SQLite DB (auth.db) initializing all services
  - `mock_decision` — deterministic stub for NVIDIA Nemotron 3.5 Decision 8B
  - `mock_llm`      — deterministic stub for OpenAI-compatible BYOM text LLM
  - `mock_openai`   — deterministic stub for OpenAI-compatible embeddings
"""
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ── temp_vault ────────────────────────────────────────────────────────────────


@pytest.fixture
def temp_vault(tmp_path, monkeypatch):
    from config import Settings, get_settings
    from services.agent_service import AgentService
    from services.ai_settings_service import AISettingsService
    from services.decision_service import DecisionService
    from services.index_service import IndexService
    from services.invite_service import InviteService
    from services.llm_service import LLMService
    from services.note_store import NoteStore
    from services.paused_pairs_service import PausedPairsService
    from services.resurfacing_service import ResurfacingService
    from services.user_service import UserService

    monkeypatch.setattr(Settings, "data_root", str(tmp_path), raising=False)
    monkeypatch.setattr(Settings, "openai_api_key", "test-openai-key", raising=False)
    monkeypatch.setattr(Settings, "llm_api_key", "test-llm-key", raising=False)
    monkeypatch.setattr(Settings, "llm_base_url", "https://mock-llm.local/v1", raising=False)
    monkeypatch.setattr(Settings, "llm_model", "mock-bonsai-8b", raising=False)
    monkeypatch.setattr(Settings, "decision_api_key", "test-nvidia-key", raising=False)
    monkeypatch.setattr(
        Settings, "decision_api_url", "https://mock-nim.local/v1/systemone", raising=False
    )
    get_settings.cache_clear()

    db = tmp_path / "auth.db"
    UserService.init(db)
    NoteStore.init(db)
    AISettingsService.init(db)
    PausedPairsService.init(db)
    ResurfacingService.init(db)
    InviteService.init(db)

    IndexService._instances.clear()
    AgentService.reset_shared()
    LLMService.reset_shared()
    DecisionService.reset_shared()

    yield tmp_path

    get_settings.cache_clear()
    IndexService._instances.clear()
    AgentService.reset_shared()
    LLMService.reset_shared()
    DecisionService.reset_shared()


# ── mock_decision (NVIDIA Nemotron 3.5 Decision 8B) ───────────────────────────


class _MockDecisionController:
    """Configurable deterministic Nemotron 3.5 Decision 8B stub."""

    def __init__(self):
        self.calls: list[dict] = []
        self.handler = self._default_handler

    def _default_handler(self, state: str, questions: dict) -> dict:
        answers: dict = {}
        for qname, qspec in questions.items():
            qtype = qspec.get("type")
            if qname == "note_type":
                answers[qname] = {"type": "choice", "choice": "note", "confidence": 0.92}
            elif qname == "folder":
                answers[qname] = {"type": "choice", "choice": "inbox", "confidence": 0.85}
            elif qname == "status":
                answers[qname] = {"type": "choice", "choice": "processed", "confidence": 0.90}
            elif qname == "collection":
                answers[qname] = {"type": "choice", "choice": "none", "confidence": 0.88}
            elif qname == "has_time_reference":
                answers[qname] = {"type": "noul", "noul": 0.10, "confidence": 0.90}
            elif qname == "needs_enrichment":
                answers[qname] = {"type": "noul", "noul": 0.85, "confidence": 0.85}
            elif qname == "intent":
                answers[qname] = {"type": "choice", "choice": "search", "confidence": 0.91}
            elif qname == "relevance":
                answers[qname] = {"type": "score", "score": 0.80, "confidence": 0.80}
            elif qname == "still_valuable":
                answers[qname] = {"type": "noul", "noul": 0.90, "confidence": 0.90}
            elif qname == "match":
                answers[qname] = {"type": "score", "score": 0.85, "confidence": 0.85}
            elif qname == "connection_type":
                answers[qname] = {"type": "choice", "choice": "complementary", "confidence": 0.88}
            elif qname == "is_surprising":
                answers[qname] = {"type": "noul", "noul": 0.82, "confidence": 0.82}
            elif qtype == "choice":
                first = next(iter(qspec.get("criteria", {"none": ""}).keys()))
                answers[qname] = {"type": "choice", "choice": first, "confidence": 0.90}
            elif qtype == "noul":
                answers[qname] = {"type": "noul", "noul": 0.50, "confidence": 0.50}
            elif qtype == "score":
                answers[qname] = {"type": "score", "score": 0.50, "confidence": 0.50}
        return answers


@pytest.fixture
def mock_decision(monkeypatch):
    from services.decision_service import DecisionService

    ctrl = _MockDecisionController()

    async def _fake_decide(self, state, questions, *, user_id=None, config=None):
        ctrl.calls.append({"state": state, "questions": questions, "user_id": user_id})
        return ctrl.handler(state, questions)

    monkeypatch.setattr(DecisionService, "decide", _fake_decide)
    DecisionService.reset_shared()
    yield ctrl
    DecisionService.reset_shared()


# ── mock_llm (Hybrid-BYOM OpenAI-compatible text LLM) ─────────────────────────


class _MockLLMController:
    def __init__(self):
        self.calls: list[dict] = []
        self.json_response = json.dumps(
            {
                "title": "Mock Title",
                "tags": ["test"],
                "note_type": "note",
                "folder": "inbox",
                "collection": "",
                "remind_at": None,
            }
        )
        self.text_response = "Das ist eine deterministische BYOM-Testantwort."
        self.should_fail = False


@pytest.fixture
def mock_llm(monkeypatch):
    from services.llm_service import LLMService

    ctrl = _MockLLMController()

    async def _fake_complete_text(
        self,
        *,
        system_prompt,
        user_message,
        user_id=None,
        max_tokens=800,
        temperature=0.2,
        json_mode=False,
    ):
        ctrl.calls.append(
            {
                "system_prompt": system_prompt,
                "user_message": user_message,
                "json_mode": json_mode,
                "user_id": user_id,
            }
        )
        if ctrl.should_fail:
            return None
        return ctrl.json_response if json_mode else ctrl.text_response

    monkeypatch.setattr(LLMService, "complete_text", _fake_complete_text)
    LLMService.reset_shared()
    yield ctrl
    LLMService.reset_shared()


# ── mock_openai (OpenAI-compatible Embeddings) ────────────────────────────────


class _MockEmbedDatum:
    def __init__(self, vec):
        self.embedding = vec


class _MockEmbedUsage:
    def __init__(self, total: int):
        self.total_tokens = total


class _MockEmbedResponse:
    def __init__(self, n_inputs: int, model: str = "text-embedding-3-small"):
        self.model = model
        self.data = [
            _MockEmbedDatum([float(i + 1), 0.0, 0.0, 0.0, 0.0])
            for i in range(n_inputs)
        ]
        self.usage = _MockEmbedUsage(n_inputs * 10)


class _MockEmbeddings:
    def create(self, model, input):
        n = len(input) if isinstance(input, list) else 1
        return _MockEmbedResponse(n, model=model)


class _MockOpenAIClient:
    def __init__(self, *args, **kwargs):
        self.embeddings = _MockEmbeddings()


@pytest.fixture
def mock_openai(monkeypatch):
    import types

    if "openai" in sys.modules:
        monkeypatch.setattr(sys.modules["openai"], "OpenAI", _MockOpenAIClient)
    else:
        fake = types.ModuleType("openai")
        fake.OpenAI = _MockOpenAIClient
        monkeypatch.setitem(sys.modules, "openai", fake)

    from services.index_service import IndexService

    for inst in IndexService._instances.values():
        inst._client = None
    yield _MockOpenAIClient
