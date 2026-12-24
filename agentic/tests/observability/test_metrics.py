"""Plan §14 timing and count metrics through an in-memory SDK reader."""

from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    HistogramDataPoint,
    InMemoryMetricReader,
    NumberDataPoint,
)

from avk_agents.observability.metrics import Metrics


def test_counts_and_durations() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(metric_readers=[reader])
    metrics = Metrics(provider.get_meter("test"))
    metrics.tool_call("actuarial-data", "success", 0.25)
    metrics.tool_call("actuarial-data", "success", 0.75)
    metrics.audit("pass")
    snapshot = reader.get_metrics_data()
    provider.shutdown()
    assert snapshot is not None
    data = {
        metric.name: metric.data.data_points
        for resource in snapshot.resource_metrics
        for scope in resource.scope_metrics
        for metric in scope.metrics
    }
    [calls] = data["avk.agent.tool.calls"]
    [duration] = data["avk.agent.tool.duration"]
    [audits] = data["avk.agent.audit.verdicts"]
    assert isinstance(calls, NumberDataPoint)
    assert isinstance(duration, HistogramDataPoint)
    assert calls.value == 2
    assert duration.count == 2
    assert duration.sum == 1  # 0.25 + 0.75 seconds
    assert audits.attributes == {"verdict": "pass"}
