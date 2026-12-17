"""Smoke tests for shared conftest.py fixtures."""
import asyncio


def test_temp_vault_initializes_all_services(temp_vault):
    from services.user_service import UserService

    assert UserService.count() == 0
    uid = UserService.create("smoke@example.com", "pw-correct!")
    assert UserService.get(uid)["email"] == "smoke@example.com"


def test_temp_vault_isolates_between_tests(temp_vault):
    from services.user_service import UserService

    assert UserService.count() == 0


def test_mock_decision_returns_calibrated_answers(temp_vault, mock_decision):
    from services.decision_service import DecisionService

    dec = asyncio.run(DecisionService.shared().classify_capture("Hallo Welt"))
    assert dec is not None
    assert dec.note_type == "note"
    assert dec.folder == "inbox"


def test_mock_openai_returns_deterministic_vectors(mock_openai):
    import openai

    client = openai.OpenAI(api_key="x")
    response = client.embeddings.create(
        model="text-embedding-3-small",
        input=["alpha", "beta", "gamma"],
    )
    assert len(response.data) == 3
    assert response.data[0].embedding == [1.0, 0.0, 0.0, 0.0, 0.0]
    assert response.data[1].embedding == [2.0, 0.0, 0.0, 0.0, 0.0]


def test_agent_service_uses_mock_byom_llm(temp_vault, mock_llm):
    from services.agent_service import AgentService

    agent = AgentService()
    result = asyncio.run(agent.run("seeker", "test question", user_id="smoke-uid"))
    assert "BYOM" in result["content"]


def test_index_service_uses_mock_openai(temp_vault, mock_openai):
    import numpy as np
    from services.index_service import IndexService
    from services.note_store import NoteStore

    note = NoteStore.create_note(
        "smoke-uid", note_id="n1", title="Test", content="body", tags=[]
    )
    svc = IndexService.for_user("smoke-uid")
    assert svc.enabled
    svc.index_note(note)
    blob = NoteStore.get_embedding_vector("smoke-uid", "n1", svc._model)
    assert blob is not None
    assert np.frombuffer(blob, dtype=np.float32).tolist() == [1.0, 0.0, 0.0, 0.0, 0.0]
