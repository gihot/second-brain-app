"""GET /discovery/daily — Nemotron 8B picks the winning conceptual pair, BYOM LLM explains it."""
import asyncio
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from auth import verify_token
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.llm_service import LLMService
from services.note_store import NoteStore
from services.paused_pairs_service import PausedPairsService

router = APIRouter()

_cache: dict[str, dict] = {}


@router.get("/daily")
async def daily_discovery(payload: dict = Depends(verify_token)):
    user_id = payload["sub"]
    cached = _cache.get(user_id)
    if cached and datetime.now(timezone.utc) - cached["at"] < timedelta(hours=24):
        return cached["data"]

    notes = await asyncio.to_thread(NoteStore.list_notes, user_id, limit=25)

    result: dict = {
        "connection": None,
        "cached_at": datetime.now(timezone.utc).isoformat(),
    }

    failed = False
    if len(notes) >= 2:
        note_a = notes[0]
        note_a_id = note_a.get("id", "")

        # Build a diverse candidate pool: semantic neighbors + older notes (not just notes[1:5])
        candidate_map: dict[str, dict] = {}
        try:
            rel = await asyncio.to_thread(
                IndexService.for_user(user_id).related_notes, note_a_id, 6
            )
            for r in rel:
                nid = r.get("note_id")
                if nid and nid != note_a_id:
                    found = await asyncio.to_thread(NoteStore.get_note, user_id, nid)
                    if found:
                        candidate_map[nid] = found
        except Exception:
            pass
        for n in notes[1:12]:
            nid = n.get("id")
            if nid and nid != note_a_id and nid not in candidate_map:
                candidate_map[nid] = n

        # Exclude dismissed/paused pairs upfront
        candidates: list[dict] = []
        for nid, note_b in candidate_map.items():
            if not await asyncio.to_thread(
                PausedPairsService.is_paused, user_id, note_a_id, nid
            ):
                candidates.append(note_b)

        if candidates:
            try:
                best = await DecisionService.shared().pick_best_connection(
                    note_a, candidates, user_id=user_id
                )
                if best is not None:
                    note_b = best.note_b
                    explanation = await LLMService.shared().explain_connection(
                        note_a, note_b, best.connection_type, user_id=user_id
                    )
                    result["connection"] = {
                        "note_a_id": note_a_id,
                        "note_a_title": note_a.get("title", ""),
                        "note_b_id": note_b.get("id", ""),
                        "note_b_title": note_b.get("title", ""),
                        "explanation": explanation
                        or f"Beide Notizen stehen in einer {best.connection_type}-Verbindung.",
                        "connection_type": best.connection_type,
                    }
            except Exception:
                failed = True

    if not failed:
        _cache[user_id] = {"data": result, "at": datetime.now(timezone.utc)}
    return result


class _DismissRequest(BaseModel):
    note_a_id: str
    note_b_id: str


@router.post("/dismiss")
async def dismiss_connection(
    req: _DismissRequest,
    payload: dict = Depends(verify_token),
):
    user_id = payload["sub"]
    await asyncio.to_thread(
        PausedPairsService.pause, user_id, req.note_a_id, req.note_b_id, 14
    )
    _cache.pop(user_id, None)
    return {"paused": True}
