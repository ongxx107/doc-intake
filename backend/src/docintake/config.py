"""Runtime configuration, read from the environment (and a local .env file)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

Effort = Literal["low", "medium", "high", "xhigh", "max"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://docintake:docintake@localhost:5544/docintake"
    data_dir: Path = Path("data")
    max_upload_mb: int = 25
    cors_origins: list[str] = ["http://localhost:5173"]
    ingest_workers: int = 2

    # --- Language model -----------------------------------------------------
    llm_model: str = "claude-opus-5-6"
    # Extraction runs once per chunk; a cheaper model here cuts ingestion cost.
    extraction_model: str = ""
    answer_effort: Effort = "medium"
    extraction_effort: Effort = "low"
    extraction_concurrency: int = 4
    # Set to false to run without any model calls even when a key is present.
    llm_enabled: bool = True

    # --- Embeddings ---------------------------------------------------------
    # The vector width is fixed by the database schema (see models.EMBEDDING_DIM).
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # --- Chunking -----------------------------------------------------------
    # Sized so a chunk fits the embedding model's 512-token window.
    chunk_target_chars: int = 1500
    chunk_max_chars: int = 2200

    # --- Retrieval ----------------------------------------------------------
    search_candidates: int = 40
    answer_sources: int = 8

    @property
    def upload_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def resolved_extraction_model(self) -> str:
        return self.extraction_model or self.llm_model

    @property
    def has_llm_credentials(self) -> bool:
        return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"))


@lru_cache
def get_settings() -> Settings:
    return Settings()
