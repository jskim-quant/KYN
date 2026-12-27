import numpy as np
import pytest

from app.succession import mortality, stochastic as st
from app.succession.model import PriceModel

N = 200_000


def _paths(model, steps=10, seed=1):
    rng = np.random.default_rng(seed)
    return st.price_paths([model], st.correlated_normals(rng, steps, np.eye(1), N), rng)[0]


def test_gbm_mean_and_variance():
    s = _paths(PriceModel(mu=.05, sigma=.2))[-1]
    assert s.mean() == pytest.approx(1.05 ** 10, rel=.01)
    assert np.log(s).var() == pytest.approx(.04 * 10, rel=.02)


@pytest.mark.parametrize("m", [
    PriceModel(kind="jump", mu=.04, sigma=.1, jump_intensity=.3, jump_mean=-.2, jump_sd=.1),
    PriceModel(kind="mean_reverting", mu=.03, sigma=.1, kappa=.3)])
def test_expected_growth_is_mu_for_every_model(m):
    assert _paths(m)[-1].mean() == pytest.approx((1 + m.mu) ** 10, rel=.01)


def test_correlation_and_psd_check():
    c = np.array([[1, .6], [.6, 1.]])
    z = st.correlated_normals(np.random.default_rng(2), 1, c, N)[0]
    assert np.corrcoef(z)[0, 1] == pytest.approx(.6, abs=.01)
    with pytest.raises(ValueError, match="PSD"):
        st.validate_correlation([[1, .9, -.9], [.9, 1, .9], [-.9, .9, 1]])
    st.cholesky_psd(np.ones((3, 3)))


def test_t_copula_has_tail_dependence_and_normal_marginals():
    c = np.array([[1, .5], [.5, 1.]])
    g = st.correlated_normals(np.random.default_rng(3), 1, c, N)[0]
    t = st.correlated_normals(np.random.default_rng(3), 1, c, N, t_dof=3)[0]
    tail = lambda z: np.mean((z[0] < -2.326) & (z[1] < -2.326)) / .01
    assert tail(t) > tail(g) * 1.5
    assert t[0].std() == pytest.approx(1, abs=.02)


def test_discounted_gains_martingale_under_q_but_not_p():
    dt, r, q, sig = .25, .03, .01, .2
    tt = np.arange(21)[:, None] * dt
    s = st.risk_neutral_paths(100, r, q, sig, 20, dt, N, np.random.default_rng(4))
    assert st.martingale_test(np.exp(-(r - q) * tt) * s) < 4.5
    p = st.risk_neutral_paths(100, .08, q, sig, 20, dt, N, np.random.default_rng(4))
    assert st.martingale_test(np.exp(-(r - q) * tt) * p) > 10


def test_girsanov_reweighting_recovers_p_mean():
    mu, r, sig, T = .08, .03, .2, 1.
    w = np.random.default_rng(5).standard_normal(N)
    s = np.exp((r - sig ** 2 / 2) * T + sig * w)
    th = (mu - r) / sig
    assert (s * np.exp(th * w - th ** 2 / 2)).mean() == pytest.approx(np.exp(mu), rel=.01)


def test_ito_integral_isometry_and_quadratic_variation():
    n, dt = 200, 1 / 200
    dw = np.random.default_rng(6).standard_normal((n, 50_000)) * np.sqrt(dt)
    w = np.cumsum(dw, 0)
    left = np.vstack([np.zeros((1, 50_000)), w[:-1]])
    i = st.ito_integral(left, dw)
    assert abs(i.mean()) < 4 * i.std() / np.sqrt(50_000)
    assert i.var() == pytest.approx(.5, rel=.03)
    assert np.allclose(i, (w[-1] ** 2 - (dw ** 2).sum(0)) / 2)
    assert st.ito_integral(w, dw).mean() == pytest.approx(1, rel=.03)


def test_ou_stationary_moments():
    z = np.random.default_rng(7).standard_normal((60, N // 4))
    x = st.ou_paths(.10, .04, .3, .02, z)[-1]
    assert x.mean() == pytest.approx(.04, abs=2e-4)
    assert x.std() == pytest.approx(.02 / np.sqrt(.6), rel=.02)


@pytest.mark.parametrize("sex,p80", [("M", .731), ("F", .874)])
def test_gompertz_reproduces_held_out_life_table_values(sex, p80):
    a, b = mortality.gompertz(sex)
    assert mortality.expectancy(a, b, 65) == pytest.approx(mortality.LIFE_EXPECTANCY[sex][65], abs=.35)
    assert float(mortality.survival(a, b, 65, 15)) == pytest.approx(p80, abs=.025)
    tau = mortality.death_times(sex, 80, np.random.default_rng(8).exponential(size=N))
    assert tau.mean() == pytest.approx(mortality.LIFE_EXPECTANCY[sex][80], rel=.01)
