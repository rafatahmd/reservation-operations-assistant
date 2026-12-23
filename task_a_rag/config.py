"""Settings, read from environment variables or the project's .env file."""
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RAG_", env_file=ROOT / ".env", extra="ignore")

    policy_dir: Path = ROOT / "candidate-pack" / "policies"
    index_dir: Path = ROOT / ".data" / "task_a_index"
    model_cache_dir: Path = ROOT / ".data" / "models"

    embedding_model: str = "BAAI/bge-small-en-v1.5"
    max_chunk_chars: int = Field(default=600, ge=100)
    top_k: int = Field(default=5, ge=1, le=20)
    # Best passage must reach this cosine similarity, or we abstain.
    # Chosen on the "dev" split only: see evaluation/ and README.
    min_similarity: float = Field(default=0.67, ge=0, le=1)

    generator: Literal["extractive", "claude"] = "extractive"
    claude_model: str = "claude-opus-5-6"
    claude_timeout_s: float = Field(default=45.0, gt=0)
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
