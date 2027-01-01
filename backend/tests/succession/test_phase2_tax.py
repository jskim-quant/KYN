"""PHASE 2 세법: 공개된 계산 사례와 손계산에 맞춰 본다."""
from datetime import date

import numpy as np
import pytest

from app.succession import tax
from app.succession.demo import EOK, demo_corporate_family, demo_family
from app.succession.model import Family, Plan
from app.succession.optimize import Optimizer, Settings
from app.succession.rulebook import RuleBook
from app.succession.service import AnalyzeRequest, analyze, snapshot
from app.succession.simulate import Simulator, build_market

from test_simulate import flat, sim

RB = RuleBook(date(2026, 12, 27))
P = {y: RB.params(date(y, 12, 31)) for y in (2026, 2027, 2028, 2029)}
home = lambda y, gain, price, held, resided, n=1, zone=False, **k: float(tax.home_gains_tax(gain * EOK, price * EOK, 1, held, resided, n, zone, P[y], **k))


def test_one_home_matches_published_examples():
    """10억에 사서 30억에 판 1주택(비즈워치 2026-08-03): 2027년 약 1억6,500만, 2028년 약 1억8,500만 (지방소득세 제외)."""
    assert home(2027, 20, 30, 10, 5) / 1.1 == pytest.approx(1.6506 * EOK, rel=1e-3)
    assert home(2028, 20, 30, 11, 6) / 1.1 == pytest.approx(1.8477 * EOK, rel=1e-3)


def test_multi_home_surcharge_matches_published_difference():
    """10년 보유, 차익 5억, 조정대상지역 2주택: 2027년과 2029년 세금 차이 8,209만원 (시대 2026-12-03)."""
    assert home(2029, 5, 10, 10, 0, 2, True) - home(2027, 5, 10, 10, 0, 2, True) == pytest.approx(8209e4, abs=1e4)


def test_one_home_boundaries():
    assert home(2027, 5, 12, 5, 5) == 0                      # 12억까지 비과세
    assert home(2027, 5, 12, 1, 1) > 0                       # 2년 미만 보유
    assert home(2027, 5, 11, 5, 0, zone=True) > 0            # 조정대상지역인데 거주하지 않음
    a, b = {}, {}
    home(2027, 5, 20, 12, 9, steps=a), home(2027, 5, 20, 12, 10, steps=b)
    assert (a["basic"], b["basic"]) == (2_500_000, 25_000_000)
    c = {}
    home(2029, 80, 100, 20, 20, steps=c)
    assert c["relief"] == 10 * EOK                           # 2029년 공제 한도


def test_property_tax_matches_published_example():
    """공시가격 4억 주택: 재산세 42만 + 교육세 8.4만 + 도시지역분 33.6만 = 84만원."""
    assert float(tax.property_tax("home", 4 * EOK, P[2027])) == pytest.approx(84e4)


def test_comprehensive_home_by_hand():
    """2026년 공시 15억 1주택: 과표 1.8억, 산출 90만, 재산세 43.2만을 빼고 농특세 20%."""
    t = lambda y, v, d, **k: float(tax.comprehensive_home_tax(v * EOK, d * EOK, False, k.get("many", False), k.get("credit", 0), P[y]))
    assert t(2026, 15, 12) == pytest.approx((90e4 - 1.8 * EOK * .6 * .004) * 1.2)
    assert t(2027, 15, 14) == pytest.approx((.7 * EOK * .005 - .7 * EOK * .6 * .004) * 1.2)
    big = t(2027, 60, 14)
    assert big - t(2027, 60, 14, credit=.8) == pytest.approx(800e4 * 1.2)   # 세액공제 금액 한도
    assert t(2027, 60, 4, many=True) > t(2027, 60, 4)
    assert t(2028, 60, 4, many=True) == t(2028, 60, 4)


def test_land_top_rate_rises_in_2028():
    f = lambda y: float(tax.comprehensive_land_tax("aggregate", 60 * EOK, P[y]))
    assert f(2028) - f(2027) == pytest.approx((55 - 45) * EOK * .01 * 1.2)
    assert float(tax.comprehensive_land_tax("separate", 80 * EOK, P[2027])) == 0


@pytest.mark.parametrize("years,before,after", [(9, 0, 0), (15, 300, 0), (25, 400, 500), (35, 600, 700), (50, 600, 1000), (60, 600, 1000)])
def test_family_business_cap(years, before, after):
    assert float(tax.family_business_cap(years, RB.params(date(2027, 6, 30)))) == before * EOK
    assert float(tax.family_business_cap(years, RB.params(date(2027, 7, 1)))) == after * EOK


def test_dividend_credit():
    p, fin, other = P[2027], 1 * EOK, 1 * EOK
    plain, div = (float(tax.financial_income_tax(fin, other, p, d)) for d in (0.0, fin))
    up = .8 * EOK * .11
    want = .2 * EOK * .154 + float(tax.income_tax(other + .8 * EOK + up, p) - tax.income_tax(other, p)) - up * 1.1
    assert div == pytest.approx(want) and div < plain
    assert float(tax.financial_income_tax(fin, 0.0, p, fin)) >= fin * .154       # 분리과세 세액이 하한
    assert float(tax.financial_income_tax(.2 * EOK, other, p, .2 * EOK)) == pytest.approx(.2 * EOK * .154)


def _single_parent(house=9, loan=1, **asset):
    f = flat(cash_reserve=0)
    f["members"] = [{**f["members"][1], "spouse_id": None, "cash": 0}, {**f["members"][2], "spouse_id": None, "parent_ids": ["GM"], "cash": 0}]
    f["assets"] = [{"id": "H", "name": "집", "kind": "home", "market_value": house * EOK, "holdings": [
        {"owner_id": "GM", "share": 1, "acquisition_cost": 3 * EOK, "acquisition_year": 2005, "loan": loan * EOK}], "annual_holding_tax": 0, "loan_rate": 0,
        "price": {"kind": "gbm", "mu": 0, "sigma": 0}, **asset}]
    f["assumptions"]["fixed_death_year"] = {"GM": 1}
    return Family.model_validate(f)


def test_cohabiting_home_matches_published_example():
    """시가 9억, 대출 1억: 일괄공제만이면 4,850만원, 동거주택 공제까지면 0원."""
    tax_of = lambda fam: sim(fam, 4).run(Plan(id="h", name="h")).tax_nominal["inheritance"].mean()
    assert tax_of(_single_parent()) == pytest.approx(4850e4)
    assert tax_of(_single_parent(cohabit_heir="P1", cohabit_since=2010)) == 0
    assert tax_of(_single_parent(cohabit_heir="P1", cohabit_since=2020)) == pytest.approx(4850e4)   # 10년이 안 됨


def _business(start=1995, qualified=True):
    d = demo_corporate_family().model_dump(mode="json")
    d["assumptions"].update(mortality="fixed", fixed_death_year={"F": 1}, horizon=3)
    d["corporations"][0]["succession"] = {"founder_id": "F", "start_year": start, "heir_id": "K1", "heir_since": 2015, "qualified": qualified}
    return Family.model_validate(d)


def test_family_business_deduction_applies_only_when_conditions_hold():
    run = lambda fam: sim(fam, 100).run(Plan(id="h", name="h"))
    tax_ = lambda fam: run(fam).tax_nominal["inheritance"].mean()
    base = tax_(_business(qualified=False))
    assert tax_(_business()) < base * .8
    assert tax_(_business(start=2012)) == pytest.approx(base)         # 2028년 사망이면 16년 경영
    own = run(_business()).ownership_end["OP_EQ"]
    assert own["K1"] == pytest.approx(1) and "K2" not in own          # 가업 주식은 물려받을 자녀에게


def test_payment_in_kind_keeps_the_books_and_needs_clean_land():
    d = flat()
    d["assumptions"]["fixed_death_year"] = {"GM": 1, "GF": 2}
    d["assets"].append({**d["assets"][0], "id": "SMALL", "name": "작은 땅", "market_value": 3 * EOK, "tax_value": 2 * EOK})
    fam = Family.model_validate(d)
    a, b = (sim(fam, 4).run(Plan(id="k", name="k", in_kind=x)) for x in (False, True))
    kinds = [x["asset"] for x in b.log if x["kind"] == "payment_in_kind"]
    assert kinds == ["SMALL"]                                        # 세금보다 비싼 땅은 넘기지 않는다
    assert b.tax_nominal["inheritance"].mean() == pytest.approx(a.tax_nominal["inheritance"].mean())
    assert "SMALL" not in b.ownership_end or not b.ownership_end["SMALL"]


def test_holding_tax_is_computed_from_official_price():
    d = demo_family().model_dump(mode="json")
    for x in d["assets"]:
        x["annual_holding_tax"] = None
    none = Family.model_validate(d)
    d["assets"][0].update(official_price=20 * EOK)
    fam = Family.model_validate(d)
    run = lambda f: Simulator(f, build_market(f, 50, 1), RB, check=True).run(Plan(id="h", name="h")).tax_nominal
    assert run(none)["holding"].mean() == 0
    assert run(fam)["holding"].mean() > 0
    s = Simulator(fam, build_market(fam, 2, 1), RB)
    s._reset(Plan(id="h", name="h"))
    want = tax.property_tax("aggregate", 20 * EOK, P[2027]) + tax.comprehensive_land_tax("aggregate", 20 * EOK, P[2027])
    assert s._auto_holding()[0].mean() == pytest.approx(float(want))


def test_calculation_steps_add_up():
    s = snapshot(demo_family())
    r = next(d for d in s["deaths"] if d["id"] == "GF")["steps"]
    assert r["base"] == pytest.approx(r["estate"] + r["prior"] - r["deduction"])
    assert r["gross"] == pytest.approx(float(tax.estate_gift_tax(r["base"], P[2027])))
    assert r["tax"] == pytest.approx((r["gross"] - r["credit"]) * .97)
    out = analyze(AnalyzeRequest(family=demo_family(), paths=300, depth="quick"))
    steps = [x for d in out["detail"].values() for x in d["steps"]]
    assert {"gift", "cgt"} <= {x["kind"] for x in steps}
    for x in steps:
        if x["kind"] == "gift":
            assert x["rows"]["tax"] == pytest.approx((x["rows"]["gross"] - x["rows"]["prior_tax"] + x["rows"]["skip"]) * .97, abs=10)


def test_rental_home_can_be_sold_but_lived_in_home_cannot():
    from app.succession.model import Action
    from app.succession.substance import check_plan
    codes = lambda fam: {f.code for f in check_plan(fam, Plan(id="x", name="x", actions=[Action(kind="sell", year=0, source="GM", asset_id="H")])) if f.level == "reject"}
    assert codes(_single_parent()) == {"HOME"} and codes(_single_parent(resident=False)) == set()
