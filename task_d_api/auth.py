"""Bearer tokens. A stand-in for a real identity provider."""
from datetime import datetime, timedelta, timezone

import jwt

from .config import ApiSettings

AUDIENCE = "reservation-assistant"


class InvalidToken(Exception):
    pass


def create_token(user_id: str, settings: ApiSettings, minutes: int | None = None) -> str:
    now = datetime.now(timezone.utc)
    # The role is deliberately left out: the server looks it up on every request.
    claims = {"sub": user_id, "aud": AUDIENCE, "iat": now,
              "exp": now + timedelta(minutes=settings.token_minutes if minutes is None else minutes)}
    return jwt.encode(claims, settings.token_secret.get_secret_value(), algorithm="HS256")


def read_token(token: str, settings: ApiSettings) -> str:
    try:
        claims = jwt.decode(token, settings.token_secret.get_secret_value(), algorithms=["HS256"],
                            audience=AUDIENCE, options={"require": ["sub", "exp", "aud"]})
    except jwt.PyJWTError as exc:
        raise InvalidToken from exc
    return claims["sub"]
