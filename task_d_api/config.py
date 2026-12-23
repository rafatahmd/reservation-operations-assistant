"""Settings, read from environment variables or the project's .env file."""
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="API_", env_file=ROOT / ".env", extra="ignore")

    # Required, with no default: the server won't start with a missing or weak secret.
    token_secret: SecretStr = Field(min_length=32)
    token_minutes: int = Field(default=60, ge=1, le=1440)

    # USD per million tokens, for the cost estimate (Claude Opus 5.6 list price).
    input_price: float = Field(default=4.0, ge=0)
    output_price: float = Field(default=20.0, ge=0)
