from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BeforeValidator, ConfigDict, Field, model_validator

from careeros_analytics.domain.lifecycle import (
    ApplicationStatus,
    ApplicationStatusObserved,
    Contract,
    Position,
    RecommendationObserved,
)


def timestamp_string(value: object) -> object:
    if not isinstance(value, str) or "T" not in value:
        raise ValueError("An RFC 3339 timestamp is required")
    return value


class Event(Contract):
    specversion: Literal["1.0"]
    id: UUID
    time: Annotated[AwareDatetime, BeforeValidator(timestamp_string)]
    correlationid: UUID
    datacontenttype: Literal["application/json"]


class Owner(Contract):
    model_config = ConfigDict(validate_by_name=False)

    tenant_id: UUID
    account_id: UUID


class RecommendationData(Owner):
    model_config = ConfigDict(extra="ignore")

    recommendation_id: UUID
    opportunity_version_id: UUID
    profile_snapshot_id: UUID
    criteria_version_id: UUID


class RecommendationCreated(Event):
    model_config = ConfigDict(extra="ignore")

    source: Literal["urn:careeros:matching-service"]
    type: Literal["com.careeros.recommendation.created.v1"]
    data: RecommendationData

    def observation(self) -> RecommendationObserved:
        return RecommendationObserved(
            event_id=self.id,
            occurred_at=self.time,
            tenant_id=self.data.tenant_id,
            account_id=self.data.account_id,
            subject_id=self.data.recommendation_id,
            opportunity_version_id=self.data.opportunity_version_id,
        )


class ApplicationData(Owner):
    application_id: UUID
    position: Position
    phase: Position
    previous_status: ApplicationStatus
    status: ApplicationStatus
    corrects_transition_id: UUID | None = None


class ApplicationStatusRecorded(Event):
    source: Literal["urn:careeros:application-service"]
    type: Literal["com.careeros.application.status-recorded.v1"]
    data: ApplicationData

    @model_validator(mode="after")
    def correction_targets_another_event(self) -> Self:
        if self.data.corrects_transition_id == self.id:
            raise ValueError("A correction must reference a different transition")
        return self

    def observation(self) -> ApplicationStatusObserved:
        return ApplicationStatusObserved(
            event_id=self.id,
            occurred_at=self.time,
            tenant_id=self.data.tenant_id,
            account_id=self.data.account_id,
            subject_id=self.data.application_id,
            position=self.data.position,
            phase=self.data.phase,
            previous_status=self.data.previous_status,
            status=self.data.status,
            corrects_transition_id=self.data.corrects_transition_id,
        )


LifecycleEvent = Annotated[
    RecommendationCreated | ApplicationStatusRecorded, Field(discriminator="type")
]
