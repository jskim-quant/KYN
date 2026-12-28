import logging

from fastapi.testclient import TestClient

from app.api import jobs, limits, v3
from app.main import app

client = TestClient(app)


def test_rate_window_counts_each_person_and_recovers():
    now = [0.0]
    w = limits.Window(lambda: now[0])
    assert [w.wait("a", "heavy") for _ in range(20)] == [0] * 20
    assert w.wait("a", "heavy") > 0 and w.wait("b", "heavy") == 0 and w.wait("a", "light") == 0
    now[0] = 60
    assert w.wait("a", "heavy") == 0


def test_heavy_calls_are_refused_with_a_wait_time(monkeypatch):
    monkeypatch.setattr(v3, "_window", limits.Window())
    h = {"x-kyn-user": "u1"}
    codes = [client.post("/v3/calibrate", json={"text": "x" * 10}, headers=h).status_code for _ in range(21)]
    assert 429 not in codes[:20] and codes[20] == 429
    r = client.post("/v3/calibrate", json={"text": "x" * 10}, headers=h)
    assert 0 < int(r.headers["retry-after"]) <= 61
    assert client.post("/v3/calibrate", json={"text": "x" * 10}, headers={"x-kyn-user": "u2"}).status_code != 429
    assert client.get("/v3/info", headers=h).status_code == 200


def test_every_route_but_health_needs_the_token(monkeypatch):
    monkeypatch.setenv("KYN_API_TOKEN", "t" * 32)
    seen = 0
    for route, ways in app.openapi()["paths"].items():
        for m in ways:
            if route == "/health":
                continue
            seen += 1
            path = route.replace("{jid}", "x")
            assert client.request(m, path, json={}).status_code == 401, (m, route)
            assert client.request(m, path, json={}, headers={"authorization": "Bearer wrong"}).status_code == 401
    assert seen > 20 and client.get("/health").status_code == 200


def test_remote_callers_are_refused_when_no_token_is_set(monkeypatch):
    monkeypatch.delenv("KYN_API_TOKEN", raising=False)
    far = TestClient(app, client=("203.0.113.5", 1))
    assert far.get("/v3/info").status_code == 403 and far.post("/calc/gift-tax", json={}).status_code == 403


def test_failures_do_not_write_input_values_to_the_log(monkeypatch, caplog):
    def boom(*a):
        raise RuntimeError("합성이름 1234567890원")
    monkeypatch.setattr(jobs, "compute", boom)
    with caplog.at_level(logging.DEBUG):
        out = jobs.attempt("analysis", {}, lambda s: None)
    assert out["status"] == "error" and "RuntimeError" in caplog.text and "boom" in caplog.text
    assert "합성이름" not in caplog.text and "1234567890" not in caplog.text and "합성이름" not in str(out)


def test_one_person_cannot_read_anothers_job():
    s = jobs.MemoryJobs()
    s.rows["J"] = {"status": "done", "owner": "a", "kind": "analysis", "ended": 9e18}
    assert s.get("J", "a") and s.get("J", "b") is None and not s.drop("J", "b")
