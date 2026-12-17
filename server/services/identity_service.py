"""IdentityService — per-user identity text stored in SQLite via NoteStore."""
from __future__ import annotations

from services.note_store import NoteStore


class IdentityService:
    """Thin per-user wrapper over NoteStore's `user_identities` table."""

    def __init__(self, user_id: str):
        self._user_id = user_id

    @classmethod
    def for_user(cls, user_id: str) -> "IdentityService":
        return cls(user_id)

    def get(self) -> str:
        return NoteStore.get_identity(self._user_id)

    def update(self, text: str) -> str:
        return NoteStore.set_identity(self._user_id, text)
