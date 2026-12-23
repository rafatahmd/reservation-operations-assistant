"""The HTTP API. Business rules live in Tasks A, B and C: this file only handles HTTP."""
import logging
import re
import time
import uuid
from typing import Annotated

from fastapi import Depends, FastAPI, Path, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.exceptions import HTTPException

from task_b_agent.booking_service import ALL_CITIES, AccessDenied
from task_b_agent.models import AgentReply, Approval, Principal
from task_b_agent.store import RequestConflict
from task_b_agent.tools import CallContext, ToolError
from task_b_agent.workflow import Assistant
from task_c_anomaly.detector import AnomalyResult

from .auth import InvalidToken, read_token
from .config import ApiSettings
from .observability import Metrics, log_request
from .schemas import (AnomalyList, ApprovalResponse, BookingResponse, CancellationRequest, ChangeRequest,
                      DecisionRequest, ErrorResponse, Event, Health, MessageRequest, MetricsResponse,
                      ProposalResponse, ReviewResponse)
from .streaming import stream_reply

log = logging.getLogger(__name__)
REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{8,64}")
BookingId = Annotated[str, Path(pattern=r"^BK-\d{6}$")]


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        self.status, self.code, self.message, self.extra = status, code, message, extra


def create_app(settings: ApiSettings, assistant: Assistant, anomalies: list[AnomalyResult],
               trace: bool = False) -> FastAPI:
    """trace adds the inner workings to the chat stream. Only the local demo UI turns it on."""
    app = FastAPI(title="Reservation Operations API", version="1.0.0",
                  description="Mock system. Nothing here can cancel, refund or change a booking.",
                  responses={code: {"model": ErrorResponse} for code in (401, 403, 409, 422, 503)})
    metrics = Metrics()
    anomaly_by_id = {a.booking_id: a for a in anomalies}

    # ---- request ID, logging, errors ----
    def error(request: Request, status: int, code: str, message: str, **extra) -> JSONResponse:
        headers = {401: {"WWW-Authenticate": "Bearer"}, 503: {"Retry-After": "5"}}.get(status)
        body = {"code": code, "message": message, "request_id": request.state.request_id, **extra}
        return JSONResponse({"error": body}, status, headers)

    @app.middleware("http")
    async def track(request: Request, call_next):
        supplied = request.headers.get("X-Request-ID", "")
        request.state.request_id = supplied if REQUEST_ID.fullmatch(supplied) else uuid.uuid4().hex
        request.state.user = None
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            # The type only: an exception message could contain customer data.
            log.error("unhandled_error request_id=%s type=%s", request.state.request_id, type(exc).__name__)
            response = error(request, 500, "internal_error", "Something went wrong. Please try again later.")
        ms = round((time.perf_counter() - started) * 1000, 1)
        # The route pattern, not the URL, so booking IDs stay out of the logs.
        route = f"{request.method} {getattr(request.scope.get('route'), 'path', 'unmatched')}"
        metrics.record(route, response.status_code, ms)
        log_request(request_id=request.state.request_id, route=route, status=response.status_code,
                    ms=ms, user=request.state.user)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @app.exception_handler(ApiError)
    async def on_api_error(request, exc):
        return error(request, exc.status, exc.code, exc.message, **exc.extra)

    @app.exception_handler(AccessDenied)
    async def on_denied(request, exc):
        return error(request, 403, "forbidden", "You don't have access to this.")

    @app.exception_handler(RequestConflict)
    async def on_conflict(request, exc):
        return error(request, 409, "conflict", str(exc))

    @app.exception_handler(RequestValidationError)
    async def on_invalid(request, exc):
        # Name the fields, but never echo the values back.
        fields = sorted({".".join(map(str, e["loc"])) for e in exc.errors()})
        return error(request, 422, "invalid_request", "Some fields are missing or invalid.", fields=fields)

    @app.exception_handler(HTTPException)
    async def on_http(request, exc):
        return error(request, exc.status_code, "http_error", str(exc.detail))

    # ---- who is calling ----
    def current_user(request: Request, credentials: Annotated[
            HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]) -> Principal:
        try:
            if credentials is None:
                raise InvalidToken
            principal = assistant.service.get_principal(read_token(credentials.credentials, settings))
        except (InvalidToken, AccessDenied):
            raise ApiError(401, "unauthenticated", "A valid bearer token is required.") from None
        request.state.user = principal.user_id
        return principal

    User = Annotated[Principal, Depends(current_user)]

    def staff_user(user: User) -> Principal:
        if user.role == "customer":
            raise AccessDenied
        return user

    def approver_user(user: User) -> Principal:
        if user.role != "approver":
            raise AccessDenied
        return user

    Staff = Annotated[Principal, Depends(staff_user)]
    Approver = Annotated[Principal, Depends(approver_user)]

    # ---- helpers ----
    def no_access(user: Principal, reason: str) -> ApiError:
        # Only staff who can see every booking may learn that one doesn't exist.
        if reason == "not_found" and user.cities >= ALL_CITIES:
            return ApiError(404, "not_found", "No booking with this reference.")
        return ApiError(403, "forbidden", "You don't have access to this booking.")

    def call_tool(name: str, booking_id: str, user: Principal, request: Request):
        ctx = CallContext(user, f"API-{request.state.request_id}", request.state.request_id)
        try:
            return assistant.tools.run(name, {"booking_id": booking_id}, ctx)
        except ToolError as exc:
            if exc.code == "no_access":
                raise no_access(user, exc.internal_reason) from None
            raise ApiError(503, "unavailable", "The booking service is temporarily unavailable.") from None

    def require_pending(reply: AgentReply) -> AgentReply:
        """Turn a workflow result into the right HTTP status."""
        if reply.status == "pending_approval":
            return reply
        if reply.status == "failed":
            raise ApiError(503, "unavailable", "Temporarily unavailable. Send the same request again with "
                           "the same idempotency_key to continue it.", workflow_id=reply.workflow_id)
        raise ApiError(409, "not_possible", reply.message, workflow_id=reply.workflow_id)

    def approval_view(a: Approval) -> ApprovalResponse:
        return ApprovalResponse(**a.model_dump(include=set(ApprovalResponse.model_fields)),
                                customer_request=a.payload.customer_request, estimate=a.payload.estimate)

    # ---- the supplied API contract ----
    @app.get("/health", tags=["system"])
    def health() -> Health:
        return Health()

    @app.get("/bookings/{booking_id}", tags=["bookings"], responses={404: {"model": ErrorResponse}})
    def get_booking(booking_id: BookingId, user: User, request: Request) -> BookingResponse:
        found = call_tool("search_booking", booking_id, user, request).bookings[0]
        status = call_tool("get_booking_status", booking_id, user, request)
        return BookingResponse(**found.model_dump(), booking_status=status.booking_status,
                               payment_status=status.payment_status)

    @app.post("/bookings/{booking_id}/cancellation-review", status_code=202, tags=["bookings"])
    def cancellation_review(booking_id: BookingId, body: CancellationRequest, user: User,
                            request: Request) -> ReviewResponse:
        """Ask a human to review a cancellation. Never cancels or refunds."""
        call_tool("search_booking", booking_id, user, request)
        reply = require_pending(assistant.submit(
            user, booking_id, "cancel", body.reason or "", request_id=body.idempotency_key,
            correlation_id=request.state.request_id))
        return ReviewResponse(**reply.model_dump(exclude={"status"}))

    @app.post("/bookings/{booking_id}/change-proposal", status_code=201, tags=["bookings"])
    def change_proposal(booking_id: BookingId, body: ChangeRequest, user: User,
                        request: Request) -> ProposalResponse:
        """Propose a change for a human to review. Never changes the booking."""
        call_tool("search_booking", booking_id, user, request)
        if body.new_pickup_at:
            if body.new_pickup_at <= assistant.now:
                raise ApiError(422, "invalid_request", "The new pickup time must be in the future.",
                               fields=["body.new_pickup_at"])
            kind, value = "pickup_time", body.new_pickup_at.isoformat()
        else:
            kind, value = "pickup_address", body.new_pickup_address
        reply = require_pending(assistant.submit(
            user, booking_id, "change", f"New {kind}: {value}\nReason: {body.reason}", change_type=kind,
            request_id=body.idempotency_key, correlation_id=request.state.request_id))
        return ProposalResponse(proposal_id=reply.approval_id, **reply.model_dump(exclude={"status"}))

    @app.get("/bookings/{booking_id}/events", tags=["bookings"])
    def booking_events(booking_id: BookingId, user: User, request: Request) -> list[Event]:
        """Staff see everything. Customers see only their own requests, without staff names."""
        call_tool("search_booking", booking_id, user, request)
        rows = assistant.store.audit_events_for_booking(booking_id)
        if user.role == "customer":
            rows = [{**r, "actor": r["actor"] if r["actor"] == user.user_id else "staff"}
                    for r in rows if r["workflow_user"] == user.user_id]
        return [Event(**r) for r in rows]

    # ---- assistant ----
    @app.post("/assistant/messages", tags=["assistant"])
    def send_message(body: MessageRequest, user: User, request: Request) -> AgentReply:
        """Returns 200 whenever the assistant replied. Read `status` for the outcome."""
        return assistant.handle(user, body.message, workflow_id=body.workflow_id,
                                request_id=body.idempotency_key, correlation_id=request.state.request_id)

    @app.post("/assistant/messages/stream", tags=["assistant"], response_class=StreamingResponse)
    def stream_message(body: MessageRequest, user: User, request: Request) -> StreamingResponse:
        """The same as /assistant/messages, as server-sent events: step, delta, then done or error."""
        def work(on_event):
            on_event("trace", {"stage": "signed_in", "user": user.user_id, "role": user.role})
            return assistant.handle(user, body.message, workflow_id=body.workflow_id, on_event=on_event,
                                    request_id=body.idempotency_key, correlation_id=request.state.request_id)
        return StreamingResponse(stream_reply(work, request.state.request_id, trace=trace),
                                 media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/assistant/workflows/{workflow_id}", tags=["assistant"])
    def get_workflow(workflow_id: str, user: User) -> AgentReply:
        return assistant.get(user, workflow_id)

    @app.post("/assistant/workflows/{workflow_id}/resume", tags=["assistant"])
    def resume_workflow(workflow_id: str, user: User, request: Request) -> AgentReply:
        return assistant.resume(user, workflow_id, request.state.request_id)

    # ---- human approval ----
    @app.get("/approvals", tags=["approvals"])
    def list_approvals(user: Approver) -> list[ApprovalResponse]:
        return [approval_view(a) for a in assistant.list_approvals(user)]

    @app.post("/approvals/{approval_id}/decision", tags=["approvals"])
    def decide(approval_id: str, body: DecisionRequest, user: Approver, request: Request) -> ApprovalResponse:
        """Records the decision only. Operations staff carry it out elsewhere."""
        return approval_view(assistant.decide(user, approval_id, body.decision == "approve", body.note,
                                              request.state.request_id))

    # ---- staff tools ----
    @app.get("/bookings/{booking_id}/anomaly", tags=["staff"])
    def booking_anomaly(booking_id: BookingId, user: Staff, request: Request) -> AnomalyResult:
        call_tool("search_booking", booking_id, user, request)
        return anomaly_by_id[booking_id]

    @app.get("/anomalies", tags=["staff"])
    def list_anomalies(user: Staff, limit: Annotated[int, Query(ge=1, le=100)] = 20) -> AnomalyList:
        """The most unusual bookings within the caller's cities."""
        flagged = (a for a in anomalies if a.level != "normal")
        visible = [a for a in flagged if assistant.service.fetch(a.booking_id)["pickup_city"] in user.cities]
        return AnomalyList(results=visible[:limit])

    @app.get("/metrics", tags=["system"])
    def get_metrics(user: Approver) -> MetricsResponse:
        calls = assistant.store.llm_usage()
        tokens_in, tokens_out = (sum(c[k] for c in calls) for k in ("input_tokens", "output_tokens"))
        cost = (tokens_in * settings.input_price + tokens_out * settings.output_price) / 1_000_000
        return MetricsResponse(routes=metrics.summary(), llm={
            "calls": len(calls), "input_tokens": tokens_in, "output_tokens": tokens_out,
            "estimated_cost_usd": round(cost, 4)})

    return app


def build_app(trace: bool = False) -> FastAPI:
    """The real app, for `uvicorn --factory task_d_api.app:build_app`."""
    from task_b_agent.config import Settings as AgentSettings
    from task_c_anomaly.data import load_bookings
    from task_c_anomaly.detector import AnomalyDetector

    for name in ("task_d_api.request", "task_b_agent.audit"):
        logger = logging.getLogger(name)
        logger.setLevel(logging.INFO)
        if not logger.handlers:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
            logger.propagate = False
    settings = ApiSettings()  # first, so a missing secret fails fast
    bookings = load_bookings()
    return create_app(settings, Assistant.from_settings(AgentSettings()),
                      AnomalyDetector.fit(bookings).score(bookings), trace)
