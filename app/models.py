from typing import Literal
from pydantic import BaseModel, ConfigDict, Field

Reason = Literal["change_of_mind", "defective", "cancel"]
OrderID = str

class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

class OrderLookupInput(StrictModel):
    order_id: OrderID = Field(pattern=r"^ORD-\d{4}$")

class EligibilityInput(OrderLookupInput):
    reason: Reason

class RefundInput(StrictModel):
    approval_id: str
    idempotency_key: str

class ChatInput(StrictModel):
    message: str = Field(min_length=1, max_length=2000)
    chaos: bool = False

class ApprovalInput(RefundInput):
    pass

class Intent(StrictModel):
    action: Literal["refund", "lookup", "policy", "unknown", "refuse", "withdraw"]
    order_id: str | None = None
    reason: Reason | None = None

class Eligibility(StrictModel):
    eligible: bool
    amount_paise: int = 0
    fee_paise: int = 0
    window_days: int | None = None
    age_days: int | None = None
    reason: Reason
    explanation: str
    citations: list[str]
    cancel_shipment: bool = False
    escalate: bool = False
