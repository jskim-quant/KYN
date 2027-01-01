from datetime import date

import numpy as np
import pytest

from app.succession.demo import EOK, demo_family
from app.succession.model import Action, Family, Plan, Trigger
from app.succession.rulebook import RuleBook
from app.succession.simulate import CORP, Simulator, build_market

RB = RuleBook(date(2026, 12, 27))
HOLD = Plan(id="hold", name="유지")


def sim(fam, n=400, seed=1, **kw):
    return Simulator(fam, build_market(fam, n, seed), RB, check=True, collect_log=True, **kw)


def flat(**kw):
    """가격·금리·사망을 고정한 결정론적 가족."""
    f = demo_family().model_dump(mode="json")
    for a in f["assets"]:
        a["price"] = {"kind": "gbm", "mu": 0, "sigma": 0}
        a.update(annual_rent=0, annual_expense=0, annual_holding_tax=0, loan_rate=0)
    for m in f["members"]:
        m.update(net_income=0, living_expense=0, taxable_income=0)
    f["assumptions"].update(horizon=10, mortality="fixed", rate_sigma=0, cash_yield=0, inflation=0,
                            discount_rate=0, settle_at_horizon=False, corp_annual_cost=0, corp_setup_cost=0, **kw)
    return f


ACTIONS = [
    Action(kind="gift_asset", year=0, source="GF", target="P1", asset_id="LAND", fraction=.2),
    Action(kind="gift_asset", year=1, source="GF", target="C1", asset_id="LAND", fraction=.1, donor_pays_tax=True),
    Action(kind="gift_asset", year=2, source="GM", target="P1", asset_id="BLDG", assume_debt=True),
    Action(kind="gift_cash", year=3, source="GF", target="C2", amount=EOK),
    Action(kind="sell", year=4, source="GF", asset_id="LAND", fraction=.3),
    Action(kind="family_loan", year=4, source="GF", target="P1", amount=2 * EOK),
    Action(kind="found_corp", year=5, source="C1", shares={"C1": 5_000_000, "C2": 5_000_000}),
    Action(kind="family_loan", year=5, source="GF", target=CORP, amount=3 * EOK),
    Action(kind="related_sale", year=6, source="GF", target=CORP, asset_id="BLDG", vendor_loan=True),
    Action(kind="invest", year=5, source=CORP),
    Action(kind="related_sale", year=6, source="GF", target="P1", asset_id="LAND", fraction=.5, price_ratio=.7, vendor_loan=True, bank_loan=2 * EOK),
    Action(kind="exchange", year=7, source="GF", target="P1", asset_id="LAND", fraction=.5, other_asset_id="BLDG"),
]


def test_consolidated_wealth_identity_over_every_transaction_type():
    """거래와 상속 하나하나에서 순자산 변화 = -(세금+비용). check=True가 위반 시 예외를 낸다."""
    r = sim(demo_family()).run(Plan(id="all", name="전부", actions=ACTIONS, bridge_loan=True, dividend_payout=.3))
    kinds = {x["kind"] for x in r.log}
    assert {"gift_asset", "burdened_gift", "gift_cash", "sell", "family_loan", "contribution", "related_sale",
            "invest", "inheritance"} <= kinds
    assert np.isfinite(r.settled).all()


def test_family_loan_and_corporate_equity_are_eliminated():
    f = Family.model_validate(flat())
    plan = Plan(id="x", name="x", actions=[
        Action(kind="family_loan", year=0, source="GF", target="P1", amount=EOK),
        Action(kind="found_corp", year=0, source="C1", shares={"C1": 5_000_000})])
    r = sim(f, 4).run(plan)
    assert np.allclose(r.wealth[0], (30 + 25 + 3 - 5 - 1) * EOK)


def test_direct_gift_tax_hand_calculation():
    """토지 6억 증여(성년 자녀): 과표 5.5억 -> 산출 1.05억 -> 신고공제 후 1.0185억. 취득세 4%."""
    f = Family.model_validate(flat())
    r = sim(f, 4).run(Plan(id="g", name="g", actions=[
        Action(kind="gift_asset", year=0, source="GF", target="P1", asset_id="LAND", fraction=.2)]))
    row = r.log[0]
    assert row["gift_tax"] == pytest.approx(1.05 * EOK * .97)
    assert row["acquisition_tax"] == pytest.approx(.24 * EOK)


def test_generation_skip_and_shared_lineal_deduction():
    """직계존속 공제 5천만원은 부모·조부모를 합쳐 한 번만 쓴다."""
    f = flat()
    f["members"][2]["cash"] = 5 * EOK
    r = sim(Family.model_validate(f), 4).run(Plan(id="g", name="g", actions=[
        Action(kind="gift_cash", year=0, source="P1", target="C1", amount=EOK),
        Action(kind="gift_cash", year=0, source="GF", target="C1", amount=EOK)]))
    assert r.log[0]["gift_tax"] == pytest.approx(.05 * EOK * .97)
    assert r.log[1]["gift_tax"] == pytest.approx(.10 * EOK * 1.3 * .97)


def test_ten_year_aggregation_window():
    f = flat()
    f["members"][0]["cash"] = 20 * EOK
    f["assumptions"]["horizon"] = 12
    g = lambda y: Action(kind="gift_cash", year=y, source="GF", target="P1", amount=5 * EOK)
    r = sim(Family.model_validate(f), 4).run(Plan(id="g", name="g", actions=[g(0), g(9), g(10)]))
    one = (4.5 * .2 - .1) * EOK * .97
    assert r.log[0]["gift_tax"] == pytest.approx(one)
    assert r.log[1]["gift_tax"] == pytest.approx((9.5 * .3 - .6 - (4.5 * .2 - .1)) * EOK * .97)
    # 10년 차: 0년 차 증여는 빠지고 9년 차 증여(과표 5억, 공제는 이미 소진)와 합산
    assert r.log[2]["gift_tax"] < r.log[1]["gift_tax"] + 1


def test_nonresident_donee_gets_no_deduction():
    f = flat()
    f["members"][4]["tax_residency"] = "DE"
    r = sim(Family.model_validate(f), 4).run(Plan(id="g", name="g", actions=[
        Action(kind="gift_cash", year=0, source="GF", target="C1", amount=EOK)]))
    assert r.log[0]["gift_tax"] == pytest.approx(.10 * EOK * 1.3 * .97)


def test_inheritance_hand_calculation():
    """현금 20억만 가진 조부 사망, 배우자·자녀 1명, 법정상속."""
    f = flat(fixed_death_year={"GF": 3})
    f["assets"] = []
    for m in f["members"]:
        m["cash"] = 20 * EOK if m["id"] == "GF" else 0
    r = sim(Family.model_validate(f), 4).run(HOLD)
    base = 20 - 5 - 12 - 2
    assert r.tax_nominal["inheritance"][0] == pytest.approx(base * .1 * EOK * .97)
    assert r.wealth[-1][0] == pytest.approx(20 * EOK - r.tax_nominal["inheritance"][0])


def test_prior_gift_is_added_back_within_ten_years_only():
    def total(year):
        f = flat(fixed_death_year={"GF": year})
        f["members"][0]["cash"] = 10 * EOK
        f["assumptions"]["horizon"] = 15
        r = sim(Family.model_validate(f), 4).run(Plan(id="g", name="g", actions=[
            Action(kind="gift_cash", year=0, source="GF", target="P1", amount=5 * EOK)]))
        return r.tax_nominal["inheritance"][0]
    assert total(9) > total(10)


def test_carryover_basis_blocks_quick_step_up():
    def cgt(y):
        f = flat()
        f["assumptions"]["horizon"] = 12
        f["members"][2]["cash"] = 20 * EOK
        r = sim(Family.model_validate(f), 4).run(Plan(id="g", name="g", actions=[
            Action(kind="gift_asset", year=0, source="GF", target="P1", asset_id="LAND"),
            Action(kind="sell", year=y, source="P1", asset_id="LAND")]))
        return r.tax_nominal["cgt"][0]
    assert cgt(9) > 10 * EOK
    assert cgt(10) == 0


def test_land_sale_before_and_after_2028_reform():
    def cgt(y):
        r = sim(Family.model_validate(flat()), 4).run(Plan(id="s", name="s", actions=[
            Action(kind="sell", year=y, source="GF", asset_id="LAND")]))
        return r.tax_nominal["cgt"][0]
    assert cgt(1) - cgt(0) > 4 * EOK


def test_low_price_sale_taxes_both_sides():
    f = flat()
    f["members"][2]["cash"] = 40 * EOK
    r = sim(Family.model_validate(f), 4).run(Plan(id="s", name="s", actions=[
        Action(kind="related_sale", year=0, source="GF", target="P1", asset_id="LAND", price_ratio=.5)]))
    row = r.log[0]
    assert row["gift_tax"] == pytest.approx((11.5 * .4 - 1.6) * EOK * .97)
    fair = sim(Family.model_validate(f), 4).run(Plan(id="s", name="s", actions=[
        Action(kind="related_sale", year=0, source="GF", target="P1", asset_id="LAND")]))
    assert row["cgt"] == pytest.approx(fair.log[0]["cgt"])


def test_trigger_uses_only_current_information():
    f = demo_family()
    m = build_market(f, 500, 3)
    act = Action(kind="sell", year=1, source="GF", asset_id="LAND",
                 trigger=Trigger(asset_id="LAND", op=">=", ratio=1.2, until=15))
    plan = Plan(id="t", name="t", actions=[act])
    a = Simulator(f, m, RB).run(plan)
    m2 = build_market(f, 500, 3)
    m2.index[:, 11:] *= 5
    b = Simulator(f, m2, RB).run(plan)
    assert np.array_equal(a.wealth[:11], b.wealth[:11])


def test_same_seed_is_reproducible():
    f = demo_family()
    x, y = (sim(f).run(HOLD) for _ in range(2))
    assert np.array_equal(x.settled, y.settled) and np.array_equal(x.tax_pv, y.tax_pv)


def test_share_validation_and_family_cycle():
    f = demo_family().model_dump(mode="json")
    f["assets"][0]["holdings"][0]["share"] = .7
    with pytest.raises(ValueError, match="지분 합계"):
        Family.model_validate(f)
    f = demo_family().model_dump(mode="json")
    f["members"][0]["parent_ids"] = ["C1"]
    with pytest.raises(ValueError, match="순환"):
        Family.model_validate(f)


def test_exchange_taxes_both_sides_and_keeps_value():
    f = flat()
    f["assets"][1]["holdings"] = [{"owner_id": "P1", "share": 1, "acquisition_cost": 10 * EOK, "acquisition_year": 2005}]
    for i in (0, 2):
        f["members"][i]["cash"] = 20 * EOK
    r = sim(Family.model_validate(f), 4).run(Plan(id="x", name="x", actions=[
        Action(kind="exchange", year=0, source="GF", target="P1", asset_id="LAND", fraction=25 / 30, other_asset_id="BLDG")]))
    rows = [x for x in r.log if x["kind"] == "exchange"]
    assert len(rows) == 2 and all(x["cgt"] > 0 and x["acquisition_tax"] > 0 for x in rows)
    assert rows[0]["market_value"] == pytest.approx(rows[1]["market_value"])
    assert r.wealth[0][0] == pytest.approx((30 + 25 + 1.5 * 0 + 40 + .5 + .2 + .2) * EOK - r.tax_total[0])


def test_annual_cash_flow_reconciles_to_wealth():
    """가격 고정: 순자산 변화 = 소득 - 생활비 + 임대순수입 + 예금이자 - 세금 - 비용."""
    f = flat()
    for m in f["members"]:
        m.update(net_income=50_000_000, living_expense=20_000_000)
    f["assets"][1].update(annual_rent=100_000_000, annual_expense=10_000_000, loan_rate=.04, annual_holding_tax=5_000_000)
    r = sim(Family.model_validate(f), 4).run(HOLD)
    earned = 10 * (6 * 30_000_000 + 90_000_000)
    assert r.wealth[-1][0] - r.wealth[0][0] == pytest.approx(earned - r.tax_total[0] - r.cost[0])
    assert r.cost[0] == pytest.approx(10 * .04 * 5 * EOK)
