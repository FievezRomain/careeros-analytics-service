from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, alias_generator=to_camel, validate_by_name=True
    )


ApplicationStatus = Literal[
    "draft",
    "ready_for_approval",
    "submitted",
    "acknowledged",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
    "archived",
]
Position = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]


class ObservedFact(Contract):
    event_id: UUID
    tenant_id: UUID
    account_id: UUID
    subject_id: UUID
    occurred_at: AwareDatetime

    @field_validator("occurred_at")
    @classmethod
    def in_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


class RecommendationObserved(ObservedFact):
    kind: Literal["recommendation"] = "recommendation"
    opportunity_version_id: UUID


class ApplicationStatusObserved(ObservedFact):
    kind: Literal["application_status"] = "application_status"
    position: Position
    phase: Position
    previous_status: ApplicationStatus
    status: ApplicationStatus
    corrects_transition_id: UUID | None


Observation = Annotated[
    RecommendationObserved | ApplicationStatusObserved, Field(discriminator="kind")
]
