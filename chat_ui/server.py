"""Adds the chat page and a password-free demo login to the Task D API.

The demo login lives here and not in Task D, so the API on its own never has it.
"""
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from task_d_api.app import ApiError
from task_d_api.auth import create_token
from task_d_api.config import ApiSettings

STATIC = Path(__file__).parent / "static"
FILES = {"index.html": "text/html", "app.js": "text/javascript", "inside.js": "text/javascript",
         "style.css": "text/css"}
DEMO_USERS = {
    "CUS-0045": "Customer with one upcoming booking",
    "CUS-0003": "Customer with two upcoming bookings",
    "staff-dhaka": "Support agent, Dhaka area",
    "ops-lead": "Operations lead, approves requests",
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                               "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}


class LoginRequest(BaseModel):
    user_id: str


def add_chat(app: FastAPI, settings: ApiSettings) -> FastAPI:
    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/chat/index.html")

    @app.get("/chat/{name}", include_in_schema=False)
    def page(name: str, request: Request):
        if name not in FILES:  # a fixed list, so no path can escape the folder
            raise ApiError(404, "not_found", "No such page.")
        return FileResponse(STATIC / name, media_type=FILES[name], headers=SECURITY_HEADERS)

    @app.get("/demo/users", include_in_schema=False)
    def demo_users() -> list[dict]:
        return [{"user_id": k, "label": v} for k, v in DEMO_USERS.items()]

    @app.post("/demo/login", include_in_schema=False)
    def demo_login(body: LoginRequest) -> dict:
        if body.user_id not in DEMO_USERS:
            raise ApiError(403, "forbidden", "Not a demo user.")
        return {"token": create_token(body.user_id, settings)}
    return app
