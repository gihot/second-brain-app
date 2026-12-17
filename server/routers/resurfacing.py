"""GET /resurfacing/today — Heuristic candidates re-scored by Nemotron 3.5 Decision 8B."""
import asyncio

from fastapi import APIRouter, Depends, Query

from auth import verify_token
from services.decision_service import DecisionService
from services.note_store import NoteStore
from services.resurfacing_service import ResurfacingService

router = APIRouter()


@router.get("/today")
async def today(
    limit: int = Query(3, ge=1, le=10),
    payload: dict = Depends(verify_token),
):
    user_id = payload["sub"]
    all_notes = await asyncio.to_thread(NoteStore.list_notes, user_id, limit=1000)

    # Pull wider heuristic pool (3x limit) so Nemotron can re-rank by
    # contextual relevance against the user's most recent thoughts.
    heuristic_pool = await asyncio.to_thread(
        ResurfacingService.select_today, user_id, all_notes, max(limit * 3, 6)
    )

    picked = heuristic_pool[:limit]
    if len(heuristic_pool) > 1:
        pool_ids = {n.get("id") for n in heuristic_pool}
        recent_focus = [n for n in all_notes if n.get("id") not in pool_ids][:4]
        reranked = await DecisionService.shared().rerank_resurfacing(
            recent_focus,
            heuristic_pool,
            limit=limit,
            user_id=user_id,
        )
        if reranked is not None:
            picked = reranked

    if picked:
        await asyncio.to_thread(
            ResurfacingService.mark_shown,
            user_id,
            [n["id"] for n in picked if "id" in n],
        )

    return {"notes": picked, "count": len(picked)}


@router.post("/{note_id}/engaged")
async def engaged(
    note_id: str,
    payload: dict = Depends(verify_token),
):
    await asyncio.to_thread(
        ResurfacingService.mark_engaged, payload["sub"], note_id
    )
    return {"ok": True}
