from careeros_analytics.application.ingestion import Actor, Forbidden
from careeros_analytics.application.ports import LifecycleHistory
from careeros_analytics.domain.funnel import FunnelReport, Period, summarize_funnel


class InvalidPeriod(Exception):
    pass


class ReadFunnel:
    def __init__(self, history: LifecycleHistory) -> None:
        self._history = history

    def report(self, actor: Actor, period: Period) -> FunnelReport:
        if "analytics:funnel:read" not in actor.scopes:
            raise Forbidden
        if period.start >= period.end:
            raise InvalidPeriod
        return summarize_funnel(
            period, self._history.observations(actor.tenant_id, actor.account_id)
        )
