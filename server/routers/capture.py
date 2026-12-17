"""POST /capture — Dual-AI capture: Nemotron 3.5 Decision 8B + Hybrid-BYOM enrichment."""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AwareDatetime, BaseModel, Field

from auth import verify_token
from services.decision_service import DecisionService
from services.index_service import IndexService
from services.llm_service import LLMService
from services.note_store import (
    NoteStore,
    VALID_FOLDERS,
    VALID_NOTE_TYPES,
    normalize_folder,
    normalize_note_type,
)

router = APIRouter()

_SIMILAR_THRESHOLD = 0.75
_SIMILAR_LIMIT = 3


class CaptureRequest(BaseModel):
    text: str
    note_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,128}$")
    tz_offset_minutes: int = Field(default=0, ge=-840, le=840)
    remind_at: AwareDatetime | None = None


class SimilarNote(BaseModel):
    note_id: str
    title: str
    similarity: float


class CaptureResponse(BaseModel):
    note_id: str
    title: str
    tags: list[str]
    file_path: str
    # v2 human model
    folder: str = "inbox"
    note_type: str = "note"
    collection: str = ""
    # v1 compatibility aliases
    para: str
    hall: str = "unclassified"
    suggested_wing: str = ""
    thought_type: str = "standard"
    remind_at: str | None = None
    similar_notes: list[SimilarNote] = []


@router.post("", response_model=CaptureResponse)
async def capture(
    req: CaptureRequest,
    payload: dict = Depends(verify_token),
):
    if not req.text.strip():
        raise HTTPException(status_code=422, detail="Text cannot be empty")

    note_id = req.note_id or str(uuid4())
    user_id = payload["sub"]

    if req.note_id is not None:
        existing = await asyncio.to_thread(NoteStore.get_note, user_id, note_id)
        if existing is not None:
            return _to_response(existing, req.text, [])

    now_utc = datetime.now(timezone.utc)
    now_local = (now_utc + timedelta(minutes=req.tz_offset_minutes)).strftime(
        "%Y-%m-%dT%H:%M:%S"
    )

    # 1. Fast Decision Pass (NVIDIA Nemotron 3.5 Decision 8B, ~20ms)
    existing_cols = [
        c["collection"]
        for c in await asyncio.to_thread(NoteStore.get_collections, user_id)
    ]
    decision = await DecisionService.shared().classify_capture(
        req.text,
        existing_collections=existing_cols,
        user_id=user_id,
    )

    # 2. Targeted Free-Text Enrichment (Hybrid-BYOM LLM: title, specific tags, date parsing)
    # Run when Nemotron isn't configured (full classification fallback) OR when
    # Nemotron detected a time reference / enrichment need.
    enriched: dict = {}
    need_llm = (
        decision is None
        or decision.needs_enrichment
        or (decision.has_time_reference and req.remind_at is None)
    )
    if need_llm:
        llm_out = await LLMService.shared().enrich_capture(
            req.text,
            now_local=now_local,
            need_full_classification=(decision is None),
            need_remind_at=(req.remind_at is None and (decision is None or decision.has_time_reference)),
            user_id=user_id,
        )
        if isinstance(llm_out, dict):
            enriched = llm_out

    # 3. Merge Decision (calibrated source of truth for closed sets) + Enrichment
    raw_title = enriched.get("title")
    title = (
        str(raw_title).strip()
        if isinstance(raw_title, str) and raw_title.strip()
        else _fallback_title(req.text)
    )
    raw_tags = enriched.get("tags")
    tags = (
        [str(t).strip() for t in raw_tags if str(t).strip()]
        if isinstance(raw_tags, list)
        else []
    )

    if decision is not None:
        folder = decision.folder
        note_type = decision.note_type
        collection = decision.collection
    else:
        raw_folder = enriched.get("folder")
        raw_para = enriched.get("para")
        folder = (
            raw_folder
            if raw_folder in VALID_FOLDERS
            else normalize_folder(folder=raw_folder, para=raw_para)
        )
        raw_type = enriched.get("note_type")
        note_type = (
            raw_type
            if raw_type in VALID_NOTE_TYPES
            else normalize_note_type(
                note_type=raw_type,
                thought_type=enriched.get("thought_type"),
                hall=enriched.get("hall"),
            )
        )
        raw_col = enriched.get("collection") or enriched.get("suggested_wing") or ""
        collection = raw_col.strip() if isinstance(raw_col, str) else ""

    remind_at = _local_remind_to_utc(enriched.get("remind_at"), req.tz_offset_minutes)
    if req.remind_at is not None:
        remind_at = req.remind_at.astimezone(timezone.utc).isoformat()
        note_type = "reminder"
    elif remind_at is not None:
        note_type = "reminder"

    stored = await asyncio.to_thread(
        NoteStore.create_note,
        user_id,
        note_id=note_id,
        title=title,
        content=req.text,
        tags=tags,
        folder=folder,
        note_type=note_type,
        collection=collection or None,
        remind_at=remind_at,
    )

    # 4. Semantic index + nearest neighbors (defensive — never breaks capture)
    similar_notes: list[SimilarNote] = []
    try:
        idx = IndexService.for_user(user_id)
        await asyncio.to_thread(idx.index_note, stored)
        raw = await asyncio.to_thread(idx.related_notes, note_id, _SIMILAR_LIMIT)
        similar_notes = [
            SimilarNote(
                note_id=r["note_id"],
                title=r["title"],
                similarity=r["similarity"],
            )
            for r in raw
            if r.get("similarity", 0) >= _SIMILAR_THRESHOLD
        ]
    except Exception as e:
        print(f"similar_notes lookup skipped for {note_id}: {e}")

    return _to_response(stored, req.text, similar_notes)


def _to_response(
    stored: dict, raw_text: str, similar_notes: list[SimilarNote]
) -> CaptureResponse:
    return CaptureResponse(
        note_id=stored["id"],
        title=stored.get("title") or _fallback_title(raw_text),
        tags=stored.get("tags") or [],
        file_path=stored["file_path"],
        folder=stored.get("folder") or "inbox",
        note_type=stored.get("note_type") or "note",
        collection=stored.get("collection") or "",
        para=stored.get("para") or "00-Inbox",
        hall=stored.get("hall") or "unclassified",
        suggested_wing=stored.get("wing") or "",
        thought_type=stored.get("thought_type") or "standard",
        remind_at=stored.get("remind_at"),
        similar_notes=similar_notes,
    )


def _fallback_title(text: str) -> str:
    first_line = text.split("\n")[0].strip()
    if len(first_line) <= 60:
        return first_line or "Untitled"
    return " ".join(first_line.split()[:8]) + "..."


def _local_remind_to_utc(raw: str | None, tz_offset_minutes: int) -> str | None:
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    utc_dt = (dt - timedelta(minutes=tz_offset_minutes)).replace(tzinfo=timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%S+00:00")
