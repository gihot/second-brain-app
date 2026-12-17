"""
AISettingsService — Hybrid-BYOM configuration per user.

Each user can optionally override the server's default BYOM endpoints/keys/models
for the 3 AI slots:
  1. Decision model (NVIDIA Nemotron 3.5 Decision 8B)
  2. Text generation LLM (OpenAI-compatible: Bonsai, OpenRouter, Ollama, Groq, OpenAI)
  3. Embeddings model (OpenAI-compatible)

Any unset user field falls back seamlessly to the server environment defaults.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from config import get_settings
from services.db import connect_db

_FIELDS = (
    "decision_api_url",
    "decision_api_key",
    "decision_model",
    "llm_base_url",
    "llm_api_key",
    "llm_model",
    "embedding_base_url",
    "embedding_api_key",
    "embedding_model",
)


@dataclass(frozen=True)
class EffectiveAIConfig:
    decision_api_url: str
    decision_api_key: str
    decision_model: str
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    embedding_base_url: str
    embedding_api_key: str
    embedding_model: str

    @property
    def decision_enabled(self) -> bool:
        return bool(self.decision_api_url and (self.decision_api_key or _is_local_url(self.decision_api_url)))

    @property
    def llm_enabled(self) -> bool:
        return bool(self.llm_base_url and self.llm_model and (self.llm_api_key or _is_local_url(self.llm_base_url)))

    @property
    def embedding_enabled(self) -> bool:
        return bool(self.embedding_model and (self.embedding_api_key or _is_local_url(self.embedding_base_url)))


def _is_local_url(url: str) -> bool:
    low = (url or "").lower()
    return (
        low.startswith("http://localhost")
        or low.startswith("http://127.0.0.1")
        or low.startswith("http://host.docker.internal")
    )


class AISettingsService:
    _db_path: Optional[Path] = None

    @classmethod
    def init(cls, db_path: Path) -> None:
        cls._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with cls._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_ai_settings (
                    user_id            TEXT PRIMARY KEY,
                    decision_api_url   TEXT,
                    decision_api_key   TEXT,
                    decision_model     TEXT,
                    llm_base_url       TEXT,
                    llm_api_key        TEXT,
                    llm_model          TEXT,
                    embedding_base_url TEXT,
                    embedding_api_key  TEXT,
                    embedding_model    TEXT,
                    updated_at         TEXT NOT NULL
                )
                """
            )

    @classmethod
    def _conn(cls):
        return connect_db(cls._db_path, "AISettingsService")

    @classmethod
    def get_raw_overrides(cls, user_id: Optional[str]) -> dict[str, Optional[str]]:
        if not user_id or cls._db_path is None:
            return {}
        with cls._conn() as conn:
            row = conn.execute(
                "SELECT * FROM user_ai_settings WHERE user_id = ?",
                (user_id,),
            ).fetchone()
        if row is None:
            return {}
        return {k: row[k] for k in _FIELDS}

    @classmethod
    def resolve(cls, user_id: Optional[str]) -> EffectiveAIConfig:
        """Merge user overrides on top of server environment defaults."""
        s = get_settings()
        ov = cls.get_raw_overrides(user_id)
        return EffectiveAIConfig(
            decision_api_url=(ov.get("decision_api_url") or "").strip() or s.decision_api_url,
            decision_api_key=(ov.get("decision_api_key") or "").strip() or s.decision_api_key,
            decision_model=(ov.get("decision_model") or "").strip() or s.decision_model,
            llm_base_url=(ov.get("llm_base_url") or "").strip() or s.llm_base_url,
            llm_api_key=(ov.get("llm_api_key") or "").strip() or s.llm_api_key,
            llm_model=(ov.get("llm_model") or "").strip() or s.llm_model,
            embedding_base_url=(ov.get("embedding_base_url") or "").strip() or s.embedding_base_url,
            embedding_api_key=(ov.get("embedding_api_key") or "").strip() or s.embedding_api_key,
            embedding_model=(ov.get("embedding_model") or "").strip() or s.embedding_model,
        )

    @classmethod
    def get_public_view(cls, user_id: str) -> dict:
        """Safe settings view for the client UI — never exposes raw API keys."""
        ov = cls.get_raw_overrides(user_id)
        eff = cls.resolve(user_id)
        return {
            "decision": {
                "api_url": ov.get("decision_api_url") or "",
                "model": ov.get("decision_model") or "",
                "has_user_key": bool(ov.get("decision_api_key")),
                "effective_model": eff.decision_model,
                "enabled": eff.decision_enabled,
            },
            "llm": {
                "base_url": ov.get("llm_base_url") or "",
                "model": ov.get("llm_model") or "",
                "has_user_key": bool(ov.get("llm_api_key")),
                "effective_model": eff.llm_model,
                "enabled": eff.llm_enabled,
            },
            "embedding": {
                "base_url": ov.get("embedding_base_url") or "",
                "model": ov.get("embedding_model") or "",
                "has_user_key": bool(ov.get("embedding_api_key")),
                "effective_model": eff.embedding_model,
                "enabled": eff.embedding_enabled,
            },
        }

    @classmethod
    def update(cls, user_id: str, updates: dict[str, Optional[str]]) -> dict:
        """Update user BYOM overrides. Pass empty string "" to clear an override back to server default."""
        current = cls.get_raw_overrides(user_id)
        merged: dict[str, Optional[str]] = {}
        for k in _FIELDS:
            if k in updates and updates[k] is not None:
                val = updates[k].strip()
                merged[k] = val or None
            else:
                merged[k] = current.get(k)

        now = datetime.now(timezone.utc).isoformat()
        with cls._conn() as conn:
            conn.execute(
                """
                INSERT INTO user_ai_settings (
                    user_id,
                    decision_api_url, decision_api_key, decision_model,
                    llm_base_url, llm_api_key, llm_model,
                    embedding_base_url, embedding_api_key, embedding_model,
                    updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    decision_api_url   = excluded.decision_api_url,
                    decision_api_key   = excluded.decision_api_key,
                    decision_model     = excluded.decision_model,
                    llm_base_url       = excluded.llm_base_url,
                    llm_api_key        = excluded.llm_api_key,
                    llm_model          = excluded.llm_model,
                    embedding_base_url = excluded.embedding_base_url,
                    embedding_api_key  = excluded.embedding_api_key,
                    embedding_model    = excluded.embedding_model,
                    updated_at         = excluded.updated_at
                """,
                (
                    user_id,
                    merged["decision_api_url"],
                    merged["decision_api_key"],
                    merged["decision_model"],
                    merged["llm_base_url"],
                    merged["llm_api_key"],
                    merged["llm_model"],
                    merged["embedding_base_url"],
                    merged["embedding_api_key"],
                    merged["embedding_model"],
                    now,
                ),
            )
        return cls.get_public_view(user_id)

    @classmethod
    def delete_user_data(cls, user_id: str) -> int:
        if cls._db_path is None:
            return 0
        with cls._conn() as conn:
            cur = conn.execute(
                "DELETE FROM user_ai_settings WHERE user_id = ?",
                (user_id,),
            )
            return cur.rowcount
