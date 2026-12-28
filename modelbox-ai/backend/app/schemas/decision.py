"""Decisions over the API.

A request body never names who entered it: the recorder is always the
signed-in caller. A body may name who *said* it (``actor``), for an answer
given in a workshop, by email or in a document, and then it must name that
channel too. Bodies refuse unknown fields, so a field such as
``recorder_user_id`` is a 422 rather than silently ignored.
"""

from __future__ import annotations

import datetime
import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

#: The channels an answer can arrive by when someone records it for another
#: person. ``portal`` is not offered: it means the actor entered it themself,
#: which is what omitting ``actor`` and ``channel`` records.
OnBehalfChannel = Literal["workshop", "email", "imported_document"]


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ActorSpec(_Body):
    """Who said it, when not the caller: a member by account, or a person by name."""

    user_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)

    @model_validator(mode="after")
    def _exactly_one(self) -> ActorSpec:
        if (self.user_id is None) == (self.name is None):
            raise ValueError("name the actor by user_id or by name, not both and not neither")
        return self


class _Spoken(_Body):
    """An act that may be recorded for someone else."""

    actor: ActorSpec | None = None
    channel: OnBehalfChannel | None = None

    @model_validator(mode="after")
    def _channel_with_actor(self) -> _Spoken:
        if (self.actor is None) != (self.channel is None):
            raise ValueError("an actor and a channel come together: name the channel they used, "
                             "or omit both to record it as your own")
        return self


class ElementSpec(_Body):
    """A governed element. Only ``model_id``: the whole model."""

    model_id: uuid.UUID
    entity_name: str | None = Field(default=None, max_length=128)
    column_name: str | None = Field(default=None, max_length=128)
    column_stable_id: int | None = None
    relationship_ref: str | None = Field(default=None, max_length=255)


class OpenRequest(_Spoken):
    question: str = Field(min_length=1)
    blocking: bool = False
    elements: list[ElementSpec] = Field(default_factory=list)
    assignee_user_id: uuid.UUID | None = None
    domain_owner: str | None = Field(default=None, max_length=255)


class ProposeRequest(_Spoken):
    hypothesis: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0, le=1)


class CommentRequest(_Spoken):
    text: str = Field(min_length=1)


class DecideRequest(_Spoken):
    #: The proposal this decision accepts: one of this decision's ``proposed`` events.
    accepts: uuid.UUID
    #: When it was decided, if earlier than it is being recorded (a workshop last week).
    occurred_on: datetime.date | None = None


class RejectRequest(_Body):
    reason: str | None = None


class SupersedeRequest(_Body):
    question: str = Field(min_length=1)
    #: The replacement's elements; omitted, it governs what this one did.
    elements: list[ElementSpec] | None = None


class _Settling(_Body):
    """An act that settles a blocking decision.

    ``single_operator_exception`` asks, explicitly, to settle a decision you
    shaped because nobody else is eligible. It is refused while anyone else
    is, and when granted it is recorded and shown as such.
    """

    single_operator_exception: bool = False


class SignOffRequest(_Settling):
    pass


class UnblockRequest(_Settling):
    pass


class SupersedeBlockingRequest(SupersedeRequest, _Settling):
    pass


class RemoveElementsRequest(_Settling):
    #: The governed elements to stop governing, each as it is listed on the decision.
    elements: list[ElementSpec] = Field(min_length=1)


class EvidenceRequest(_Body):
    kind: Literal["mapping_decision", "audit_event", "model_suggestion", "model_element", "document", "note"]
    ref_id: uuid.UUID | None = None
    ref_text: str | None = None
    #: What was shown, for a row that can change after it is cited.
    snapshot: dict[str, Any] | None = None


class AssigneeRequest(_Body):
    assignee_user_id: uuid.UUID | None


class DomainOwnerRequest(_Body):
    #: The domain that owns the question, or null for none.
    domain_owner: str | None = Field(max_length=255)


class ChangeLinkRequest(_Body):
    model_id: uuid.UUID
    version: int = Field(ge=1)


class ElementView(BaseModel):
    model_id: uuid.UUID
    entity_name: str | None
    column_name: str | None
    column_stable_id: int | None
    relationship_ref: str | None


class DecisionView(BaseModel):
    decision_id: uuid.UUID
    workspace_id: uuid.UUID
    question: str
    status: Literal["open", "proposed", "decided", "superseded"]
    blocking: bool
    origin: Literal["person", "ai"]
    hypothesis: str | None
    confidence: float | None
    assignee_user_id: uuid.UUID | None
    domain_owner: str | None
    decided_event_id: uuid.UUID | None
    #: Derived from the events: ``recorded`` until the person who decided attests it.
    attestation_status: Literal["recorded", "attested", "rejected"] | None
    #: Derived from the events: how the current decided event is settled by
    #: someone outside its excluded set, or null while it is not.
    settled_by: Literal["sign_off", "attestation", "single_operator_exception"] | None
    #: Whether it still needs an answer or a settlement: what the workshop
    #: agenda lists, by the agenda's own rule.
    is_open: bool
    superseded_by: uuid.UUID | None
    created_by_email: str
    created_at: datetime.datetime
    updated_at: datetime.datetime
    elements: list[ElementView]


class EventView(BaseModel):
    event_id: uuid.UUID
    kind: str
    refers_to_event_id: uuid.UUID | None
    actor_kind: Literal["person", "named", "ai"]
    actor_user_id: uuid.UUID | None
    actor_email: str | None
    actor_name: str | None
    recorder_user_id: uuid.UUID
    recorder_email: str
    credential: Literal["bearer", "api_key"]
    channel: str
    attestation_status: str | None
    recorded_at: datetime.datetime
    occurred_on: datetime.date | None
    payload: dict[str, Any]


class EvidenceView(BaseModel):
    evidence_id: uuid.UUID
    kind: str
    ref_id: uuid.UUID | None
    ref_text: str | None
    snapshot: dict[str, Any] | None
    added_by_email: str
    added_at: datetime.datetime
    withdrawn: bool


class DecisionDetail(DecisionView):
    events: list[EventView]
    evidence: list[EvidenceView]


class DecisionsResponse(BaseModel):
    workspace_id: uuid.UUID
    decisions: list[DecisionView]
