"""Typed data used by the tools and the workflow."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

BookingId = Annotated[str, StringConstraints(pattern=r"^BK-\d{6}$")]
BookingStatus = Literal["confirmed", "completed", "cancelled", "in_progress"]
PaymentStatus = Literal["paid", "unpaid", "refunded", "partial"]
Intent = Literal["booking_info", "refund_quote", "cancel", "change", "policy_question",
                 "incident", "unclear"]
ChangeType = Literal["pickup_time", "pickup_address", "other"]
WorkflowStatus = Literal["running", "completed", "awaiting_input", "pending_approval",
                         "failed", "handoff", "denied"]


class Principal(BaseModel):
    """Who is calling. Built by the server, never from message text."""
    model_config = ConfigDict(frozen=True)
    user_id: str
    role: Literal["customer", "support", "approver"]
    cities: frozenset[str] = frozenset()  # operational scope, for staff


class Booking(BaseModel):
    """A record from the booking service. Validated because the service is not trusted."""
    booking_id: BookingId
    customer_id: str
    pickup_at: AwareDatetime
    pickup_city: str
    dropoff_city: str
    vehicle_class: str
    booking_status: BookingStatus
    fare_amount_bdt: Decimal = Field(ge=0)
    payment_status: PaymentStatus
    contract_snapshot_id: str = ""


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- tool inputs and outputs ----
class SearchInput(Strict):
    booking_id: BookingId | None = None  # None lists the customer's own upcoming bookings


class BookingSummary(Strict):
    booking_id: BookingId
    pickup_at: AwareDatetime
    pickup_city: str
    dropoff_city: str
    vehicle_class: str
    fare_amount_bdt: Decimal


class SearchOutput(Strict):
    bookings: list[BookingSummary]


class StatusInput(Strict):
    booking_id: BookingId


class StatusOutput(Strict):
    booking_id: BookingId
    booking_status: BookingStatus
    payment_status: PaymentStatus
    pickup_at: AwareDatetime
    pickup_passed: bool


class PolicyInput(Strict):
    question: str = Field(min_length=1, max_length=1000)


class PolicySource(Strict):
    source: str
    version: str
    paragraph: int
    quote: str


class PolicyOutput(Strict):
    status: Literal["answered", "insufficient_evidence", "conflicting_evidence"]
    answer: str
    sources: list[PolicySource]


class RefundInput(Strict):
    booking_id: BookingId
    # Version of the cancellation policy that was retrieved, or None if it wasn't found.
    policy_version: str | None


class RefundEstimate(Strict):
    booking_id: BookingId
    outcome: Literal["estimate", "needs_operator"]
    hours_before_pickup: float
    refund_min_bdt: Decimal | None = None
    refund_max_bdt: Decimal | None = None
    explanation: str
    calculated_at: AwareDatetime


class ApprovalInput(Strict):
    booking_id: BookingId
    kind: Literal["cancellation", "change"]
    idempotency_key: str = Field(min_length=8, max_length=100)
    customer_request: str = Field(max_length=1000)
    change_type: ChangeType | None = None
    estimate: RefundEstimate | None = None


class ApprovalOutput(Strict):
    approval_id: str
    status: Literal["pending_approval"]
    already_existed: bool


# ---- workflow ----
class Interpretation(BaseModel):
    intent: Intent
    change_type: ChangeType | None = None


class LlmUsage(BaseModel):
    model: str
    input_tokens: int
    output_tokens: int


class Plan(Interpretation):
    """What a planner returns: its reading of the message, plus any LLM cost."""
    usage: LlmUsage | None = None


class AgentReply(BaseModel):
    workflow_id: str
    status: WorkflowStatus
    message: str
    intent: Intent | None = None
    booking_id: str | None = None
    tools_called: list[str] = []
    sources: list[PolicySource] = []
    estimate: RefundEstimate | None = None
    approval_id: str | None = None
    awaiting_confirmation: bool = False  # the reply asks for a plain yes or no


class WorkflowState(BaseModel):
    """Everything needed to continue later. Saved after every step."""
    workflow_id: str
    user_id: str
    status: WorkflowStatus = "running"
    intent: Intent | None = None
    booking_id: str | None = None
    change_type: ChangeType | None = None
    request_text: str = ""
    confirmed: bool = False  # the user said yes to sending the request
    awaiting_confirmation: bool = False
    idempotency_base: str = ""  # stays the same if the client repeats the request
    tools_called: list[str] = []  # includes tools that failed
    results: dict[str, Any] = {}  # tool name -> validated output
    reply: AgentReply | None = None


class Approval(BaseModel):
    approval_id: str
    workflow_id: str
    booking_id: str
    kind: str
    status: Literal["pending_approval", "approved", "rejected"]
    requested_by: str
    created_at: datetime
    payload: ApprovalInput
    decided_by: str | None = None
    note: str | None = None
