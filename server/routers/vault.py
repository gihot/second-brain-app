"""Notes/Vault routes backed by multi-user SQLite NoteStore."""
import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from auth import verify_token
from services.identity_service import IdentityService
from services.index_service import IndexService
from services.note_store import NoteStore

router = APIRouter()


class NoteUpdateRequest(BaseModel):
    file_path: str | None = None
    note_id: str | None = None
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None
    status: str | None = None
    # v2 fields
    folder: str | None = None
    note_type: str | None = None
    collection: str | None = None
    # v1 compatibility fields
    para: str | None = None
    hall: str | None = None
    wing: str | None = None
    thought_type: str | None = None
    remind_at: str | None = None


class NoteDeleteRequest(BaseModel):
    file_path: str | None = None
    note_id: str | None = None


@router.get("/status")
async def vault_status(payload: dict = Depends(verify_token)):
    return await asyncio.to_thread(NoteStore.get_status, payload["sub"])


@router.get("/notes")
async def get_all_notes(
    limit: int = Query(500, ge=1, le=5000),
    folder: str | None = Query(None),
    collection: str | None = Query(None),
    note_type: str | None = Query(None),
    payload: dict = Depends(verify_token),
):
    """Return notes for the authenticated user."""
    notes = await asyncio.to_thread(
        NoteStore.list_notes,
        payload["sub"],
        limit=limit,
        folder=folder,
        collection=collection,
        note_type=note_type,
    )
    return {"notes": notes}


@router.put("/notes")
async def update_note(
    req: NoteUpdateRequest,
    payload: dict = Depends(verify_token),
):
    """Update an existing note in NoteStore and refresh its semantic vector."""
    ref = req.note_id or req.file_path
    if not ref:
        raise HTTPException(status_code=400, detail="note_id or file_path is required")
    user_id = payload["sub"]
    try:
        updated = await asyncio.to_thread(
            NoteStore.update_note,
            user_id,
            ref,
            title=req.title,
            content=req.content,
            tags=req.tags,
            status=req.status,
            folder=req.folder,
            para=req.para,
            note_type=req.note_type,
            thought_type=req.thought_type,
            hall=req.hall,
            collection=req.collection,
            wing=req.wing,
            remind_at=req.remind_at,
        )
        await asyncio.to_thread(IndexService.for_user(user_id).index_note, updated)
        return {"file_path": updated["file_path"], "note": updated}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/notes")
async def delete_note(
    req: NoteDeleteRequest,
    payload: dict = Depends(verify_token),
):
    """Permanently delete a note and its embedding for the authenticated user."""
    ref = req.note_id or req.file_path
    if not ref:
        raise HTTPException(status_code=400, detail="note_id or file_path is required")
    try:
        deleted_id = await asyncio.to_thread(NoteStore.delete_note, payload["sub"], ref)
        return {"deleted": ref, "note_id": deleted_id}
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/wings")
async def get_wings(payload: dict = Depends(verify_token)):
    """Return all distinct collections (wings) with note counts."""
    wings = await asyncio.to_thread(NoteStore.get_collections, payload["sub"])
    return {"wings": wings, "collections": wings}


class WingRenameRequest(BaseModel):
    old_wing: str
    new_wing: str


@router.put("/wings/rename")
async def rename_wing(
    req: WingRenameRequest,
    payload: dict = Depends(verify_token),
):
    """Rename a collection (wing) across all of the user's notes."""
    count, normalized = await asyncio.to_thread(
        NoteStore.rename_collection, payload["sub"], req.old_wing, req.new_wing
    )
    return {"updated": count, "new_wing": normalized, "new_collection": normalized}


@router.get("/related/{note_id}")
async def related_notes(
    note_id: str,
    limit: int = Query(5, ge=1, le=20),
    payload: dict = Depends(verify_token),
):
    related = await asyncio.to_thread(
        IndexService.for_user(payload["sub"]).related_notes, note_id, limit
    )
    return {"related": related}


@router.get("/identity")
async def get_identity(payload: dict = Depends(verify_token)):
    content = await asyncio.to_thread(IdentityService.for_user(payload["sub"]).get)
    return {"content": content}


class IdentityUpdateRequest(BaseModel):
    content: str


@router.put("/identity")
async def update_identity(
    req: IdentityUpdateRequest,
    payload: dict = Depends(verify_token),
):
    saved = await asyncio.to_thread(
        IdentityService.for_user(payload["sub"]).update, req.content
    )
    return {"content": saved}
