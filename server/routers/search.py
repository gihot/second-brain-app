"""GET /search — SQLite FTS5 + semantic hybrid search + Nemotron 8B intent reranking."""
import asyncio

from fastapi import APIRouter, Depends, Query

from auth import verify_token
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.note_store import (
    NoteStore,
    normalize_collection,
    normalize_folder,
    normalize_note_type,
)

router = APIRouter()


@router.get("")
async def search(
    q: str = Query(..., min_length=1),
    limit: int = Query(20, ge=1, le=50),
    rerank: bool = Query(True),
    # v2 filters
    folder: str | None = Query(None),
    collection: str | None = Query(None),
    note_type: str | None = Query(None),
    # v1 compatibility filters
    wing: str | None = Query(None),
    hall: str | None = Query(None),
    payload: dict = Depends(verify_token),
):
    user_id = payload["sub"]
    col_filter = normalize_collection(collection or wing)
    has_filters = any([folder, col_filter, note_type, hall])
    fetch_limit = max(limit * 5, 200) if has_filters else limit

    kw = await asyncio.to_thread(NoteStore.search, user_id, q, fetch_limit)
    results = await asyncio.to_thread(
        IndexService.for_user(user_id).hybrid_search, q, kw, fetch_limit
    )

    if folder:
        norm_f = normalize_folder(folder=folder)
        results = [r for r in results if r.get("folder") == norm_f]
    if col_filter:
        results = [r for r in results if r.get("collection") == col_filter]
    if note_type:
        norm_t = normalize_note_type(note_type=note_type)
        results = [r for r in results if r.get("note_type") == norm_t]
    if hall:
        results = [r for r in results if r.get("hall") == hall]

    if rerank and len(results) > 1:
        reranked = await DecisionService.shared().rerank_search(
            q, results, limit=limit, user_id=user_id
        )
        if reranked is not None:
            results = reranked

    results = results[:limit]
    return {"query": q, "results": results, "count": len(results)}
