"""PHASE 3: 새 확률 모형과 분산 감소, 자료 추정을 이론값이나 만든 자료로 확인한다."""
import numpy as np
import pytest

from app.succession import calibrate as cal
from app.succession import stochastic as st
from app.succession.demo import demo_family
from app.succession.model import Family, MacroFactors, Plan
from app.succession.precision import PrecisionRequest, Runner, controls, pairs, refine, regress
from app.succession.rulebook import RuleBook
from app.succession.simulate import Simulator, build_market, correlation
from datetime import date

N = 200_000


def test_cir_matches_theoretical_moments_and_never_goes_negative():
    k, th, s, x0, T = .24, .026, .054, .0325, 10
    x = st.cir_paths(x0, th, k, s, np.random.default_rng(1).standard_normal((T, N)))[-1]
    d = np.exp(-k * T)
    assert x.min() >= 0
    assert x.mean() == pytest.approx(th + (x0 - th) * d, rel=.005)
    assert x.var() == pytest.approx(s * s / k * (x0 * (d - d * d) + th / 2 * (1 - d) ** 2), rel=.02)


def test_cir_survives_when_feller_condition_fails():
    x = st.cir_paths(.01, .01, .2, .15, np.random.default_rng(2).standard_normal((20, N)))
    assert np.isfinite(x).all() and x.min() == 0
    assert x[-1].mean() == pytest.approx(.01, rel=.03)


def test_pca_rotation_is_orthogonal_and_sobol_keeps_the_distribution():
    R = st.pca_rotation(15)
    assert np.allclose(R @ R.T, np.eye(15))
    z, u = st.sobol_normals(5, 3, 2, 2 ** 13, 1)
    assert np.allclose(np.cov(z.reshape(15, -1)), np.eye(15), atol=.03)
    assert u.mean(1) == pytest.approx([.5, .5], abs=1e-3)


def test_macro_factor_correlation():
    m = MacroFactors(land_stock=.2, land_rate=.3, stock_rate=-.2, land_share=.6, stock_share=.7)
    c = st.factor_correlation(["re", "re", "fin"], m)
    assert c[0, 1] == pytest.approx(.6) and c[0, 2] == pytest.approx(np.sqrt(.42) * .2) and c[2, 3] == pytest.approx(-.2 * np.sqrt(.7))
    with pytest.raises(ValueError):
        MacroFactors(land_stock=.9, land_rate=.9, stock_rate=-.9)
    f = demo_family()
    g = f.model_copy(update={"assumptions": f.assumptions.model_copy(update={"macro": m})})
    assert correlation(g)[0, 1] == pytest.approx(.6) and not np.allclose(correlation(g), correlation(f))


def test_valuation_error_keeps_mean_and_widens_today():
    f = demo_family().model_copy(deep=True)
    f.assets[0].price.value_se = .1
    x = build_market(f, 40_000, 1).index[0, 0]
    assert x.mean() == pytest.approx(1, abs=.003) and np.log(x).std() == pytest.approx(.1, rel=.03)


def test_controls_have_zero_mean_and_regression_is_unbiased():
    f = demo_family()
    c = controls(f, build_market(f, 100_000, 3))
    assert (np.abs(c.mean(1)) < 5 * pairs(c).std(1) / np.sqrt(50_000)).all()
    rng = np.random.default_rng(4)
    x = rng.standard_normal((1, 20_000))
    m, se, gain = regress(3 + 2 * x[0] + rng.standard_normal(20_000), x)
    assert m == pytest.approx(3, abs=4 * se) and gain == pytest.approx(5, rel=.1)


@pytest.fixture(scope="module")
def req():
    p = Plan(id="g", name="g", actions=[{"kind": "gift_asset", "year": 0, "source": "GF", "target": "C1", "asset_id": "LAND", "fraction": .05, "donor_pays_tax": True}])
    return PrecisionRequest(family=demo_family(), plan=p, paths=20_000, seed=5)


def test_precision_is_reproducible_and_agrees_with_a_plain_run(req):
    a, b = refine(req), refine(req)
    a.pop("seconds"), b.pop("seconds")
    assert a == b
    f = req.family
    mk, rb = build_market(f, 20_000, 99), RuleBook(date(2026, 12, 27))
    d = Simulator(f, mk, rb).run(req.plan).settled - Simulator(f, mk, rb).run(Plan(id="B", name="B")).settled
    se = pairs(d).std() / 100
    assert a["difference"]["wealth"]["mean"] == pytest.approx(d.mean(), abs=4 * np.hypot(se, a["difference"]["wealth"]["se"]))
    q = a["plan"]["quantiles"]
    assert all(v["lo"] <= v["value"] <= v["hi"] for v in q.values()) and q["p5"]["value"] < q["p50"]["value"]
    assert a["sources"][0]["removed"] == 0


def test_qmc_batches_agree_with_monte_carlo(req):
    r = Runner(req, RuleBook(date(2026, 12, 27)))
    q = np.array([r.batch(7, i, 2048, True)["plan"]["settled"].mean() for i in range(12)])
    m = r.batch(8, 0, 20_000)["plan"]["settled"]
    assert q.mean() == pytest.approx(m.mean(), abs=4 * np.hypot(q.std(ddof=1) / 12 ** .5, pairs(m).std() / 100))


def test_calibration_recovers_known_parameters():
    rng = np.random.default_rng(6)
    r = rng.normal(np.log(1.04) - .005, .1, 4000)
    f = cal.fit(list(range(4000)), r)
    assert f["mu"] == pytest.approx(.04, abs=.006) and f["sigma"] == pytest.approx(.1, rel=.05) and f["mu_se"] == pytest.approx(.1 / 4000 ** .5, rel=.15)


def test_unsmoothing_recovers_true_volatility():
    rng = np.random.default_rng(7)
    true, r = rng.normal(0, .1, 5000), np.zeros(5000)
    for t in range(1, 5000):
        r[t] = .5 * r[t - 1] + .5 * true[t]
    assert cal.unsmoothed_sd(r, cal.smoothing(r)) == pytest.approx(.1, rel=.06) and r.std() < .07


def test_mean_reversion_is_not_found_in_random_walks():
    rng = np.random.default_rng(8)
    hits = np.mean([cal.reversion_p(rng.standard_normal(30), 400) < .05 for _ in range(200)])
    assert hits < .11
    x = np.zeros(61)
    for t in range(1, 61):
        x[t] = .2 * x[t - 1] + rng.normal()
    assert cal.reversion_p(np.diff(x)) < .01


def test_walk_forward_never_looks_ahead():
    r = np.random.default_rng(9).normal(.03, .05, 40)
    a = cal.walk_forward(r)
    changed = r.copy()
    changed[30:] += 1
    b = cal.walk_forward(changed)
    assert a["rows"][:20] == b["rows"][:20] and a["rows"][21:] != b["rows"][21:]


def test_published_series_are_complete():
    for k, first, last in (("land", 1998, 2025), ("kospi", 1990, 2025), ("base_rate", 1999, 2026)):
        assert sorted(cal.series()[k]["values"]) == list(range(first, last + 1))
    v = cal.series()["kospi"]["values"]
    assert v[2025] / v[2024] - 1 == pytest.approx(.756, abs=.001)   # 거래소 발표 75.6%


def test_paste_index_and_transactions():
    idx = "연도,지수\n" + "\n".join(f"{y},{100 * 1.05 ** (y - 2010):.4f}" for y in range(2010, 2022))
    assert cal.fit_text(idx)["mu"] == pytest.approx(.05, abs=1e-4)
    rows = ["시군구\t계약면적(㎡)\t계약년월\t거래금액(만원)"]
    rng = np.random.default_rng(1)
    for y in range(2014, 2026):
        rows += [f"가상시 가상동\t{a:.1f}\t{y}{1 + i % 12:02d}\t\"{a * 100 * 1.03 ** (y - 2014) * np.exp(rng.normal(0, .2)):,.0f}\"" for i, a in enumerate(rng.uniform(50, 500, 200))]
    f = cal.fit_text("\n".join(rows))
    assert f["n"] == 11 and f["mu"] == pytest.approx(.03, abs=.015) and f["within_year_sd"] == pytest.approx(.2, rel=.1)
    for bad in ("2020,100\n2021,103", "\n".join(f"{y},{y - 2015}" for y in range(2010, 2022)), "\n".join(f"{y},100" for y in range(2010, 2022) if y != 2015)):
        with pytest.raises(ValueError):
            cal.fit_text(bad)


def test_rate_and_macro_fits():
    r, m = cal.rate_fit(), cal.macro_fit()
    assert .005 < r["cir"]["theta"] < .06 and r["now"] == .0325 and r["cir"]["feller"]
    assert all(m["lo"][k] <= m["corr"][k] <= m["hi"][k] for k in m["corr"])
    MacroFactors(**m["corr"])
    f = demo_family().model_dump(mode="json")
    f["assumptions"].update(rate_model="cir", rate_now=r["now"], rate_mean=r["cir"]["theta"], rate_kappa=r["cir"]["kappa"], rate_sigma=r["cir"]["sigma"], macro=m["corr"])
    mk = build_market(Family.model_validate(f), 2000, 1)
    assert mk.rate[0].max() == 0 and mk.rate.min() >= -r["now"] - 1e-12
