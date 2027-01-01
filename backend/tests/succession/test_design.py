"""법인 구조 비교: 주주 구성, 지분 합계, 받을 사람 제한, 비교의 일관성."""
import pytest

from app.succession.demo import demo_family
from app.succession.design import structures
from app.succession.model import Action, Family
from app.succession.service import AnalyzeRequest, analyze
from app.succession.substance import check_plan
from app.succession.model import Plan


@pytest.fixture(scope="module")
def out():
    return analyze(AnalyzeRequest(family=demo_family(), paths=600, depth="quick"))


def test_structures_cover_owners_and_counts():
    s = {x.key: x for x in structures(demo_family(), "GF", ["P1"], ["C1", "C2"])}
    assert {"kids", "grand", "mix20", "mix50", "mix80", "layers", "each_grand", "elder"} <= set(s)
    assert len(s["each_grand"].corps) == 2 and len(s["layers"].corps) == 2
    assert s["mix20"].corps[0].weights == pytest.approx({"P1": .2, "C1": .4, "C2": .4})
    for x in s.values():
        for c in x.corps:
            assert sum(c.weights.values()) == pytest.approx(1)
    names = [c.name for x in s.values() for c in x.corps]
    assert len(names) == len(set(names))


def test_report_is_consistent_with_plans(out):
    c, plans = out["corporate"], {p["id"]: p for p in out["plans"]}
    assert c["verdict"] in {"corporation", "similar", "personal"}
    for r in c["rows"]:
        p = plans[r["plan_id"]]
        assert (r["status"] == "rejected") == (p["status"] == "rejected")
        if r["metrics"]:
            assert r["metrics"]["tax_vs_hold"] == p["metrics"]["tax_vs_hold"]
        else:
            assert r["reason"]
    best, ref = plans[c["best"]]["metrics"], plans[c["personal"]]["metrics"]
    assert c["wealth_vs_personal"] == pytest.approx(best["wealth_vs_hold"] - ref["wealth_vs_hold"])
    if c["verdict"] == "corporation":
        assert best["utility"] > ref["utility"]


def test_deemed_benefit_by_hand(out):
    r = next(x for x in out["corporate"]["rows"] if x["key"] == "grand")
    assert r["deemed"] == pytest.approx(r["loan"] * .046 / 2)  # 주주 두 명이 절반씩


def test_new_corporation_respects_recipients():
    d = demo_family().model_dump(mode="json")
    next(a for a in d["assets"] if a["id"] == "BLDG")["recipients"] = ["C1"]
    fam = Family.model_validate(d)
    plan = lambda who: Plan(id="x", name="x", actions=[
        Action(kind="found_corp", year=0, source=who[0], target="새 법인", shares={w: 1_000_000 for w in who}),
        Action(kind="related_sale", year=0, source="GF", target="새 법인", asset_id="BLDG", vendor_loan=True, loan_rate=.02)])
    codes = lambda who: {f.code for f in check_plan(fam, plan(who))}
    assert "RECIPIENT" not in codes(["C1"])
    assert "RECIPIENT" in codes(["C1", "C2"])


def test_no_money_explains_instead_of_empty():
    d = demo_family().model_dump(mode="json")
    for a in d["assets"]:
        a["no_transfer"] = True
    r = analyze(AnalyzeRequest(family=Family.model_validate(d), paths=300, depth="quick"))["corporate"]
    assert r["verdict"] == "unavailable" and r["reason"]
