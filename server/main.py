"""
Second Brain Backend — FastAPI + SQLite NoteStore (FTS5 + Embeddings).
"""
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from config import get_settings
from rate_limit import limiter
from routers import (
    agent,
    ai_settings,
    auth,
    capture,
    discovery,
    inbox,
    resurfacing,
    search,
    vault,
)
from services.ai_settings_service import AISettingsService
from services.index_service import IndexService
from services.invite_service import InviteService
from services.note_store import NoteStore
from services.paused_pairs_service import PausedPairsService
from services.resurfacing_service import ResurfacingService
from services.user_service import UserService


def purge_due_user_data(data_root: Path) -> int:
    """Hard-delete users whose 30-day pending deletion grace period has expired."""
    due = UserService.get_due_deletions()
    for uid in due:
        for fn in (
            lambda: NoteStore.delete_user_data(uid),
            lambda: AISettingsService.delete_user_data(uid),
            lambda: PausedPairsService.delete_user_data(uid),
            lambda: ResurfacingService.delete_user_data(uid),
            lambda: InviteService.delete_user_data(uid),
        ):
            try:
                fn()
            except Exception as e:
                print(f"purge step failed for {uid}: {e}")
        try:
            IndexService.forget_user(uid)
        except Exception as e:
            print(f"index cache eviction failed for {uid}: {e}")
        try:
            UserService.hard_delete(uid)
            print(f"hard-deleted user {uid}")
        except Exception as e:
            print(f"hard delete failed for {uid}: {e}")
    return len(due)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    data_root = Path(settings.data_root)
    db_path = data_root / "auth.db"

    UserService.init(db_path)
    NoteStore.init(db_path)
    AISettingsService.init(db_path)
    PausedPairsService.init(db_path)
    ResurfacingService.init(db_path)
    InviteService.init(db_path)

    try:
        n = purge_due_user_data(data_root)
        if n:
            print(f"startup: hard-deleted {n} expired user(s)")
    except Exception as e:
        print(f"startup hard-delete sweep failed: {e}")

    if (
        UserService.count() == 0
        and settings.bootstrap_email
        and settings.bootstrap_password
    ):
        try:
            uid = UserService.create(
                settings.bootstrap_email, settings.bootstrap_password
            )
            print(f"Bootstrap user created: {settings.bootstrap_email} ({uid})")

            # One-time idempotent import of any legacy v1 Markdown vault on disk.
            for legacy_dir in (
                data_root / "users" / uid / "vault",
                data_root / "vault",
            ):
                if legacy_dir.exists():
                    imported = NoteStore.import_markdown_dir(uid, legacy_dir)
                    if imported:
                        print(f"Imported {imported} legacy notes from {legacy_dir}")
        except Exception as e:
            print(f"Bootstrap failed: {e}")

    yield


app = FastAPI(
    title="Second Brain API",
    version="2.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://gihot.github.io",
    ],
    allow_origin_regex=r"^http://localhost(:\d+)?$",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router, prefix="/auth", tags=["auth"])
app.include_router(capture.router, prefix="/capture", tags=["capture"])
app.include_router(search.router, prefix="/search", tags=["search"])
app.include_router(inbox.router, prefix="/inbox", tags=["inbox"])
app.include_router(vault.router, prefix="/vault", tags=["vault"])
app.include_router(agent.router, prefix="/agent", tags=["agent"])
app.include_router(discovery.router, prefix="/discovery", tags=["discovery"])
app.include_router(resurfacing.router, prefix="/resurfacing", tags=["resurfacing"])
app.include_router(ai_settings.router, prefix="/settings/ai", tags=["ai-settings"])


@app.get("/health")
async def health():
    return {"status": "ok", "version": "2.0.0"}
