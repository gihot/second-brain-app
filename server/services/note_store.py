"""
NoteStore — Multi-user SQLite persistence layer (FTS5 full-text + vector storage).

Designed behind a clean store interface so the backend can start zero-ops on
SQLite (Railway persistent volume) and later swap to PostgreSQL + pgvector
without changing any router or client contract.

Human-friendly v2 taxonomy:
  - note_type: note | reminder | idea | question | person
  - folder:    inbox | projects | life | knowledge | friends | archive
  - collection: free topic/project slug (optional)
  - tags:      list[str]

Backward-compatible v1 aliases (`para`, `hall`, `wing`, `thought_type`,
`file_path`, `created`, `modified`) are included on every returned note dict
and accepted on writes so existing clients keep working seamlessly until
upgraded.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from services.db import connect_db
from services.frontmatter import parse_frontmatter

# ── Taxonomy mappings (v2 <-> v1 compat) ──────────────────────────────────────

VALID_FOLDERS = frozenset({"inbox", "projects", "life", "knowledge", "friends", "archive"})
VALID_NOTE_TYPES = frozenset({"note", "reminder", "idea", "question", "person"})
VALID_STATUSES = frozenset({"inbox", "processed", "archived"})

_PARA_TO_FOLDER = {
    "00-Inbox": "inbox",
    "01-Projects": "projects",
    "02-Areas": "life",
    "03-Resources": "knowledge",
    "04-Archive": "archive",
}

_FOLDER_TO_PARA = {
    "inbox": "00-Inbox",
    "projects": "01-Projects",
    "life": "02-Areas",
    "knowledge": "03-Resources",
    "friends": "02-Areas",
    "archive": "04-Archive",
}

_NOTE_TYPE_TO_THOUGHT_TYPE = {
    "note": "standard",
    "reminder": "reminder",
    "idea": "idea",
    "question": "question",
    "person": "standard",
}

_NOTE_TYPE_TO_HALL = {
    "note": "discovery",
    "reminder": "event",
    "idea": "discovery",
    "question": "unclassified",
    "person": "fact",
}

_STOPWORDS = frozenset({
    "der", "die", "das", "und", "ist", "war", "ein", "eine", "einen",
    "mit", "den", "dem", "des", "was", "wie", "wer", "wo", "ich", "du",
    "es", "sie", "er", "auf", "für", "von", "im", "in", "zu", "zum",
    "zur", "noch", "nochmal", "mal", "dass", "oder", "aber", "nicht",
    "the", "and", "for", "with", "this", "that",
})


def normalize_collection(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    slug = re.sub(r"[^a-z0-9äöüß]+", "-", raw.strip().lower()).strip("-")
    return slug or None


def normalize_folder(folder: Optional[str] = None, para: Optional[str] = None) -> str:
    if folder and folder in VALID_FOLDERS:
        return folder
    if para and para in _PARA_TO_FOLDER:
        return _PARA_TO_FOLDER[para]
    if folder and folder in _PARA_TO_FOLDER:
        return _PARA_TO_FOLDER[folder]
    return "inbox"


def normalize_note_type(
    note_type: Optional[str] = None,
    thought_type: Optional[str] = None,
    hall: Optional[str] = None,
) -> str:
    if note_type and note_type in VALID_NOTE_TYPES:
        return note_type
    if thought_type == "reminder":
        return "reminder"
    if thought_type == "idea":
        return "idea"
    if thought_type == "question":
        return "question"
    if hall == "event":
        return "reminder"
    return "note"


def status_for_folder(folder: str, explicit_status: Optional[str] = None) -> str:
    if explicit_status in VALID_STATUSES:
        return explicit_status
    if folder == "inbox":
        return "inbox"
    if folder == "archive":
        return "archived"
    return "processed"


def _parse_tags(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return []
        try:
            loaded = json.loads(s)
            if isinstance(loaded, list):
                return [str(t).strip() for t in loaded if str(t).strip()]
        except ValueError:
            pass
        return [
            t.strip().strip("\"'")
            for t in s.strip("[]").split(",")
            if t.strip().strip("\"'")
        ]
    return []


def _virtual_path(folder: str, note_id: str) -> str:
    para = _FOLDER_TO_PARA.get(folder, "00-Inbox")
    return f"{para}/{note_id}.md"


def _row_to_dict(row: sqlite3.Row) -> dict:
    tags = _parse_tags(row["tags_json"])
    folder = row["folder"]
    note_type = row["note_type"]
    collection = row["collection"] or ""
    para = _FOLDER_TO_PARA.get(folder, "00-Inbox")
    hall = _NOTE_TYPE_TO_HALL.get(note_type, "unclassified")
    thought_type = _NOTE_TYPE_TO_THOUGHT_TYPE.get(note_type, "standard")
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "tags": tags,
        # v2 fields
        "note_type": note_type,
        "folder": folder,
        "collection": collection,
        "status": row["status"],
        "remind_at": row["remind_at"],
        "source": row["source"],
        "created_at": row["created_at"],
        "modified_at": row["modified_at"],
        # v1 compatibility aliases
        "file_path": _virtual_path(folder, row["id"]),
        "para": para,
        "hall": hall,
        "wing": collection,
        "thought_type": thought_type,
        "created": row["created_at"],
        "modified": row["modified_at"],
    }


class NoteStore:
    """SQLite-backed multi-user store for notes, FTS5 search, embeddings, and identity."""

    _db_path: Optional[Path] = None

    @classmethod
    def init(cls, db_path: Path) -> None:
        cls._db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        with cls._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    user_id      TEXT NOT NULL,
                    id           TEXT NOT NULL,
                    title        TEXT NOT NULL,
                    content      TEXT NOT NULL DEFAULT '',
                    tags_json    TEXT NOT NULL DEFAULT '[]',
                    note_type    TEXT NOT NULL DEFAULT 'note',
                    folder       TEXT NOT NULL DEFAULT 'inbox',
                    collection   TEXT,
                    status       TEXT NOT NULL DEFAULT 'inbox',
                    remind_at    TEXT,
                    source       TEXT NOT NULL DEFAULT 'capture',
                    created_at   TEXT NOT NULL,
                    modified_at  TEXT NOT NULL,
                    PRIMARY KEY (user_id, id)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_user_mod "
                "ON notes(user_id, modified_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_user_folder "
                "ON notes(user_id, folder)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_notes_user_collection "
                "ON notes(user_id, collection)"
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
                    user_id UNINDEXED,
                    note_id UNINDEXED,
                    title,
                    content,
                    tags,
                    collection,
                    tokenize='unicode61'
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS note_embeddings (
                    user_id      TEXT NOT NULL,
                    note_id      TEXT NOT NULL,
                    model        TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    vector_blob  BLOB NOT NULL,
                    PRIMARY KEY (user_id, note_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_identities (
                    user_id    TEXT PRIMARY KEY,
                    content    TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                )
                """
            )

    @classmethod
    def _conn(cls):
        return connect_db(cls._db_path, "NoteStore")

    # ── Internal FTS sync ─────────────────────────────────────────────────────

    @staticmethod
    def _upsert_fts(
        conn: sqlite3.Connection,
        user_id: str,
        note_id: str,
        title: str,
        content: str,
        tags: list[str],
        collection: Optional[str],
    ) -> None:
        conn.execute(
            "DELETE FROM notes_fts WHERE user_id = ? AND note_id = ?",
            (user_id, note_id),
        )
        conn.execute(
            """
            INSERT INTO notes_fts (user_id, note_id, title, content, tags, collection)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, note_id, title, content, " ".join(tags), collection or ""),
        )

    @classmethod
    def _resolve_id(cls, conn: sqlite3.Connection, user_id: str, ref: str) -> Optional[str]:
        """Resolve either a direct note_id or a virtual/legacy `folder/id.md` path."""
        cleaned = (ref or "").strip()
        if not cleaned:
            return None
        row = conn.execute(
            "SELECT id FROM notes WHERE user_id = ? AND id = ?",
            (user_id, cleaned),
        ).fetchone()
        if row:
            return row["id"]
        # Virtual path: "<para>/<id>.md"
        stem = cleaned.replace("\\", "/").split("/")[-1]
        if stem.endswith(".md"):
            stem = stem[:-3]
        row = conn.execute(
            "SELECT id FROM notes WHERE user_id = ? AND id = ?",
            (user_id, stem),
        ).fetchone()
        return row["id"] if row else None

    # ── CRUD ──────────────────────────────────────────────────────────────────

    @classmethod
    def create_note(
        cls,
        user_id: str,
        *,
        note_id: str,
        title: str,
        content: str,
        tags: list[str] | None = None,
        folder: Optional[str] = None,
        para: Optional[str] = None,
        note_type: Optional[str] = None,
        thought_type: Optional[str] = None,
        hall: Optional[str] = None,
        collection: Optional[str] = None,
        wing: Optional[str] = None,
        remind_at: Optional[str] = None,
        status: Optional[str] = None,
        source: str = "capture",
        created_at: Optional[str] = None,
        modified_at: Optional[str] = None,
    ) -> dict:
        norm_folder = normalize_folder(folder=folder, para=para)
        norm_type = normalize_note_type(
            note_type=note_type, thought_type=thought_type, hall=hall
        )
        norm_collection = normalize_collection(collection if collection is not None else wing)
        norm_tags = _parse_tags(tags)
        norm_status = status_for_folder(norm_folder, status)
        now = datetime.now(timezone.utc).isoformat()
        created = created_at or now
        modified = modified_at or now

        with cls._conn() as conn:
            existing = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ?",
                (user_id, note_id),
            ).fetchone()
            if existing is not None:
                return _row_to_dict(existing)

            conn.execute(
                """
                INSERT INTO notes (
                    user_id, id, title, content, tags_json, note_type, folder,
                    collection, status, remind_at, source, created_at, modified_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    note_id,
                    title.strip() or "Unbenannt",
                    content,
                    json.dumps(norm_tags, ensure_ascii=False),
                    norm_type,
                    norm_folder,
                    norm_collection,
                    norm_status,
                    remind_at or None,
                    source,
                    created,
                    modified,
                ),
            )
            cls._upsert_fts(
                conn, user_id, note_id, title, content, norm_tags, norm_collection
            )
            row = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ?",
                (user_id, note_id),
            ).fetchone()
            return _row_to_dict(row)

    @classmethod
    def get_note(cls, user_id: str, note_ref: str) -> Optional[dict]:
        with cls._conn() as conn:
            nid = cls._resolve_id(conn, user_id, note_ref)
            if not nid:
                return None
            row = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ?",
                (user_id, nid),
            ).fetchone()
            return _row_to_dict(row) if row else None

    @classmethod
    def list_notes(
        cls,
        user_id: str,
        *,
        limit: int = 500,
        folder: Optional[str] = None,
        collection: Optional[str] = None,
        note_type: Optional[str] = None,
    ) -> list[dict]:
        clauses = ["user_id = ?"]
        params: list = [user_id]
        if folder:
            clauses.append("folder = ?")
            params.append(normalize_folder(folder=folder))
        if collection:
            clauses.append("collection = ?")
            params.append(normalize_collection(collection))
        if note_type:
            clauses.append("note_type = ?")
            params.append(normalize_note_type(note_type=note_type))
        params.append(limit)
        sql = (
            f"SELECT * FROM notes WHERE {' AND '.join(clauses)} "
            "ORDER BY modified_at DESC LIMIT ?"
        )
        with cls._conn() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [_row_to_dict(r) for r in rows]

    @classmethod
    def get_inbox_notes(cls, user_id: str) -> list[dict]:
        return cls.list_notes(user_id, folder="inbox", limit=500)

    @classmethod
    def update_note(
        cls,
        user_id: str,
        note_ref: str,
        *,
        title: Optional[str] = None,
        content: Optional[str] = None,
        tags: Optional[list[str]] = None,
        status: Optional[str] = None,
        folder: Optional[str] = None,
        para: Optional[str] = None,
        note_type: Optional[str] = None,
        thought_type: Optional[str] = None,
        hall: Optional[str] = None,
        collection: Optional[str] = None,
        wing: Optional[str] = None,
        remind_at: Optional[str] = None,
    ) -> dict:
        with cls._conn() as conn:
            nid = cls._resolve_id(conn, user_id, note_ref)
            if not nid:
                raise FileNotFoundError(f"Note not found: {note_ref}")
            row = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ?",
                (user_id, nid),
            ).fetchone()
            if row is None:
                raise FileNotFoundError(f"Note not found: {note_ref}")

            new_title = title.strip() if title is not None and title.strip() else row["title"]
            new_content = content if content is not None else row["content"]
            new_tags = _parse_tags(tags) if tags is not None else _parse_tags(row["tags_json"])

            if folder is not None or para is not None:
                new_folder = normalize_folder(folder=folder, para=para)
            else:
                new_folder = row["folder"]

            if status is not None and status in VALID_STATUSES:
                new_status = status
            elif folder is not None or para is not None:
                new_status = status_for_folder(new_folder)
            else:
                new_status = row["status"]

            if note_type is not None or thought_type is not None or hall is not None:
                new_type = normalize_note_type(
                    note_type=note_type, thought_type=thought_type, hall=hall
                )
            else:
                new_type = row["note_type"]

            raw_col = collection if collection is not None else wing
            if raw_col is not None:
                new_collection = normalize_collection(raw_col)
            else:
                new_collection = row["collection"]

            if remind_at is not None:
                new_remind = remind_at.strip() or None
            else:
                new_remind = row["remind_at"]

            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                UPDATE notes
                SET title = ?, content = ?, tags_json = ?, note_type = ?,
                    folder = ?, collection = ?, status = ?, remind_at = ?,
                    modified_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (
                    new_title,
                    new_content,
                    json.dumps(new_tags, ensure_ascii=False),
                    new_type,
                    new_folder,
                    new_collection,
                    new_status,
                    new_remind,
                    now,
                    user_id,
                    nid,
                ),
            )
            cls._upsert_fts(
                conn, user_id, nid, new_title, new_content, new_tags, new_collection
            )
            updated = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND id = ?",
                (user_id, nid),
            ).fetchone()
            return _row_to_dict(updated)

    @classmethod
    def move_note(
        cls,
        user_id: str,
        note_ref: str,
        new_folder_or_para: str,
        new_status: Optional[str] = None,
    ) -> dict:
        target_folder = normalize_folder(folder=new_folder_or_para, para=new_folder_or_para)
        return cls.update_note(
            user_id,
            note_ref,
            folder=target_folder,
            status=status_for_folder(target_folder, new_status),
        )

    @classmethod
    def delete_note(cls, user_id: str, note_ref: str) -> str:
        with cls._conn() as conn:
            nid = cls._resolve_id(conn, user_id, note_ref)
            if not nid:
                raise FileNotFoundError(f"Note not found: {note_ref}")
            conn.execute(
                "DELETE FROM notes WHERE user_id = ? AND id = ?",
                (user_id, nid),
            )
            conn.execute(
                "DELETE FROM notes_fts WHERE user_id = ? AND note_id = ?",
                (user_id, nid),
            )
            conn.execute(
                "DELETE FROM note_embeddings WHERE user_id = ? AND note_id = ?",
                (user_id, nid),
            )
            return nid

    # ── Collections (Wings) & Status ──────────────────────────────────────────

    @classmethod
    def get_collections(cls, user_id: str) -> list[dict]:
        with cls._conn() as conn:
            rows = conn.execute(
                """
                SELECT collection, COUNT(*) AS n
                FROM notes
                WHERE user_id = ? AND collection IS NOT NULL AND collection != ''
                GROUP BY collection
                ORDER BY collection ASC
                """,
                (user_id,),
            ).fetchall()
        return [
            {
                "collection": r["collection"],
                "wing": r["collection"],
                "display": r["collection"].replace("-", " ").title(),
                "count": int(r["n"]),
            }
            for r in rows
        ]

    @classmethod
    def rename_collection(cls, user_id: str, old_name: str, new_name: str) -> tuple[int, str]:
        old_slug = normalize_collection(old_name) or old_name.strip()
        new_slug = normalize_collection(new_name)
        now = datetime.now(timezone.utc).isoformat()
        with cls._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? AND collection = ?",
                (user_id, old_slug),
            ).fetchall()
            if not rows:
                return 0, new_slug or ""
            conn.execute(
                """
                UPDATE notes
                SET collection = ?, modified_at = ?
                WHERE user_id = ? AND collection = ?
                """,
                (new_slug, now, user_id, old_slug),
            )
            for r in rows:
                cls._upsert_fts(
                    conn,
                    user_id,
                    r["id"],
                    r["title"],
                    r["content"],
                    _parse_tags(r["tags_json"]),
                    new_slug,
                )
            return len(rows), new_slug or ""

    @classmethod
    def get_status(cls, user_id: str) -> dict:
        with cls._conn() as conn:
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM notes WHERE user_id = ?",
                (user_id,),
            ).fetchone()["n"]
            inbox_count = conn.execute(
                "SELECT COUNT(*) AS n FROM notes WHERE user_id = ? AND folder = 'inbox'",
                (user_id,),
            ).fetchone()["n"]
        return {
            "total_notes": int(total),
            "inbox_count": int(inbox_count),
            "last_sync": datetime.now(timezone.utc).isoformat(),
        }

    # ── FTS5 Full-Text Search ─────────────────────────────────────────────────

    @classmethod
    def search(cls, user_id: str, query: str, limit: int = 20) -> list[dict]:
        raw = [t for t in re.split(r"[^\w]+", query.lower()) if t]
        tokens = [t for t in raw if len(t) >= 2 and t not in _STOPWORDS]
        if not tokens:
            tokens = raw
        if not tokens:
            return []

        # Prefix-OR FTS5 query finds partial/inflected German terms cleanly.
        fts_expr = " OR ".join(f'"{t}"*' for t in dict.fromkeys(tokens))
        with cls._conn() as conn:
            try:
                rows = conn.execute(
                    """
                    SELECT n.*, bm25(notes_fts, 3.0, 1.0, 2.0, 1.5) AS rank
                    FROM notes_fts f
                    JOIN notes n
                      ON n.user_id = f.user_id AND n.id = f.note_id
                    WHERE f.user_id = ? AND notes_fts MATCH ?
                    ORDER BY rank ASC
                    LIMIT ?
                    """,
                    (user_id, fts_expr, limit),
                ).fetchall()
            except sqlite3.OperationalError:
                rows = []

            if not rows:
                # Fallback substring match (covers symbols/short tokens FTS5 skips).
                like_pat = f"%{tokens[0]}%"
                rows = conn.execute(
                    """
                    SELECT * FROM notes
                    WHERE user_id = ?
                      AND (lower(title) LIKE ? OR lower(content) LIKE ? OR lower(tags_json) LIKE ?)
                    ORDER BY modified_at DESC
                    LIMIT ?
                    """,
                    (user_id, like_pat, like_pat, like_pat, limit),
                ).fetchall()

        results = []
        for r in rows:
            d = _row_to_dict(r)
            d["excerpt"] = _excerpt(d["content"] or d["title"], tokens[0])
            results.append(d)
        return results

    # ── Embeddings Storage ────────────────────────────────────────────────────

    @classmethod
    def get_embedding_meta(cls, user_id: str, note_id: str, model: str) -> Optional[str]:
        with cls._conn() as conn:
            row = conn.execute(
                """
                SELECT content_hash FROM note_embeddings
                WHERE user_id = ? AND note_id = ? AND model = ?
                """,
                (user_id, note_id, model),
            ).fetchone()
            return row["content_hash"] if row else None

    @classmethod
    def upsert_embedding(
        cls,
        user_id: str,
        note_id: str,
        model: str,
        content_hash: str,
        vector_blob: bytes,
    ) -> None:
        with cls._conn() as conn:
            conn.execute(
                """
                INSERT INTO note_embeddings (user_id, note_id, model, content_hash, vector_blob)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, note_id) DO UPDATE SET
                    model = excluded.model,
                    content_hash = excluded.content_hash,
                    vector_blob = excluded.vector_blob
                """,
                (user_id, note_id, model, content_hash, vector_blob),
            )

    @classmethod
    def delete_embedding(cls, user_id: str, note_id: str) -> None:
        with cls._conn() as conn:
            conn.execute(
                "DELETE FROM note_embeddings WHERE user_id = ? AND note_id = ?",
                (user_id, note_id),
            )

    @classmethod
    def list_embeddings(cls, user_id: str, model: str) -> list[sqlite3.Row]:
        with cls._conn() as conn:
            return conn.execute(
                """
                SELECT e.note_id, e.content_hash, e.vector_blob,
                       n.title, n.folder
                FROM note_embeddings e
                JOIN notes n ON n.user_id = e.user_id AND n.id = e.note_id
                WHERE e.user_id = ? AND e.model = ?
                """,
                (user_id, model),
            ).fetchall()

    @classmethod
    def get_embedding_vector(cls, user_id: str, note_id: str, model: str) -> Optional[bytes]:
        with cls._conn() as conn:
            row = conn.execute(
                """
                SELECT vector_blob FROM note_embeddings
                WHERE user_id = ? AND note_id = ? AND model = ?
                """,
                (user_id, note_id, model),
            ).fetchone()
            return row["vector_blob"] if row else None

    # ── Identity Storage ──────────────────────────────────────────────────────

    @classmethod
    def get_identity(cls, user_id: str) -> str:
        with cls._conn() as conn:
            row = conn.execute(
                "SELECT content FROM user_identities WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            return row["content"] if row else ""

    @classmethod
    def set_identity(cls, user_id: str, content: str) -> str:
        cleaned = (content or "").strip()[:800]
        now = datetime.now(timezone.utc).isoformat()
        with cls._conn() as conn:
            conn.execute(
                """
                INSERT INTO user_identities (user_id, content, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    content = excluded.content,
                    updated_at = excluded.updated_at
                """,
                (user_id, cleaned, now),
            )
        return cleaned

    # ── Legacy Markdown Vault One-Time Import ─────────────────────────────────

    @classmethod
    def import_markdown_dir(cls, user_id: str, vault_dir: Path) -> int:
        """Idempotently import existing v1 Markdown vault notes into SQLite."""
        if not vault_dir.exists() or not vault_dir.is_dir():
            return 0
        imported = 0
        for path in vault_dir.rglob("*.md"):
            if ".git" in path.parts or path.is_symlink():
                continue
            if path.name.lower() == "identity.md":
                if not cls.get_identity(user_id):
                    try:
                        cls.set_identity(user_id, path.read_text(encoding="utf-8"))
                    except Exception:
                        pass
                continue
            meta = parse_frontmatter(path, vault_dir)
            if not meta:
                continue
            note_id = meta.get("id") or path.stem
            if cls.get_note(user_id, note_id) is not None:
                continue
            cls.create_note(
                user_id,
                note_id=note_id,
                title=meta.get("title") or path.stem,
                content=meta.get("content") or "",
                tags=_parse_tags(meta.get("tags")),
                para=meta.get("para"),
                thought_type=meta.get("thought_type"),
                hall=meta.get("hall"),
                wing=meta.get("wing"),
                remind_at=meta.get("remind_at"),
                status=meta.get("status"),
                source=meta.get("source") or "import",
                created_at=meta.get("created") or meta.get("created_at"),
                modified_at=meta.get("modified") or meta.get("modified_at"),
            )
            imported += 1
        return imported

    # ── User Cleanup ──────────────────────────────────────────────────────────

    @classmethod
    def delete_user_data(cls, user_id: str) -> int:
        if cls._db_path is None:
            return 0
        with cls._conn() as conn:
            cur = conn.execute("DELETE FROM notes WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM notes_fts WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM note_embeddings WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM user_identities WHERE user_id = ?", (user_id,))
            return cur.rowcount


def _excerpt(text: str, query: str, radius: int = 80) -> str:
    lower = text.lower()
    idx = lower.find(query.lower())
    if idx == -1:
        return text[: radius * 2]
    start = max(0, idx - radius)
    end = min(len(text), idx + len(query) + radius)
    return ("..." if start > 0 else "") + text[start:end] + ("..." if end < len(text) else "")
