"""PHASE 16: 지역 자료, 대출 심사, 공실, 스트레스, 확률적 다목적 최적화."""
import numpy as np
import pytest

from app.succession import frontier, regions, stress
from app.succession.demo import demo_family
from app.succession.frontier import Frontier, FrontierRequest, Space, World, choose, nondominated, rank, tail, upper, volume, worst_mean
from app.succession.model import Action, Credit, Plan, Vacancy
from app.succession.simulate import Simulator, build_market
from app.succession.substance import check_plan

EOK = 10 ** 8


def family(credit=None, **asset):
    f = demo_family()
    if asset:
        f = f.model_copy(update={"assets": [a.model_copy(update=asset) if a.id == "BLDG" else a for a in f.assets]})
    return f.model_copy(update={"assumptions": f.assumptions.model_copy(update={"credit": credit})})


@pytest.fixture(scope="module")
def world():
    return World(family(Credit()), "promulgated", 7)


# ── 지역 ────────────────────────────────────────────────────

def test_every_region_gives_a_conservative_estimate_with_sources():
    assert len(regions.names()) == 17
    for r in regions.names():
        for k in ("land", "home", "commercial"):
            e = regions.estimate(r, k)
            assert -.05 < e["price"]["mu"] < .05 and .05 < e["price"]["sigma"] < .2
            assert all(b["source"] and b["confidence"] in {"보통", "낮음", "가정"} for b in e["basis"])
            assert (e["vacancy"] is not None) == (k == "commercial")


def test_regional_drift_is_below_the_historical_mean_and_missing_data_is_flagged():
    years, r = regions._returns("서울", "land")
    assert years[0] == 1998 and regions.estimate("서울", "land")["price"]["mu"] < np.expm1(r.mean())
    flag = lambda x: next(b["confidence"] for b in regions.estimate(x, "land")["basis"] if b["name"] == "시군구 차이")
    assert flag("전남") == "가정" and flag("서울") == "보통"
    with pytest.raises(ValueError):
        regions.estimate("전국", "land")


# ── 공실과 대출 ─────────────────────────────────────────────

def test_vacancy_starts_at_todays_rent_and_moves_toward_the_mean():
    f = family(vacancy=Vacancy(now=.1, mean=.3, sd=0, speed=.5))
    mk = build_market(f, 200, 1)
    k = [a.id for a in f.assets].index("BLDG")
    assert np.allclose(mk.rent[k, 0], 1) and np.allclose(mk.rent[k, 1], .8 / .9) and np.all(np.diff(mk.rent[k, :, 0]) < 0)
    assert np.array_equal(mk.index, build_market(family(), 200, 1).index)  # 공실을 넣어도 가격 경로는 그대로다


def test_no_credit_model_keeps_the_old_market_and_result():
    f, p = family(), Plan(id="B", name="B")
    from app.succession.rulebook import RuleBook
    from datetime import date
    mk = build_market(f, 200, 3)
    assert mk.credit is None and mk.rent is None
    r = Simulator(f, mk, RuleBook(date(2026, 12, 27))).run(p)
    assert not r.refinance_failed.any() and not r.loan_denied.any()


def test_approved_loan_never_exceeds_collateral_and_falls_with_rates(world):
    c = world.fam.assumptions.credit
    s = Simulator(world.fam, world.market(400, 1), world.rb)
    s._reset(Plan(id="B", name="B"))
    s.t = 0
    k, i = s.x["BLDG"], s.e["GF"]
    got = s._approved(k, i)
    assert (got <= 25 * EOK * .5 * c.ltv + 1).all() and ((got == 0).mean() == pytest.approx(c.refusal, abs=.05))
    s.mk = stress.shocked(world.fam, s.mk, stress.Shock("", "", "", rate=.05))
    s.t = stress.WHEN
    before = Simulator(world.fam, world.market(400, 1), world.rb)
    before._reset(Plan(id="B", name="B"))
    before.t = stress.WHEN
    assert s._approved(k, i).mean() < before._approved(k, i).mean()


def test_borrow_action_receives_only_what_the_bank_approves(world):
    p = Plan(id="a", name="a", actions=[Action(kind="borrow", year=0, source="GF", asset_id="LAND", amount=17 * EOK)])
    r = world.simulate(p, world.market(400, 1))
    row = next(x for x in r.log if x["kind"] == "borrow")
    assert row["debt"] < 17 * EOK and r.loan_denied.mean() > .9


def test_repay_reduces_debt_and_refinancing_risk(world):
    sell = [Action(kind="sell", year=0, source="GF", asset_id="LAND"), Action(kind="invest", year=0, source="GF")]
    pay = Action(kind="repay", year=0, source="GF", asset_id="BLDG")
    a = world.simulate(Plan(id="a", name="a", actions=sell), world.market(400, 1), trace=True)
    b = world.simulate(Plan(id="b", name="b", actions=[sell[0], pay, sell[1]]), world.market(400, 1), trace=True)
    assert np.allclose(a.path["debt"][0] - b.path["debt"][0], 2.5 * EOK)
    assert np.allclose(a.wealth[0], b.wealth[0], rtol=2e-3) and b.refinance_failed.mean() <= a.refinance_failed.mean() and b.shortfall.mean() <= a.shortfall.mean()


def test_invest_weight_shrinks_risk(world):
    acts = [Action(kind="sell", year=0, source="GF", asset_id="LAND"), Action(kind="invest", year=0, source="GF")]
    run = lambda w: world.simulate(Plan(id="a", name="a", actions=acts, invest_weight=w), world.market(400, 1)).settled
    assert run(0).std() < run(.5).std() < run(1).std()


# ── 위험 척도 ───────────────────────────────────────────────

def test_tail_and_kl_worst_mean_match_closed_forms():
    x = np.random.default_rng(1).standard_normal(400_000)
    var, es = tail(x, .99)
    assert var == pytest.approx(2.326, abs=.02) and es == pytest.approx(2.665, abs=.03)
    # 정규분포에서 KL 거리 r 안의 가장 불리한 평균은 mu - sd sqrt(2r)
    assert worst_mean(100 + 10 * x, .05) == pytest.approx(100 - 10 * np.sqrt(.1), abs=.1)
    assert tail(np.arange(10.0), .85)[1] == pytest.approx((9 + .5 * 8) / 1.5)


def test_upper_bound_covers_the_true_probability():
    hits = np.random.default_rng(2).binomial(400, .05, 5000)
    assert np.mean([upper(h / 400, 400) >= .05 for h in hits]) >= .94


# ── 다목적 선택 ─────────────────────────────────────────────

def test_ranking_puts_feasible_first_and_finds_the_pareto_front():
    F = np.array([[1, 4], [2, 2], [4, 1], [3, 3], [0, 0]], float)
    level, _ = rank(F, np.array([0, 0, 0, 0, 1.0]))
    assert list(level[:3]) == [0, 0, 0] and level[3] == 1 and level[4] == 2
    assert list(nondominated(F[:4])) == [True, True, True, False]
    assert volume(np.array([[0.0, 0.0]]), np.zeros(2), np.ones(2)) == 1.0


def _pt(i, tax, short, n=1, **k):
    acts = [Action(kind="gift_cash", year=y, source="GF", target="P1", amount=EOK) for y in range(n)]
    m = {"tax": tax, "wealth": -tax, "worst": -tax, "short_hi": short, "cvar99": 0}
    return {"id": i, "plan": Plan(id=i, name=i, actions=acts), "m": m, "hard": k.get("hard", []), "review": k.get("review", [])}


def test_choice_is_constrained_not_weighted():
    pts = [_pt("risky", 1e9, .4), _pt("safe", 3e9, .01), _pt("illegal", 0, 0, hard=["CIRCULAR"]), _pt("unclear", 0, 0, review=["x"])]
    hold = {"cvar99": 1e9}
    assert choose(pts, "tax", .05, hold)["id"] == "safe" and choose(pts, "tax", 1.0, hold)["id"] == "risky"
    assert choose(pts, "tax", .001, hold) is None
    assert choose([_pt("many", 1.000e9, 0, 5), _pt("few", 1.001e9, 0, 1)], "tax", .05, hold)["id"] == "few"


def test_space_makes_valid_varied_plans_and_never_uses_sold_assets():
    f = family(Credit())
    sp = Space(f, 3)
    plans = sp.start(64)
    kinds = {a.kind for p in plans for a in p.actions}
    assert {"sell", "borrow", "gift_asset", "gift_cash", "found_corp", "family_loan", "repay"} <= kinds
    grown = plans + [sp.mutate(sp.cross(plans[i], plans[i + 1])) for i in range(60)]
    for p in grown:
        sold = {(a.asset_id, a.source) for a in p.actions if a.kind == "sell"}
        assert not any((a.asset_id, a.source) in sold and a.kind != "sell" and a.year >= 0 for a in p.actions)
        Plan.model_validate(p.model_dump())
    assert sum(not any(x.level == "reject" for x in check_plan(f, p)) for p in grown) > 60


def test_simplify_merges_gifts_down_to_the_limit():
    sp = Space(family(Credit()), 4)
    g = lambda y: Action(kind="gift_asset", year=y, source="GF", target="P1", asset_id="LAND", fraction=.1, donor_pays_tax=True)
    p = Plan(id="a", name="a", actions=[g(y) for y in range(12)])
    q = sp.simplify(p)
    assert frontier.deals(q) <= frontier.MAX_DEALS and max(a.fraction for a in q.actions) >= .19


# ── 스트레스 ────────────────────────────────────────────────

def test_shocks_move_only_what_they_name(world):
    mk = world.market(400, 1)
    a = stress.shocked(world.fam, mk, stress.Shock("", "", "", estate=-.3))
    assert np.allclose(a.index[0, 2:] / mk.index[0, 2:], .7) and np.array_equal(a.index[:, :2], mk.index[:, :2])
    assert np.array_equal(a.index[-1], mk.index[-1]) and np.array_equal(a.rate, mk.rate)
    h = stress.shocked(world.fam, mk, stress.HISTORICAL[0])
    assert np.allclose(h.index[0, 2] / h.index[0, 1], 1 - .136)          # 1998년 전국 지가 -13.6%
    assert np.allclose(h.index[0, 6] / h.index[0, 5], mk.index[0, 6] / mk.index[0, 5])
    assert all("probability" not in s.__dataclass_fields__ for s in stress.HYPOTHETICAL)


def test_worse_shocks_cost_more_and_law_change_waits(world):
    mk, hold = world.market(400, 3), frontier.HOLD
    go = lambda s: stress.run(world.fam, mk, world.rb, s, hold, world.df)
    calm = go(stress.Shock("", "", ""))
    assert go(stress.Shock("", "", "", estate=-.4))["wealth"] < go(stress.Shock("", "", "", estate=-.2))["wealth"] < calm["wealth"]
    assert go(stress.HYPOTHETICAL[6])["tax"] > calm["tax"]
    from datetime import date
    law, y = stress.LaterLaw(world.rb, 2029), date(2028, 12, 31)
    assert law.params(y) == world.rb.params(y)
    assert law.params(date(2029, 12, 31))["inheritance_deduction"]["lump_sum"] == 250_000_000


def test_bisection_reports_the_breaking_point():
    assert stress._bisect(lambda x: x > .1234, 0, 1, 20)[1] == pytest.approx(.1234, abs=1e-4)
    assert stress._bisect(lambda x: False, 0, 1)[0] == "never" and stress._bisect(lambda x: True, 0, 1)[0] == "already"


# ── 전체 ────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def result():
    return Frontier(FrontierRequest(family=demo_family(), depth="quick"), workers=1).result()


def test_same_seed_gives_the_same_answer(result):
    again = Frontier(FrontierRequest(family=demo_family(), depth="quick"), workers=2).result()
    assert again["stops"] == result["stops"] and [p["m"] for p in again["points"]] == [p["m"] for p in result["points"]]


def test_recommendations_obey_every_constraint(result):
    pts = {p["id"]: p for p in result["points"]}
    for eps, row in result["stops"].items():
        for i in filter(None, row.values()):
            p = pts[i]
            assert not p["hard"] and not p["review"] and p["checked"]
            assert frontier.deals(Plan.model_validate(p["plan"])) <= frontier.MAX_DEALS
            assert float(eps) >= 1 or p["m"]["short_hi"] <= float(eps)
            assert p["m"]["wealth_gain"] >= -1e6 and "holdout" in p


def test_new_engine_is_at_least_as_good_as_the_simple_one_on_the_choice_sample(result):
    pts = {p["id"]: p["m"] for p in result["points"]}
    wide = {r["method"]: r for r in result["compare"] if r["eps"] == 1.0}
    new, old = wide["새 엔진"]["tax"], wide["전략 틀만 비교"]["tax"]
    assert pts[new["id"]]["tax"] <= pts[old["id"]]["tax"] * (1 + 2 * frontier.SIMPLER)


def test_metrics_are_ordered_and_the_label_is_honest(result):
    for p in result["points"]:
        m = p["m"]
        assert m["cvar95"] <= m["cvar99"] + 1 <= m["cvar995"] + 2 and m["var95"] <= m["cvar95"] + 1 and m["forced"] <= m["short"] + 1e-9 and m["worst"] <= m["wealth"] + 1
    assert result["search"]["gap"] is None and result["search"]["label"] == "근사 최적해"
    h = [x["volume"] for x in result["search"]["history"]]
    assert all(b >= a - 1e-9 for a, b in zip(h, h[1:]))


def test_rolling_policy_uses_only_the_price_seen_that_year(result):
    w = result["rolling"]
    assert w["low"] < w["high"] and w["year"] == 2032 and (not w["useful"] or w["tax_cut"] > 2 * w["tax_se"])
