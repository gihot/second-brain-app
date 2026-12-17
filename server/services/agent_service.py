"""
AgentService — Thin compatibility facade over Hybrid-BYOM LLMService.

Zero Anthropic lock-in: delegates all chat/agent calls to the user's configured
OpenAI-compatible BYOM model via `LLMService`.
"""
from __future__ import annotations

from typing import Optional

from services.llm_service import LLMService

_AGENT_TO_INTENT = {
    "seeker": "search",
    "connector": "connections",
    "librarian": "overview",
}


class AgentService:
    _shared: "AgentService | None" = None

    def __init__(self, llm: Optional[LLMService] = None):
        self._llm = llm or LLMService.shared()

    @classmethod
    def shared(cls) -> "AgentService":
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    @classmethod
    def reset_shared(cls) -> None:
        cls._shared = None
        LLMService.reset_shared()

    async def run(
        self,
        agent_name: str,
        user_message: str,
        context: dict | None = None,
        user_id: str | None = None,
        endpoint: str | None = None,
    ) -> dict:
        ctx = context or {}
        intent = _AGENT_TO_INTENT.get(agent_name, "search")
        notes = (
            ctx.get("vault_notes")
            or ctx.get("all_notes")
            or ctx.get("notes")
            or []
        )
        status_summary = ctx.get("vault_status")
        reply = await self._llm.chat(
            intent,
            user_message,
            context_notes=notes if isinstance(notes, list) else [],
            status_summary=status_summary if isinstance(status_summary, dict) else None,
            user_id=user_id,
        )
        return {
            "agent": agent_name,
            "intent": intent,
            "content": reply or "Keine KI konfiguriert — bitte in den Einstellungen ein BYOM-Modell hinterlegen.",
            "metadata": {},
        }
