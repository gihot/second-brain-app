"""GET /inbox + POST /inbox/triage — Nemotron 3.5 Decision 8B primary, BYOM LLM fallback."""
import asyncio

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel

from auth import verify_token
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.llm_service import LLMService
from services.note_store import NoteStore

router = APIRouter()


@router.get("")
async def get_inbox(payload: dict = Depends(verify_token)):
    notes = await asyncio.to_thread(NoteStore.get_inbox_notes, payload["sub"])
    return {"notes": notes, "count": len(notes)}


class TriageRequest(BaseModel):
    note_ids: list[str] | None = None


@router.post("/triage")
async def triage(
    req: TriageRequest,
    background: BackgroundTasks,
    payload: dict = Depends(verify_token),
):
    user_id = payload["sub"]
    inbox_notes = await asyncio.to_thread(NoteStore.get_inbox_notes, user_id)

    if req.note_ids:
        inbox_notes = [n for n in inbox_notes if n.get("id") in req.note_ids]

    if not inbox_notes:
        return {"triaged": 0, "message": "Inbox is already empty"}

    background.add_task(_triage_notes, user_id, inbox_notes)

    return {
        "triaged": len(inbox_notes),
        "message": f"Triage started for {len(inbox_notes)} notes",
    }


async def _triage_notes(user_id: str, notes: list[dict]) -> None:
    existing_cols = [
        c["collection"]
        for c in await asyncio.to_thread(NoteStore.get_collections, user_id)
    ]
    decision_svc = DecisionService.shared()
    llm_svc = LLMService.shared()

    for note in notes:
        note_id = note.get("id")
        if not note_id:
            continue
        try:
            title = note.get("title", "")
            content = note.get("content", "")
            tags = note.get("tags") or []

            dec = await decision_svc.classify_triage(
                title,
                content,
                tags,
                existing_collections=existing_cols,
                user_id=user_id,
            )
            if dec is not None:
                folder = dec.folder
                status = dec.status
                collection = dec.collection or None
            else:
                fb = await llm_svc.fallback_triage(
                    title, content, tags, user_id=user_id
                )
                if not fb:
                    continue
                folder = fb.get("folder") or "knowledge"
                status = fb.get("status") or "processed"
                collection = None

            if folder == "inbox":
                # Low confidence — keep safely in inbox for manual review
                continue

            updated = await asyncio.to_thread(
                NoteStore.update_note,
                user_id,
                note_id,
                folder=folder,
                status=status,
                collection=collection,
            )
            await asyncio.to_thread(
                IndexService.for_user(user_id).index_note, updated
            )
        except Exception as e:
            print(f"triage failed for note {note_id}: {e}")
