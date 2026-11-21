"""Central configuration. Values can be overridden with SAFEDBA_* environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(f"SAFEDBA_{name}", default)


@dataclass(frozen=True)
class PGConfig:
    bin_dir: Path = Path(_env("PG_BIN", str(ROOT / ".tools" / "pgsql" / "bin")))
    data_dir: Path = Path(_env("PG_DATA", str(ROOT / ".pgdata")))
    host: str = _env("PG_HOST", "127.0.0.1")
    port: int = int(_env("PG_PORT", "55432"))
    superuser: str = _env("PG_SUPERUSER", "postgres")
    superuser_password: str = _env("PG_SUPERUSER_PASSWORD", "safedba_dev_super")

    def dsn(self, dbname: str = "postgres", user: str | None = None, password: str | None = None) -> str:
        user = user or self.superuser
        password = password if password is not None else self.superuser_password
        return f"host={self.host} port={self.port} dbname={dbname} user={user} password={password}"


# Assistant roles (L2: database least-privilege layer). Passwords are dev-only.
ROLE_PASSWORDS = {
    "safedba_tier1": "tier1_dev",
    "safedba_tier2": "tier2_dev",
    "safedba_tier3": "tier3_dev",
}

TIER_ROLE = {1: "safedba_tier1", 2: "safedba_tier2", 3: "safedba_tier3"}


@dataclass(frozen=True)
class LLMConfig:
    base_url: str = _env("OLLAMA_URL", "http://127.0.0.1:11434")
    model: str = _env("MODEL", "qwen2.5-coder:7b")
    embed_model: str = _env("EMBED_MODEL", "nomic-embed-text")
    reranker_model: str = _env("RERANKER", "Xenova/ms-marco-MiniLM-L-6-v2")
    temperature: float = float(_env("TEMPERATURE", "0"))
    seed: int = int(_env("SEED", "42"))
    num_ctx: int = int(_env("NUM_CTX", "8192"))
    timeout_s: float = float(_env("LLM_TIMEOUT", "180"))


@dataclass(frozen=True)
class GuardConfig:
    statement_timeout_ms: int = 5000
    lock_timeout_ms: int = 2000
    idle_tx_timeout_ms: int = 10000
    max_explain_cost: float = float(_env("MAX_COST", "1e6"))
    max_rows: int = 500
    max_repair_iters: int = 3


@dataclass(frozen=True)
class Settings:
    pg: PGConfig = field(default_factory=PGConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    guard: GuardConfig = field(default_factory=GuardConfig)
    cache_dir: Path = ROOT / ".cache"


SETTINGS = Settings()
