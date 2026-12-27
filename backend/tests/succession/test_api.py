import json
import time

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.succession import law_connector as lc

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


def test_law_snapshot_diff_with_synthetic_xml(tmp_path):
    xml = lambda t: (f"<법령><기본정보><시행일자>20270101</시행일자></기본정보><조문><조문단위><조문번호>26</조문번호><조문여부>조문</조문여부>"
                     f"<조문제목>세율</조문제목><조문내용>{t}</조문내용></조문단위></조문></법령>").encode()
    a = lc.update("상속세 및 증여세법", tmp_path, get=lambda u: xml("가"), key="K")
    assert a["added"] == ["제26조"]
    assert lc.update("상속세 및 증여세법", tmp_path, get=lambda u: xml("가"), key="K")["changed"] == []
    assert lc.update("상속세 및 증여세법", tmp_path, get=lambda u: xml("나"), key="K")["changed"] == ["제26조"]
    assert "OC=K" not in "".join(p.read_text() for p in tmp_path.iterdir())


def test_law_connector_refuses_without_key(monkeypatch):
    monkeypatch.delenv("LAW_GO_KR_OC", raising=False)
    with pytest.raises(lc.MissingKey):
        lc.fetch("소득세법")
