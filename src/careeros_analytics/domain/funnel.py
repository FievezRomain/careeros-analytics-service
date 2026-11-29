from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from careeros_analytics.domain.lifecycle import (
    ApplicationStatus,
    ApplicationStatusObserved,
    Contract,
    Observation,
    RecommendationObserved,
)

Stage = Literal["detected", "saved", "applied", "interviewed", "offered", "accepted"]
APPLICATION_STAGES: dict[ApplicationStatus, Stage] = {
    "submitted": "applied",
    "interview": "interviewed",
    "offer": "offered",
}
ADJACENT_STAGES: tuple[tuple[Stage, Stage], ...] = (
    ("detected", "saved"),
    ("saved", "applied"),
    ("applied", "interviewed"),
    ("interviewed", "offered"),
    ("offered", "accepted"),
)


class Period(Contract):
    start: date = Field(alias="from")
    end: date = Field(alias="to")

    def contains(self, instant: datetime) -> bool:
        return self.start <= instant.date() < self.end


class StageCounts(Contract):
    detected: int | None
    saved: int | None
    applied: int | None
    interviewed: int | None
    offered: int | None
    accepted: int | None


class Conversion(Contract):
    from_stage: Stage
    to_stage: Stage
    numerator: int | None
    denominator: int | None
    rate: float | None


class FunnelReport(Contract):
    period: Period
    scope: Literal["owned_lifecycle_observations"] = "owned_lifecycle_observations"
    counts: StageCounts
    conversions: tuple[Conversion, ...]


@dataclass(slots=True)
class EffectiveTransition:
    occurred_at: datetime
    position: int
    phase: int
    status: ApplicationStatus
    latest_event_id: UUID

    @classmethod
    def from_observation(cls, fact: ApplicationStatusObserved) -> EffectiveTransition:
        return cls(fact.occurred_at, fact.position, fact.phase, fact.status, fact.event_id)


type Milestones = dict[Stage, EffectiveTransition]


def _application_milestones(history: list[ApplicationStatusObserved]) -> Milestones | None:
    effective = []
    by_event_id: dict[UUID, EffectiveTransition] = {}
    for expected_position, fact in enumerate(sorted(history, key=lambda item: item.position), 1):
        if fact.position != expected_position:
            return None
        if fact.corrects_transition_id is None:
            transition = EffectiveTransition.from_observation(fact)
            effective.append(transition)
        else:
            original = by_event_id.get(fact.corrects_transition_id)
            if (
                original is None
                or original.latest_event_id != fact.corrects_transition_id
                or original.phase != fact.phase
            ):
                return None
            original.latest_event_id = fact.event_id
            original.status = fact.status
            transition = original
        by_event_id[fact.event_id] = transition

    first: Milestones = {}
    for transition in effective:
        stage = APPLICATION_STAGES.get(transition.status)
        if stage is not None:
            first.setdefault(stage, transition)
    return first


def _application_progress(
    histories: dict[UUID, list[ApplicationStatusObserved]],
) -> list[Milestones] | None:
    if not histories:
        return None
    progress = []
    for history in histories.values():
        milestones = _application_milestones(history)
        if milestones is None:
            return None
        progress.append(milestones)
    return progress


def _conversion(
    from_stage: Stage,
    to_stage: Stage,
    counts: StageCounts,
    in_period: list[Milestones],
) -> Conversion:
    denominator: int | None = getattr(counts, from_stage)
    target_count: int | None = getattr(counts, to_stage)
    numerator = None
    rate = None
    if denominator is not None and target_count is not None:
        numerator = sum(
            1
            for milestones in in_period
            if from_stage in milestones
            and to_stage in milestones
            and milestones[from_stage].position < milestones[to_stage].position
        )
        if denominator > 0:
            rate = numerator / denominator
    return Conversion(
        from_stage=from_stage,
        to_stage=to_stage,
        numerator=numerator,
        denominator=denominator,
        rate=rate,
    )


def summarize_funnel(period: Period, observations: Iterable[Observation]) -> FunnelReport:
    detections: dict[UUID, datetime] = {}
    histories: dict[UUID, list[ApplicationStatusObserved]] = {}
    for fact in observations:
        if isinstance(fact, RecommendationObserved):
            previous = detections.get(fact.subject_id, fact.occurred_at)
            detections[fact.subject_id] = min(previous, fact.occurred_at)
        else:
            histories.setdefault(fact.subject_id, []).append(fact)

    progress = _application_progress(histories)
    in_period = [
        {stage: point for stage, point in first.items() if period.contains(point.occurred_at)}
        for first in progress or []
    ]

    def count(stage: Stage) -> int | None:
        return (
            sum(stage in milestones for milestones in in_period) if progress is not None else None
        )

    counts = StageCounts(
        detected=sum(period.contains(instant) for instant in detections.values())
        if detections
        else None,
        saved=None,
        applied=count("applied"),
        interviewed=count("interviewed"),
        offered=count("offered"),
        accepted=None,
    )
    return FunnelReport(
        period=period,
        counts=counts,
        conversions=tuple(
            _conversion(source, target, counts, in_period) for source, target in ADJACENT_STAGES
        ),
    )
