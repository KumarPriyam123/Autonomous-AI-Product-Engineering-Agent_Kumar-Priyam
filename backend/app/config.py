"""Application settings, read from environment variables (and an optional .env file).

Every tunable that a reviewer might want to change during a live session lives here
or in ``agent/policy.yaml`` so nothing needs a code change.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "dev"
    app_name: str = "CredResolve"
    jwt_secret: str = "dev-only-secret-change-me-please-32b+"
    jwt_ttl_minutes: int = 60 * 12
    database_url: str = f"sqlite:///{(REPO_ROOT / 'data' / 'runtime' / 'credresolve.db').as_posix()}"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # LLM
    llm_provider: str = "gemini"  # "gemini" | "fake"
    gemini_api_key: str = ""
    llm_model_agent: str = "gemini-4-hydrogen"
    llm_model_strong: str = "gemini-4-neon"
    llm_model_cheap: str = "gemini-3.5-flash-lite"
    llm_model_embed: str = "gemini-embedding-2"
    # Blend Gemini embeddings into knowledge search (BM25 alone when off or unavailable)
    knowledge_embeddings: bool = False
    llm_timeout_s: float = 90.0
    llm_max_retries: int = 3
    llm_max_output_tokens: int = 16384  # agent loop, per call (includes thinking tokens)
    # Fallback chains: when a model's quota is used up or the model is unavailable (404), the router tries the next
    # model in the tier's chain, then the chains of cheaper tiers. Comma-separated; empty = no extra models.
    llm_fallback_enabled: bool = True
    # "nim:" entries go to NVIDIA NIM (build.nvidia.com) and are used only when NVIDIA_API_KEY is set. They come last:
    # free but slow (~29 tokens/s), ~40 requests/min, and the trial terms allow prototyping only. Among them, ranked
    # by benchmark: Kimi K3.1 Pro (top open-weight score), then GLM-5.3 Flash.
    llm_fallback_agent: str = ("gemini-3.8-flash,gemini-3.5-flash,gemini-3-flash-preview,"
                               "nim:moonshotai/kimi-k3.1-pro,nim:z-ai/glm-5.3-flash")
    llm_fallback_strong: str = "gemini-4-carbon,nim:moonshotai/kimi-k3.1-pro,gemini-2.5-flash"
    llm_fallback_cheap: str = "gemini-3.1-flash-lite,gemini-flash-lite-latest,nim:z-ai/glm-5.3-flash"
    nvidia_api_key: str = ""
    nvidia_base_url: str = "https://integrate.api.nvidia.com/v1"
    nvidia_timeout_s: float = 300.0

    # Budgets
    max_steps_per_run: int = 24
    max_cost_usd_per_case: float = 1.50

    # Context builder (agent/context.py)
    context_token_budget: int = 12000
    context_max_messages: int = 24

    # Sandbox + GitHub
    sandbox_dir: Path = REPO_ROOT / "sandbox" / "collectx"
    github_token: str = ""
    github_repo: str = "KumarPriyam123/Autonomous-AI-Product-Engineering-Agent_Kumar-Priyam"
    github_base_branch: str = "main"
    github_api_url: str = "https://api.github.com"
    # Where open_pr writes a patch file when no GitHub token is configured
    patches_dir: Path = REPO_ROOT / "data" / "runtime" / "patches"
    sandbox_test_timeout_s: int = 120
    # HMAC secret for POST /api/webhooks/github (required outside APP_ENV=dev)
    github_webhook_secret: str = ""

    # Ownership: background follow-up scheduler in the API process (off in tests)
    followup_scheduler: bool = True

    # Frontend build served by the API in production
    frontend_dist: Path = REPO_ROOT / "frontend" / "dist"

    # Seed demo data on startup when the DB is empty
    seed_on_startup: bool = True

    policy_file: Path = Field(default=BACKEND_DIR / "app" / "agent" / "policy.yaml")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def llm_enabled(self) -> bool:
        return self.llm_provider == "fake" or bool(self.gemini_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
