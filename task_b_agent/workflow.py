"""The assistant workflow.

The planner picks an intent. Code then decides which tools run, in what order,
and when to stop. State is saved after every step so work can continue later.
"""
import hashlib
import re
import uuid
from collections.abc import Callable
from typing import Literal

from .booking_service import AccessDenied, BookingService
from .config import Settings
from .models import AgentReply, Approval, ChangeType, Principal, WorkflowState
from .planner import ClaudePlanner, Planner, RulesPlanner, find_booking_ids
from .store import RequestConflict, Store
from .tools import CallContext, PolicyProvider, RagPolicyProvider, ToolBox, ToolError

LOOKUP = ["search_booking", "get_booking_status"]
QUOTE = LOOKUP + ["get_booking_policy", "calculate_refund"]
STEPS = {
    "booking_info": LOOKUP,
    "refund_quote": QUOTE,
    "cancel": QUOTE + ["request_human_approval"],
    "change": LOOKUP + ["get_booking_policy", "request_human_approval"],
    "policy_question": ["get_booking_policy"],
}
POLICY_QUESTIONS = {
    "cancellation": "What refund or fee applies when a standard reservation is cancelled before pickup?",
    "pickup_time": "Can a pickup time change be requested before scheduled pickup?",
    "pickup_address": "Can the pickup address be changed before pickup?",
    "other": "What are the rules for changing a booking?",
}
CANCELLATION_POLICY = "02_cancellation_policy.md"
NO_ACCESS = "I can't find a booking with that reference that you have access to."
MAX_MESSAGE_CHARS = 1000
YES = re.compile(r"(?:yes|y|yes please|confirm|confirmed|go ahead|submit it)[.!]*", re.IGNORECASE)
NO = re.compile(r"(?:no|n|no thanks|stop|never ?mind)[.!]*", re.IGNORECASE)


class Assistant:
    def __init__(self, service: BookingService, policies: PolicyProvider, store: Store,
                 planner: Planner, settings: Settings):
        self.service, self.policies, self.store = service, policies, store
        self.planner, self._settings = planner, settings
        self.now = settings.now
        self.tools = ToolBox(service, policies, store, settings)

    @classmethod
    def from_settings(cls, settings: Settings) -> "Assistant":
        from task_a_rag.config import Settings as RagSettings
        from task_a_rag.pipeline import RagPipeline

        if settings.planner == "claude":
            key = settings.anthropic_api_key
            planner = ClaudePlanner(settings.claude_model, settings.claude_timeout_s,
                                    key.get_secret_value() if key else None)
        else:
            planner = RulesPlanner()
        return cls(BookingService(settings.data_dir),
                   RagPolicyProvider(RagPipeline.from_settings(RagSettings())),
                   Store(settings.db_path), planner, settings)

    # ---- public actions ----
    def handle(self, principal: Principal, message: str, *, request_id: str | None = None,
               workflow_id: str | None = None, correlation_id: str | None = None,
               on_event: Callable[[str, dict], None] | None = None) -> AgentReply:
        """Process a message. Repeating a request_id returns the first reply and does no new work."""
        message = message.strip()
        if not message or len(message) > MAX_MESSAGE_CHARS:
            raise ValueError(f"The message must be 1 to {MAX_MESSAGE_CHARS} characters")
        correlation_id = correlation_id or uuid.uuid4().hex

        def work():
            state = (self._claim(principal, workflow_id, "awaiting_input") if workflow_id
                     else self._new_state(principal, request_id))
            ctx = CallContext(principal, state.workflow_id, correlation_id, on_event)
            return self._understand(state, message, ctx) or self._run(state, ctx)
        return self._once(principal, request_id, f"{workflow_id}\n{message}", correlation_id, work, on_event)

    def submit(self, principal: Principal, booking_id: str, intent: Literal["cancel", "change"], text: str,
               *, request_id: str | None = None, change_type: ChangeType | None = None,
               correlation_id: str | None = None) -> AgentReply:
        """A request from a form or API call instead of a chat message.

        The caller stated exactly what they want, so there is nothing to interpret or confirm.
        """
        correlation_id = correlation_id or uuid.uuid4().hex

        def work():
            state = self._new_state(principal, request_id)
            state.intent, state.booking_id, state.change_type = intent, booking_id, change_type
            state.request_text, state.confirmed = text, True
            return self._run(state, CallContext(principal, state.workflow_id, correlation_id))
        return self._once(principal, request_id, f"{intent}\n{booking_id}\n{text}", correlation_id, work)

    def _new_state(self, principal: Principal, request_id: str | None) -> WorkflowState:
        new_id = f"WF-{uuid.uuid4().hex[:12]}"
        base = f"{principal.user_id}:{request_id}" if request_id else new_id
        state = WorkflowState(workflow_id=new_id, user_id=principal.user_id,
                              idempotency_base=hashlib.sha256(base.encode()).hexdigest()[:32])
        self.store.save(state)
        return state

    def _once(self, principal: Principal, request_id: str | None, content: str, correlation_id: str,
              work: Callable[[], AgentReply],
              on_event: Callable[[str, dict], None] | None = None) -> AgentReply:
        """Do the work once per request ID. A repeat gets the first reply, or continues a failed one."""
        if request_id is None:
            return work()
        earlier = self.store.begin_request(principal.user_id, request_id, content)
        if earlier:
            if on_event:
                on_event("trace", {"stage": "duplicate", "status": earlier.status})
            self.store.audit(correlation_id, earlier.workflow_id, principal.user_id, "duplicate_request")
            if earlier.status != "failed":
                return earlier
            now = self.get(principal, earlier.workflow_id)
            if now.status != "failed":
                return now
            return self.resume(principal, now.workflow_id, correlation_id, on_event)
        reply = None
        try:
            reply = work()
            return reply
        finally:
            self.store.finish_request(principal.user_id, request_id, reply)

    def resume(self, principal: Principal, workflow_id: str, correlation_id: str | None = None,
               on_event: Callable[[str, dict], None] | None = None) -> AgentReply:
        """Continue after a failure. Finished steps are not repeated."""
        state = self._claim(principal, workflow_id, "failed")
        ctx = CallContext(principal, workflow_id, correlation_id or uuid.uuid4().hex, on_event)
        self.store.audit(ctx.correlation_id, workflow_id, principal.user_id, "resumed",
                         completed_steps=list(state.results))
        if state.intent is None:
            return self._finish(state, ctx, "awaiting_input", "Please tell me again what you need.")
        return self._run(state, ctx)

    def get(self, principal: Principal, workflow_id: str) -> AgentReply:
        state = self._owned(principal, workflow_id)
        return state.reply or AgentReply(workflow_id=workflow_id, status=state.status, message="In progress.")

    def list_approvals(self, principal: Principal) -> list[Approval]:
        self._require_approver(principal)
        return [a for a in self.store.list_approvals() if self._in_scope(principal, a)]

    def decide(self, principal: Principal, approval_id: str, approve: bool, note: str = "",
               correlation_id: str | None = None) -> Approval:
        """Record a human decision. Nothing here can cancel or change a booking."""
        correlation_id = correlation_id or uuid.uuid4().hex
        approval = self.store.get_approval(approval_id)
        allowed = (principal.role == "approver" and approval is not None
                   and approval.requested_by != principal.user_id and self._in_scope(principal, approval))
        if not allowed:
            self.store.audit(correlation_id, approval.workflow_id if approval else None,
                             principal.user_id, "approval_denied", approval_id=approval_id)
            raise AccessDenied("You can't decide this request.")
        status = "approved" if approve else "rejected"
        if not self.store.decide_approval(approval_id, status, principal.user_id, note[:500]):
            raise RequestConflict("This request has already been decided.")
        self.store.audit(correlation_id, approval.workflow_id, principal.user_id, "approval_decided",
                         approval_id=approval_id, decision=status)
        text = (f"Your {approval.kind} request for {approval.booking_id} was approved. The operations "
                "team will carry it out; this assistant has not changed the booking." if approve else
                f"Your {approval.kind} request for {approval.booking_id} was not approved. "
                "The booking is unchanged.")
        for state in self.store.workflows_waiting_on(approval_id):
            state.status = "completed"
            state.reply = state.reply.model_copy(update={"status": "completed", "message": text})
            self.store.save(state)
        return self.store.get_approval(approval_id)

    # ---- access helpers ----
    def _owned(self, principal: Principal, workflow_id: str) -> WorkflowState:
        state = self.store.load(workflow_id)
        if state is None or state.user_id != principal.user_id:
            raise AccessDenied("Workflow not found.")
        return state

    def _claim(self, principal: Principal, workflow_id: str, expected: str) -> WorkflowState:
        self._owned(principal, workflow_id)
        if not self.store.claim(workflow_id, expected, self._settings.lease_s):
            raise RequestConflict(f"This conversation can't be continued: it is not {expected}.")
        return self._owned(principal, workflow_id)  # read again now that it is ours

    def _require_approver(self, principal: Principal) -> None:
        if principal.role != "approver":
            raise AccessDenied("Only approvers can do this.")

    def _in_scope(self, principal: Principal, approval: Approval) -> bool:
        return self.service.fetch(approval.booking_id)["pickup_city"] in principal.cities

    # ---- understanding the message ----
    def _understand(self, state: WorkflowState, message: str, ctx: CallContext) -> AgentReply | None:
        """Fill in what we know. Returns a reply if we must stop or ask something."""
        if state.awaiting_confirmation:
            # Decided by exact match in code. A model never decides that the user said yes.
            state.awaiting_confirmation = False
            answer = "yes" if YES.fullmatch(message) else "no" if NO.fullmatch(message) else "other"
            self.store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "confirmation",
                             answer=answer)
            ctx.emit("trace", stage="confirmation", answer=answer)
            if answer == "yes":
                state.confirmed = True
                return None
            if answer == "no":
                return self._finish(state, ctx, "completed", "OK, I haven't sent anything. "
                                    "The booking is unchanged.")
        found = self.planner.interpret(message)
        ids = find_booking_ids(message)
        self.store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "interpreted",
                         planner=self.planner.name, intent=found.intent, booking_ids=len(ids))
        ctx.emit("trace", stage="understood", planner=self.planner.name, intent=found.intent, booking_ids=ids)
        if found.usage:
            self.store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "llm_usage",
                             component="planner", **found.usage.model_dump())

        follow_up = state.intent is not None
        # While we wait for change details, "to 5pm tomorrow" is an answer, not a new
        # request. Only a cancellation or an incident may interrupt.
        locked = state.intent == "change" and found.intent not in ("cancel", "incident")
        if found.intent != "unclear" and not locked:
            if found.intent != state.intent:
                state.results, state.request_text = {}, ""
            state.intent, state.change_type = found.intent, found.change_type
        elif state.intent == "change" and found.change_type:
            state.change_type = found.change_type
        state.request_text = f"{state.request_text}\n{message}".strip()[-MAX_MESSAGE_CHARS:]

        if state.intent == "policy_question":
            state.request_text = message

        def ask(text):
            return self._finish(state, ctx, "awaiting_input", text)

        if state.intent == "incident":
            return self._finish(state, ctx, "handoff",
                                "I'm sorry this has happened. This needs a person right away: please contact "
                                "the operations lead now, and emergency services if anyone is in danger. "
                                "I have not contacted anyone for you.")
        if len(ids) > 1:
            return ask("I can only handle one booking at a time. Which one do you mean?")
        if ids and ids[0] != state.booking_id:
            state.booking_id, state.results = ids[0], {}
        if state.intent is None:
            about = f" with {state.booking_id}" if state.booking_id else ""
            return ask(f"What would you like to do{about}: check it, get a refund estimate, request a "
                       "change, or request a cancellation? You can also ask a policy question.")
        if state.intent != "policy_question" and not state.booking_id:
            return self._ask_for_booking(state, ctx)
        if state.intent == "change" and not follow_up and state.change_type != "other":
            if not any(w in message.lower() for w in (" to ", "later", "earlier", "instead")):
                return ask("What should it be changed to? Please give the new pickup time or address.")
        return None

    def _ask_for_booking(self, state: WorkflowState, ctx: CallContext) -> AgentReply:
        text = "Which booking is this about? Please give the reference, for example BK-000123."
        if ctx.principal.role == "customer":
            state.tools_called.append("search_booking")
            try:
                found = self.tools.run("search_booking", {}, ctx).bookings
            except ToolError:
                found = []  # the plain question still works
            if found:
                text += " Your upcoming bookings: " + "; ".join(
                    f"{b.booking_id} ({b.pickup_at:%d %b %Y %H:%M} UTC, {b.pickup_city} to {b.dropoff_city})"
                    for b in found[:5]) + "."
        return self._finish(state, ctx, "awaiting_input", text)

    # ---- running the steps ----
    def _run(self, state: WorkflowState, ctx: CallContext) -> AgentReply:
        ctx.emit("trace", stage="plan", intent=state.intent, steps=STEPS[state.intent],
                 done=list(state.results))
        for step in STEPS[state.intent]:
            if step == "request_human_approval" and not state.confirmed:
                return self._ask_to_confirm(state, ctx)
            if step not in state.results:
                if step not in state.tools_called:
                    state.tools_called.append(step)
                try:
                    output = self.tools.run(step, self._arguments(step, state), ctx)
                except ToolError as exc:
                    return self._stopped(state, ctx, step, exc)
                state.results[step] = output.model_dump(mode="json")
                state.status = "running"
                self.store.save(state)
            if step == "get_booking_status" and state.intent != "booking_info":
                if blocked := self._not_changeable(state, ctx):
                    return blocked
        return self._success(state, ctx)

    def _ask_to_confirm(self, state: WorkflowState, ctx: CallContext) -> AgentReply:
        """Nothing is sent on our reading of a message alone: the user must agree first."""
        state.awaiting_confirmation = True
        kind = "change" if state.intent == "change" else "cancellation"
        return self._finish(state, ctx, "awaiting_input", " ".join([
            *self._estimate_text(state), f"Shall I send a {kind} request for {state.booking_id} to a "
            "human operator? Reply yes or no. Nothing has been sent yet."]))

    @staticmethod
    def _estimate_text(state: WorkflowState) -> list[str]:
        estimate = state.results.get("calculate_refund")
        if not estimate:
            return []
        if estimate["outcome"] == "needs_operator":
            return [estimate["explanation"]]
        low, high = estimate["refund_min_bdt"], estimate["refund_max_bdt"]
        amount = f"BDT {low}" if low == high else f"between BDT {low} and BDT {high}"
        return [f"Estimated refund for {state.booking_id}: {amount}.", estimate["explanation"],
                "This is an estimate, not a final amount."]

    def _arguments(self, step: str, state: WorkflowState) -> dict:
        if step == "get_booking_policy":
            if state.intent == "policy_question":
                return {"question": state.request_text}
            return {"question": POLICY_QUESTIONS[
                state.change_type if state.intent == "change" else "cancellation"]}
        args = {"booking_id": state.booking_id}
        if step == "calculate_refund":
            sources = state.results["get_booking_policy"]["sources"]
            args["policy_version"] = next(
                (s["version"] for s in sources if s["source"] == CANCELLATION_POLICY), None)
        elif step == "request_human_approval":
            args |= {"kind": "change" if state.intent == "change" else "cancellation",
                     # Same key on every retry, so a retry can't create a second request.
                     "idempotency_key": f"{state.idempotency_base}:{state.intent}:{state.booking_id}",
                     "customer_request": state.request_text, "change_type": state.change_type,
                     "estimate": state.results.get("calculate_refund")}
        return args

    def _not_changeable(self, state: WorkflowState, ctx: CallContext) -> AgentReply | None:
        status = state.results["get_booking_status"]
        if status["booking_status"] == "in_progress":
            return self._finish(state, ctx, "handoff", f"{state.booking_id} is already in progress, so "
                                "please contact live operations.")
        if status["booking_status"] != "confirmed":
            return self._finish(state, ctx, "completed", f"{state.booking_id} is already "
                                f"{status['booking_status']}, so it can't be cancelled or changed.")
        if status["pickup_passed"]:
            return self._finish(state, ctx, "handoff", f"The pickup time for {state.booking_id} has passed, "
                                "so an operator needs to review it. Please contact operations.")
        return None

    def _stopped(self, state: WorkflowState, ctx: CallContext, step: str, error: ToolError) -> AgentReply:
        if error.code == "no_access":
            return self._finish(state, ctx, "denied", NO_ACCESS)
        if error.transient:
            uncertain = (" I'm not certain whether your request was recorded; resuming is safe and won't "
                         "create a second one." if step == "request_human_approval" else "")
            return self._finish(state, ctx, "failed", "That information is temporarily unavailable, so I've "
                                "stopped rather than guess." + uncertain + " You can resume this "
                                f"conversation ({state.workflow_id}) or contact a human agent.")
        return self._finish(state, ctx, "handoff", "I can't complete this request. "
                            "Please contact a human agent.")

    def _success(self, state: WorkflowState, ctx: CallContext) -> AgentReply:
        results = state.results
        if state.intent == "policy_question":
            return self._finish(state, ctx, "completed", results["get_booking_policy"]["answer"])
        if state.intent == "booking_info":
            b, s = results["search_booking"]["bookings"][0], results["get_booking_status"]
            return self._finish(state, ctx, "completed", (
                f"{b['booking_id']} is {s['booking_status'].replace('_', ' ')}. Payment: {s['payment_status']}. "
                f"Pickup: {b['pickup_at'][:16].replace('T', ' ')} UTC, {b['pickup_city']} to "
                f"{b['dropoff_city']}, {b['vehicle_class'].replace('_', ' ')}, fare BDT {b['fare_amount_bdt']}."))

        parts = self._estimate_text(state)
        if state.intent == "refund_quote":
            return self._finish(state, ctx, "completed", " ".join(parts + ["Nothing has been cancelled."]))

        approval = results["request_human_approval"]
        kind = "change" if state.intent == "change" else "cancellation"
        opening = (f"There is already an open {kind} request for {state.booking_id} "
                   f"({approval['approval_id']})." if approval["already_existed"] else
                   f"I've sent your {kind} request for {state.booking_id} to a human operator "
                   f"({approval['approval_id']}).")
        closing = ("The booking is unchanged until an operator decides"
                   + (", and I can't promise availability." if kind == "change" else "."))
        return self._finish(state, ctx, "pending_approval", " ".join([opening, *parts, closing]))

    def _finish(self, state: WorkflowState, ctx: CallContext, status: str, text: str) -> AgentReply:
        results = state.results
        state.status = status
        state.reply = AgentReply(
            workflow_id=state.workflow_id, status=status, message=text, intent=state.intent,
            booking_id=state.booking_id, tools_called=state.tools_called,
            sources=results.get("get_booking_policy", {}).get("sources", []),
            estimate=results.get("calculate_refund"),
            approval_id=results.get("request_human_approval", {}).get("approval_id"),
            awaiting_confirmation=state.awaiting_confirmation)
        self.store.save(state)
        self.store.audit(ctx.correlation_id, ctx.workflow_id, ctx.principal.user_id, "workflow_status",
                         status=status)
        return state.reply
