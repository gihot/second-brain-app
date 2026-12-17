"""
Environment-based configuration (Hybrid-BYOM + NVIDIA Nemotron 3.5 Decision 8B).
All secrets come from environment variables — never hardcoded.
"""
import os
from functools import lru_cache


class Settings:
    # JWT
    jwt_secret: str = os.environ.get("JWT_SECRET", "change-me-in-production")
    jwt_algorithm: str = "HS256"
    jwt_ttl_days: int = int(os.environ.get("JWT_TTL_DAYS", "30"))

    # Persistent data root — auth.db lives here on Railway persistent volume.
    data_root: str = os.environ.get("DATA_ROOT", "/tmp/second-brain-data")

    # ── Decision Model Slot (NVIDIA Nemotron 3.5 Decision 8B) ────────────────
    decision_api_url: str = os.environ.get(
        "DECISION_API_URL", "https://integrate.api.nvidia.com/v1/systemone"
    )
    decision_api_key: str = os.environ.get(
        "DECISION_API_KEY", os.environ.get("NVIDIA_API_KEY", "")
    )
    decision_model: str = os.environ.get(
        "DECISION_MODEL", "nvidia/nemotron-3.5-decision-8b"
    )

    # ── Text Generation LLM Slot (OpenAI-compatible BYOM) ────────────────────
    # Works with OpenRouter, NVIDIA NIM, Ollama, LM Studio, Groq, OpenAI, Bonsai.
    llm_base_url: str = os.environ.get(
        "LLM_BASE_URL", "https://openrouter.ai/api/v1"
    )
    llm_api_key: str = os.environ.get(
        "LLM_API_KEY",
        os.environ.get("OPENROUTER_API_KEY", os.environ.get("OPENAI_API_KEY", "")),
    )
    llm_model: str = os.environ.get("LLM_MODEL", "qwen/qwen3-8b")

    # ── Semantic Search Embeddings Slot (OpenAI-compatible BYOM) ─────────────
    openai_api_key: str = os.environ.get("OPENAI_API_KEY", "")
    embedding_base_url: str = os.environ.get("EMBEDDING_BASE_URL", "")
    embedding_model: str = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")

    @property
    def embedding_api_key(self) -> str:
        return os.environ.get("EMBEDDING_API_KEY", "") or self.openai_api_key

    # Bootstrap user (created once when users table is empty)
    bootstrap_email: str = os.environ.get("BOOTSTRAP_EMAIL", "")
    bootstrap_password: str = os.environ.get("BOOTSTRAP_PASSWORD", "")

    # Whether POST /auth/signup is open without an invite code
    signup_enabled: bool = os.environ.get("SIGNUP_ENABLED", "false").lower() in (
        "1",
        "true",
        "yes",
    )


@lru_cache
def get_settings() -> Settings:
    return Settings()
