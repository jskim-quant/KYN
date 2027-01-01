"""물려받은 뒤 팔기와 법인에 해마다 증여하기를 엔진과 따로 손으로 계산해 맞춘다. 모두 합성 자료다."""
from datetime import date

import numpy as np
import pytest

from app.succession.model import Action, Family, Plan
from app.succession.rulebook import RuleBook
from app.succession.simulate import Simulator, build_market
from app.succession.substance import check_plan

EOK = 100_000_000
RB = RuleBook(date(2026, 12, 28))


def family(death=3, horizon=8, land=20 * EOK, tax=None, cost=1 * EOK, cash=30 * EOK, nbl=False, owners=None, grow=0.0, **more):
    flat = {"kind": "gbm", "mu": grow, "sigma": 0, "mu_se": 0}
    return Family.model_validate({
        "name": "t", "synthetic": True,
        "members": [{"id": "F", "name": "부", "birth_year": 1945, "sex": "M", "cash": cash, "net_income": 0, "living_expense": 0},
                    {"id": "K", "name": "자녀", "birth_year": 1975, "sex": "M", "parent_ids": ["F"], "cash": 0, "net_income": 0, "living_expense": 0},
                    {"id": "G", "name": "손자", "birth_year": 2002, "sex": "M", "parent_ids": ["K"], "cash": 2 * EOK, "net_income": 0, "living_expense": 0}],
        "assets": [{"id": "L", "name": "토지", "kind": "land", "market_value": land, "tax_value": tax or land, "non_business_land": nbl, "annual_holding_tax": 0, "selling_cost": 0,
                    "holdings": owners or [{"owner_id": "F", "share": 1, "acquisition_cost": cost, "acquisition_year": 1990}], "price": flat}],
        "assumptions": {"base_year": 2027, "horizon": horizon, "mortality": "fixed", "fixed_death_year": {"F": death} if death else {}, "settle_at_horizon": False, "cash_reserve": 0,
                        "corp_annual_cost": 0, "corp_setup_cost": 0, "inflation": 0, "cash_yield": 0, "portfolio_mu": 0, "portfolio_sigma": 0, "portfolio_yield": 0, "rate_sigma": 0, "discount_rate": 0} | more})


def go(fam, **plan):
    s = Simulator(fam, build_market(fam, 2, 1), RB, check=True, collect_log=True)
    r = s.run(Plan(id="p", name="p", **plan))
    return s, r, {k: float(v.mean()) for k, v in r.tax_nominal.items()}


def ladder(x, steps):
    """(구간 상한, 세율)을 위에서부터 더한 세액"""
    out = lo = 0
    for hi, rate in steps:
        out += max(min(x, hi) - lo, 0) * rate
        lo = hi
    return out


INC = [(14e6, .06), (50e6, .15), (88e6, .24), (150e6, .35), (300e6, .38), (500e6, .40), (1e9, .42), (1e18, .45)]
EST = [(1e8, .1), (5e8, .2), (1e9, .3), (3e9, .4), (1e18, .5)]


def test_selling_alive_pays_on_the_old_gain_but_heirs_do_not():
    fam = family()
    _, now, t_now = go(fam, actions=[Action(kind="sell", year=0, source="F", asset_id="L")])
    gain = 19 * EOK * .7 - 2_500_000  # 장기보유공제 30%
    assert t_now["cgt"] == pytest.approx(ladder(gain, INC) * 1.1, rel=1e-6)
    _, later, t_later = go(fam, sell_after={"L": 0})
    assert t_later.get("cgt", 0) == 0 and [x["kind"] for x in later.log].count("heir_sell") == 1
    row = next(x for x in later.log if x["kind"] == "heir_sell")
    assert row["year"] == 2030 and row["market_value"] == pytest.approx(20 * EOK) and row["probability"] == 1
    # 살아서 팔면 낸 양도세만큼 상속재산이 줄어 상속세도 준다
    assert t_now["inheritance"] < t_later["inheritance"] and t_now["cgt"] + t_now["inheritance"] > t_later["inheritance"]


def test_sale_within_six_months_sets_the_estate_value_to_the_price():
    low = family(tax=12 * EOK)
    _, _, soon = go(low, sell_after={"L": 0})
    _, _, hold = go(low)
    _, _, wait = go(low, sell_after={"L": 1})
    net = lambda v: (ladder(v + 30 * EOK - 5 * EOK - 2 * EOK, EST)) * .97  # 일괄공제 5억, 금융재산공제 2억, 신고세액공제 3%
    assert soon["inheritance"] == pytest.approx(net(20 * EOK), rel=1e-6) and hold["inheritance"] == pytest.approx(net(12 * EOK), rel=1e-6)
    assert soon.get("cgt", 0) == 0
    # 1년 뒤에 팔면 상속세는 낮은 평가액으로, 양도세는 평가액과 판 값의 차이로 낸다. 아버지가 1990년에 샀으므로 단기 세율(50%)은 아니다
    assert wait["inheritance"] == pytest.approx(net(12 * EOK), rel=1e-6)
    assert wait["cgt"] == pytest.approx(ladder(8 * EOK - 2_500_000, INC) * 1.1, rel=1e-6)


def test_waits_until_every_parent_owner_is_gone_and_sells_as_a_whole():
    fam = family().model_dump()
    fam["members"][0]["spouse_id"] = "M"
    fam["members"].append({**fam["members"][0], "id": "M", "name": "모", "sex": "F", "birth_year": 1950, "spouse_id": "F", "cash": 0})
    fam["members"][1]["parent_ids"] = ["F", "M"]
    half = {"share": .5, "acquisition_cost": EOK // 2, "acquisition_year": 1990}
    fam["assets"][0]["holdings"] = [{"owner_id": "F", **half}, {"owner_id": "M", **half}]
    fam["assumptions"]["fixed_death_year"] = {"F": 2, "M": 5}
    fam = Family.model_validate(fam)
    s, r, t = go(fam, sell_after={"L": 1})
    rows = [x for x in r.log if x["kind"] == "heir_sell"]
    assert [x["year"] for x in rows] == [2033] and rows[0]["cost"] == pytest.approx(0) and rows[0]["cgt"] == 0
    assert r.ownership_end["L"] == {} and not r.shortfall.any()


def test_lifetime_joint_sale_has_no_fraction_discount():
    half = {"share": .5, "acquisition_cost": EOK // 2, "acquisition_year": 1990}
    fam = family(owners=[{"owner_id": "F", **half}, {"owner_id": "K", **half}])
    _, r, _ = go(fam, actions=[Action(kind="sell", year=0, source=i, asset_id="L") for i in ("F", "K")])
    assert sum(x["cash"] + x["cgt"] for x in r.log if x["kind"] == "sell") == pytest.approx(20 * EOK)


def test_planned_sale_pays_the_estate_tax_without_a_fire_sale():
    fam = family(cash=0)
    _, hold, _ = go(fam)
    _, sale, _ = go(fam, sell_after={"L": 0})
    assert hold.shortfall.all() and hold.forced_sale.all()
    assert not sale.shortfall.any() and not sale.forced_sale.any() and sale.wealth[-1].mean() > hold.wealth[-1].mean()


CORP = Action(kind="found_corp", year=0, source="G", shares={"G": EOK, "K": EOK})


def gift(amount, repeat=1, year=1):
    return Action(kind="corp_gift", year=year, source="F", target="FC", amount=amount, repeat=repeat)


def two_kids():
    f = family(death=None).model_dump()
    f["members"][1]["cash"] = 2 * EOK
    return Family.model_validate(f)


def corp_levy(x):
    """가족 주주 소규모 법인 20%, 200억까지"""
    return x * .20


def test_yearly_corporate_gift_below_the_line_pays_only_corporate_tax():
    fam, amt = two_kids(), 2 * EOK
    rate = RB.params(date(2028, 12, 31))["corporate_income"]["small_family_rate"]
    assert rate[0] == .20
    s, r, t = go(fam, actions=[CORP, gift(amt, 3)])
    assert t["corporate"] == pytest.approx(3 * corp_levy(amt) * 1.1) and t.get("gift", 0) == 0
    rows = [x for x in r.log if x["kind"] == "corp_gift"]
    assert [x["year"] for x in rows] == [2028, 2029, 2030]


def test_benefit_of_one_hundred_million_or_more_is_taxed_up_to_the_statutory_cap():
    """증여세는 직접 받았을 때의 증여세에서 법인세를 뺀 금액을 넘지 않는다(상증세법 제45조의5 제2항)."""
    for amt, bites in ((3 * EOK, True), (30 * EOK, False)):
        fam = family(death=None, cash=40 * EOK).model_dump()
        fam["members"][1]["cash"] = 2 * EOK
        _, _, t = go(Family.model_validate(fam), actions=[CORP, gift(amt)])
        part, direct, levy = (amt - corp_levy(amt)) * .5, amt * .5, corp_levy(amt) * .5
        assert part >= EOK
        due = 0
        for skip in (1, 1.3):
            own = lambda v: ladder(v - 50_000_000, EST) * skip * .97
            due += min(own(part), max(own(direct) - levy, 0))
        assert t.get("gift", 0) == pytest.approx(due, rel=1e-6) and (due == 0) == bites


def test_two_gifts_in_one_year_are_added_together():
    fam, one = two_kids(), 15 * EOK // 10
    assert (one - corp_levy(one)) * .5 < EOK
    a, b = gift(one), gift(one).model_copy(update={"amount": one + 1})
    _, _, t = go(fam, actions=[CORP, a, b])
    whole = (2 * one + 1) * .8 * .5
    assert t["gift"] == pytest.approx(ladder(whole - 50_000_000, EST) * 2.3 * .97, rel=1e-6)


def test_corporate_gift_returns_to_the_estate_for_five_years():
    tax = {}
    for d in (6, 7):
        f = two_kids().model_dump()
        f["assumptions"]["fixed_death_year"] = {"F": d}
        tax[d] = go(Family.model_validate(f), actions=[CORP, gift(2 * EOK, year=1)])[2]["inheritance"]
    assert tax[6] == tax[7]  # 2028년 증여는 2033년부터 더하지 않는다
    f = two_kids().model_dump()
    f["assumptions"]["fixed_death_year"] = {"F": 5}
    near = go(Family.model_validate(f), actions=[CORP, gift(2 * EOK, year=1)])[2]["inheritance"]
    assert near - tax[6] == pytest.approx(2 * EOK * .5 * .97, rel=1e-6)


def test_yearly_cash_gifts_are_added_over_ten_years():
    fam = two_kids()
    each = Action(kind="gift_cash", year=0, source="F", target="K", amount=EOK, repeat=5)
    once = each.model_copy(update={"amount": 5 * EOK, "repeat": 1})
    a, b = go(fam, actions=[each])[2]["gift"], go(fam, actions=[once])[2]["gift"]
    assert a == pytest.approx(b) == pytest.approx(ladder(45e7, EST) * .97)


def test_rules_reject_what_the_engine_cannot_do():
    fam = two_kids()
    code = lambda **p: {f.code for f in check_plan(fam, Plan(id="p", name="p", **p)) if f.level == "reject"}
    assert "HEIR_SALE" in code(sell_after={"없음": 0})
    assert "REPEAT" in code(actions=[Action(kind="sell", year=0, source="F", asset_id="L", repeat=2)])
    assert "NOT_A_CORP" in code(actions=[Action(kind="corp_gift", year=0, source="F", target="K", amount=1)])
    assert "BEYOND_HORIZON" in code(actions=[CORP, gift(EOK, 12)])
    locked = fam.model_copy(update={"assets": [fam.assets[0].model_copy(update={"no_sale": True})]})
    assert "PROTECTED_SALE" in {f.code for f in check_plan(locked, Plan(id="p", name="p", sell_after={"L": 0}))}
    assert not code(actions=[CORP, gift(EOK, 5)], sell_after={"L": 0})
