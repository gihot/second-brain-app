"""POST /agent/auto & POST /agent/{name} — Auto-routed chat via Nemotron 8B + BYOM LLM."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from auth import verify_token
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.llm_service import LLMService
from services.note_store import NoteStore, normalize_collection

router = APIRouter()

_AGENT_TO_INTENT = {
    "seeker": "search",
    "connector": "connections",
    "librarian": "overview",
}


class AgentRequest(BaseModel):
    message: str
    context: dict | None = None


@router.post("/auto")
async def run_agent_auto(
    req: AgentRequest,
    payload: dict = Depends(verify_token),
):
    """Zero-friction chat: Nemotron 3.5 Decision 8B picks the right mode automatically."""
    return await _handle_chat("auto", req, payload["sub"])


@router.post("/{name}")
async def run_agent(
    name: str,
    req: AgentRequest,
    payload: dict = Depends(verify_token),
):
    allowed = {"auto", "seeker", "librarian", "connector"}
    if name not in allowed:
        raise HTTPException(status_code=404, detail=f"Agent '{name}' not found")
    return await _handle_chat(name, req, payload["sub"])


async def _handle_chat(name: str, req: AgentRequest, user_id: str) -> dict:
    routed_confidence: float | None = None
    if name == "auto":
        route = await DecisionService.shared().route_chat(req.message, user_id=user_id)
        if route is not None:
            intent = route.intent
            agent_name = route.agent
            routed_confidence = route.confidence
        else:
            intent = "search"
            agent_name = "seeker"
    else:
        agent_name = name
        intent = _AGENT_TO_INTENT[name]

    ctx = req.context or {}
    col_scope = normalize_collection(ctx.get("collection_scope") or ctx.get("wing_scope"))
    folder_scope = ctx.get("folder_scope")

    status_summary = None
    if intent == "search":
        kw = await asyncio.to_thread(NoteStore.search, user_id, req.message, 25)
        notes = await asyncio.to_thread(
            IndexService.for_user(user_id).hybrid_search, req.message, kw, 20
        )
    elif intent == "overview":
        status_summary = await asyncio.to_thread(NoteStore.get_status, user_id)
        notes = await asyncio.to_thread(NoteStore.list_notes, user_id, limit=25)
    else:  # connections
        notes = await asyncio.to_thread(NoteStore.list_notes, user_id, limit=25)

    if col_scope:
        notes = [n for n in notes if n.get("collection") == col_scope]
    if folder_scope:
        notes = [n for n in notes if n.get("folder") == folder_scope]

    reply = await LLMService.shared().chat(
        intent,
        req.message,
        context_notes=notes,
        status_summary=status_summary,
        user_id=user_id,
    )
    return {
        "agent": agent_name,
        "intent": intent,
        "routed_confidence": routed_confidence,
        "content": reply
        or "Keine Text-KI konfiguriert — bitte in den KI-Einstellungen ein BYOM-Modell hinterlegen.",
        "metadata": {},
    }
