"""GET/PUT /settings/ai + POST /settings/ai/test — Hybrid-BYOM user settings."""
import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth import verify_token
from services.ai_settings_service import AISettingsService
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.llm_service import LLMService

router = APIRouter()


class AISettingsUpdateRequest(BaseModel):
    decision_api_url: str | None = None
    decision_api_key: str | None = None
    decision_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    embedding_base_url: str | None = None
    embedding_api_key: str | None = None
    embedding_model: str | None = None


@router.get("")
async def get_ai_settings(payload: dict = Depends(verify_token)):
    return await asyncio.to_thread(AISettingsService.get_public_view, payload["sub"])


@router.put("")
async def update_ai_settings(
    req: AISettingsUpdateRequest,
    payload: dict = Depends(verify_token),
):
    user_id = payload["sub"]
    updates = req.model_dump(exclude_unset=True)
    view = await asyncio.to_thread(AISettingsService.update, user_id, updates)
    # Evict cached IndexService so updated embedding model/base_url takes effect immediately
    IndexService.forget_user(user_id)
    return view


@router.post("/test")
async def test_ai_settings(payload: dict = Depends(verify_token)):
    """Verify connectivity for both the Decision model (Nemotron 8B) and BYOM Text LLM."""
    user_id = payload["sub"]
    cfg = await asyncio.to_thread(AISettingsService.resolve, user_id)

    decision_ok = False
    if cfg.decision_enabled:
        ans = await DecisionService.shared().decide(
            "Test: Morgen um 10 Uhr Zahnarzttermin.",
            {
                "is_reminder": {
                    "type": "noul",
                    "instructions": "Ist das ein Termin oder eine Erinnerung?",
                }
            },
            user_id=user_id,
            config=cfg,
        )
        decision_ok = ans is not None

    llm_ok = False
    if cfg.llm_enabled:
        reply = await LLMService.shared().complete_text(
            system_prompt="Antworte nur mit OK.",
            user_message="Ping",
            user_id=user_id,
            max_tokens=8,
            temperature=0.0,
        )
        llm_ok = bool(reply)

    return {
        "decision": {"enabled": cfg.decision_enabled, "ok": decision_ok, "model": cfg.decision_model},
        "llm": {"enabled": cfg.llm_enabled, "ok": llm_ok, "model": cfg.llm_model},
        "embedding": {"enabled": cfg.embedding_enabled, "model": cfg.embedding_model},
    }
