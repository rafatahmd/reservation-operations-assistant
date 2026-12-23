"""Request and response shapes."""
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from task_b_agent.models import BookingStatus, PaymentStatus, PolicySource, RefundEstimate
from task_c_anomaly.detector import AnomalyResult

Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{8,64}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")  # reject unknown fields, such as "role": "admin"


class MessageRequest(Body):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    workflow_id: str | None = Field(default=None, max_length=40)
    idempotency_key: Key | None = None


class CancellationRequest(Body):
    idempotency_key: Key
    reason: Text | None = None


class ChangeRequest(Body):
    new_pickup_at: AwareDatetime | None = None
    new_pickup_address: Text | None = None
    reason: Text
    idempotency_key: Key | None = None

    @model_validator(mode="after")
    def exactly_one_change(self):
        if (self.new_pickup_at is None) == (self.new_pickup_address is None):
            raise ValueError("Give either new_pickup_at or new_pickup_address")
        return self


class DecisionRequest(Body):
    decision: Literal["approve", "reject"]
    note: Annotated[str, StringConstraints(max_length=500)] = ""


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class BookingResponse(BaseModel):
    booking_id: str
    booking_status: BookingStatus
    payment_status: PaymentStatus
    pickup_at: datetime
    pickup_city: str
    dropoff_city: str
    vehicle_class: str
    fare_amount_bdt: Decimal


class ReviewResponse(BaseModel):
    status: Literal["pending_approval"] = "pending_approval"
    approval_id: str
    workflow_id: str
    booking_id: str
    message: str
    estimate: RefundEstimate | None
    sources: list[PolicySource]


class ProposalResponse(BaseModel):
    proposal_id: str
    status: Literal["pending_approval"] = "pending_approval"
    requires_human_approval: Literal[True] = True
    workflow_id: str
    booking_id: str
    message: str
    sources: list[PolicySource]


class Event(BaseModel):
    at: datetime
    event: str
    actor: str
    workflow_id: str
    detail: dict


class ApprovalResponse(BaseModel):
    approval_id: str
    booking_id: str
    kind: str
    status: str
    requested_by: str
    created_at: datetime
    customer_request: str
    estimate: RefundEstimate | None
    decided_by: str | None
    note: str | None


class AnomalyList(BaseModel):
    results: list[AnomalyResult]


class MetricsResponse(BaseModel):
    routes: dict[str, dict]
    llm: dict


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str
    workflow_id: str | None = None
    fields: list[str] | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail
