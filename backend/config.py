"""Application settings loaded from environment variables and .env."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")


def _get_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _get_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass
class Settings:
    project_root: Path = PROJECT_ROOT
    canonical_facts_path: Path = PROJECT_ROOT / "data" / "canonical_facts.yaml"
    chunks_path: Path = PROJECT_ROOT / "data" / "processed" / "chunks.jsonl"
    pages_path: Path = PROJECT_ROOT / "data" / "processed" / "pages.jsonl"
    vectors_path: Path = PROJECT_ROOT / "data" / "processed" / "vectors.npz"
    faiss_index_dir: Path = PROJECT_ROOT / "data" / "processed" / "faiss_index"
    index_stats_path: Path = PROJECT_ROOT / "data" / "processed" / "index_stats.json"
    widget_dir: Path = PROJECT_ROOT / "widget"

    llm_provider: str = field(default_factory=lambda: os.getenv("LLM_PROVIDER", "auto").strip().lower())
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", "").strip())
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip())
    gemini_embed_model: str = field(default_factory=lambda: os.getenv("GEMINI_EMBED_MODEL", "text-embedding-004").strip())

    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", "").strip())
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip())
    openai_embed_model: str = field(default_factory=lambda: os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small").strip())

    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", "").strip())
    anthropic_model: str = field(default_factory=lambda: os.getenv("ANTHROPIC_MODEL", "claude-sonnet-4-20250514").strip())

    host: str = field(default_factory=lambda: os.getenv("HOST", "127.0.0.1").strip())
    port: int = field(default_factory=lambda: _get_int("PORT", 8000))
    allowed_origins: str = field(default_factory=lambda: os.getenv("ALLOWED_ORIGINS", "*").strip())

    retrieval_top_k: int = field(default_factory=lambda: _get_int("RETRIEVAL_TOP_K", 6))
    min_bm25_score: float = field(default_factory=lambda: _get_float("MIN_BM25_SCORE", 2.2))
    min_vector_score: float = field(default_factory=lambda: _get_float("MIN_VECTOR_SCORE", 0.35))

    max_message_chars: int = field(default_factory=lambda: _get_int("MAX_MESSAGE_CHARS", 600))
    max_requests_per_minute: int = field(default_factory=lambda: _get_int("MAX_REQUESTS_PER_MINUTE", 25))
    max_jailbreak_strikes: int = field(default_factory=lambda: _get_int("MAX_JAILBREAK_STRIKES", 3))
    session_history_turns: int = field(default_factory=lambda: _get_int("SESSION_HISTORY_TURNS", 6))
    response_mode: str = field(default_factory=lambda: os.getenv("RESPONSE_MODE", "buffered").strip().lower())

    # Process-local canary string embedded ONLY inside system prompt boundary to catch leaks in Layer 5.
    canary_token: str = field(default_factory=lambda: f"PT-CANARY-{secrets.token_hex(6).upper()}")

    def resolve_provider(self) -> str:
        if self.llm_provider in ("gemini", "openai", "anthropic", "extractive"):
            if self.llm_provider == "gemini" and not self.gemini_api_key:
                return "extractive"
            if self.llm_provider == "openai" and not self.openai_api_key:
                return "extractive"
            if self.llm_provider == "anthropic" and not self.anthropic_api_key:
                return "extractive"
            return self.llm_provider
        # auto mode
        if self.gemini_api_key:
            return "gemini"
        if self.openai_api_key:
            return "openai"
        if self.anthropic_api_key:
            return "anthropic"
        return "extractive"
