import numpy as np
import pytest

from app.succession.demo import EOK, demo_family
from app.succession.model import Action, Family, Plan
from app.succession.optimize import Optimizer, Settings, expected_shortfall, pair_stats, pareto, template_plans
from app.succession.simulate import CORP
from app.succession.substance import check_plan

FAST = Settings(paths=400, search_paths=100, beam=3, depth=2, pool=6)


def codes(fam, *acts):
    return {(f.level, f.code) for f in check_plan(fam, Plan(id="x", name="x", actions=list(acts)))}


@pytest.fixture(scope="module")
def solved():
    return Optimizer(demo_family(), settings=FAST).run()


def test_protected_circular_and_home_are_rejected():
    f = demo_family()
    f.assets[0].no_sale = True
    sell = Action(kind="sell", year=0, source="GF", asset_id="LAND")
    assert ("reject", "PROTECTED_SALE") in codes(f, sell)
    a = Action(kind="gift_asset", year=0, source="GF", target="P1", asset_id="BLDG")
    b = Action(kind="gift_asset", year=2, source="P1", target="GF", asset_id="BLDG")
    assert ("reject", "CIRCULAR") in codes(f, a, b)
    l1 = Action(kind="family_loan", year=0, source="GF", target="P1", amount=1)
    l2 = Action(kind="family_loan", year=1, source="P1", target="GF", amount=1)
    assert ("reject", "CIRCULAR_LOAN") in codes(f, l1, l2)


def test_german_resident_donee_is_flagged():
    f = demo_family()
    f.members[4].tax_residency = "DE"
    c = codes(f, Action(kind="gift_cash", year=0, source="GF", target="C1", amount=EOK))
    assert {("expert_review", "NONRESIDENT"), ("expert_review", "DE_GIFT_TAX")} <= c


def test_unrepayable_loan_is_rejected():
    o = Optimizer(demo_family(), settings=FAST)
    bench = o._simulate(Plan(id="B", name="B"), o.mk)
    e = o.evaluate(Plan(id="l", name="l", actions=[
        Action(kind="related_sale", year=0, source="GF", target="P1", asset_id="LAND", fraction=.3, vendor_loan=True)]), bench)
    # 못 갚으면 산 땅을 급히 되팔아 갚게 되므로 현금 부족으로도 걸린다
    assert e.rejected and {"LOAN_NOT_REPAID", "TAX_FUNDING_GAP"} & {f.code for f in e.findings}


def test_plan_without_tax_cash_is_rejected_until_funded():
    o = Optimizer(demo_family(), settings=FAST)
    small = o._simulate(Plan(id="B", name="B"), o.search_mk)
    p = next(p for p in template_plans(o.fam) if p.code == "S03")
    assert "TAX_FUNDING_GAP" in {f.code for f in o.evaluate(p, o._simulate(Plan(id="B", name="B"), o.mk)).findings}
    q = o.fund(p, small)
    assert "재원" in q.name and len(q.actions) == len(p.actions) + 1


def test_benchmark_and_six_slots(solved):
    assert solved["benchmark"].plan.code == "S01"
    assert set(solved["slots"]) == {"max_tax_saving", "balanced", "conservative", "family_corporation",
                                    "personal_only", "conditional"}
    s = solved["slots"]
    assert s["max_tax_saving"].metrics["tax_pv"] <= s["balanced"].metrics["tax_pv"] <= solved["stage1_limit"] + 1


def test_tax_minimum_never_comes_from_destroying_wealth(solved):
    assert solved["slots"]["max_tax_saving"].metrics["wealth_vs_hold"] >= 0
    worst = min((e for e in solved["evaluated"] if not e.rejected), key=lambda e: e.metrics["tax_pv"])
    if worst.metrics["wealth_vs_hold"] < 0:
        assert worst is not solved["slots"]["max_tax_saving"]


def test_worth_it_requires_material_benefit(solved):
    nw = solved["benchmark"].result.wealth[0].mean()
    for e in solved["evaluated"]:
        if solved["worth_it"].get(e.plan.id):
            assert e.metrics["wealth_vs_hold"] > .005 * nw and e.metrics["tax_vs_hold"] < 0
    assert not solved["worth_it"]["T-S01"]


def test_all_slot_plans_pass_constraints(solved):
    for e in solved["slots"].values():
        assert e is None or not e.rejected


def test_pareto_front_has_no_dominated_member(solved):
    ok = [e for e in solved["evaluated"] if not e.rejected]
    assert solved["pareto"] == pareto(ok) and len(solved["pareto"]) >= 1


def test_every_executed_corporate_plan_really_funds_the_corporation():
    f = demo_family()
    o = Optimizer(f, settings=FAST)
    bench = o._simulate(Plan(id="B", name="B"), o.mk)
    p = next(p for p in template_plans(f) if p.code == "S11")
    r = o._simulate(p, o.mk)
    loans = [x for x in r.log if x["kind"] == "family_loan" and x["to"] == CORP]
    assert loans and loans[0]["cash"] > 9 * EOK
    assert r.tax_nominal["corporate"].mean() > 0 and "corporate" not in bench.tax_nominal


def test_pair_statistics_and_expected_shortfall():
    z = np.random.default_rng(0).standard_normal(50_000)
    m, se = pair_stats(np.concatenate([z, -z]))
    assert m == pytest.approx(0, abs=1e-12) and se < 1e-12
    x = np.random.default_rng(1).standard_normal(400_000)
    var, es = expected_shortfall(x)
    assert var == pytest.approx(1.645, abs=.02) and es == pytest.approx(2.063, abs=.03)
