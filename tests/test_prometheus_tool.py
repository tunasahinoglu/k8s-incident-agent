import httpx

from agent.tools import prometheus


def test_summarize_instant_result():
    data = {
        "resultType": "vector",
        "result": [
            {"metric": {"__name__": "up", "service": "payment"}, "value": [1700000000, "1"]},
            {"metric": {"service": "orders"}, "value": [1700000000, "0.123456"]},
        ],
    }
    text = prometheus.summarize_result(data)
    assert "up{service=payment} = 1" in text
    assert "{service=orders} = 0.1235" in text


def test_summarize_range_result_gives_last_min_max():
    data = {
        "resultType": "matrix",
        "result": [{"metric": {"pod": "p"}, "values": [[1, "2"], [2, "9"], [3, "4"]]}],
    }
    assert prometheus.summarize_result(data) == "{pod=p} last=4 min=2 max=9 (3 points)"


def test_summarize_empty_and_long_results():
    assert "No data" in prometheus.summarize_result({"resultType": "vector", "result": []})
    many = [{"metric": {"i": str(n)}, "value": [1, "1"]} for n in range(15)]
    text = prometheus.summarize_result({"resultType": "vector", "result": many})
    assert "and 5 more series" in text


def test_tool_reports_unreachable_prometheus(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(prometheus.httpx, "get", fail)
    result = prometheus.query_prometheus.invoke({"promql": "up"})
    assert "Cannot reach Prometheus" in result


def test_tool_reports_invalid_query(monkeypatch):
    class FakeResponse:
        def json(self):
            return {"status": "error", "error": "parse error"}

    monkeypatch.setattr(prometheus.httpx, "get", lambda *a, **k: FakeResponse())
    assert "parse error" in prometheus.query_prometheus.invoke({"promql": "up{"})
