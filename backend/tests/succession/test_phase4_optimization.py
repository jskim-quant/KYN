"""PHASE 4: 작은 문제를 전수 탐색한 답과 비교하고, 제약과 정보 순서를 확인한다."""
from datetime import date

import numpy as np
import pytest

from app.succession import mathopt
from app.succession.demo import EOK, demo_family
from app.succession.model import Plan
from app.succession.multistop import Tranches, solve_split
from app.succession.optimize import Optimizer, Settings
from app.succession.rulebook import RuleBook
from app.succession.simulate import build_market
from app.succession.stopping import StoppingInput, solve
from app.succession.tax import estate_gift_tax

RB = RuleBook(date(2026, 12, 27))


@pytest.fixture(scope="module")
def model():
    f = demo_family()
    return mathopt.GiftModel(f, RB, build_market(f, 400, 1), ["GF", "GM"], scenarios=12)


def test_epigraph_equals_the_tax_table(model):
    for base in (0, .5, 1, 3, 7, 12, 45):
        p = mathopt.Program()
        x = p.var(ub=100)
        p.add({x: 1.0}, lo=base, hi=base)
        u = model._tax(p, {x: 1.0}, 0.0, 0, 1.0)
        assert p.solve().x[u] * EOK == pytest.approx(float(estate_gift_tax(base * EOK, model.P[0])), abs=10)


def test_lp_beats_random_feasible_points_and_mip_respects_limits(model):
    p, x, b = model.build()
    best = p.solve()
    rng = np.random.default_rng(1)
    for _ in range(15):
        q, xi, _ = model.build()
        v = rng.dirichlet(np.ones(len(xi) + 1))[:-1] * rng.uniform(0, .1)
        for i, z in zip(xi, v):
            q.add({int(i): 1.0}, lo=z, hi=z)
        r = q.solve()
        assert r.x is None or r.fun >= best.fun - 1e-6
    p, x, b = model.build(mips=True)
    r = p.solve()
    used = r.x[x] > 1e-6
    lot = np.array([model.value(g.holding, 0, 0) for g in model.gifts])
    assert used.sum() <= mathopt.MAX_TRADES and (r.x[x] * lot)[used].min() >= .999
    assert r.fun >= best.fun - 1e-6                     # 제약이 늘면 더 좋아질 수 없다


def test_robust_minimizes_the_worst_regret(model):
    r, x, _, info = mathopt.robust(model)
    cases = [model.build(shock=s, early=e) for _, s, e in mathopt.CASES]
    best = [p.solve().fun for p, _, _ in cases]

    def regret(v):
        out = []
        for (_, s, e), b in zip(mathopt.CASES, best):
            p, xi, _ = model.build(shock=s, early=e)
            for i, z in zip(xi, v):
                p.add({int(i): 1.0}, lo=max(z - 1e-5, 0), hi=z + 1e-5)
            r = p.solve()
            out.append(np.inf if r.x is None else r.fun - b)   # 그 가정에서는 세금 낼 돈이 없는 배분
        return max(out)

    base = cases[0][0].solve().x[cases[0][1]]
    assert regret(r.x[x]) == pytest.approx(info["regret"] / EOK, abs=1e-3)
    assert info["regret"] / EOK <= regret(base) + 1e-4


def test_no_gift_when_recipient_is_excluded():
    f = demo_family().model_copy(deep=True)
    f.assets[0].recipients = ["C2"]
    f.assets[1].no_transfer = True
    g = mathopt.GiftModel(f, RB, build_market(f, 100, 1), ["GF", "GM"])
    assert {x.donee for x in g.gifts} == {"C2"}


def test_bayes_finds_the_peak_of_a_known_function():
    f = lambda u: None if u[0] > .9 else -((u[0] - .3) ** 2 + (u[1] - .7) ** 2)
    u, v, n = mathopt.bayes(f, 2, np.array([.8, .2]), 40)
    assert n == 40 and v > -.002 and np.allclose(u, [.3, .7], atol=.05)


def test_optimizer_reports_every_method_and_keeps_candidates_feasible():
    o = Optimizer(demo_family(), RB, Settings(paths=1000, search_paths=200, beam=3, depth=2, pool=8))
    r = o.run()
    assert [m["method"] for m in r["methods"]] == ["BEAM", "LP", "MIP", "ROBUST", "BAYES"]
    ev = {e.plan.id: e for e in r["evaluated"]}
    for m in r["methods"]:
        if m["plan_id"]:
            assert not ev[m["plan_id"]].rejected
    assert any(m["plan_id"] for m in r["methods"] if m["method"] in {"LP", "MIP", "ROBUST"})


BIG = StoppingInput(asset_value=int(20 * EOK), other_estate=int(10 * EOK), donor_sex="F", donor_age=60, spouse_alive=False, horizon=20, sigma=.15)


def test_one_tranche_equals_the_single_stopping_problem():
    a = solve(BIG, RB)
    g = Tranches(BIG, RB, 1)
    v = float(np.interp(np.log(BIG.asset_value), np.log(g.s), g.solve()[0]))
    assert v == pytest.approx(a["cost_optimal"], rel=.005)


def test_splitting_never_costs_more_and_matches_its_forward_simulation():
    r = solve_split(BIG, RB)
    p, dp = r["policies"], r["dp"]
    assert dp["split"] <= dp["once"] * 1.001
    assert p["split"]["cost"] == pytest.approx(dp["split"], rel=.01)
    assert p["split"]["cost"] <= min(p[k]["cost"] for k in ("now", "never", "decade")) + 3 * p["split"]["se"]
    assert sum(x["share"] for x in r["plan"]) <= 1 + 1e-9


def test_policy_uses_only_past_prices():
    """미래 가격만 바꾸면 그 전의 결정은 그대로여야 한다."""
    g = Tranches(BIG, RB, 3, 41)
    f = g.rule(g.solve()[1])
    rng = np.random.default_rng(1)
    S = BIG.asset_value * np.exp(np.cumsum(rng.normal(0, .15, (21, 500)), 0))
    T = S.copy()
    T[8:] *= 300
    u = rng.random((20, 500))
    a, b = g.simulate(f, S, u)[1], g.simulate(f, T, u)[1]
    assert np.array_equal(a[:8], b[:8]) and not np.array_equal(a, b)
