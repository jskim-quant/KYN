"""복수 법인, 증자, 감자, 합병. 기대값은 조문 산식으로 손으로 계산했다."""
from datetime import date

import numpy as np
import pytest
from pydantic import ValidationError

from app.succession.demo import EOK, demo_corporate_family
from app.succession.model import Action, Family, Plan
from app.succession.optimize import Optimizer, Settings, template_plans
from app.succession.rulebook import RuleBook
from app.succession.simulate import Simulator, build_market
from app.succession.substance import check_plan
from app.succession.tax import share_tax_value, share_transfer_tax

RB = RuleBook(date(2026, 12, 27))
P27 = RB.params(date(2027, 12, 31))
cap = lambda **k: Action(kind="capital_increase", year=0, **k)


def flat(corps, assets=(), cash=100 * EOK, **kw):
    """부 F, 자녀 K1·K2. 가격·금리·사망 고정, 비용 0."""
    who = lambda i, y, **k: {"id": i, "name": i, "birth_year": y, "sex": "M", "cash": cash, **k}
    return Family.model_validate({
        "name": "t", "members": [who("F", 1960), who("K1", 1990, parent_ids=["F"]), who("K2", 1992, parent_ids=["F"])],
        "corporations": corps, "assets": list(assets),
        "assumptions": dict(horizon=6, mortality="fixed", rate_sigma=0, cash_yield=0, inflation=0, discount_rate=0,
                            settle_at_horizon=False, corp_annual_cost=0, corp_setup_cost=0, capital_change_cost=0,
                            merger_cost=0, cash_reserve=0, portfolio_sigma=0, portfolio_mu=0, portfolio_yield=0) | kw})


def corp(i, holders, cash, founded=2024, cost=0, **k):
    """설립 3년 이상이면 가중평균 평가라 founded=2025(3년 미만 -> 순자산가치)를 써서 1주 가치를 현금과 같게 만들 수 있다."""
    return {"id": i, "name": i, "founded_year": founded, "cash": int(cash), "shareholders": [
        {"owner_id": o, "share": s, "acquisition_cost": cost, "acquisition_year": 2020} for o, s in holders.items()], **k}


def run(fam, *acts, n=4, **kw):
    s = Simulator(fam, build_market(fam, n, 1), RB, check=True, collect_log=True)
    return s, s.run(Plan(id="p", name="p", actions=list(acts), **kw))


def paid(r, *kinds):
    return sum(float(np.max(r.tax_nominal.get(k, 0))) for k in kinds)


# ── 증자 (법 제39조, 영 제29조) ─────────────────────────────

def test_low_price_third_party_issue_hand_calculation():
    """평가액 10억(F 100%), 발행가 50%, K1이 5억 납입 -> 신주 1.0배.
    증자 후 1주 = (10+5)/2 = 7.5억, 이익 = (7.5-5)x1 = 2.5억. 과표 2억 -> 3천만원 x 0.97."""
    s, r = run(flat([corp("A", {"F": 1}, 10 * EOK, 2025)]), cap(source="K1", target="A", shares={"K1": 5 * EOK}, price_ratio=.5))
    row = r.log[0]
    assert row["benefit"] == pytest.approx(2.5 * EOK)
    assert row["gift_tax"] == pytest.approx(30_000_000 * .97)
    assert row["fraction"] == pytest.approx(.5)
    assert s.basis[s.x["A_EQ"], s.e["K1"], 0] * .5 == pytest.approx(7.5 * EOK)  # 납입액 + 과세된 이익 (소득세법 영 제163조 제10항)


def test_statutory_benefit_equals_economic_transfer():
    """초과배정 이익 산식이 주주가 실제로 얻은 가치와 같고, 합계는 0이다. 고가발행도 같다."""
    for ratio in (.4, .8, 1.0, 1.5, 2.0):
        fam = flat([corp("A", {"F": .5, "K1": .3, "K2": .2}, 20 * EOK, 2025)])
        s, r = run(fam, cap(source="K1", target="A", shares={"K1": 6 * EOK, "K2": 1 * EOK}, price_ratio=ratio))
        q, A = s.x["A_EQ"], 27 * EOK
        u = s.units[q, :, 0]
        got = {x["from"]: x["benefit"] for x in r.log if x["kind"] == "capital_increase"}
        for k, u0, paid in (("K1", .3, 6 * EOK), ("K2", .2, EOK)):
            assert got[k] == pytest.approx(u[s.e[k]] * A - u0 * 20 * EOK - paid, abs=2)
        assert u.sum() == pytest.approx(1)
        if ratio == 1:
            assert all(abs(v) < 2 for v in got.values())


def test_proportional_issue_is_tax_free_at_any_price():
    """모두가 지분대로 받으면 발행가가 얼마든 증여가 아니다."""
    for ratio in (.1, 1.0, 2.0):
        _, r = run(flat([corp("A", {"F": .6, "K1": .4}, 10 * EOK, 2025)]),
                   cap(source="F", target="A", shares={"F": 6 * EOK, "K1": 4 * EOK}, price_ratio=ratio))
        assert paid(r, "gift") == 0


def test_high_price_issue_taxes_the_shareholder_who_did_not_subscribe():
    """F가 평가액 2배로 10억 인수 -> 신주 0.5배, 증자 후 1주 20/1.5=13.33억. K1(50%) 이익 = (20-13.33)x0.25 = 1.667억."""
    _, r = run(flat([corp("A", {"F": .5, "K1": .5}, 10 * EOK, 2025)]), cap(source="F", target="A", shares={"F": 10 * EOK}, price_ratio=2))
    gain = (20 - 20 / 1.5) * .25 * EOK
    assert gain == pytest.approx(1.6667 * EOK, rel=1e-3)
    assert r.tax_nominal["gift"][0] == pytest.approx((10_000_000 + (gain - .5 * EOK - EOK) * .2) * .97)


# ── 감자 (법 제39조의2, 영 제29조의2) ───────────────────────

def test_unequal_reduction_hand_calculation():
    """평가액 20억, F 50%를 절반 가격에 전부 소각. 이익 = (20-10)x0.5x지분 100%x1 = 5억.
    차액이 30% 이상이라 기준금액 0. 과표 4.5억 -> 8천만원 x 0.97."""
    fam = flat([corp("A", {"F": .5, "K1": .5}, 20 * EOK, 2025, cost=10 * EOK)])
    s, r = run(fam, Action(kind="capital_reduction", year=0, source="F", target="A", price_ratio=.5))
    assert r.log[0]["cash"] == pytest.approx(5 * EOK)
    assert r.tax_nominal["gift"][0] == pytest.approx(80_000_000 * .97)
    assert s.units[s.x["A_EQ"], s.e["K1"], 0] == pytest.approx(1)
    assert paid(r, "income") == 0  # 받은 5억 < 취득가액 10억


def test_reduction_threshold_is_300m_when_gap_is_under_30_percent():
    """차액 20%, 이익 2억 < 3억 -> 과세 없음. 회사가 2배면 4억 >= 3억 -> 전액 과세."""
    for size, taxed in ((20, False), (40, True)):
        fam = flat([corp("A", {"F": .5, "K1": .5}, size * EOK, 2025, cost=100 * EOK)])
        _, r = run(fam, Action(kind="capital_reduction", year=0, source="F", target="A", price_ratio=.8))
        assert (paid(r, "gift") > 0) == taxed
        if taxed:
            assert r.tax_nominal["gift"][0] == pytest.approx((10_000_000 + (3.5 - 1) * EOK * .2) * .97)


def test_equal_reduction_is_a_dividend_not_a_gift():
    fam = flat([corp("A", {"F": .5, "K1": .5}, 20 * EOK, 2025)])
    _, r = run(fam, Action(kind="capital_reduction", year=0, source="A", target="A", fraction=.1))
    assert paid(r, "gift") == 0 and r.tax_nominal["income"][0] > 0


# ── 합병 (상증세법 제38조, 법인세법 제44조) ─────────────────

def two(owner_a, owner_b, a=20, b=10, **k):
    return flat([corp("A", owner_a, a * EOK, 2025), corp("B", owner_b, b * EOK, 2025)], **k)


merge = lambda **k: Action(kind="merge", year=0, source="B", target="A", **k)


def test_fair_qualified_merger_has_no_gift_or_corporate_tax():
    s, r = run(two({"F": 1}, {"K1": 1}), merge())
    u = s.units[s.x["A_EQ"], :, 0]
    assert u[s.e["F"]] == pytest.approx(2 / 3) and u[s.e["K1"]] == pytest.approx(1 / 3)
    assert paid(r, "gift", "corporate", "income") == 0
    assert r.log[0]["qualified"] == 1


def test_unfair_merger_gift_hand_calculation():
    """A 20억(F), B 10억(K1). 공정비율 0.5의 2배인 1.0으로 합병 -> 합병 후 1주 = 30/2 = 15억.
    K1 이익 = 15-10 = 5억 (기준 min(15x30%, 3억)=3억 이상) -> 과표 4.5억 -> 8천만원 x 0.97."""
    _, r = run(two({"F": 1}, {"K1": 1}), merge(price_ratio=2))
    assert r.log[0]["benefit"] == pytest.approx(5 * EOK)
    assert r.tax_nominal["gift"][0] == pytest.approx(80_000_000 * .97)


def test_merger_benefit_below_threshold_is_not_taxed():
    """비율 1.1배: 합병 후 1주 = 30/1.55 = 19.355억, 이익 = 0.55x19.355-10 = 0.645억 < 3억."""
    _, r = run(two({"F": 1}, {"K1": 1}), merge(price_ratio=1.1))
    assert r.log[0]["benefit"] == pytest.approx((.55 * 30 / 1.55 - 10) * EOK)
    assert paid(r, "gift") == 0


def test_same_shareholders_merger_at_any_ratio_transfers_nothing():
    own = {"F": .5, "K1": .5}
    _, r = run(two(own, own), merge(price_ratio=1.8))
    # 각자 얻은 이익의 절반은 자기 자신에게서 온 것이고, 나머지는 서로 상쇄되지만 법문은 이익만 본다
    assert r.log[0]["benefit"] > 0
    assert np.allclose(r.wealth[0], (300 + 30) * EOK - r.tax_total)


def test_nonqualified_merger_taxes_target_gain_and_shareholder_dividend():
    """B: 건물 시가 10억, 장부 4억. 비적격이면 양도차익 6억 x 20% x 1.1 = 1.32억, 주주 의제배당도 과세."""
    bld = {"id": "X", "name": "X", "kind": "commercial", "market_value": 10 * EOK, "price": {"mu": 0, "sigma": 0},
           "holdings": [{"owner_id": "B", "share": 1, "acquisition_cost": 4 * EOK, "acquisition_year": 2020}]}
    fam = flat([corp("A", {"F": 1}, 20 * EOK, 2025), corp("B", {"K1": 1}, 0, 2025, cost=4 * EOK)], [bld])
    s0, q = run(fam, merge())
    s1, n = run(fam, merge(qualified=False))
    assert paid(q, "corporate") == 0 and paid(q, "income") == 0
    assert n.tax_nominal["corporate"][0] == pytest.approx(1.32 * EOK)
    assert n.tax_nominal["income"][0] > 0
    assert q.tax_nominal["acquisition"][0] == pytest.approx(10 * EOK * P27["merger_acquisition"]["qualified"])
    x, a = s0.x["X"], s0.e["A"]
    assert s0.basis[x, a, 0] == pytest.approx(4 * EOK) and s1.basis[x, a, 0] == pytest.approx(10 * EOK)


def test_corporation_younger_than_one_year_cannot_be_qualified():
    fam = flat([corp("A", {"F": 1}, 20 * EOK, 2025), corp("B", {"K1": 1}, 10 * EOK, 2027)])
    _, r = run(fam, merge())
    assert r.log[0]["qualified"] == 0


def test_absorbing_wholly_owned_subsidiary_issues_no_shares():
    s, r = run(flat([corp("A", {"F": .7, "K1": .3}, 20 * EOK, 2025), corp("B", {"A": 1}, 10 * EOK, 2027)]), merge())
    u = s.units[s.x["A_EQ"], :, 0]
    assert u[s.e["F"]] == pytest.approx(.7) and u.sum() == pytest.approx(1)
    assert r.log[0]["qualified"] == 1 and paid(r, "gift") == 0
    assert s.cash[s.e["A"], 0] > 29.9 * EOK and not s.alive[s.e["B"], 0]


# ── 복수 법인 ───────────────────────────────────────────────

def test_holding_company_value_looks_through_and_is_eliminated():
    fam = flat([corp("H", {"F": 1}, 5 * EOK, 2025), corp("O", {"H": .6, "K1": .4}, 10 * EOK, 2025)])
    s, r = run(fam)
    assert s.mv(s.x["H_EQ"])[0] == pytest.approx(11 * EOK)
    assert r.wealth[0][0] == pytest.approx((300 + 15) * EOK)
    assert s._look_through()[s.e["F"], s.e["O"], 0] == pytest.approx(.6)


@pytest.mark.parametrize("share,exempt", [(.6, 1.0), (.3, .8), (.1, .3)])
def test_intercorporate_dividend_exclusion(share, exempt):
    """자회사 이익 1억을 전액 배당. 모회사는 (1-익금불산입률)만 과세된다."""
    biz = {"id": "Z", "name": "Z", "kind": "business", "market_value": 10 * EOK, "annual_rent": EOK, "price": {"mu": 0, "sigma": 0},
           "holdings": [{"owner_id": "O", "share": 1, "acquisition_cost": 10 * EOK, "acquisition_year": 2020}]}
    fam = flat([corp("H", {"F": 1}, EOK, 2025), corp("O", {"H": share, "K1": 1 - share}, EOK, 2025)], [biz], horizon=1)
    s, r = run(fam, dividend_payout=1.0)
    div = EOK * (1 - .22)
    assert r.tax_nominal["corporate"][0] == pytest.approx(EOK * .22 + div * share * (1 - exempt) * .22)


def test_circular_and_cross_holdings_are_refused():
    with pytest.raises(ValidationError, match="순환출자"):
        flat([corp("A", {"B": 1}, EOK), corp("B", {"A": 1}, EOK)])
    fam = flat([corp("A", {"F": 1}, 20 * EOK, 2025), corp("B", {"A": 1}, 10 * EOK, 2025)])
    _, r = run(fam, cap(source="B", target="A", shares={"B": EOK}))
    assert not r.log  # 자회사는 모회사 주식을 인수할 수 없다


def test_contribution_to_holding_company_taxes_share_transfer():
    """F가 O 주식(10억, 취득 1억)을 H에 현물출자: 양도차익 9억 - 250만원, 3억까지 20%, 초과 25%."""
    fam = flat([corp("H", {"K1": 1}, 5 * EOK, 2025), corp("O", {"F": 1}, 10 * EOK, 2025, cost=EOK)])
    s, r = run(fam, Action(kind="contribute", year=0, source="F", target="H", asset_id="O_EQ"))
    assert r.tax_nominal["cgt"][0] == pytest.approx((.6 * EOK + (6 * EOK - 2_500_000) * .25) * 1.1)
    assert r.tax_nominal["securities"][0] == pytest.approx(10 * EOK * .0035)
    assert s.units[s.x["H_EQ"], s.e["F"], 0] == pytest.approx(10 / 15, rel=1e-3)
    assert paid(r, "gift") == 0


def test_corporate_shareholder_in_unfair_issue_is_rejected_not_ignored():
    fam = flat([corp("H", {"F": 1}, 5 * EOK, 2025), corp("O", {"H": 1}, 10 * EOK, 2025)])
    _, r = run(fam, cap(source="K1", target="O", shares={"K1": 3 * EOK}, price_ratio=.5))
    assert r.unsupported


def test_everything_together_keeps_the_consolidated_identity():
    """확률 경로 전체에서 모든 법인 거래와 상속이 항등식을 지킨다."""
    fam = demo_corporate_family()
    acts = [Action(kind="found_corp", year=0, source="K1", target="HC", shares={"K1": EOK, "K2": EOK}),
            Action(kind="family_loan", year=0, source="F", target="HC", amount=2 * EOK, loan_rate=0),
            Action(kind="contribute", year=1, source="F", target="HC", asset_id="OP_EQ", fraction=.5),
            cap(source="K2", target="RE", shares={"K2": 50_000_000}, price_ratio=.7),
            Action(kind="gift_asset", year=2, source="F", target="K2", asset_id="OP_EQ", fraction=.3),
            Action(kind="capital_reduction", year=3, source="F", target="OP", fraction=.2, price_ratio=.9),
            Action(kind="merge", year=4, source="RE", target="OP", price_ratio=1.0),
            Action(kind="merge", year=6, source="OP", target="HC", qualified=False)]
    for payout in (0, .5):
        s, r = run(fam, *acts, n=300, dividend_payout=payout)
        assert {"contribute", "capital_increase", "capital_reduction", "merge", "inheritance"} <= {x["kind"] for x in r.log}
        assert np.isfinite(r.settled).all()
        for c in range(s.nm, s.E):
            total = s.units[s.eq(c)].sum(0)
            assert np.all(np.isclose(total, 1, atol=1e-6) | np.isclose(total, 0, atol=1e-6))


# ── 평가·세율·제약 ──────────────────────────────────────────

def test_2026_amendment_of_asset_heavy_share_valuation():
    """자산의 80% 이상이 부동산인 법인: 2026-02-27 전에는 순자산가치, 이후에는 가중평균과 순자산가치 중 큰 금액."""
    old, new = RB.params(date(2026, 1, 1)), P27
    args = dict(nav=10 * EOK, earnings=3 * EOK, re_ratio=.9, age=10)
    assert share_tax_value(*args.values(), old) == pytest.approx(10 * EOK)
    assert share_tax_value(*args.values(), new) == pytest.approx((2 * 30 + 3 * 10) / 5 * EOK)
    assert share_tax_value(10 * EOK, 0, .9, 10, new) == pytest.approx(10 * EOK)
    assert share_tax_value(10 * EOK, 0, 0, 10, new, .85) == pytest.approx(10 * EOK)  # 지주회사
    assert share_tax_value(10 * EOK, 0, 0, 10, new, .5) == pytest.approx(8 * EOK)


def test_share_transfer_rates():
    assert share_transfer_tax(5 * EOK + 2_500_000, 5, P27) == pytest.approx((.6 + .5) * EOK * 1.1)
    assert share_transfer_tax(EOK + 2_500_000, .5, P27, sme=False) == pytest.approx(.3 * EOK * 1.1)


def codes(fam, *acts):
    return {f.code for f in check_plan(fam, Plan(id="p", name="p", actions=list(acts))) if f.level == "reject"}


def test_invalid_corporate_deals_are_rejected():
    fam = demo_corporate_family()
    assert "NOT_A_CORP" in codes(fam, cap(source="F", target="K1", shares={"F": 1}))
    assert "CORP_LENDING" in codes(fam, Action(kind="family_loan", year=0, source="OP", target="K1", amount=EOK))
    assert "HIGH_REDUCTION" in codes(fam, Action(kind="capital_reduction", year=0, source="F", target="OP", price_ratio=1.2))
    assert "BUSINESS" in codes(fam, Action(kind="sell", year=0, source="OP", asset_id="BIZ"))
    assert "CORP_MISSING" in codes(fam, Action(kind="merge", year=0, source="RE", target="OP"),
                                   cap(source="F", target="RE", shares={"F": 1}).model_copy(update={"year": 2}))
    assert "CORP_MISSING" in codes(fam, Action(kind="invest", year=0, source="ZZ")) or "UNKNOWN_PARTY" in codes(fam, Action(kind="invest", year=0, source="ZZ"))
    assert "NO_SHAREHOLDER" in codes(fam, cap(source="F", target="OP"))


def test_corporate_family_produces_corporate_strategies():
    fam = demo_corporate_family()
    plans = {p.code: p for p in template_plans(fam)}
    assert {"C01", "C03", "C04", "C06", "C07", "C08"} <= set(plans)
    o = Optimizer(fam, settings=Settings(paths=300, search_paths=100, beam=3, depth=2, pool=8))
    out = o.run()
    assert out["benchmark"].plan.code == "S01"
    merged = next(e for e in out["evaluated"] if e.plan.code == "C06")
    assert any(x["kind"] == "merge" for x in merged.result.log)
    assert any(f.code == "MERGER" and f.level == "expert_review" for f in merged.findings)
