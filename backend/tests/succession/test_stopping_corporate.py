from datetime import date

import numpy as np
import pytest

from app.succession.corporate import CorpInput, compare, irr
from app.succession.rulebook import RuleBook
from app.succession.stochastic import risk_neutral_paths
from app.succession.stopping import StoppingInput, lsmc, solve

RB = RuleBook(date(2026, 12, 27))
E8 = 100_000_000
BASE = dict(asset_value=10 * E8, other_estate=30 * E8, donor_sex="M", donor_age=75)


def _crr_put(s, k, r, sig, T, n=2000):
    dt = T / n
    u = np.exp(sig * np.sqrt(dt))
    q = (np.exp(r * dt) - 1 / u) / (u - 1 / u)
    j = np.arange(n + 1)
    v = np.maximum(k - s * u ** (2 * j - n), 0)
    for i in range(n - 1, -1, -1):
        j = np.arange(i + 1)
        v = np.maximum(np.exp(-r * dt) * (q * v[1:] + (1 - q) * v[:-1]), k - s * u ** (2 * j - i))
    return v[0]


def test_lsmc_american_put_benchmark():
    s = risk_neutral_paths(36, .06, 0, .2, 50, 1 / 50, 100_000, np.random.default_rng(1))
    v, _ = lsmc(np.maximum(40 - s, 0), s, np.exp(-.06 / 50))
    assert v == pytest.approx(_crr_put(36, 40, .06, .2, 1), rel=.01)
    assert v == pytest.approx(4.478, abs=.05)


@pytest.mark.parametrize("kw", [{}, {"donee_is_heir": False, "generation_gap": 2}, {"mu": -.05}])
def test_dp_policy_simulation_and_lsmc_agree(kw):
    r = solve(StoppingInput(**{**BASE, **kw}), RB)
    tol = 4 * r["policy_simulation"]["se"] + .004 * r["cost_optimal"]
    assert r["policy_simulation"]["mean"] == pytest.approx(r["cost_optimal"], abs=tol)
    assert r["lsmc_check"] == pytest.approx(r["cost_optimal"], rel=.015)


def test_optimal_is_never_worse_than_fixed_rules():
    for age in (65, 80, 92):
        r = solve(StoppingInput(**{**BASE, "donor_age": age}), RB)
        assert r["cost_optimal"] <= min(r["cost_gift_now"], r["cost_never_gift"]) * 1.001


def test_deduction_reset_creates_value_of_waiting():
    k = {**BASE, "asset_value": E8, "mu": .03}
    a = solve(StoppingInput(**k), RB)
    b = solve(StoppingInput(**k, deduction_used=50_000_000, deduction_reset_year=1), RB)
    assert b["cost_optimal"] > a["cost_optimal"]
    assert b["cost_gift_now"] > a["cost_gift_now"]
    assert b["saving_vs_now"] > a["saving_vs_now"]


def test_falling_price_makes_waiting_better_and_rising_price_favours_now():
    up = solve(StoppingInput(**{**BASE, "mu": .08}), RB)
    down = solve(StoppingInput(**{**BASE, "mu": -.08}), RB)
    assert up["gift_now_is_optimal"] and not down["gift_now_is_optimal"]


def test_irr_known_value():
    f = np.array([[-100.], [10.], [110.]])
    assert irr(f)[0] == pytest.approx(.10, abs=1e-6)


def test_corporate_comparison_accounting():
    r = compare(CorpInput(growth_sigma=0, growth_mu=0, income_yield=0, annual_cost=0, setup_cost=0, is_real_estate=False,
                          parent_marginal_estate_rate=0), RB, 200)
    for s in r["structures"]:
        if not s["sources"]["bank_loan"] and s["id"] != "personal_gift":
            assert s["family_wealth_end"] == pytest.approx(10 * E8, rel=1e-6), s["id"]


def test_large_free_parent_loan_triggers_deemed_gift():
    row = lambda k: next(s for s in compare(CorpInput(investment=k * E8), RB, 200)["structures"] if s["id"] == "child_equity_parent_loan")
    assert row(10)["deemed_gift_years"] == 0
    assert row(60)["deemed_gift_years"] > 0


def test_leverage_raises_dispersion_and_default_risk():
    r = {s["id"]: s for s in compare(CorpInput(growth_sigma=.18, bank_rate=.065), RB, 2000)["structures"]}
    a, b = r["parent_equity"], r["parent_equity_bank"]
    assert b["irr_p95"] - b["irr_p5"] > a["irr_p95"] - a["irr_p5"]
    assert b["p_dscr_below_1"] > .5
    assert all(abs(s["roe"]) < 5 for s in r.values())
