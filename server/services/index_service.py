"""
IndexService — SQLite-backed embedding index for semantic search & related notes.

Vectors live in `NoteStore`'s `note_embeddings` table as compact float32 blobs,
tagged with `model` so switching embedding models (e.g. OpenAI -> local/BYOM)
never mixes vector dimensions or crashes numpy.

Graceful degradation: without an embedding API key (or on any API error), every
method is a no-op and search falls back cleanly to SQLite FTS5 keyword search.
"""
from __future__ import annotations

import hashlib
from typing import Optional

import numpy as np

from services.ai_settings_service import AISettingsService
from services.note_store import NoteStore, _virtual_path

_MAX_EMBED_CHARS = 24000


def _cosine_scores(qvec: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    return matrix @ qvec / (np.linalg.norm(matrix, axis=1) * np.linalg.norm(qvec) + 1e-9)


class IndexService:
    """Per-user semantic index backed by NoteStore's SQLite `note_embeddings` table."""

    _instances: dict[str, "IndexService"] = {}

    def __init__(self, user_id: str):
        self._user_id = user_id
        self._cfg = AISettingsService.resolve(user_id)
        self._model = self._cfg.embedding_model
        self.enabled = self._cfg.embedding_enabled
        self._client = None  # lazy OpenAI-compatible client

    @classmethod
    def forget_user(cls, user_id: str) -> None:
        cls._instances.pop(user_id, None)

    @classmethod
    def for_user(cls, user_id: str) -> "IndexService":
        inst = cls._instances.get(user_id)
        if inst is None:
            inst = cls(user_id)
            cls._instances[user_id] = inst
        return inst

    # ── Embedding client (OpenAI-compatible / BYOM-ready) ─────────────────────

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI

            kwargs = {"api_key": self._cfg.embedding_api_key or "local-no-key"}
            if self._cfg.embedding_base_url:
                kwargs["base_url"] = self._cfg.embedding_base_url
            self._client = OpenAI(**kwargs)
        return self._client

    def _embed(self, texts: list[str], source: str = "unknown") -> list[list[float]]:
        if not self.enabled or not texts:
            return []
        try:
            client = self._get_client()
            out: list[list[float]] = []
            for i in range(0, len(texts), 100):
                batch = [t[:_MAX_EMBED_CHARS] for t in texts[i : i + 100]]
                resp = client.embeddings.create(model=self._model, input=batch)
                out.extend(d.embedding for d in resp.data)
            return out
        except Exception as e:
            print(f"Embedding API failed ({source}): {e}")
            return []

    @staticmethod
    def _hash(title: str, content: str, tags) -> str:
        if isinstance(tags, (list, tuple)):
            tags_str = ", ".join(str(t) for t in tags)
        else:
            tags_str = str(tags or "")
        payload = f"{title}\n{content}\n{tags_str}"
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    # ── Mutation hooks ────────────────────────────────────────────────────────

    def index_note(self, meta: Optional[dict]) -> None:
        """Embed (or re-embed) a single note into SQLite. No-op when disabled."""
        if not self.enabled or not meta:
            return
        note_id = meta.get("id")
        if not note_id:
            return
        title = meta.get("title", "")
        content = meta.get("content", "")
        tags = meta.get("tags", [])
        h = self._hash(title, content, tags)

        if NoteStore.get_embedding_meta(self._user_id, note_id, self._model) == h:
            return

        vectors = self._embed([f"{title}\n{content}"], source="index_note")
        if not vectors:
            return
        blob = np.asarray(vectors[0], dtype=np.float32).tobytes()
        NoteStore.upsert_embedding(self._user_id, note_id, self._model, h, blob)

    def remove_note(self, note_ref: str) -> None:
        """Remove embedding for a note by id or legacy path."""
        if not self.enabled:
            return
        note_id = note_ref.replace("\\", "/").split("/")[-1]
        if note_id.endswith(".md"):
            note_id = note_id[:-3]
        NoteStore.delete_embedding(self._user_id, note_id)

    def reconcile(self, notes: list[dict]) -> bool:
        """Embed any new/changed notes in batch. Returns True if all succeeded."""
        if not self.enabled:
            return True
        pending: list[tuple[str, dict, str]] = []
        for meta in notes:
            note_id = meta.get("id")
            if not note_id:
                continue
            h = self._hash(meta.get("title", ""), meta.get("content", ""), meta.get("tags", []))
            if NoteStore.get_embedding_meta(self._user_id, note_id, self._model) == h:
                continue
            pending.append((note_id, meta, h))

        if not pending:
            return True

        texts = [f"{m.get('title', '')}\n{m.get('content', '')}" for _, m, _ in pending]
        vectors = self._embed(texts, source="reconcile")
        if not vectors or len(vectors) != len(pending):
            return False

        for (note_id, _meta, h), vec in zip(pending, vectors):
            blob = np.asarray(vec, dtype=np.float32).tobytes()
            NoteStore.upsert_embedding(self._user_id, note_id, self._model, h, blob)
        return True

    # ── Search & Nearest Neighbors ────────────────────────────────────────────

    def semantic_search_ids(self, query: str, limit: int) -> list[str]:
        """Return up to `limit` note_ids ranked by cosine similarity."""
        if not self.enabled:
            return []
        rows = NoteStore.list_embeddings(self._user_id, self._model)
        if not rows:
            return []
        qvecs = self._embed([query], source="search")
        if not qvecs:
            return []
        qvec = np.asarray(qvecs[0], dtype=np.float32)
        dim = qvec.shape[0]
        valid = []
        vecs = []
        for r in rows:
            v = np.frombuffer(r["vector_blob"], dtype=np.float32)
            if v.shape[0] == dim:
                valid.append(r["note_id"])
                vecs.append(v)
        if not vecs:
            return []
        sims = _cosine_scores(qvec, np.vstack(vecs))
        order = np.argsort(-sims)[:limit]
        return [valid[i] for i in order]

    def semantic_search(self, query: str, limit: int) -> list[str]:
        """Compatibility helper returning virtual file_paths for top-k note_ids."""
        ids = self.semantic_search_ids(query, limit)
        out: list[str] = []
        for nid in ids:
            note = NoteStore.get_note(self._user_id, nid)
            if note:
                out.append(note["file_path"])
        return out

    def related_notes(self, note_id: str, limit: int) -> list[dict]:
        """Nearest-neighbor lookup for a single note by cosine similarity."""
        if not self.enabled:
            return []
        target_blob = NoteStore.get_embedding_vector(self._user_id, note_id, self._model)
        if not target_blob:
            return []
        qvec = np.frombuffer(target_blob, dtype=np.float32)
        dim = qvec.shape[0]
        rows = NoteStore.list_embeddings(self._user_id, self._model)
        others = []
        vecs = []
        for r in rows:
            if r["note_id"] == note_id:
                continue
            v = np.frombuffer(r["vector_blob"], dtype=np.float32)
            if v.shape[0] == dim:
                others.append(r)
                vecs.append(v)
        if not others:
            return []
        sims = _cosine_scores(qvec, np.vstack(vecs))
        order = np.argsort(-sims)[:limit]
        return [
            {
                "note_id": others[i]["note_id"],
                "file_path": _virtual_path(others[i]["folder"], others[i]["note_id"]),
                "title": others[i]["title"],
                "similarity": float(sims[i]),
            }
            for i in order
        ]

    def hybrid_search(
        self, query: str, keyword_results: list[dict], limit: int
    ) -> list[dict]:
        """Combine semantic ranking with SQLite FTS5 keyword results."""
        if not self.enabled:
            kw = keyword_results[:limit]
            n = max(len(kw), 1)
            return [{**r, "score": 1.0 - i / n} for i, r in enumerate(kw)]

        sem_ids = self.semantic_search_ids(query, limit)
        kw_by_id = {r.get("id"): r for r in keyword_results if r.get("id")}

        scores: dict[str, float] = {}
        n = max(len(sem_ids), 1)
        for idx, nid in enumerate(sem_ids):
            scores[nid] = scores.get(nid, 0.0) + (1.0 - idx / n)
        for nid in kw_by_id:
            scores[nid] = scores.get(nid, 0.0) + 0.5

        ranked = sorted(scores.items(), key=lambda x: x[1], reverse=True)[:limit]
        max_score = ranked[0][1] if ranked else 1.0
        results: list[dict] = []
        for nid, score in ranked:
            normalized = score / max_score if max_score > 0 else 0.0
            if nid in kw_by_id:
                results.append({**kw_by_id[nid], "score": normalized})
            else:
                note = NoteStore.get_note(self._user_id, nid)
                if note:
                    results.append({**note, "score": normalized})
        return results
