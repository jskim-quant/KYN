"""가족 전체 상태를 경로별로 굴리는 시뮬레이터.

소유권·부채·현금·세금은 모든 경로에서 따로 관리하고, 거래마다 다음 항등식을 확인한다.
    연결 순자산 변화 = -(세금 + 외부 거래비용)
가족 간 대여금과 법인 지분은 연결 기준에서 상계되므로 순자산 계산식에 아예 들어가지 않는다.
법인은 여러 개일 수 있고 서로 소유할 수 있다(순환출자 제외). 법인 지분은 법인마다 자산 한 줄이며 전체 주식이 1단위다.
증자·감자·합병은 capital.py에 있다.

연도 순서: 가격 갱신 -> 소득·비용·이자·보유/소득세 -> 예정 거래 -> 사망·상속 -> 유동성 해소.
모든 거래는 그 연도까지 관측된 값만 사용한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from functools import cached_property

import numpy as np

from . import mortality, stochastic, tax
from .capital import CapitalMixin
from .model import Action, AssetKind, Corporation, Family, Plan, PriceModel, REAL_ESTATE, equity
from .rulebook import RuleBook

CORP, EQUITY, PORTFOLIO = "FC", "FC_EQ", "PF"  # 계획에서 새로 세우는 법인의 기본 id
PENALTY_RATE = 0.08
FAMILY_LOAN_AMORT = 0.10
CORR_DEFAULT = {("re", "re"): .6, ("re", "fin"): .2, ("fin", "fin"): .7}


@dataclass
class Market:
    """모든 전략이 공유하는 난수 경로(Common Random Numbers)."""
    index: np.ndarray        # [asset, t, n]
    rate: np.ndarray         # [t, n] 기준연도 대비 금리 변화
    death: np.ndarray        # [member, n] 사망 연차 (연말 기준)
    seed: int
    n: int
    rent: np.ndarray | None = None    # [asset, t, n] 임대수입 배율 (공실)
    credit: np.ndarray | None = None  # [t, 2, n] 감정가 충격(정규)과 거절 여부(균등)
    frozen: tuple[int, int] | None = None  # 부동산을 팔 수 없는 기간 [시작, 끝)
    margin: np.ndarray | None = None       # [t] 대출에만 더 붙는 금리
    refuse: tuple[int, int] | None = None  # 어떤 대출도 새로 받거나 연장할 수 없는 기간


def default_correlation(kinds: list[AssetKind]) -> np.ndarray:
    k = len(kinds)
    c = np.eye(k + 1)
    grp = ["re" if x in REAL_ESTATE else "fin" for x in kinds]
    for i in range(k):
        for j in range(i):
            c[i, j] = c[j, i] = CORR_DEFAULT.get((grp[i], grp[j]), CORR_DEFAULT.get((grp[j], grp[i])))
        c[i, k] = c[k, i] = -0.2
    return c


def correlation(fam: Family) -> np.ndarray:
    """실제로 쓰는 상관행렬: 직접 입력 > 거시 요인 모형 > 기본값."""
    a = fam.assumptions
    kinds = [x.kind for x in fam.assets] + [AssetKind.FINANCIAL]
    if a.correlation:
        return np.array(a.correlation)
    if a.macro:
        return stochastic.factor_correlation(["re" if k in REAL_ESTATE else "fin" for k in kinds], a.macro)
    return default_correlation(kinds)


def build_market(fam: Family, n: int, seed: int, sobol: bool = False) -> Market:
    a = fam.assumptions
    rng = np.random.default_rng(seed)
    kinds = [x.kind for x in fam.assets] + [AssetKind.FINANCIAL]
    models = [x.price for x in fam.assets]
    models.append(PriceModel(mu=a.portfolio_mu - a.portfolio_yield, sigma=a.portfolio_sigma))
    corr = correlation(fam)
    if corr.shape[0] != len(kinds) + 1:
        raise ValueError(f"상관행렬 크기는 자산 수+2({len(kinds) + 1})여야 한다: 자산, 투자포트폴리오, 금리")
    base, uni = stochastic.sobol_normals(a.horizon, len(corr), len(fam.members), n, seed) if sobol else (None, None)
    z = stochastic.correlated_normals(rng, a.horizon, corr, n, a.t_dof, base)
    index = stochastic.price_paths(models, z[:, :-1], rng)
    extra = np.random.default_rng([seed, 1])  # 개발계획이 없는 가족의 난수는 그대로 둔다
    for k, x in enumerate(fam.assets):
        t0 = x.development.year - a.base_year if x.development else 0
        if 0 < t0 <= a.horizon:
            index[k, t0:] *= 1 + x.development.uplift * (extra.random(n) < x.development.probability)
        if x.price.value_se:
            e = extra.standard_normal((n + 1) // 2)
            index[k] *= np.exp(x.price.value_se * np.concatenate([e, -e])[:n] - x.price.value_se ** 2 / 2)
    if a.rate_model == "cir":
        rate = stochastic.cir_paths(a.rate_now, a.rate_mean, a.rate_kappa, a.rate_sigma, z[:, -1]) - a.rate_now
    else:
        rate = stochastic.ou_paths(0.0, 0.0, a.rate_kappa, a.rate_sigma, z[:, -1])
    death = np.full((len(fam.members), n), 10_000)
    half = (n + 1) // 2
    for i, m in enumerate(fam.members):
        u = rng.random(half)
        u = uni[i] if sobol else np.concatenate([u, 1 - u])[:n]
        if a.mortality == "fixed":
            if m.id in a.fixed_death_year:
                death[i] = max(1, a.fixed_death_year[m.id])
            continue
        mult = a.stress_multiplier if a.mortality == "stress" else 1.0
        tau = mortality.death_times(m.sex, a.base_year - m.birth_year, -np.log(u), mult)
        death[i] = np.floor(tau).astype(int) + 1
    side = np.random.default_rng([seed, 2])
    both = lambda x: np.concatenate([x, -x], -1)[..., :n]
    rent = None
    if any(x.vacancy for x in fam.assets):
        rent = np.ones((len(fam.assets), a.horizon + 1, n))
        for k, x in enumerate(fam.assets):
            if x.vacancy:
                v, q = np.full(n, x.vacancy.now), x.vacancy
                e = both(side.standard_normal((a.horizon, half)))
                for t in range(a.horizon):
                    v = np.clip(v + q.speed * (q.mean - v) + q.sd * e[t], 0, .95)
                    rent[k, t + 1] = (1 - v) / (1 - q.now)
    credit = None
    if a.credit:
        credit = np.stack([both(side.standard_normal((a.horizon + 1, half))), side.random((a.horizon + 1, n))], 1)
    return Market(index, rate, death, seed, n, rent, credit)


@dataclass
class Gift:
    donor: int
    donee: int
    t: int
    relation: str
    amount: np.ndarray
    base: np.ndarray
    deduction: np.ndarray
    calc_tax: np.ndarray


@dataclass
class Result:
    plan: Plan
    wealth: np.ndarray                 # [t, n] 연결 순자산
    settled: np.ndarray                # [n] 잔여 상속·법인 청산세까지 뺀 최종 순자산
    tax_nominal: dict[str, np.ndarray]
    tax_pv: np.ndarray
    tax_by_year: np.ndarray            # [t] 기대 납세(확정 기준)
    cost: np.ndarray
    shortfall: np.ndarray
    forced_sale: np.ndarray
    max_gap: np.ndarray
    unresolved: np.ndarray
    loan_repayment: float              # 약정 원금 중 실제 상환 비율 (대여가 없으면 1)
    short_by_year: np.ndarray
    cash_mean: np.ndarray              # [t]
    ownership_end: dict[str, dict[str, float]]
    log: list[dict] = field(default_factory=list)
    ownership_after: dict[str, dict[str, float]] = field(default_factory=dict)  # 마지막 계획 거래 직후
    worth_after: dict[str, float] = field(default_factory=dict)  # 같은 시점의 개인별 순자산
    unsupported: dict[str, float] = field(default_factory=dict)  # 계산하지 못한 과세가 생긴 경로 비율

    refinance_failed: np.ndarray | None = None   # [n] 만기 때 한도가 줄어 갚아야 했던 경로
    loan_denied: np.ndarray | None = None        # [n] 원하는 만큼 빌리지 못한 경로
    path: dict[str, np.ndarray] = field(default_factory=dict)  # trace일 때 [t, n]

    @cached_property
    def tax_total(self) -> np.ndarray:
        return sum(self.tax_nominal.values())


class Simulator(CapitalMixin):
    def __init__(self, fam: Family, market: Market, rules: RuleBook, check: bool = False,
                 collect_log: bool = False, track: bool = False, explain: bool = False, trace: bool = False):
        self.fam, self.mk, self.rb, self.check, self.collect, self.track = fam, market, rules, check, collect_log, track
        self.explain, self.trace = explain, trace
        self.a = fam.assumptions
        self.N, self.T = market.n, self.a.horizon
        self.nm, self.nk = len(fam.members), len(fam.assets) + 1
        self.PF = self.nk - 1
        self.e = {m.id: i for i, m in enumerate(fam.members)}
        self.kind = [x.kind for x in fam.assets] + [AssetKind.FINANCIAL]
        self.mv0 = np.array([float(x.market_value) for x in fam.assets] + [1.0])
        self.tvr = np.array([(x.tax_value or x.market_value) / x.market_value for x in fam.assets] + [1.0])
        col = lambda f, pf: np.array([float(f(x)) for x in fam.assets] + [pf])
        self.rent0, self.exp0 = col(lambda x: x.annual_rent, 0), col(lambda x: x.annual_expense, 0)
        self.hold0 = col(lambda x: x.annual_holding_tax or 0, 0)
        self.home = np.array([x.kind == AssetKind.HOME for x in fam.assets] + [False])
        self.auto = [k for k, x in enumerate(fam.assets) if x.is_real_estate and x.annual_holding_tax is None and (x.official_price or x.official_building)]
        self.lrate = col(lambda x: x.loan_rate, 0)
        self.yld = col(lambda x: x.income_yield if x.kind == AssetKind.FINANCIAL else 0, self.a.portfolio_yield)
        self.sellc = col(lambda x: x.selling_cost, .003)
        self.disc = col(lambda x: x.forced_sale_discount, .0)
        self.nbl = [x.non_business_land for x in fam.assets] + [False]
        self.age0 = np.array([self.a.base_year - m.birth_year for m in fam.members])
        self.kids = [[self.e[c.id] for c in fam.members if m.id in c.parent_ids] for m in fam.members]
        self.par = [[self.e[p] for p in m.parent_ids] for m in fam.members]
        self.sp = [self.e[m.spouse_id] if m.spouse_id else None for m in fam.members]
        self.rel = {(d.id, r.id): fam.relation(d.id, r.id) for d in fam.members for r in fam.members if d.id != r.id}
        self.P = [rules.params(date(self.a.base_year + t, 12, 31)) for t in range(self.T + 1)]

    # ── 상태 ────────────────────────────────────────────────
    def _layout(self, plan: Plan):
        """이 계획에 나오는 법인까지 포함해 주체와 자산의 자리를 정한다."""
        fam = self.fam
        members = {m.id for m in fam.members}
        self.corps: dict[str, Corporation | None] = {c.id: c for c in fam.corporations}
        for a in plan.actions:
            named = [a.target or CORP] if a.kind == "found_corp" else [a.source, a.target]
            for i in [*named, *a.shares]:
                if i and i not in members:
                    self.corps.setdefault(i, None)
        self.ids = [m.id for m in fam.members] + list(self.corps)
        self.e = {k: i for i, k in enumerate(self.ids)}
        self.aids = [x.id for x in fam.assets] + [PORTFOLIO] + [equity(c) for c in self.corps]
        self.x = {k: i for i, k in enumerate(self.aids)}
        self.E, self.A = len(self.ids), len(self.aids)
        self.re = np.array([k in REAL_ESTATE for k in self.kind] + [False] * len(self.corps))
        self.small = [c.small_family if c else True for c in self.corps.values()]
        self.sme = [c.sme if c else True for c in self.corps.values()]

    def eq(self, c: int) -> int:
        """법인 주체 번호 -> 그 법인 지분의 자산 번호."""
        return self.nk + c - self.nm

    def _reset(self, plan: Plan):
        self._layout(plan)
        A, E, N = self.A, self.E, self.N
        z = lambda *s: np.zeros((*s, N))
        self.plan, self.t = plan, 0
        self.index, w = self.mk.index, plan.invest_weight
        self.pf_yield = (w * self.yld[self.PF] + (1 - w) * np.maximum(self.a.cash_yield + self.mk.rate, 0)) if w < 1 else None
        if w < 1:  # 위험자산과 예금을 해마다 정한 비중으로 맞춘다
            p = self.mk.index[self.PF]
            self.index = self.mk.index.copy()
            self.index[self.PF, 1:] = np.cumprod(1 + w * (p[1:] / p[:-1] - 1), 0)
        self.origin = np.full((A, E, N), -1)  # 대출을 받은 해. 만기를 세는 데 쓴다
        self.refi = np.zeros(N, bool)
        self.denied = np.zeros(N, bool)
        self.path: dict[str, np.ndarray] = {}
        self.units, self.basis, self.acq = z(A, E), z(A, E), z(A, E)
        self.cbasis, self.cacq, self.gift_t = z(A, E), z(A, E), z(A, E) - 99
        self.racq = z(A, E)  # 단기 세율의 보유기간을 세는 날. 상속받으면 피상속인의 취득일을 잇는다
        self.loan, self.dep, self.cash = z(A, E), z(A, E), z(E)
        self.il, self.due = z(E, E), z(E, self.T + 14)
        self.ilr = np.full((E, E), self.a.family_loan_rate)
        self.sched, self.repaid = z(), z()
        self.pay_y = np.zeros((self.T + 1, 2))
        self.short_y = np.zeros(self.T + 1)
        self.alive = np.ones((E, N), bool)
        self.corp_t = np.full((E, N), 10_000)
        self.paid_in, self.earn, self.nol = z(E), z(E, 3), z(E)
        self.fin_y, self.ti_y = z(self.nm), np.stack([np.full(N, float(m.taxable_income)) for m in self.fam.members])
        self.unsupported: dict[str, np.ndarray] = {}
        self.inh_amt, self.inh_tax, self.inh_t = z(E), z(E), z(E) - 99
        self.tax_n: dict[str, np.ndarray] = {}
        self.tax_pv, self.cost, self.tax_year = z(), z(), np.zeros(self.T + 1)
        self.short, self.forced = np.zeros(N, bool), np.zeros(N, bool)
        self.gap = z()
        self.flow: dict[str, np.ndarray] = {}
        self.steps: list[dict] = []  # explain일 때 세금 계산 과정
        self.calc: dict = {}
        self.year_gain: dict = {}   # 올해 (사람, 종류)마다 이미 판 것. 같은 해 양도는 합산해서 누진한다
        self.pending: dict = {}     # 계산만 하고 아직 실행하지 않은 양도
        self.low_price: list = []   # (파는 사람, 사는 사람, 연차, 시가, 대가, 이미 과세한 이익)
        self.cash_by = np.zeros((self.T + 1, self.E))
        self.gifts: list[Gift] = []
        self.done = [np.zeros(N, bool) for _ in plan.actions]
        self.corp_year: dict = {}   # 올해 (주주, 법인)마다 [법인이 거저 받은 돈에서 생긴 이익, 그중 이미 과세한 이익]
        # 물려받은 뒤 파는 부동산. 처음 가진 부모 세대가 모두 사망해야 판다
        self.after = {self.x[a]: k for a, k in plan.sell_after.items()}
        self.first = {a: [self.e[h.owner_id] for h in self.fam.assets[a].holdings if self.e[h.owner_id] < self.nm and self.fam.generation(h.owner_id) > 0] for a in self.after}
        self.gone_t = {a: np.full(N, 10_000) for a in self.after}
        self.sold = {a: {"mask": np.zeros(N, bool), **{k: z() for k in ("t", "price", "cgt", "cost", "cash", "debt")}} for a in self.after}
        self.log: list[dict] = []
        self.notes: set[str] = set()
        for i, m in enumerate(self.fam.members):
            self.cash[i] = m.cash
        for k, x in enumerate(self.fam.assets):
            for h in x.holdings:
                i = self.e[h.owner_id]
                self.units[k, i], self.loan[k, i], self.dep[k, i] = h.share, h.loan, h.deposit
                self.basis[k, i] = self.cbasis[k, i] = h.acquisition_cost / h.share
                self.acq[k, i] = self.cacq[k, i] = self.racq[k, i] = h.acquisition_year - self.a.base_year
        for c in self.fam.corporations:
            i, a = self.e[c.id], self.x[equity(c.id)]
            self.cash[i], self.paid_in[i], self.corp_t[i] = c.cash, c.paid_in, c.founded_year - self.a.base_year
            self.earn[i] = np.array(c.past_net_income, float)[:, None]
            for h in c.shareholders:
                j = self.e[h.owner_id]
                self.units[a, j] = h.share
                self.basis[a, j] = self.cbasis[a, j] = h.acquisition_cost / h.share
                self.acq[a, j] = self.cacq[a, j] = self.racq[a, j] = h.acquisition_year - self.a.base_year
        for l in self.fam.family_loans:
            self.il[self.e[l.lender_id], self.e[l.borrower_id]] += l.principal
        for g in sorted(self.fam.prior_gifts, key=lambda g: g.year):
            self._gift_tax(self.e[g.donor_id], self.e[g.donee_id], np.full(N, float(g.amount)),
                           g.year - self.a.base_year, record=True)

    @property
    def p(self):
        return self.P[self.t]

    def mv(self, a: int) -> np.ndarray:
        if a >= self.nk:
            return np.maximum(self._corp_nav(self.nm + a - self.nk, False), 0)
        return self.mv0[a] * self.index[a, self.t]

    def tv(self, a: int) -> np.ndarray:
        """세법상 평가액. 법인 지분은 최대주주 할증까지 포함한다."""
        if a < self.nk:
            return self.mv(a) * self.tvr[a]
        c = self.nm + a - self.nk
        return self._share_value(c) * (1 if self.sme[c - self.nm] else 1 + self.p["controlling_share_premium"]["rate"])

    def _share_value(self, c: int) -> np.ndarray:
        """비상장주식 보충적 평가액 (전체 주식, 할증 전)."""
        held = [(k, self.units[k, c] * (self.tv(k) if k < self.nk else self._share_value(self.nm + k - self.nk)))
                for k in range(self.A) if self.units[k, c].any()]
        z = np.zeros(self.N)
        gross = sum((v for _, v in held), z)
        total = gross + np.maximum(self.cash[c], 0)
        part = lambda f: np.divide(sum((v for k, v in held if f(k)), z), total, out=np.zeros(self.N), where=total > 0)
        e = (3 * self.earn[c, 0] + 2 * self.earn[c, 1] + self.earn[c, 2]) / 6
        return tax.share_tax_value(gross + self._net_other(c), e, part(lambda k: self.re[k]), self.t - self.corp_t[c],
                                   self.p, part(lambda k: k >= self.nk))

    def _net_other(self, c: int) -> np.ndarray:
        return (self.cash[c] - self.loan[:, c].sum(0) - self.dep[:, c].sum(0) + self.il[c].sum(0) - self.il[:, c].sum(0))

    def _corp_nav(self, c: int, for_tax: bool = False) -> np.ndarray:
        val = self.tv if for_tax else self.mv
        return sum((self.units[k, c] * val(k) for k in range(self.A) if self.units[k, c].any()), np.zeros(self.N)) + self._net_other(c)

    def _running(self, c: int) -> np.ndarray:
        return (self.corp_t[c] <= self.t) & self.alive[c]

    def _owns(self, c: int, d: int) -> np.ndarray:
        """법인 c가 법인 d의 주식을 직접 또는 자회사를 거쳐 가지고 있는 경로."""
        hit = self.units[self.eq(d), c] > 1e-12
        for x in range(self.nm, self.E):
            via = self.units[self.eq(d), x] > 1e-12
            if x not in (c, d) and via.any():
                hit = hit | (via & self._owns(c, x))
        return hit

    def _corp_order(self) -> list[int]:
        """자회사부터 모회사 순서."""
        left, out = list(range(self.nm, self.E)), []
        while left:
            c = next(c for c in left if not any(self.units[self.eq(d), c].any() for d in left if d != c))
            out.append(c)
            left.remove(c)
        return out

    def _look_through(self) -> np.ndarray:
        """[구성원, 법인] 직접 지분 + 다른 법인을 통한 간접 지분."""
        own = np.zeros((self.nm, self.E, self.N))
        for c in reversed(self._corp_order()):
            u = self.units[self.eq(c)]
            own[:, c] = u[:self.nm] + sum((u[d] * own[:, d] for d in range(self.nm, self.E) if u[d].any()), np.zeros(self.N))
        return own

    def consolidated(self) -> np.ndarray:
        gross = sum(self.units[k].sum(0) * self.mv(k) for k in range(self.nk))
        return (gross + self.cash.sum(0) - self.loan.sum((0, 1)) - self.dep.sum((0, 1))
                - self.due[:, self.t + 1:].sum((0, 1)))

    # ── 기장 ────────────────────────────────────────────────
    def _book(self, kind: str, amount: np.ndarray):
        self.tax_n[kind] = self.tax_n.get(kind, 0) + amount
        self.tax_pv = self.tax_pv + amount * (1 + self.a.discount_rate) ** -self.t
        self.tax_year[self.t] += amount.mean()

    def _note(self, kind: str, e: int, amount):
        """현금흐름표. 해마다 사람·법인별 평균 유입(+)과 유출(-)을 적는다."""
        if self.track:
            self.flow.setdefault(kind, np.zeros((self.T + 1, self.E)))[self.t, e] += float(np.mean(amount))

    def _pay_tax(self, e: int, kind: str, amount: np.ndarray, installment: str | None = None):
        self._book(kind, amount)
        if kind in {"cgt", "corporate"}:
            self._commit(e, amount)
        now = amount
        if installment and self.plan.installment:
            r = self.p["installment"]
            yrs = r[f"{installment}_years"]
            use = (amount > r["min_tax"]) & (self.cash[e] < amount)
            part = np.where(use, amount / (yrs + 1), 0)
            now = amount - part * yrs
            self.due[e, self.t + 1:self.t + 1 + yrs] += part
        self.cash[e] -= now
        self._note("transfer_tax", e, -now)

    def _spend(self, e: int, amount: np.ndarray):
        self.cost = self.cost + amount
        self.cash[e] -= amount
        self._note("corporate_cost", e, -amount)

    def _record(self, act: str, src: int | None, dst: int | None, asset: int | None, mask: np.ndarray, **values):
        if self.explain and self.calc and mask.any() and src is not None and np.any(np.asarray(values.get("cgt", 0)) > 0):
            self._step("cgt", src, dst, self.calc, asset)
        self.calc = {}
        if not self.collect or not mask.any():
            return
        row = {"kind": act, "year": self.a.base_year + self.t, "t": self.t,
               "from": self.ids[src] if src is not None else None,
               "to": self.ids[dst] if dst is not None else None,
               "asset": self.aids[asset] if asset is not None else None,
               "probability": float(mask.mean())}
        row.update({k: float(np.broadcast_to(v, (self.N,))[mask].mean()) for k, v in values.items()})
        self.log.append(row)

    # ── 소유권 이동 ─────────────────────────────────────────
    def _move(self, a: int, i: int, j: int, q: np.ndarray, basis: np.ndarray, acq, carry: bool = False, since=None):
        old = self.units[a, j]
        new = old + q
        w = np.divide(q, new, out=np.zeros(self.N), where=new > 0)
        cb, ca = (self.cbasis[a, i].copy(), self.cacq[a, i].copy()) if carry else (basis, acq)
        within = self.t - self.gift_t[a, i] < self._carry_years(a)
        if carry:
            cb, ca = np.where(within, cb, self.basis[a, i]), np.where(within, ca, self.acq[a, i])
        for arr, v in ((self.basis, basis), (self.acq, acq), (self.cbasis, cb), (self.cacq, ca), (self.racq, acq if since is None else since)):
            arr[a, j] = arr[a, j] * (1 - w) + v * w
        if carry:
            self.gift_t[a, j] = np.where(q > 0, self.t, self.gift_t[a, j])
        else:
            self.gift_t[a, j] = np.where((q > 0) & (old <= 1e-12), -99, self.gift_t[a, j])
        self.units[a, i] -= q
        self.units[a, j] = new

    def _carry_years(self, a: int) -> int:
        r = self.p["gift_carryover_basis"]
        return r["years"] if a < self.nk else r.get("share_years", 0)

    def _homes(self, i: int) -> np.ndarray:
        """본인과 배우자가 가진 주택 수"""
        own = self.units[:self.nk][self.home][:, [i, *([self.sp[i]] if self.sp[i] is not None else [])]].sum(1)
        return (own > 1e-9).sum(0)

    def _resided(self, a: int, i: int) -> float:
        """거주기간은 처음 소유자와 그 배우자에게만 인정한다. 새로 받은 사람의 거주 여부는 알 수 없다."""
        x = self.fam.assets[a]
        first = {self.e[h.owner_id] for h in x.holdings}
        mine = i in first or (self.sp[i] is not None and self.sp[i] in first)
        return x.resided_years + (self.t if x.resident else 0) if mine else 0

    def _auto_holding(self) -> np.ndarray:
        """공시가격에서 계산한 재산세와 종합부동산세. 공시가격은 시장가격과 같은 비율로 변한다고 본다."""
        out = np.zeros((self.E, self.N))
        if not self.auto:
            return out
        p, c = self.p, self.p["comprehensive_home"]
        land = {k: np.zeros((self.E, self.N)) for k in ("aggregate", "separate")}
        own, lived, count, zone = (np.zeros((self.E, self.N)) for _ in range(4))
        for k in self.auto:
            x, grow, u = self.fam.assets[k], self.index[k, self.t], self.units[k]
            value = (x.official_price or 0) * grow
            if x.kind == AssetKind.HOME:
                out += u * tax.property_tax("home", value, p)
                own += u * value
                first = [self.e[h.owner_id] for h in x.holdings]
                lived[first] += u[first] * value * x.resident
                count += u > 1e-9
                zone += (u > 1e-9) * x.regulated_area
                continue
            for e in range(self.E):
                if u[e].any():
                    out[e] += tax.property_tax(x.land_class, u[e] * value, p) + tax.property_tax("building", u[e] * (x.official_building or 0) * grow, p)
            if x.land_class in land:
                land[x.land_class] += u * value
        for k, v in land.items():
            out += tax.comprehensive_land_tax(k, v, p)
        if not own.any():
            return out
        out[self.nm:] += own[self.nm:] * np.where(count[self.nm:] >= 3, c["corporate_heavy"], c["corporate"]) * c["ratio"] * (1 + c["rural"])
        tier = lambda v, cuts, rates: np.select([v >= x for x in cuts[::-1]], rates[::-1], 0.0)
        for i in range(self.nm):
            if not own[i].any():
                continue
            j, homes = self.sp[i], self._homes(i)
            pair = own[i] + (own[j] if j is not None else 0)
            here = (lived[i] + (lived[j] if j is not None else 0)) > 0
            k = next(q for q in self.auto if self.home[q] and self.units[q, i].any())
            stay, held = self._resided(k, i), self.t - self.acq[k, i]
            credit = tier(np.float64(self.age0[i] + self.t), (60, 65, 70), c["age_credit"]) + np.maximum(
                tier(held, (5, 10, 15), c["hold_credit"]), tier(np.float64(stay), (5, 10, 15), c["reside_credit"]))
            single = tax.comprehensive_home_tax(pair, np.where(here, c["one_resident"], c["one_absent"]), False, False, credit, p)
            each = np.where(here, c["joint_resident"], c["joint_absent"])
            split = sum(tax.comprehensive_home_tax(own[q], each, False, False, 0.0, p) for q in (i, j) if q is not None)
            both = (own[j] > 0) if j is not None else np.zeros(self.N, bool)
            one = np.where(pair > c["one_threshold"], np.where(both, np.minimum(single, split), single), 0) * np.divide(own[i], pair, out=np.zeros(self.N), where=pair > 0)
            ded = c["other_base"] + c["other_resident"] * np.divide(lived[i], own[i], out=np.zeros(self.N), where=own[i] > 0)
            many = np.where(own[i] > c["other_threshold"], tax.comprehensive_home_tax(own[i], ded, (count[i] >= 3) | (zone[i] > 0), count[i] >= 3, 0.0, p), 0)
            out[i] += np.where(homes <= 1, one, many)
        return out

    def _corp_tax(self, c: int, income: np.ndarray) -> np.ndarray:
        return tax.corporate_tax(income, self.p, self.small[c - self.nm])

    def _corp_more(self, c: int, income: np.ndarray) -> np.ndarray:
        """올해 이미 생긴 법인 소득 위에 얹은 소득의 추가 법인세."""
        old = self.year_gain.get(c, np.zeros(self.N))
        self.pending[c] = old + income
        return self._corp_tax(c, old + income) - self._corp_tax(c, old)

    def _commit(self, i: int, amount: np.ndarray):
        """세금을 실제로 낸 경로만 올해 양도로 적는다."""
        new = self.pending.pop(i, None)
        if new is None:
            return
        done = np.asarray(amount) > 0
        if i >= self.nm:
            self.year_gain[i] = np.where(done, new, self.year_gain.get(i, 0.0))
        else:
            key, state = new
            self.year_gain[key] = tax.pick_gains(done, state, self.year_gain.get(key))

    def _cgt(self, a: int, i: int, q: np.ndarray, unit_price: np.ndarray, cost: np.ndarray | float = 0.0):
        """i가 q 단위를 unit_price에 양도할 때의 양도세(법인은 모든 자산에 법인세)."""
        if i >= self.nm:
            gain = np.maximum(q * (unit_price - self.basis[a, i]) - cost, 0)
            extra = self.p["non_business_land"]["corporate_surcharge"] * 1.1 if a < self.nk and self.nbl[a] else 0
            return self._corp_more(i, gain) + gain * extra
        if a < self.nk and not self.re[a]:
            return np.zeros(self.N)
        if a >= self.nk:
            f = lambda b, y, r, s, u: tax.share_transfer_tax(q * (unit_price - b) - cost, self.t - r, self.p, self.sme[a - self.nk], s, u)
        else:
            if self.home[a]:
                n, x = self._homes(i), self.fam.assets[a]
                f = lambda b, y, r, s, u: tax.home_gains_tax(q * (unit_price - b) - cost, unit_price, q, self.t - y, self._resided(a, i), n,
                                                    x.regulated_area, self.p, s, u, self.t - r)
            else:
                f = lambda b, y, r, s, u: tax.capital_gains_tax(q * (unit_price - b) - cost, self.t - y, self.p,
                                                       land_non_business=self.nbl[a], steps=s, basic_used=u, rate_years=self.t - r)
        key = (i, "share" if a >= self.nk else "estate")
        old = self.year_gain.get(key)
        used = old["basic"] if old else 0.0

        def run(b, y, r):
            s: dict = {}
            f(b, y, r, s, used)
            return (s, *tax.stack_gains(old, s, self.p, a >= self.nk))
        s, out, state = run(self.basis[a, i], self.acq[a, i], self.racq[a, i])
        within = self.t - self.gift_t[a, i] < self._carry_years(a)
        if within.any():
            s2, out2, state2 = run(self.cbasis[a, i], self.cacq[a, i], self.cacq[a, i])
            pick = within & (out2 > out)
            out, state = np.where(pick, out2, out), tax.pick_gains(pick, state2, state)
            s = s2 if pick.mean() > .5 else s
        self.pending[i] = (key, state)
        if self.explain and a < self.nk:
            self.calc = {k: s[k] for k in ("gain", "exempt", "relief", "basic", "base", "surcharge")} | {
                "prior_base": old["total"] if old else 0.0, "prior_tax": old["paid"] if old else 0.0, "tax": out}
        return out

    def _securities_tax(self, a: int, price: np.ndarray) -> np.ndarray:
        return price * self.p["share_transfer"]["securities_tax"] if a >= self.nk else np.zeros(self.N)

    # ── 증여세 ──────────────────────────────────────────────
    def _gift_tax(self, d: int, r: int, amount: np.ndarray, t: int, record: bool) -> np.ndarray:
        p = self.P[max(t, 0)]
        g, rel = p["gift_deduction"], self.rel[self.ids[d], self.ids[r]]
        m = self.fam.members[r]
        window = [h for h in self.gifts if h.donee == r and 0 <= t - h.t < g["aggregation_years"]]
        group = {d} | ({self.sp[d]} if rel[0] == "lineal_ascendant" and self.sp[d] is not None else set())
        prev = sum((h.base for h in window if h.donor in group), np.zeros(self.N))
        prev_amt = sum((h.amount for h in window if h.donor in group), np.zeros(self.N))
        age = self.age0[r] + t
        if m.tax_residency != "KR":
            limit = 0
        elif rel[0] == "lineal_ascendant":
            limit = g["lineal_ascendant_adult"] if age >= 19 else g["lineal_ascendant_minor"]
            if m.marriage_year and abs(self.a.base_year + t - m.marriage_year) <= g["marriage_window_years"]:
                limit += g["marriage_birth_bonus"]
        else:
            limit = g[rel[0]]
        used = sum((h.deduction for h in window if h.relation == rel[0]), np.zeros(self.N))
        ded = np.minimum(amount, np.maximum(limit - used, 0))
        base = amount - ded
        calc = tax.estate_gift_tax(prev + base, p) - tax.estate_gift_tax(prev, p)
        sur = 0.0
        if rel[1] >= 2:
            s = p["generation_skip"]
            rate = np.where((age < 19) & (prev_amt + amount > s["minor_threshold"]), s["minor_over"], s["general"])
            mids = [q for q in self.par[r] if q in self.kids[d] or (self.sp[d] is not None and q in self.kids[self.sp[d]])]
            sur = rate * (np.any(self.alive[mids], axis=0) if mids else False)
        out = calc * (1 + sur) * (1 - p["filing_credit"]["rate"])
        if record:
            self.gifts.append(Gift(d, r, t, rel[0], amount, base, ded, calc))
            if self.explain and t >= 0 and np.any(amount > 0):
                self._step("gift", d, r, {"value": amount, "prior": prev, "deduction": ded, "base": prev + base, "gross": tax.estate_gift_tax(prev + base, p),
                                          "prior_tax": tax.estate_gift_tax(prev, p), "skip": calc * sur, "tax": out})
        return out

    def _step(self, kind: str, src: int, dst: int | None, rows: dict, asset: int | None = None):
        self.steps.append({"kind": kind, "year": self.a.base_year + self.t, "from": self.ids[src], "to": self.ids[dst] if dst is not None else None,
                           "asset": self.aids[asset] if asset is not None else None, "rows": {k: float(np.mean(v)) for k, v in rows.items()}})

    # ── 연간 현금흐름 ───────────────────────────────────────
    def _flows(self):
        a, t, p = self.a, self.t, self.p
        infl, dr = (1 + a.inflation) ** t, self.mk.rate[t]
        idx, prev = self.index[:, t], self.index[:, t - 1]
        E, nk = self.E, self.nk
        if self.mk.rent is None:
            rent = np.einsum("a,aen->en", (self.rent0 - self.exp0)[:nk] * infl, self.units[:nk])
        else:
            rent = np.einsum("an,aen->en", self.rent0[:self.PF, None] * infl * self.mk.rent[:, t], self.units[:self.PF]) - np.einsum(
                "a,aen->en", self.exp0[:nk] * infl, self.units[:nk])
        hold = np.einsum("a,an,aen->en", self.hold0[:nk], idx, self.units[:nk]) + self._auto_holding()
        intr = sum(self.loan[k] * np.maximum(self.lrate[k] + dr + self._margin(), 0) for k in range(nk))
        yld = np.einsum("a,an,aen->en", (self.yld * self.mv0)[:nk], prev, self.units[:nk])
        if self.pf_yield is not None:
            yld = yld + (self.pf_yield[t] - self.yld[self.PF]) * prev[self.PF] * self.units[self.PF]
        fin = np.maximum(self.cash, 0) * np.maximum(a.cash_yield + dr, 0) + yld
        charged = self.il * self.ilr[:, :, None]
        fin_il, pay_il = charged.sum(1), charged.sum(0)
        penalty = np.maximum(-self.cash, 0) * PENALTY_RATE
        self._deemed_loan_gifts()

        # 법인: 자회사부터 결산해 배당을 모회사로 올린다
        div_in, exempt, div_to = np.zeros((E, self.N)), np.zeros((E, self.N)), np.zeros((self.nm, self.N))
        for c in self._corp_order():
            size = sum((self.units[k, c] * self.mv(k) for k in range(self.A) if self.units[k, c].any()), np.zeros(self.N)) + np.maximum(self.cash[c], 0)
            live = (self.corp_t[c] < t) & self.alive[c] & (size > 5e7)  # 자산이 사실상 없는 법인은 청산·휴면으로 보고 유지비를 멈춘다
            admin = np.where(live, a.corp_annual_cost * infl, 0)
            inc = rent[c] - hold[c] - intr[c] + fin[c] + fin_il[c] - pay_il[c] - admin - penalty[c] + div_in[c]
            if exempt[c].any():  # 차입금 이자 중 주식 보유분만큼 익금불산입을 줄인다
                held = sum((self.units[k, c] * self.mv(k) for k in range(nk, self.A)), np.zeros(self.N))
                lost = (intr[c] + pay_il[c]) * np.divide(held, size, out=np.zeros(self.N), where=size > 0)
                exempt[c] = np.maximum(exempt[c] - lost * np.divide(exempt[c], div_in[c], out=np.zeros(self.N), where=div_in[c] > 0), 0)
            base = inc - exempt[c]
            usable = np.minimum(self.nol[c], np.maximum(base, 0))
            self.nol[c] += np.maximum(-base, 0) - usable
            ctax = self._corp_tax(c, base - usable)
            self.year_gain[c] = np.maximum(base - usable, 0)
            net = inc - ctax
            div = np.clip(net * self.plan.dividend_payout, 0, np.maximum(self.cash[c] + net - a.cash_reserve, 0))
            self.earn[c] = np.stack([net, self.earn[c, 0], self.earn[c, 1]])
            self._book("corporate", ctax)
            self._book("holding", hold[c])
            self.cash[c] += net - div
            for k, v in (("rent", rent[c]), ("investment", fin[c] + fin_il[c] + div_in[c]), ("interest", -intr[c] - pay_il[c] - penalty[c]),
                         ("holding_tax", -hold[c]), ("corporate_cost", -admin), ("income_tax", -ctax), ("dividend_paid", -div)):
                self._note(k, c, v)
            self.cost = self.cost + admin + intr[c] + penalty[c]
            for h in range(E):
                u = self.units[self.eq(c), h]
                if u.any() and div.any():
                    if h < self.nm:
                        div_to[h] += div * u
                    else:
                        div_in[h] += div * u
                        exempt[h] += div * u * tax.dividend_exclusion(u, p)

        for i in range(self.nm):
            m = self.fam.members[i]
            on = self.alive[i]
            f = fin[i] + fin_il[i] + div_to[i]
            nr = np.maximum(rent[i] - hold[i] - intr[i], 0)
            ti = m.taxable_income * infl * on
            t_rent = tax.income_tax(ti + nr, p) - tax.income_tax(ti, p)
            t_fin = tax.financial_income_tax(f, ti + nr, p, div_to[i])
            self.fin_y[i], self.ti_y[i] = f, ti + nr
            self._book("income", t_rent + t_fin)
            self._book("holding", hold[i])
            self.cost = self.cost + intr[i] + penalty[i]
            self.cash[i] += ((m.net_income - m.living_expense) * infl * on + rent[i] - hold[i] - intr[i]
                             + f - pay_il[i] - t_rent - t_fin - penalty[i])
            for k, v in (("salary", m.net_income * infl * on), ("living", -m.living_expense * infl * on), ("rent", rent[i]), ("investment", f),
                         ("interest", -intr[i] - pay_il[i] - penalty[i]), ("holding_tax", -hold[i]), ("income_tax", -t_rent - t_fin)):
                self._note(k, i, v)

        # 연부연납 회차와 가족 간 대여 상환
        rate = p["installment"]["rate"]
        for e in range(E):
            bal = self.due[e, t:].sum(0)
            self.cash[e] -= self.due[e, t] + bal * rate
            self.cost = self.cost + bal * rate
            self._note("transfer_tax", e, -self.due[e, t] - bal * rate)
            owed = self.il[:, e].sum(0)
            if owed.any():
                plan = owed * FAMILY_LOAN_AMORT
                lack = np.maximum(plan + a.cash_reserve - self.cash[e], 0)  # 예비비를 채우고도 원금을 낼 만큼 금융자산을 판다
                self._liquidate(self.PF, e, lack)
                pay = np.minimum(plan, np.maximum(self.cash[e] - a.cash_reserve, 0))
                self.sched, self.repaid = self.sched + plan, self.repaid + pay
                self.pay_y[t] += plan.mean(), pay.mean()
                share = np.divide(self.il[:, e], owed, out=np.zeros((E, self.N)), where=owed > 0)
                self.il[:, e] -= share * pay
                self.cash += share * pay
                self.cash[e] -= pay
                self._note("principal", e, -pay)
                for q in range(E):
                    self._note("principal", q, share[q] * pay)
        for k in range(self.A):
            self.loan[k] = np.maximum(self.loan[k], 0)

    def _liquidate(self, a: int, e: int, need: np.ndarray):
        unit = self.mv(a) * (1 - self.sellc[a])
        q = np.minimum(need / unit, self.units[a, e])
        if e >= self.nm:  # 매각차익 법인세만큼 더 팔아야 필요한 돈이 남는다
            t = np.divide(self._cgt(a, e, q, self.mv(a), q * self.mv(a) * self.sellc[a]), q, out=np.zeros(self.N), where=q > 0)
            q = np.minimum(need / np.maximum(unit - t, 1e-9), self.units[a, e])
        gross = q * self.mv(a)
        if e >= self.nm:
            self._pay_tax(e, "corporate", self._cgt(a, e, q, self.mv(a), gross * self.sellc[a]))
        self.units[a, e] -= q
        self.cash[e] += gross * (1 - self.sellc[a])
        self.cost = self.cost + gross * self.sellc[a]

    def _deemed_loan_gifts(self):
        f, sc = self.p["free_loan"], self.p["specific_corporation"]
        gaps = np.maximum(f["fair_rate"] - self.ilr, 0)
        if not gaps.any():
            return
        own = self._look_through() if self.E > self.nm else None
        for i in range(self.nm):
            for j in range(self.E):
                b = self.il[i, j] * gaps[i, j]
                if i == j or not b.any():
                    continue
                if j < self.nm:
                    b = np.where(b >= f["threshold"], b, 0)
                    if b.any():
                        self._pay_tax(j, "gift", self._gift_tax(i, j, b, self.t, True))
                    continue
                for s in range(self.nm):
                    part = b * own[s, j] if s != i else np.zeros(self.N)
                    part = np.where(part >= sc["threshold"], part, 0)
                    if part.any():
                        self._pay_tax(s, "gift", self._gift_tax(i, s, part, self.t, True))

    # ── 거래 ────────────────────────────────────────────────
    def _act(self, k: int, act: Action):
        trig = act.trigger
        if trig is None:
            if not act.year <= self.t < act.year + act.repeat:
                return
            mask = np.ones(self.N, bool)
        else:
            if not act.year <= self.t <= trig.until:
                return
            level = self.index[self.x[trig.asset_id], self.t]
            mask = (level <= trig.ratio) if trig.op == "<=" else (level >= trig.ratio)
        s = self.e[act.source]
        mask = mask & self.alive[s]
        if act.repeat == 1:
            mask = mask & ~self.done[k]
        if act.target:
            mask = mask & self.alive[self.e[act.target]]
        if not mask.any():
            return
        before = (self.consolidated(), sum(self.tax_n.values(), np.zeros(self.N)) + self.cost) if self.check else None
        ran = getattr(self, f"_do_{act.kind}")(act, s, mask)
        self.done[k] |= ran
        if before:
            self._assert_invariant(before, act.kind)

    def _assert_invariant(self, before, label: str):
        dw = self.consolidated() - before[0]
        spent = sum(self.tax_n.values(), np.zeros(self.N)) + self.cost - before[1]
        err = np.abs(dw + spent).max()
        if err > 10:
            raise AssertionError(f"연결 순자산 항등식 위반: {label} t={self.t} 오차 {err:.0f}원")

    def _slice(self, a: int, i: int, frac, mask):
        q = self.units[a, i] * frac * mask
        ratio = np.divide(q, self.units[a, i], out=np.zeros(self.N), where=self.units[a, i] > 0)
        return q, self.loan[a, i] * ratio, self.dep[a, i] * ratio

    def _shift_debt(self, a, i, j, loan, dep):
        self.loan[a, i] -= loan
        self.dep[a, i] -= dep
        self.loan[a, j] += loan
        self.dep[a, j] += dep

    def _acq_tax(self, a: int, value, debt, asset_mv, corp: bool, only_home=False):
        """only_home: 1세대 1주택자가 배우자나 직계에게 주는 집. 무상취득 중과에서 빠진다(지방세법 시행령 제28조의6 제2항)."""
        r = self.p["acquisition"]
        if not self.re[a]:
            return np.zeros(self.N)
        if self.kind[a] == AssetKind.HOME:
            x = self.fam.assets[a]
            heavy = x.regulated_area and asset_mv.max() >= r["gift_housing_regulated_min"]
            g = np.where(only_home, r["gift"], r["gift_housing_regulated"]) if heavy else r["gift"]
            return value * g + debt * (r["corporate_housing"] if corp else r["sale_housing"])
        return value * r["gift"] + debt * r["sale_non_housing"]

    def _do_gift_asset(self, act: Action, d: int, mask):
        a, r = self.x[act.asset_id], self.e[act.target]
        mask = mask & (self.units[a, d] > 1e-12)
        q, loan, dep = self._slice(a, d, act.fraction, mask)
        loan = loan if act.assume_debt else np.zeros(self.N)
        debt = loan + dep
        val, market = q * self.tv(a), q * self.mv(a)
        ok = mask & (val >= debt)
        q, loan, dep, debt, val, market = (v * ok for v in (q, loan, dep, debt, val, market))
        net = val - debt
        cgt = np.zeros(self.N)
        if debt.any():
            part = np.divide(debt, val, out=np.zeros(self.N), where=val > 0)
            cgt = self._cgt(a, d, q * part, self.tv(a))
        kin = self.rel[self.ids[d], self.ids[r]][0] != "other_relative"
        acq = self._acq_tax(a, net, debt, self.mv(a), False, (self._homes(d) <= 1) if kin else False)
        top = np.zeros(self.N)
        if act.donor_pays_tax:
            avail = np.maximum(self.cash[d] - cgt - self.a.cash_reserve, 0) * ok
            for _ in range(25):
                top = np.minimum(self._gift_tax(d, r, net + top, self.t, False) + acq, avail)
        gtax = self._gift_tax(d, r, net + top, self.t, True)
        self.cash[d] -= top
        self.cash[r] += top
        basis = self.tv(a).copy()
        self._move(a, d, r, q, basis, self.t, carry=bool(self.re[a]) or a >= self.nk)
        self._shift_debt(a, d, r, loan, dep)
        self._pay_tax(d, "cgt", cgt)
        self._pay_tax(r, "acquisition", acq)
        self._pay_tax(r, "gift", gtax, "gift")
        self._record("burdened_gift" if debt.any() else "gift_asset", d, r, a, ok, fraction=q, market_value=market,
                     tax_value=val, debt=debt, cash=top, gift_tax=gtax, cgt=cgt, acquisition_tax=acq)
        return ok

    def _do_gift_cash(self, act: Action, d: int, mask):
        r = self.e[act.target]
        if act.repeat > 1:
            self._raise(d, act.amount * mask)
        amt = np.minimum(act.amount, np.maximum(self.cash[d] - self.a.cash_reserve, 0)) * mask
        ok = amt > 0
        gtax = self._gift_tax(d, r, amt, self.t, True)
        self.cash[d] -= amt
        self.cash[r] += amt
        self._pay_tax(r, "gift", gtax, "gift")
        self._record("gift_cash", d, r, None, ok, market_value=amt, tax_value=amt, cash=amt, gift_tax=gtax)
        return ok

    def _raise(self, i: int, want: np.ndarray):
        """예비비를 남기고 want만큼 쓸 수 있게 금융자산을 판다."""
        self._liquidate(self.PF, i, np.maximum(want + self.a.cash_reserve - self.cash[i], 0) * (want > 0))

    def _do_corp_gift(self, act: Action, d: int, mask):
        """가족법인에 돈을 준다. 법인은 받은 돈에 법인세를 내고, 주주 몫의 이익이 한 해 1억원 이상이면 그 주주가 증여세도 낸다
        (상증세법 제45조의5, 시행령 제34조의5 제4·5항). 같은 거래의 이익은 1년 치를 합친다(제43조 제2항)."""
        c, rule = self.e[act.target], self.p["specific_corporation"]
        mask = mask & self._running(c)
        self._raise(d, act.amount * mask)
        amt = np.minimum(act.amount, np.maximum(self.cash[d] - self.a.cash_reserve, 0)) * mask
        ok = amt > 0
        income = self.year_gain.get(c, np.zeros(self.N)) + amt
        ctax = self._corp_more(c, amt)
        # 이익 = 받은 돈 - 산출세액 x (받은 돈 / 소득금액). 산출세액에 지방소득세는 들어가지 않는다
        levy = self._corp_tax(c, income) / (1 + self.p["corporate_income"]["local_rate"]) * np.divide(amt, income, out=np.zeros(self.N), where=income > 0)
        own, left, gtax = self._look_through(), np.ones(self.N), np.zeros(self.N)
        for s in range(self.nm):
            if s == d or not own[s, c].any():
                continue
            part = (amt - levy) * own[s, c]
            seen, done = self.corp_year.get((s, c), (np.zeros(self.N), np.zeros(self.N)))
            total = seen + part
            hit = (total >= rule["threshold"]) & ok & (own[:self.nm, c].sum(0) >= rule["holding_ratio"])
            now = np.where(hit, total - done, 0.0)
            self.corp_year[s, c] = total, done + now
            if not hit.any():
                continue
            direct = self._gift_tax(d, s, amt * own[s, c], self.t, False) - levy * own[s, c]  # 제45조의5 제2항의 한도
            due = self._gift_tax(d, s, now, self.t, True)
            due = np.where(seen > 0, due, np.minimum(due, np.maximum(direct, 0)))
            self._pay_tax(s, "gift", due, "gift")
            gtax, left = gtax + due, left - np.where(hit, own[s, c], 0)
        self.cash[d] -= amt
        self.cash[c] += amt
        self._pay_tax(c, "corporate", ctax)
        self._commit(c, ctax)
        # 영리법인은 상속인이 아니므로 5년 안에 증여자가 사망하면 상속재산에 더한다(제13조 제1항 제2호)
        # VERIFY: 이때 공제할 증여세 산출세액 상당액(제28조)은 해석이 갈릴 수 있어 공제하지 않았다. 세금이 많게 나오는 쪽이다
        rest = amt * np.clip(left, 0, 1)
        self.gifts.append(Gift(d, c, self.t, "corporation", rest, rest, np.zeros(self.N), np.zeros(self.N)))
        self._record("corp_gift", d, c, None, ok, market_value=amt, cash=amt, gift_tax=gtax, income_tax=ctax)
        return ok

    def _passed(self, a: int) -> np.ndarray:
        """처음 가진 부모 세대 가운데 사망한 사람이 있고, 살아서 지분을 가진 사람은 없다."""
        first = self.first[a]
        return np.any(~self.alive[first], axis=0) & ~np.any(self.alive[first] & (self.units[a, first] > 1e-12), axis=0) if first else np.zeros(self.N, bool)

    def _heir_sales(self, last: bool = False):
        """물려받은 부동산을 계획한 해에 소유자 전원이 함께 판다. last면 기간 말 정산이라 남은 것을 모두 판다."""
        out = {}
        for a, wait in self.after.items():
            x, now = self.sold[a], self._passed(a)
            self.gone_t[a] = np.where(now & (self.gone_t[a] == 10_000), self.t, self.gone_t[a])
            mask = now & ~x["mask"] & (last | (self.t >= self.gone_t[a] + wait)) & (self.units[a].sum(0) > 1e-9) & (self.units[a, self.nm:].sum(0) <= 1e-9)
            if not last and self.mk.frozen and self.mk.frozen[0] <= self.t < self.mk.frozen[1] or not mask.any():
                continue
            for i in range(self.nm):
                m = mask & (self.units[a, i] > 1e-12)
                if not m.any():
                    continue
                q, loan, dep = self._slice(a, i, 1.0, m)
                net, t, cost = self._external_sale(a, i, q, loan, dep, whole=True)
                self._apply_sale(a, i, q, loan, dep, net, t, cost)
                out[i] = out.get(i, 0) + np.maximum(net, 0)
                for k, v in (("price", q * self.mv(a)), ("cgt", t), ("cost", cost), ("cash", net), ("debt", loan + dep)):
                    x[k] = x[k] + v * m * (not last)
            x["t"] = np.where(mask, self.t, x["t"])
            x["mask"] = x["mask"] | mask
            x["real"] = x.get("real", np.zeros(self.N, bool)) | (mask & (not last))
        return out

    def _park(self, got: dict):
        """판 돈에서 세금과 빚을 내고 남은 것을 금융자산에 넣는다."""
        for i, v in got.items():
            amt = np.minimum(v, np.maximum(self.cash[i] - self.a.cash_reserve, 0))
            self._move(self.PF, i, i, 0 * amt, self.mv(self.PF), self.t)
            self.units[self.PF, i] += amt / self.mv(self.PF)
            self.cash[i] -= amt

    def _external_sale(self, a, i, q, loan, dep, discount=0.0, whole=False):
        """외부 매각. (순유입, 세금, 비용). whole이면 공동소유자가 함께 전부를 팔아 지분 할인이 없다"""
        if self.re[a] and not whole:
            discount = np.where(q < 1 - 1e-9, 1 - (1 - discount) * (1 - self.a.partial_sale_discount), discount)
        gross = q * self.mv(a)
        price = gross * (1 - discount)
        fee = price * self.sellc[a]
        t = self._cgt(a, i, q, self.mv(a) * (1 - discount), fee)
        return price - fee - t - loan - dep, t, fee + gross * discount

    def _apply_sale(self, a, i, q, loan, dep, net, t, cost):
        self.units[a, i] -= q
        self.loan[a, i] -= loan
        self.dep[a, i] -= dep
        self.cash[i] += net
        self._book("corporate" if i >= self.nm else "cgt", t)
        self._commit(i, t)
        self.cost = self.cost + cost

    def _do_sell(self, act: Action, i: int, mask):
        a = self.x[act.asset_id]
        if self.re[a] and self.mk.frozen and self.mk.frozen[0] <= self.t < self.mk.frozen[1]:
            return np.zeros(self.N, bool)
        mask = mask & (self.units[a, i] > 1e-12)
        # 같은 해에 소유자 전원이 함께 전부를 팔면 지분 할인이 없다
        mates = {x.source: x.fraction for x in self.plan.actions if x.kind == "sell" and x.asset_id == act.asset_id and x.year == act.year and x.trigger == act.trigger}
        whole = bool(np.all(self.units[a].sum(0) - sum(self.units[a, self.e[k]] * f for k, f in mates.items()) < 1e-6))
        q, loan, dep = self._slice(a, i, act.fraction, mask)
        net, t, cost = self._external_sale(a, i, q, loan, dep, whole=whole)
        self._apply_sale(a, i, q, loan, dep, net, t, cost)
        self._record("sell", i, None, a, mask, fraction=q, market_value=q * self.mv(a), debt=loan + dep,
                     cash=net, cgt=t, cost=cost)
        return mask

    def _do_related_sale(self, act: Action, s: int, mask):
        a, b = self.x[act.asset_id], self.e[act.target]
        if b >= self.nm:
            mask = mask & self._running(b)
        mask = mask & (self.units[a, s] > 1e-12) & self._may_hold(b, a)
        q, loan, dep = self._slice(a, s, act.fraction, mask)
        market = q * self.tv(a)
        price = market * act.price_ratio
        debt = loan + dep
        unfair = tax.is_unfair_price(market, price, self.p) & mask
        deemed = np.zeros(self.N)
        if b < self.nm:  # 같은 사람끼리 1년 안에 싸게 넘긴 거래는 이익을 합쳐 기준금액을 따진다 (상증세법 시행령 제32조의4)
            before = [x for x in self.low_price if x[:3] == (s, b, self.t)]
            whole = tax.deemed_low_price_gift(market + sum(x[3] for x in before), price + sum(x[4] for x in before), self.p)
            deemed = np.maximum(whole - sum(x[5] for x in before), 0) * mask
        acq = self._acq_tax(a, 0 * price, np.where(unfair, market, price), self.mv(a), b >= self.nm)
        due = price - debt
        own = self.cash[b].copy()
        if self.re[a] and self.a.credit:
            room = np.maximum(self._approved(a, b, q) - self.loan[a, b] - debt, 0) if act.bank_loan else 0
        else:
            room = np.maximum(q * self.mv(a) * self.a.bridge_ltv - debt, 0) if self.re[a] else 0
        bank = np.minimum(np.minimum(act.bank_loan, room), np.maximum(due + acq + self.a.cash_reserve - own, 0)) * mask
        afford = np.maximum(own + bank - acq, 0)
        ok = mask & (due >= 0) & ((afford >= due) if not act.vendor_loan else (own + bank >= acq))
        q, loan, dep, market, price, due, deemed, acq, bank = (v * ok for v in (q, loan, dep, market, price, due, deemed, acq, bank))
        cash = np.minimum(due, np.minimum(afford, act.amount) if act.vendor_loan and act.amount else afford)
        t = self._cgt(a, s, q, np.where(unfair, self.tv(a), self.tv(a) * act.price_ratio))
        gtax = self._gift_tax(s, b, deemed, self.t, True) if deemed.any() else np.zeros(self.N)
        if act.price_ratio < 1:
            self.low_price.append((s, b, self.t, market, price, deemed))
        unit = np.divide(price + deemed, q, out=np.zeros(self.N), where=q > 0)
        self._move(a, s, b, q, unit, self.t)
        self._shift_debt(a, s, b, loan, dep)
        self.loan[a, b] += bank
        self.origin[a, b] = np.where(bank > 0, self.t, self.origin[a, b])
        self.cash[s] += cash
        self.cash[b] += bank - cash
        self.il[s, b] += due - cash
        self._set_rate(s, b, act)
        self._pay_tax(s, "corporate" if s >= self.nm else "cgt", t)
        self._pay_tax(s, "securities", self._securities_tax(a, price))
        self._pay_tax(b, "acquisition", acq)
        self._pay_tax(b, "gift", gtax, "gift")
        self._record("related_sale", s, b, a, ok, fraction=q, market_value=q * self.mv(a), tax_value=market,
                     price=price, debt=loan + dep, cash=cash, bank_loan=bank, family_loan=due - cash, cgt=t, gift_tax=gtax,
                     acquisition_tax=acq)
        return ok

    def _do_exchange(self, act: Action, s: int, mask):
        """시가 등가교환. 차액은 현금으로 정산하고 양쪽 모두 양도·취득으로 과세한다."""
        a, b, o = self.x[act.asset_id], self.x[act.other_asset_id], self.e[act.target]
        qa, la, da = self._slice(a, s, act.fraction, mask)
        va = qa * self.tv(a) - la - da
        qb, lb, db = self._slice(b, o, 1.0, mask)
        vb = qb * self.tv(b) - lb - db
        f = np.divide(va, vb, out=np.ones(self.N), where=vb > va)
        qb, lb, db, vb = qb * f, lb * f, db * f, vb * f
        settle = np.maximum(va - vb, 0)
        acq_s = self._acq_tax(b, 0 * va, qb * self.tv(b), self.mv(b), s >= self.nm)
        acq_o = self._acq_tax(a, 0 * va, qa * self.tv(a), self.mv(a), o >= self.nm)
        ta, tb = self._cgt(a, s, qa, self.tv(a)), self._cgt(b, o, qb, self.tv(b))
        ok = mask & (va > 0) & (vb > 0) & (self.cash[o] >= settle + acq_o + tb) & (self.cash[s] + settle >= acq_s + ta)
        qa, la, da, qb, lb, db, settle, acq_s, acq_o, ta, tb = (
            v * ok for v in (qa, la, da, qb, lb, db, settle, acq_s, acq_o, ta, tb))
        self._move(a, s, o, qa, self.tv(a).copy(), self.t)
        self._move(b, o, s, qb, self.tv(b).copy(), self.t)
        self._shift_debt(a, s, o, la, da)
        self._shift_debt(b, o, s, lb, db)
        self.cash[s] += settle
        self.cash[o] -= settle
        for e, c, q in ((s, ta, acq_s), (o, tb, acq_o)):
            self._pay_tax(e, "cgt", c)
            self._pay_tax(e, "acquisition", q)
        self._record("exchange", s, o, a, ok, fraction=qa, market_value=qa * self.mv(a), debt=la + da,
                     cash=-settle, cgt=ta, acquisition_tax=acq_o)
        self._record("exchange", o, s, b, ok, fraction=qb, market_value=qb * self.mv(b), debt=lb + db,
                     cash=settle, cgt=tb, acquisition_tax=acq_s)
        return ok

    def _set_rate(self, lender: int, borrower: int, act: Action):
        if act.loan_rate is not None:
            self.ilr[lender, borrower] = act.loan_rate

    def _margin(self) -> float:
        return 0.0 if self.mk.margin is None else float(self.mk.margin[self.t])

    def _approved(self, a: int, i: int, bought: np.ndarray | float = 0.0, renewal: bool = False) -> np.ndarray:
        """은행이 i에게 a를 담보로 허락하는 대출 총액. 담보 한도, 임대수입 배율, 소득 한도 중 작은 값이고 거절되면 0."""
        c, t = self.a.credit, self.t
        z, u = self.mk.credit[t]
        if self.mk.refuse and self.mk.refuse[0] <= t < self.mk.refuse[1]:
            return np.zeros(self.N)
        units = self.units[:self.PF, i].copy()
        units[a] += bought
        appraisal = units[a] * self.mv(a) * np.clip(1 - c.haircut + c.haircut_sd * z, .3, 1)
        rate = np.maximum(self.lrate[a] + self.mk.rate[t] + self._margin(), .01) + c.stress_rate
        rents = self.rent0[:self.PF, None] * (1 + self.a.inflation) ** t * (self.mk.rent[:, t] if self.mk.rent is not None else 1)
        rent = (rents * units).sum(0)
        other = self.loan[:, i].sum(0) - self.loan[a, i]
        by_rent = rent / (c.rti * rate) - other
        wage = (self.fam.members[i].net_income * (1 + self.a.inflation) ** t * self.alive[i]) if i < self.nm else np.maximum(self.earn[i, 0], 0)
        annuity = rate / (1 - (1 + rate) ** -30.0)   # 원리금은 30년 분할로 본다
        by_income = c.dsr * (wage + rent) / annuity - other
        ok = u >= (c.renewal_refusal if renewal else c.refusal)
        return np.maximum(np.minimum(appraisal * c.ltv - self.dep[a, i], np.maximum(by_rent, by_income)), 0) * ok

    def _refinance(self):
        """만기마다 다시 심사한다. 새 한도를 넘는 원금은 그해에 갚아야 하고, 현금이 없으면 자산을 팔게 된다."""
        c = self.a.credit
        for a in np.flatnonzero(self.re[:self.PF]):
            for i in range(self.E):
                debt = self.loan[a, i]
                if not (debt > 1).any():
                    continue
                born = np.where(self.origin[a, i] < 0, 0, self.origin[a, i])
                due = (debt > 1) & (self.t > born) & ((self.t - born) % c.term == 0)
                if not due.any():
                    continue
                over = np.maximum(debt - self._approved(a, i, renewal=True), 0) * due
                self.refi |= over > 1e6
                self.loan[a, i] = debt - over
                self.cash[i] -= over
                self._note("principal", i, -over)

    def _do_borrow(self, act: Action, i: int, mask):
        """보유 부동산을 담보로 한 금융기관 차입. 심사 모형이 있으면 승인된 만큼만 빌리고, 없으면 담보 한도를 넘을 때 실행하지 않는다."""
        a = self.x[act.asset_id]
        if self.a.credit:
            got = np.clip(self._approved(a, i) - self.loan[a, i], 0, act.amount) * mask
            self.denied |= mask & (got < act.amount - 1e6)
            ok = got > 1e6
            self.origin[a, i] = np.where(ok, self.t, self.origin[a, i])
            self.loan[a, i] += got * ok
            self.cash[i] += got * ok
            self._record("borrow", i, None, a, ok, debt=got, cash=got)
            return ok
        room = self.units[a, i] * self.mv(a) * self.a.bridge_ltv - self.loan[a, i] - self.dep[a, i]
        ok = mask & (room >= act.amount)
        self.loan[a, i] += act.amount * ok
        self.cash[i] += act.amount * ok
        self._record("borrow", i, None, a, ok, debt=np.full(self.N, float(act.amount)), cash=np.full(self.N, float(act.amount)))
        return ok

    def _do_repay(self, act: Action, i: int, mask):
        a = self.x[act.asset_id]
        owed = np.minimum(self.loan[a, i], act.amount) if act.amount else self.loan[a, i]
        if self.kind[a] != AssetKind.FINANCIAL and act.amount == 0:
            self._liquidate(self.PF, i, np.maximum(owed + self.a.cash_reserve - self.cash[i], 0) * mask)
        pay = np.minimum(owed, np.maximum(self.cash[i] - self.a.cash_reserve, 0)) * mask
        self.loan[a, i] -= pay
        self.cash[i] -= pay
        self._note("principal", i, -pay)
        self._record("repay", i, None, a, pay > 0, market_value=pay, cash=pay)
        return pay > 0

    def _do_family_loan(self, act: Action, l: int, mask):
        b = self.e[act.target]
        if b >= self.nm:
            mask = mask & self._running(b)
        amt = np.minimum(act.amount, np.maximum(self.cash[l] - self.a.cash_reserve, 0)) * mask
        self.cash[l] -= amt
        self.cash[b] += amt
        self.il[l, b] += amt
        self._set_rate(l, b, act)
        self._record("family_loan", l, b, None, amt > 0, market_value=amt, cash=amt, family_loan=amt)
        return amt > 0

    def _do_found_corp(self, act: Action, s: int, mask):
        c = self.e[act.target or CORP]
        q, total = self.eq(c), sum(act.shares.values())
        mask = mask & (self.corp_t[c] > self.t)
        for k, v in act.shares.items():
            i = self.e[k]
            mask = mask & self.alive[i] & (self.cash[i] >= v) & (i < self.nm or self._running(i))
        for k, v in act.shares.items():
            i = self.e[k]
            self.cash[i] -= v * mask
            self.cash[c] += v * mask
            self._move(q, c, i, v / total * mask, np.full(self.N, float(total)), self.t)
            self._record("contribution", i, c, q, mask, market_value=np.full(self.N, float(v)),
                         cash=np.full(self.N, float(v)), fraction=np.full(self.N, v / total))
        self.units[q, c] = 0
        self.paid_in[c] += total * mask
        self.corp_t[c] = np.where(mask, self.t, self.corp_t[c])
        self._spend(c, self.a.corp_setup_cost * mask)
        return mask

    def _do_invest(self, act: Action, i: int, mask):
        free = np.maximum(self.cash[i] - self.a.cash_reserve, 0) * mask
        amt = np.minimum(free, act.amount) if act.amount else free
        q = amt / self.mv(self.PF)
        self._move(self.PF, i, i, 0 * q, self.mv(self.PF), self.t)
        self.units[self.PF, i] += q
        self.cash[i] -= amt
        self._record("invest", i, i, self.PF, amt > 0, market_value=amt, cash=amt)
        return amt > 0

    # ── 상속 ────────────────────────────────────────────────
    def _heirs(self, d: int):
        w = np.zeros((self.E, self.N))
        for k in self.kids[d]:
            w[k] += self.alive[k]
            sub = self.kids[k]
            if sub:
                cnt = self.alive[sub].sum(0)
                for g in sub:
                    w[g] += np.where(~self.alive[k] & (cnt > 0), self.alive[g] / np.maximum(cnt, 1), 0)
        desc = w.sum(0) > 0
        sp = self.sp[d]
        s_alive = self.alive[sp] if sp is not None else np.zeros(self.N, bool)
        if sp is not None:
            w[sp] = np.where(s_alive, 1.5, 0)
        none = ~desc & ~s_alive
        for q in self.par[d]:
            w[q] += none * self.alive[q]
        tot = w.sum(0)
        return np.divide(w, tot, out=np.zeros_like(w), where=tot > 0), desc, s_alive, tot > 0

    def _inherit(self, d: int, mask: np.ndarray, prefix: str = ""):
        self.alive[d] &= ~mask
        w, desc, s_alive, has = self._heirs(d)
        self.alive[d] |= mask & ~has
        mask = mask & has
        if not mask.any():
            return
        before = (self.consolidated(), sum(self.tax_n.values(), np.zeros(self.N)) + self.cost) if self.check else None
        tv = [self.tv(a) for a in range(self.A)]
        for a, wait in self.after.items():
            if wait == 0:  # 상속 뒤 6개월 안에 팔면 그 매매가액이 상속재산의 시가이고 취득가액도 된다(상증령 제49조, 소득령 제163조 제9항)
                others = [i for i in self.first[a] if i != d]
                sole = ~np.any(self.alive[others] & (self.units[a, others] > 1e-12), axis=0) if others else np.ones(self.N, bool)
                tv[a] = np.where(mask & sole & (d in self.first[a]), self.mv(a), tv[a])
        own = [self.units[a, d] * tv[a] for a in range(self.A)]
        debts = self.loan[:, d].sum(0) + self.dep[:, d].sum(0) + self.il[:, d].sum(0) + self.due[d, self.t + 1:].sum(0)
        net = (sum(own) + self.cash[d] + self.il[d].sum(0) - debts) * mask
        fin = (np.maximum(self.cash[d], 0) + sum(own[a] for a in range(self.nk) if not self.re[a])
               - self.loan[:, d].sum(0)) * mask
        pr = self.p["prior_gift_addback"]
        z = np.zeros(self.N)
        pa, ph, pb, pt, psb = z, z, z, z, z
        for g in self.gifts:
            if g.donor != d:
                continue
            heir, age = w[g.donee] > 0, self.t - g.t
            use = mask & np.where(heir, age < pr["heir_years"], age < pr["non_heir_years"])
            pa, pb, pt = pa + g.amount * use, pb + g.base * use, pt + g.calc_tax * use
            ph = ph + g.amount * (use & heir)
            if g.donee == self.sp[d]:
                psb = psb + g.base * use
        sp = self.sp[d]
        legal = w[sp] if sp is not None else z
        ded = self.p["inheritance_deduction"]
        if self.plan.spouse_share == "none":
            s_share = np.where(desc, 0.0, legal)
        elif self.plan.spouse_share == "deduction_max":
            s_share = np.where(desc, np.minimum(legal, np.divide(ded["spouse_max"], net, out=np.ones(self.N), where=net > 0)), legal)
        else:
            s_share = legal
        share = w.copy()
        if sp is not None:
            rest = 1 - legal
            scale = np.divide(1 - s_share, rest, out=np.zeros(self.N), where=rest > 1e-12)
            share = w * scale
            share[sp] = s_share
        kids = self.kids[d]
        ages = [self.age0[k] + self.t for k in kids]
        minor = sum((max(0, 19 - g) * self.alive[k] for k, g in zip(kids, ages)), z)
        elder = sum(((g >= 65) & self.alive[k] for k, g in zip(kids, ages)), z)
        business, homes_ded, route = self._special_deductions(d, tv, mask)
        r = tax.inheritance_tax(special=business + homes_ded, net_estate=net, prior_all=pa, prior_heirs=ph, prior_base=pb, prior_tax=pt,
                                spouse_alive=s_alive & mask, spouse_received=np.maximum(net, 0) * s_share,
                                spouse_legal=legal, spouse_prior_base=psb, n_children=self.alive[kids].sum(0) if kids else z,
                                minor_years=minor, n_elderly=elder, has_descendant=desc, fin_assets=fin, p=self.p)
        rr = self.p["rapid_reinheritance"]
        gone = np.floor(self.t - self.inh_t[d])
        rate = np.where(gone < rr["years"], np.clip(rr["first_year"] - rr["step"] * np.maximum(gone, 0), 0, 1), 0)
        part = np.minimum(np.divide(np.maximum(net, 0), self.inh_amt[d], out=np.zeros(self.N), where=self.inh_amt[d] > 0), 1)
        credit = np.minimum(self.inh_tax[d] * part * rate, r["tax"])
        itax = (r["tax"] - credit) * mask
        if self.explain and not prefix:
            self._step("inheritance", d, None, {"estate": net, "prior": pa, "personal": r["base_deduction"], "spouse": r["spouse_deduction"], "financial": r["financial_deduction"],
                                                "business": business, "cohabit": homes_ded, "deduction": r["deduction"], "base": r["tax_base"], "gross": r["gross_tax"],
                                                "credit": r["gift_tax_credit"] + credit, "tax": itax})
        re_val = sum((own[a] for a in range(self.nk) if self.re[a]), z) * mask
        acq = re_val * self.p["acquisition"]["inheritance"]

        if self.plan.in_kind and not prefix:
            itax = itax - self._pay_in_kind(d, tv, itax, fin, sum(own), mask)
        cash, il_out, il_in, due = (self.cash[d] * mask, self.il[d] * mask, self.il[:, d] * mask, self.due[d] * mask)
        self.cash[d] -= cash
        self.il[d] -= il_out
        self.il[:, d] -= il_in
        self.due[d] -= due
        take = [(self.units[a, d] * mask, self.loan[a, d] * mask, self.dep[a, d] * mask) for a in range(self.A)]
        old_basis = {a: self.basis[a, d].copy() for a in route}
        since = [self.racq[a, d].copy() for a in range(self.A)]
        for h in range(self.nm):
            s = share[h] * mask
            if h == d or not (s.any() or any(h == x[0] for x in route.values())):
                continue
            for a in range(self.A):
                q, loan, dep = take[a]
                g, basis = s, tv[a]
                if a in route:  # 가업 주식과 함께 산 집은 그 상속인이 모두 받는다. 가업 주식은 부모의 취득가액을 물려받는다
                    heir, ok, w = route[a]
                    g = np.where(ok, float(h == heir), s) * mask
                    basis = tv[a] * (1 - w) + old_basis[a] * w
                if q.any():
                    self._move(a, d, h, q * g, basis, self.t, since=since[a])
                self._shift_debt(a, d, h, loan * g, dep * g)
            self.ilr[h] = np.where(il_out.any(1) & ~self.il[h].any(1), self.ilr[d], self.ilr[h])
            self.cash[h] += cash * s
            self.due[h] += due * s
            self.il[h] += il_out * s
            self.il[:, h] += il_in * s
            self._pay_tax(h, prefix + "acquisition", acq * s)
            self._pay_tax(h, prefix + "inheritance", itax * s, "inheritance" if not prefix else None)
            got = s > 0
            self.inh_amt[h] = np.where(got, np.maximum(net, 0) * s, self.inh_amt[h])
            self.inh_tax[h] = np.where(got, itax * s, self.inh_tax[h])
            self.inh_t[h] = np.where(got, self.t, self.inh_t[h])
            if not prefix:
                self._record("inheritance", d, h, None, got, market_value=np.maximum(net, 0) * s,
                             inheritance_tax=itax * s, acquisition_tax=acq * s)
        for i in range(self.E):
            self.il[i, i] = 0
        if before:
            self._assert_invariant(before, "inheritance")

    def _special_deductions(self, d: int, tv: list, mask: np.ndarray):
        """(가업상속공제, 동거주택공제, {자산: (받는 사람, 적용 경로, 취득가액 승계 비율)})"""
        z, route = np.zeros(self.N), {}
        business, home = z, z
        year = self.a.base_year + self.t
        for c in self.fam.corporations:
            s = c.succession
            if not s or not s.qualified or self.e[s.founder_id] != d or s.heir_id == s.founder_id:
                continue
            i, a, heir, r = self.e[c.id], self.x[equity(c.id)], self.e[s.heir_id], self.p["family_business"]
            value = self.units[a, d] * tv[a]
            cap = tax.family_business_cap(year - s.start_year, self.p)
            ready = year - s.heir_since >= r["heir_years"] and self.age0[heir] + self.t >= r["heir_age"]
            ok = mask & self.alive[heir] & (cap > 0) & ready & (value > 0) & (self.units[a, :self.nm].sum(0) >= r["family_share"])
            ded = np.minimum(value * self._business_ratio(i, c), np.maximum(cap - business, 0)) * ok
            business = business + ded
            route[a] = (heir, ok, np.divide(ded, value, out=np.zeros(self.N), where=value > 0))
        for a, x in enumerate(self.fam.assets):
            if x.kind != AssetKind.HOME or not x.cohabit_heir or not x.cohabit_since or not self.units[a, d].any():
                continue
            heir, r = self.e[x.cohabit_heir], self.p["cohabiting_home"]
            other = sum((self.units[k, heir] for k in range(self.nk) if self.home[k] and k != a), z)
            ok = mask & self.alive[heir] & (year - x.cohabit_since >= r["years"]) & (self._homes(d) == 1) & (other < 1e-9) & (heir in self.kids[d])
            home = home + np.clip(self.units[a, d] * tv[a] - self.loan[a, d], 0, r["cap"]) * ok
            route[a] = (heir, ok, z)
        return business, np.minimum(home, self.p["cohabiting_home"]["cap"]), route

    def _business_ratio(self, i: int, c: Corporation) -> np.ndarray:
        """법인 자산 중 가업에 쓰는 비율. 임대 부동산과 금융자산, 처음의 1.5배를 넘는 현금은 사업무관자산으로 본다."""
        used, total = np.zeros(self.N), np.zeros(self.N)
        for k in range(self.A):
            v = self.units[k, i] * self.mv(k)
            total = total + v
            if k < self.PF and (self.kind[k] == AssetKind.BUSINESS or self.fam.assets[k].business_use):
                used = used + v
        cash = np.maximum(self.cash[i], 0)
        return np.divide(used + np.minimum(cash, 1.5 * c.cash), total + cash, out=np.zeros(self.N), where=total + cash > 0)

    def _pay_in_kind(self, d: int, tv: list, itax, fin, gross, mask) -> np.ndarray:
        """물납. 빚과 보증금이 없고 혼자 가진 부동산만 통째로, 세금보다 비싸지 않은 것부터 넘긴다."""
        r = self.p["payment_in_kind"]
        land = [a for a in range(self.PF) if self.re[a] and not self.home[a]]
        clean = {a: (self.units[a, d] > 1 - 1e-9) & (self.loan[a, d] + self.dep[a, d] < 1) for a in land}
        value = sum((self.units[a, d] * tv[a] * clean[a] for a in land), np.zeros(self.N))
        whole = np.maximum(gross + np.maximum(self.cash[d], 0), 1)
        ok = mask & (value > r["min_share"] * whole) & (itax > r["min_tax"]) & (itax > fin)
        left = np.maximum(np.minimum(itax * value / whole, itax - fin), 0) * ok
        paid = np.zeros(self.N)
        for a in sorted(land, key=lambda k: -float(np.mean(tv[k]))):
            give = ok & clean[a] & (tv[a] <= left)
            if not give.any():
                continue
            v = tv[a] * give
            self._record("payment_in_kind", d, None, a, give, fraction=np.ones(self.N), market_value=self.mv(a), tax_value=tv[a], cash=np.zeros(self.N))
            self.units[a, d] -= give
            self.cost = self.cost + (self.mv(a) - tv[a]) * give  # 시가와 세법상 평가액의 차이
            left, paid = left - v, paid + v
        self._book("inheritance", paid)
        return paid

    # ── 유동성 ──────────────────────────────────────────────
    def _resolve(self):
        order = [self.PF] + [a for a in range(self.PF) if self.kind[a] == AssetKind.FINANCIAL]
        if (self.cash < 0).any():
            for e in range(self.E):
                for a in order:
                    self._cover(a, e)
        # 금융자산을 팔아 낼 수 있으면 모자란 것이 아니다. 그래도 남는 부족만 센다
        need0 = np.maximum(-self.cash, 0).sum(0)
        self.short |= need0 > 1e6
        self.short_y[self.t] = (need0 > 1e6).mean()
        self.gap = np.maximum(self.gap, need0)
        if not (need0 > 0).any():
            return
        estate = [a for a in range(self.PF) if self.kind[a] == AssetKind.COMMERCIAL]
        estate += [a for a in range(self.PF) if self.kind[a] == AssetKind.LAND]
        for e in range(self.E):
            if self.plan.bridge_loan:
                for a in estate:
                    need = np.maximum(-self.cash[e], 0)
                    if self.a.credit:
                        room = self._approved(a, e) - self.loan[a, e] if need.any() else np.zeros(self.N)
                        self.denied |= (need > 1e6) & (room < need - 1e6)
                    else:
                        room = self.units[a, e] * self.mv(a) * self.a.bridge_ltv - self.loan[a, e] - self.dep[a, e]
                    draw = np.minimum(need, np.maximum(room, 0))
                    self.origin[a, e] = np.where(draw > 1, self.t, self.origin[a, e])
                    self.loan[a, e] += draw
                    self.cash[e] += draw
            if self.mk.frozen and self.mk.frozen[0] <= self.t < self.mk.frozen[1]:
                continue
            for a in estate:
                hit = self._cover(a, e)
                self.forced |= hit & (need0 > 1e6)  # 모자람을 세는 기준(100만원)과 맞춘다

    def _cover(self, a: int, e: int) -> np.ndarray:
        need = np.maximum(-self.cash[e], 0)
        mask = (need > 1) & (self.units[a, e] > 1e-12)
        if not mask.any():
            return mask
        q, loan, dep = self._slice(a, e, 1.0, mask)
        net, t, cost = self._external_sale(a, e, q, loan, dep, self.disc[a])
        # 부동산은 필요한 만큼만 떼어 팔 수 없다. 가진 몫을 모두 팔고 남는 돈은 금융자산에 넣는다
        f = np.where(mask & (net > 0), 1 if self.re[a] else np.minimum(need / np.maximum(net, 1), 1), 0)
        self._apply_sale(a, e, q * f, loan * f, dep * f, net * f, t * f, cost * f)
        if self.re[a]:
            left = np.maximum(self.cash[e] - self.a.cash_reserve, 0) * (f > 0)
            u = left / self.mv(self.PF)
            self._move(self.PF, e, e, 0 * u, self.mv(self.PF), self.t)
            self.units[self.PF, e] += u
            self.cash[e] -= left
        return f > 0

    # ── 실행 ────────────────────────────────────────────────
    def run(self, plan: Plan) -> Result:
        self._reset(plan)
        wealth = np.empty((self.T + 1, self.N))
        cash = np.empty(self.T + 1)
        last = min(max((a.trigger.until if a.trigger else a.year + a.repeat - 1 for a in plan.actions), default=0), self.T)
        for t in range(self.T + 1):
            self.t = t
            self.year_gain, self.pending, self.corp_year = {}, {}, {}
            if t:
                self._flows()
                if self.a.credit:
                    self._refinance()
            for k, act in enumerate(plan.actions):
                self._act(k, act)
            if t == last:
                after, worth = self._ownership(), self._worth()
            if t:
                for d in sorted(range(self.nm), key=lambda i: -self.age0[i]):
                    dead = self.alive[d] & (self.mk.death[d] <= t)
                    if dead.any():
                        self._inherit(d, dead)
            got = self._heir_sales() if t and self.after else {}
            self._resolve()
            self._park(got)
            wealth[t] = self.consolidated()
            cash[t] = self.cash.sum(0).mean()
            if self.track:
                self.cash_by[t] = self.cash.mean(1)
            if self.trace:
                self._remember(t)
        for a, x in self.sold.items():
            if x.get("real", np.zeros(1)).any():
                m, t = x["real"], self.t
                self.t = int(round(float(x["t"][m].mean())))
                self._record("heir_sell", None, None, a, m, market_value=x["price"], cgt=x["cgt"], cost=x["cost"], cash=x["cash"], debt=x["debt"], fraction=np.ones(self.N))
                self.t = t
        ownership = self._ownership()
        unresolved = np.maximum(-self.cash, 0).sum(0)
        repaid = float(self.repaid.mean() / self.sched.mean()) if self.sched.mean() > 1 else 1.0
        # 나중에 상속받은 돈으로 갚는 것은 갚을 능력이 아니다. 상환을 시작한 뒤 5년도 따로 본다
        begun = np.flatnonzero(self.pay_y[:, 0] > 1)
        if len(begun):
            due, paid = self.pay_y[begun[0]:begun[0] + 5].sum(0)
            repaid = min(repaid, float(paid / due))
        if self.a.settle_at_horizon:
            track, self.track = self.track, False  # 기간 말 정산은 현금흐름이 아니다
            self._settle()
            self.track = track
        return Result(plan, wealth, self.consolidated(), self.tax_n, self.tax_pv, self.tax_year, self.cost,
                      self.short, self.forced, self.gap, unresolved, repaid, self.short_y, cash, ownership, self.log, after, worth,
                      {k: float(v.mean()) for k, v in self.unsupported.items() if v.any()}, self.refi, self.denied, self.path)

    def _remember(self, t: int):
        """경로마다 해마다의 상태. 스펙트럼과 결합분포를 그리는 데 쓴다."""
        if not self.path:
            self.path = {k: np.zeros((self.T + 1, self.N)) for k in ("debt", "liquid", "corp", "tax", "estate", "cover", "lent")}
        liquid = self.cash.sum(0) + sum((self.units[k].sum(0) * self.mv(k) for k in range(self.nk) if self.kind[k] == AssetKind.FINANCIAL), np.zeros(self.N))
        corp = sum((np.maximum(self._corp_nav(c), 0) for c in range(self.nm, self.E)), np.zeros(self.N))
        debt = self.loan.sum((0, 1))
        rate = sum((self.loan[k].sum(0) * np.maximum(self.lrate[k] + self.mk.rate[t] + self._margin(), 0) for k in range(self.PF)), np.zeros(self.N))
        rents = self.rent0[:self.PF, None] * (1 + self.a.inflation) ** t * (self.mk.rent[:, t] if self.mk.rent is not None else 1)
        income = (rents * self.units[:self.PF].sum(1)).sum(0) + sum(m.net_income * (1 + self.a.inflation) ** t * self.alive[i] for i, m in enumerate(self.fam.members))
        for k, v in (("debt", debt), ("liquid", liquid), ("corp", corp), ("tax", sum(self.tax_n.values(), np.zeros(self.N))),
                     ("estate", sum((self.units[k].sum(0) * self.mv(k) for k in range(self.PF) if self.re[k]), np.zeros(self.N))),
                     ("cover", np.where(rate > 1, income / np.maximum(rate, 1), 99.0)), ("lent", self.il.sum((0, 1)))):
            self.path[k][t] = v

    def _worth(self) -> dict[str, float]:
        """구성원별 순자산. 법인 지분과 가족 대여금을 포함한다."""
        out = {}
        for i in range(self.nm):
            gross = sum((self.units[k, i] * self.mv(k) for k in range(self.A) if self.units[k, i].any()), np.zeros(self.N))
            net = gross + self.cash[i] - self.loan[:, i].sum(0) - self.dep[:, i].sum(0) + self.il[i].sum(0) - self.il[:, i].sum(0) - self.due[i]
            out[self.ids[i]] = float(net.mean())
        return out

    def _ownership(self) -> dict[str, dict[str, float]]:
        return {self.aids[a]: {self.ids[e]: float(self.units[a, e].mean()) for e in range(self.E)
                               if self.units[a, e].mean() > 1e-4} for a in range(self.A) if a != self.PF}

    def _settle(self):
        """기간 말에 남은 세금을 확정한다. 생존자가 많다는 이유로 '보유'가 유리해 보이는 착시를 없앤다."""
        extra = np.zeros((self.E, self.N))  # 자회사 청산으로 모회사가 얻는 과세 대상 이익
        for c in self._corp_order():
            live = self._running(c)
            if not live.any():
                continue
            gains = {a: np.maximum(self.units[a, c] * (self.mv(a) - self.basis[a, c]), 0)
                     for a in range(self.nk) if self.units[a, c].any()}
            z = np.zeros(self.N)
            ctax = self._corp_tax(c, np.maximum(sum(gains.values(), z) + extra[c] - self.nol[c], 0))
            ctax = ctax + sum((g for a, g in gains.items() if self.nbl[a]), z) * self.p["non_business_land"]["corporate_surcharge"] * 1.1
            self._pay_tax(c, "settle_corporate", ctax * live)
            q, nav = self.eq(c), np.maximum(self._corp_nav(c), 0)
            for h in range(self.E):
                u = self.units[q, h]
                profit = np.maximum(u * (nav - self.basis[q, h]), 0) * live
                if h >= self.nm:
                    extra[h] += profit * (1 - tax.dividend_exclusion(u, self.p))
                elif profit.any():
                    self._pay_tax(h, "settle_corporate", tax.financial_income_tax(
                        profit, np.full(self.N, float(self.fam.members[h].taxable_income)), self.p, profit))
        order = [i for i in range(self.nm) if self.fam.generation(self.ids[i]) >= 1]
        for d in sorted(order, key=lambda i: -self.age0[i]):
            self._inherit(d, self.alive[d].copy(), "settle_")
            if self.after:
                self._heir_sales(last=True)
