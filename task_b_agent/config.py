"""Settings, read from environment variables or the project's .env file."""
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGENT_", env_file=ROOT / ".env", extra="ignore")

    data_dir: Path = ROOT / "candidate-pack" / "data"
    db_path: Path = ROOT / ".data" / "task_b.sqlite3"
    # The supplied bookings are historical, so the mock system runs on a fixed clock.
    now: AwareDatetime = datetime.fromisoformat("2026-10-01T09:00:00+00:00")

    tool_timeout_s: float = Field(default=5.0, gt=0)
    # Policy answers may call an LLM, so they get longer.
    policy_timeout_s: float = Field(default=100.0, gt=0)
    # A workflow still "running" after this long is treated as crashed and can be resumed.
    lease_s: float = Field(default=300.0, gt=0)

    planner: Literal["rules", "claude"] = "rules"
    claude_model: str = "claude-opus-5-6"
    claude_timeout_s: float = Field(default=20.0, gt=0)
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
