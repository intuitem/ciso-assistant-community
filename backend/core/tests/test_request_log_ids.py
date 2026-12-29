import pytest
from structlog.contextvars import merge_contextvars
from structlog.testing import capture_logs


@pytest.mark.django_db
def test_upstream_ids_reach_the_request_logs(client):
    with capture_logs(processors=[merge_contextvars]) as logs:
        client.get(
            "/api/health/",
            headers={"X-Request-ID": "req-1", "X-Correlation-ID": "corr-1"},
        )

    finished = [e for e in logs if e["event"] == "request_finished"]
    assert [(e["request_id"], e["correlation_id"]) for e in finished] == [
        ("req-1", "corr-1")
    ]
