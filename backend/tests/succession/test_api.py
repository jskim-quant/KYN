import json
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(scope="module")
def finished():
    fam = client.get("/v3/demo").json()
    r = client.post("/v3/analyze", json={"family": fam, "paths": 400, "depth": "quick"})
    assert r.status_code == 202
    jid = r.json()["job_id"]
    for _ in range(600):
        j = client.get(f"/v3/jobs/{jid}").json()
        if j["status"] in {"done", "error"}:
            break
        time.sleep(.2)
    assert j["status"] == "done", j["error"]
    return jid, j["result"]


def test_result_is_complete_and_traceable(finished):
    _, r = finished
    ids = {p["id"] for p in r["plans"]}
    assert r["benchmark_id"] in ids and len(r["recommendations"]) == 6
    assert r["meta"]["professional_review"] == "없음" and r["meta"]["synthetic"]
    assert r["balance_sheet"]["consolidated"]["net_worth"] == 52 * 10**8
    known = {x["rule_id"] for x in r["rules"]}
    for d in r["detail"].values():
        for t in d["transactions"]:
            assert set(t["rules"]) <= known
    assert "NaN" not in json.dumps(r)


def test_pdf_report(finished):
    jid, _ = finished
    r = client.get(f"/v3/jobs/{jid}/report.pdf")
    assert r.status_code == 200 and r.content[:5] == b"%PDF-" and r.headers["cache-control"] == "no-store"


def test_token_required_and_jobs_are_isolated(finished, monkeypatch):
    jid, _ = finished
    monkeypatch.setenv("KYN_API_TOKEN", "test-only-value")
    assert client.get("/v3/info").status_code == 401
    ok = {"Authorization": "Bearer test-only-value", "X-KYN-User": "someone-else"}
    assert client.get("/v3/info", headers=ok).status_code == 200
    assert client.get(f"/v3/jobs/{jid}", headers=ok).status_code == 404


def test_remote_host_is_blocked_without_token(monkeypatch):
    monkeypatch.delenv("KYN_API_TOKEN", raising=False)
    assert TestClient(app, client=("203.0.113.9", 1)).get("/v3/info").status_code == 403


def test_invalid_input_is_rejected():
    fam = client.get("/v3/demo").json()
    fam["assets"][0]["holdings"][0]["share"] = .5
    assert client.post("/v3/analyze", json={"family": fam}).status_code == 422
    assert client.post("/v3/analyze", json={"family": client.get("/v3/demo").json(), "paths": 10**7}).status_code == 422


def test_corporate_demo_analysis():
    fam = client.get("/v3/demo?kind=corporate").json()
    b = client.post("/v3/balance-sheet", json=fam).json()
    assert {c["id"] for c in b["corporations"]} == {"OP", "RE"}
    # 법인 지분은 구성원에게 표시하되 연결에서는 법인의 자산·부채로 바꿔 한 번만 센다
    assert b["consolidated"]["net_worth"] == sum(m["net_worth"] for m in b["members"])
    r = client.post("/v3/analyze", json={"family": fam, "paths": 200, "depth": "quick"}).json()
    for _ in range(600):
        j = client.get(f"/v3/jobs/{r['job_id']}").json()
        if j["status"] in {"done", "error"}:
            break
        time.sleep(.2)
    assert j["status"] == "done", j["error"]
    out = j["result"]
    assert out["names"]["OP_EQ"] == "합성정밀 주식" and out["names"]["HC"] == "지주회사"
    assert "C06" in {p["code"] for p in out["plans"]}
    assert client.get(f"/v3/jobs/{r['job_id']}/report.pdf").content[:5] == b"%PDF-"


def test_law_status_never_exposes_the_key(monkeypatch):
    monkeypatch.setenv("LAW_GO_KR_OC", "secret-oc")
    r = client.get("/v3/law-status")
    assert r.json()["configured"] is True and "secret-oc" not in r.text
