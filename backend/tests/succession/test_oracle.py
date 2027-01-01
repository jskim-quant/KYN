"""PHASE 2·3·4 재검증: 따로 짠 계산기, 해석해, 전수 탐색과 맞춰 본다."""
from datetime import date

import numpy as np
import pytest
from scipy import stats

import oracle as O
from app.succession import stochastic, tax
from app.succession.model import Action, Family, MacroFactors, Plan, PriceModel
from app.succession.rulebook import RuleBook
from app.succession.simulate import Simulator, build_market

E8 = O.E8
RB = RuleBook(date(2026, 12, 27))
P = {y: RB.params(date(y, 12, 31)) for y in range(2027, 2048)}


# ── PHASE 2: 세액 함수 ──────────────────────────────────────

def test_brackets_agree_with_the_quick_deduction_table_everywhere():
    rng = np.random.default_rng(1)
    x = np.concatenate([rng.integers(0, 80 * E8, 4000), [b + d for t in (O.ESTATE, O.INCOME) for b, _, _ in t if b for d in (-1, 0, 1)]])
    assert np.allclose(tax.estate_gift_tax(x, P[2027]), [float(O.quick(int(v), O.ESTATE)) for v in x], atol=1)
    assert np.allclose(tax.income_tax(x, P[2027]), [float(O.quick(int(v), O.INCOME)) * 1.1 for v in x], atol=1)


def test_inheritance_tax_agrees_on_random_estates():
    rng = np.random.default_rng(2)
    n = 5000
    net = rng.integers(-2 * E8, 80 * E8, n)
    spouse = rng.random(n) < .5
    kids = rng.integers(1, 5, n)
    legal = np.where(spouse, 1.5 / (1.5 + kids), 0)
    took = np.maximum(net, 0) * np.where(spouse, legal * rng.random(n), 0)
    gh, go = rng.integers(0, 10 * E8, n) * (rng.random(n) < .6), rng.integers(0, 5 * E8, n) * (rng.random(n) < .4)
    gb = np.maximum(gh - 5000_0000, 0) + np.maximum(go - 5000_0000, 0)
    gt = tax.estate_gift_tax(np.maximum(gh - 5000_0000, 0), P[2027]) + tax.estate_gift_tax(np.maximum(go - 5000_0000, 0), P[2027])
    fin = rng.integers(0, 15 * E8, n)
    elder, minor = rng.integers(0, 2, n), rng.integers(0, 15, n)
    got = tax.inheritance_tax(net_estate=net.astype(float), prior_all=(gh + go).astype(float), prior_heirs=gh.astype(float), prior_base=gb.astype(float), prior_tax=gt,
                              spouse_alive=spouse, spouse_received=took, spouse_legal=legal, spouse_prior_base=np.zeros(n), n_children=kids, minor_years=minor, n_elderly=elder,
                              has_descendant=np.ones(n, bool), fin_assets=fin.astype(float), p=P[2027])["tax"]
    want = [float(O.estate(int(net[i]), int(gh[i] + go[i]), int(gh[i]), int(gb[i]), O.F(float(gt[i])), bool(spouse[i]), int(kids[i]), int(elder[i]), int(minor[i]), int(fin[i]),
                           O.F(float(legal[i])), O.F(float(took[i])))) for i in range(n)]
    assert np.allclose(got, want, atol=2)


# ── PHASE 2: 같은 해 여러 양도의 합산 ───────────────────────

def _family(price=0.0, death=None, horizon=15, cash=60, lands=2):
    """부 한 사람, 자녀 하나, 손자녀 하나. 소득과 이자를 없애 세금만 남긴다."""
    who = lambda i, y, parents: {"id": i, "name": i, "birth_year": y, "sex": "M", "parent_ids": parents, "cash": cash * E8}
    asset = lambda k: {"id": f"L{k}", "name": f"L{k}", "kind": "land", "market_value": (12 + 7 * k) * E8, "non_business_land": k == 0, "annual_holding_tax": 0, "selling_cost": 0,
                       "holdings": [{"owner_id": "F", "share": 1, "acquisition_cost": 3 * E8, "acquisition_year": 2010 + 3 * k}], "price": {"kind": "gbm", "mu": price, "sigma": 0}}
    return Family.model_validate({"name": "검산", "synthetic": True, "members": [who("F", 1950, []), who("K", 1980, ["F"]), who("G", 2005, ["K"])],
                                  "assets": [asset(k) for k in range(lands)],
                                  "assumptions": {"base_year": 2027, "horizon": horizon, "discount_rate": 0, "cash_yield": 0, "inflation": 0, "rate_sigma": 0, "mortality": "fixed",
                                                  "fixed_death_year": {"F": death} if death else {}, "settle_at_horizon": False, "cash_reserve": 0}})


def _run(fam, acts, **k):
    r = Simulator(fam, build_market(fam, 2, 1), RB, check=True, collect_log=True).run(Plan(id="x", name="x", actions=acts, installment=False, **k))
    return {k: float(v[0]) for k, v in r.tax_nominal.items()}, r


def test_two_sales_in_one_year_are_taxed_together():
    sell = lambda k, y: Action(kind="sell", year=y, source="F", asset_id=f"L{k}")
    same, _ = _run(_family(), [sell(0, 0), sell(1, 0)])
    apart, _ = _run(_family(), [sell(0, 0), sell(1, 1)])
    want = float(O.land_year([(9 * E8, 17, True), (16 * E8, 14, False)], 2027))
    assert same["cgt"] == pytest.approx(want, abs=2)
    assert apart["cgt"] == pytest.approx(float(O.land_year([(9 * E8, 17, True)], 2027) + O.land_year([(16 * E8, 15, False)], 2028)), abs=2)
    assert same["cgt"] > apart["cgt"]


def test_splitting_one_sale_into_pieces_saves_nothing():
    """한 해 안에서 지분을 여러 번 나눠 팔아도 한 번에 판 것과 세금이 같다."""
    g = lambda f, to: Action(kind="related_sale", year=0, source="F", target=to, asset_id="L1", fraction=f, vendor_loan=False)
    once, _ = _run(_family(), [g(1, "K")])
    split, _ = _run(_family(), [g(.4, "K"), g(.5, "G"), g(1, "K")])
    assert split["cgt"] == pytest.approx(once["cgt"], abs=2)


def test_low_price_benefit_is_added_up_within_a_year():
    """시가 19억을 70%에 두 번 나눠 팔아도 기준금액 3억은 한 번만 뺀다."""
    f = _family()
    g = lambda q: Action(kind="related_sale", year=0, source="F", target="K", asset_id="L1", fraction=q, price_ratio=.7)
    once, _ = _run(f, [g(1)])
    split, _ = _run(f, [g(.5), g(1)])
    assert once["gift"] == pytest.approx(float(O.gift(0, int(19 * E8 * .3) - 3 * E8, 0, 5000_0000)[0]), abs=2)
    assert split["gift"] == pytest.approx(once["gift"], abs=2)


# ── PHASE 2: 여러 해 장부 전체 ──────────────────────────────

def _ledger(mu, death, plan):
    """증여와 매각, 상속까지 손으로 적은 장부. plan = [(연차, 종류, 대상, 자산, 비율)]"""
    val = lambda k, t: (12 + 7 * k) * E8 * (1 + mu) ** t
    left, cash, gifts, tot = {0: 1.0, 1: 1.0}, 60.0 * E8, [], {"gift": 0.0, "acquisition": 0.0, "cgt": 0.0, "inheritance": 0.0}
    for t in range(death):
        sales = []
        for _, kind, to, k, f in sorted((x for x in plan if x[0] == t), key=lambda x: (x[1] != "sell",)):
            q = left[k] * (1 if kind == "sell" else f)
            left[k] -= q
            v = q * val(k, t)
            if kind == "sell":
                sales.append((v - q * 3 * E8, 2027 + t - (2010 + 3 * k), k == 0))
                cash += v
                continue
            near = [g for g in gifts if g[0] == to and t - g[1] < 10]
            tx, base, ded, calc = O.gift(sum(g[3] for g in near), v, sum(g[4] for g in near), 5000_0000, skip=to == "G")
            gifts.append((to, t, v, base, ded, calc))
            tot["gift"] += float(tx)
            tot["acquisition"] += v * .04
        if sales:
            c = float(O.land_year(sales, 2027 + t))
            tot["cgt"] += c
            cash -= c
    heir = [g for g in gifts if (g[0] == "K" and death - g[1] < 10)]
    other = [g for g in gifts if (g[0] == "G" and death - g[1] < 5)]
    land = sum(left[k] * val(k, death) for k in left)
    use = heir + other
    tot["inheritance"] = float(O.estate(land + cash, sum(g[2] for g in use), sum(g[2] for g in heir), sum(g[3] for g in use), sum(g[5] for g in use), False, 1, 0, 0, cash))
    tot["acquisition"] += land * .0316
    return tot


@pytest.mark.parametrize("seed", range(40))
def test_whole_life_ledger_matches_the_second_calculator(seed):
    rng = np.random.default_rng(seed)
    mu, death = float(rng.choice([0, .03, -.02])), int(rng.integers(2, 14))
    plan, sold = [], {}
    for k in (0, 1):
        if rng.random() < .4:
            sold[k] = int(rng.integers(0, death))
            plan.append((sold[k], "sell", None, k, 1.0))
        for _ in range(int(rng.integers(0, 4))):
            t = int(rng.integers(0, death))
            if k not in sold:
                plan.append((t, "gift", str(rng.choice(["K", "G"])), k, float(np.round(rng.uniform(.05, .5), 3))))
    acts = [Action(kind="sell", year=t, source="F", asset_id=f"L{k}") if kind == "sell" else
            Action(kind="gift_asset", year=t, source="F", target=to, asset_id=f"L{k}", fraction=f) for t, kind, to, k, f in sorted(plan, key=lambda x: (x[0], x[1] != "sell"))]
    plan = sorted(plan, key=lambda x: (x[0], x[1] != "sell"))
    got, _ = _run(_family(mu, death), acts)
    for k, v in _ledger(mu, death, plan).items():
        assert got.get(k, 0) == pytest.approx(v, rel=1e-9, abs=5), k


# ── PHASE 3: 해석해 ─────────────────────────────────────────

def test_gbm_quantiles_match_the_lognormal_law():
    m = PriceModel(kind="gbm", mu=.04, sigma=.12)
    z = stochastic.correlated_normals(np.random.default_rng(3), 20, np.eye(1), 200_000)
    x = stochastic.price_paths([m], z, np.random.default_rng(4))[0, 20]
    for q in (.01, .05, .5, .95, .99):
        want = np.exp((np.log(1.04) - .12 ** 2 / 2) * 20 + .12 * np.sqrt(20) * stats.norm.ppf(q))
        assert np.quantile(x, q) == pytest.approx(want, rel=.012)
    assert stats.kstest((np.log(x[:20_000]) - (np.log(1.04) - .0072) * 20) / (.12 * np.sqrt(20)), "norm").pvalue > .001


def test_jump_diffusion_cumulants():
    m = PriceModel(kind="jump", mu=.03, sigma=.08, jump_intensity=.2, jump_mean=-.1, jump_sd=.15)
    z = stochastic.correlated_normals(np.random.default_rng(5), 10, np.eye(1), 400_000)
    x = np.log(stochastic.price_paths([m], z, np.random.default_rng(6))[0, 10])
    lt, d, s = .2 * 10, -.1, .15
    assert np.exp(x).mean() == pytest.approx(1.03 ** 10, rel=.005)
    assert x.var() == pytest.approx(.08 ** 2 * 10 + lt * (d ** 2 + s ** 2), rel=.02)
    assert ((x - x.mean()) ** 3).mean() == pytest.approx(lt * (d ** 3 + 3 * d * s ** 2), rel=.12)


def test_parameter_uncertainty_adds_its_own_variance():
    z = stochastic.correlated_normals(np.random.default_rng(7), 20, np.eye(1), 200_000)
    var = lambda se: np.log(stochastic.price_paths([PriceModel(mu=.03, sigma=.1, mu_se=se)], z, np.random.default_rng(8))[0, 20]).var()
    assert var(.01) - var(0) == pytest.approx((.01 * 20) ** 2, rel=.03)


def test_t_copula_tail_dependence_matches_theory():
    nu, rho = 4.0, .5
    z = stochastic.correlated_normals(np.random.default_rng(9), 1, np.array([[1, rho], [rho, 1]]), 2_000_000, nu)[0]
    u = .002
    lo = z < stats.norm.ppf(u)
    want = 2 * stats.t.cdf(-np.sqrt((nu + 1) * (1 - rho) / (1 + rho)), nu + 1)     # 극한값. 유한한 u에서는 조금 크다
    assert want * .95 < (lo[0] & lo[1]).mean() / u < want * 1.35


def test_macro_factor_correlation_is_what_the_paths_show():
    c = stochastic.factor_correlation(["re", "re", "fin"], MacroFactors(land_stock=.3, land_rate=-.2, stock_rate=-.1))
    z = stochastic.correlated_normals(np.random.default_rng(10), 1, c, 400_000)[0]
    assert np.allclose(np.corrcoef(z), c, atol=.006)


def test_two_public_sources_of_land_prices_agree():
    """e-나라지표에서 옮긴 전국 지가와 R-ONE에서 옮긴 전국 지가가 같은 값인지."""
    from app.succession import calibrate, regions
    a = calibrate.series()["land"]["values"]
    b = dict(zip(range(1998, 2026), regions.data()["regions"]["전국"]["land"]))
    assert set(a) == set(b) and max(abs(a[y] - b[y]) for y in a) <= .02


# ── PHASE 4: 전수 탐색과 비교 ───────────────────────────────

def test_search_reaches_the_brute_force_optimum_on_a_small_problem():
    """토지 하나를 자녀에게 언제 얼마나 줄지만 남긴 문제. 모든 (연차, 비율) 격자를 계산한 최솟값보다 나쁘지 않아야 한다."""
    from app.succession.frontier import Space, World
    from app.succession.model import Credit
    f = _family(.03, None, 12, cash=20, lands=1)
    f = f.model_copy(update={"members": f.members[:2], "assumptions": f.assumptions.model_copy(update={"mortality": "life_table", "settle_at_horizon": True, "credit": Credit()})})
    w = World(f, "promulgated", 3)
    mk = w.market(400, 1)
    cost = lambda acts: float(w.simulate(Plan(id="p", name="p", actions=acts), mk).tax_pv.mean())
    gift = lambda y, q: Action(kind="gift_asset", year=y, source="F", target="K", asset_id="L0", fraction=q)
    grid = {(y, q): cost([gift(y, q)]) for y in range(12) for q in np.round(np.linspace(.05, 1, 20), 3)}
    best = min(grid.values())
    assert best < cost([])
    sp = Space(f, 1)
    pop = sorted(((cost(p.actions), p) for p in [Plan(id="p", name="p", actions=[gift(0, .3)])]), key=lambda x: x[0])
    for _ in range(40):  # 엔진의 변이 연산만으로 같은 문제를 푼다
        kids = []
        for c, p in pop[:4]:
            for _ in range(4):
                a = sp.mutate(p).actions
                if a and all(x.kind == "gift_asset" and x.source == "F" and x.target == "K" for x in a) and len(a) == 1:
                    kids.append((cost(a), Plan(id="p", name="p", actions=a)))
        pop = sorted(pop + kids, key=lambda x: x[0])[:6]
    assert pop[0][0] <= best * 1.002
