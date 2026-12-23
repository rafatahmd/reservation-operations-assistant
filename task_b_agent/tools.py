"""The business tools, and one place that runs them safely.

Every call goes through ToolBox.run: validate input -> run with a timeout ->
validate output -> audit. Read-only tools get one retry; writes never do.
"""
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel, ValidationError

from .booking_service import (AccessDenied, BookingNotFound, BookingService, ServiceError, is_upcoming)
from .config import Settings
from .models import (ApprovalInput, ApprovalOutput, Booking, BookingSummary, PolicyInput, PolicyOutput,
                     Principal, RefundEstimate, RefundInput, SearchInput, SearchOutput, StatusInput,
                     StatusOutput)
from .refund import calculate_refund
from .store import Store


class ToolError(Exception):
    """code is one of: invalid_input, no_access, refused, timeout, unavailable, malformed."""

    def __init__(self, code: str, internal_reason: str = ""):
        super().__init__(code)
        self.code, self.internal_reason = code, internal_reason

    @property
    def transient(self) -> bool:
        return self.code in ("timeout", "unavailable", "malformed")


class PolicyProvider(Protocol):
    def lookup(self, question: str) -> dict: ...


class RagPolicyProvider:
    """The only link to Task A."""

    def __init__(self, pipeline):
        self._pipeline = pipeline

    def lookup(self, question: str) -> dict:
        answer = self._pipeline.ask(question)
        if answer.status == "unavailable":
            raise ServiceError("policy answers unavailable")
        found = {"status": answer.status, "answer": answer.answer, "sources": [
            {"source": c.source, "version": c.version, "paragraph": c.paragraph, "quote": c.quote}
            for c in answer.citations]}
        if answer.usage.input_tokens:
            found["usage"] = {"model": answer.generator.removeprefix("claude:"),
                              **answer.usage.model_dump()}
        found["trace"] = {"passages": answer.retrieved, "cutoff": answer.min_similarity,
                          "generator": answer.generator, "result": answer.status,
                          "note": answer.limitation, "ms": answer.latency_ms}
        return found


@dataclass(frozen=True)
class CallContext:
    principal: Principal
    workflow_id: str
    correlation_id: str
    # Told what happens as it happens. Gets ("step", ...) for progress a user may see,
    # and ("trace", ...) for the inner workings, which only the demo UI shows.
    on_event: Callable[[str, dict], None] | None = None

    def emit(self, name: str, **data) -> None:
        if self.on_event:
            self.on_event(name, data)


@dataclass(frozen=True)
class Tool:
    run: Callable[[CallContext, Any], Any]
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    timeout_s: float
    retry_once: bool = True  # only for read-only tools


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 1)


def _run_with_timeout(fn: Callable[[], Any], timeout_s: float) -> Any:
    """Run fn in a daemon thread, so a hung call can't block the caller or shutdown."""
    box: dict[str, Any] = {}

    def target():
        try:
            box["value"] = fn()
        except BaseException as exc:  # handed to the caller below
            box["error"] = exc

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout_s)
    if thread.is_alive():
        raise ToolError("timeout")
    if "error" in box:
        raise box["error"]
    return box["value"]


class ToolBox:
    def __init__(self, service: BookingService, policies: PolicyProvider, store: Store, settings: Settings):
        self._service, self._policies, self._store = service, policies, store
        self._now = settings.now
        t = settings.tool_timeout_s
        self.tools = {
            "search_booking": Tool(self._search, SearchInput, SearchOutput, t),
            "get_booking_status": Tool(self._status, StatusInput, StatusOutput, t),
            "get_booking_policy": Tool(self._policy, PolicyInput, PolicyOutput, settings.policy_timeout_s,
                                       retry_once=False),  # Task A already retries its model call once
            "calculate_refund": Tool(self._refund, RefundInput, RefundEstimate, t),
            "request_human_approval": Tool(self._approval, ApprovalInput, ApprovalOutput, t, retry_once=False),
        }

    def run(self, name: str, args: dict, ctx: CallContext) -> BaseModel:
        tool = self.tools[name]
        try:
            parsed = tool.input_model.model_validate(args)
        except ValidationError as exc:
            self._audit(ctx, name, "invalid_input", 0, 0.0)
            raise ToolError("invalid_input") from exc

        attempts = 2 if tool.retry_once else 1
        ctx.emit("step", tool=name, state="started")
        for attempt in range(1, attempts + 1):
            started = time.perf_counter()
            try:
                output = self._call(tool, parsed, ctx)
            except ToolError as exc:
                self._audit(ctx, name, exc.code, attempt, started, exc.internal_reason)
                # Never the internal reason: it would reveal whether someone else's booking exists.
                ctx.emit("trace", stage="tool", tool=name, outcome=exc.code, attempt=attempt, ms=_ms(started))
                if not exc.transient or attempt == attempts:
                    ctx.emit("step", tool=name, state="failed")
                    raise
                ctx.emit("step", tool=name, state="retrying")
            else:
                self._audit(ctx, name, "ok", attempt, started)
                ctx.emit("trace", stage="tool", tool=name, outcome="ok", attempt=attempt, ms=_ms(started),
                         input=parsed.model_dump(mode="json"), output=output.model_dump(mode="json"))
                ctx.emit("step", tool=name, state="done")
                return output
        raise AssertionError("unreachable")

    def _call(self, tool: Tool, parsed: BaseModel, ctx: CallContext) -> BaseModel:
        try:
            raw = _run_with_timeout(lambda: tool.run(ctx, parsed), tool.timeout_s)
            return tool.output_model.model_validate(raw)
        except ValidationError as exc:
            raise ToolError("malformed") from exc
        except (ServiceError, OSError, sqlite3.Error) as exc:
            raise ToolError("unavailable") from exc

    def _audit(self, ctx, tool, outcome, attempt, started, reason="") -> None:
        ms = _ms(started) if started else 0
        detail = {"tool": tool, "outcome": outcome, "attempt": attempt, "ms": ms}
        if reason:
            detail["reason"] = reason
        self._store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "tool_call", **detail)

    # ---- tool bodies ----
    def _authorized_booking(self, ctx: CallContext, booking_id: str) -> Booking:
        """Every booking read goes through here. "Missing" and "not yours" look the same outside."""
        try:
            booking = Booking.model_validate(self._service.fetch(booking_id))
        except BookingNotFound:
            raise ToolError("no_access", "not_found") from None
        if booking.booking_id != booking_id:
            raise ToolError("malformed", "wrong_booking_returned")
        if not self._service.can_access(ctx.principal, booking):
            raise ToolError("no_access", "forbidden")
        return booking

    def _search(self, ctx, args: SearchInput):
        if args.booking_id:
            found = [self._authorized_booking(ctx, args.booking_id)]
        elif ctx.principal.role == "customer":
            own = map(Booking.model_validate, self._service.fetch_for_customer(ctx.principal.user_id))
            found = sorted((b for b in own if is_upcoming(b, self._now)), key=lambda b: b.pickup_at)
        else:
            raise ToolError("invalid_input", "staff_must_give_a_reference")
        wanted = BookingSummary.model_fields.keys()
        return {"bookings": [b.model_dump(include=set(wanted)) for b in found]}

    def _status(self, ctx, args: StatusInput):
        b = self._authorized_booking(ctx, args.booking_id)
        return {"booking_id": b.booking_id, "booking_status": b.booking_status,
                "payment_status": b.payment_status, "pickup_at": b.pickup_at,
                "pickup_passed": b.pickup_at <= self._now}

    def _policy(self, ctx, args: PolicyInput):
        found = self._policies.lookup(args.question)
        if trace := found.pop("trace", None):
            ctx.emit("trace", stage="policy_search", **trace)
        if usage := found.pop("usage", None):
            self._store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "llm_usage",
                              component="policy_answer", **usage)
        return found

    def _refund(self, ctx, args: RefundInput):
        # The fare is read again here, never taken from the message or the saved state.
        booking = self._authorized_booking(ctx, args.booking_id)
        return calculate_refund(booking, args.policy_version, self._now).model_dump()

    def _approval(self, ctx, args: ApprovalInput):
        booking = self._authorized_booking(ctx, args.booking_id)
        if not is_upcoming(booking, self._now):
            raise ToolError("refused", "booking_not_upcoming")
        approval_id, existed = self._store.create_approval(ctx.workflow_id, ctx.principal.user_id, args)
        return {"approval_id": approval_id, "status": "pending_approval", "already_existed": existed}
