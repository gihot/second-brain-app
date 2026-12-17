"""Tests for AgentService facade over Hybrid-BYOM LLMService."""
from services.agent_service import AgentService


def test_shared_returns_same_instance(temp_vault, mock_llm):
    a = AgentService.shared()
    b = AgentService.shared()
    assert a is b


def test_reset_shared_forces_new_instance(temp_vault, mock_llm):
    a = AgentService.shared()
    AgentService.reset_shared()
    b = AgentService.shared()
    assert a is not b


def test_constructor_still_public_for_tests(temp_vault, mock_llm):
    one = AgentService()
    two = AgentService()
    assert one is not two
