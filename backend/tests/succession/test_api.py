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
    assert r["reference_id"] in ids and r["benchmark_id"] in ids and len(r["recommendations"]) == 6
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


def test_snapshot_matches_hand_calculation():
    """부의 재산은 상가 20억뿐이고 배우자가 없다. 자녀 한 명이 상속한다."""
    who = lambda i, y, **k: {"id": i, "name": i, "birth_year": y, "sex": "M", **k}
    fam = {"name": "t", "members": [who("F", 1950, cash=0), who("K", 1985, parent_ids=["F"])],
           "assets": [{"id": "L", "name": "상가", "kind": "commercial", "market_value": 2_000_000_000, "annual_rent": 90_000_000,
                       "holdings": [{"owner_id": "F", "share": 1, "acquisition_cost": 2_000_000_000, "acquisition_year": 2010}]}]}
    r = client.post("/v3/snapshot", json=fam).json()
    d, = r["deaths"]
    # 20억 - 일괄공제 5억 = 15억 -> 2.4억 + 5억 x 40% = 4.4억, 신고세액공제 3%
    assert d["tax"] == pytest.approx(440_000_000 * .97, rel=1e-6)
    assert d["liquid"] == 0 and d["gap"] == pytest.approx(d["tax"])
    assert r["sales"][0]["tax"] == 0  # 차익 없음


def test_recipients_limit_transfers():
    from app.succession.demo import demo_family
    from app.succession.model import Action, Family, Plan
    from app.succession.substance import check_plan
    raw = demo_family().model_dump(mode="json")
    a = next(x for x in raw["assets"] if x["kind"] == "land")
    owner = a["holdings"][0]["owner_id"]
    kids = [m["id"] for m in raw["members"] if owner in m["parent_ids"]]
    others = [m["id"] for m in raw["members"] if m["id"] not in (owner, kids[0])]
    a["recipients"] = [kids[0]]
    fam = Family.model_validate(raw)
    code = lambda to: {f.code for f in check_plan(fam, Plan(id="p", name="p", actions=[Action(kind="gift_asset", year=0, source=owner, target=to, asset_id=a["id"])]))}
    assert "RECIPIENT" not in code(kids[0]) and "RECIPIENT" in code(others[0])
