"""가족 전체 상태를 경로별로 굴리는 시뮬레이터.

소유권·부채·현금·세금은 모든 경로에서 따로 관리하고, 거래마다 다음 항등식을 확인한다.
    연결 순자산 변화 = -(세금 + 외부 거래비용)
가족 간 대여금과 법인 지분은 연결 기준에서 상계되므로 순자산 계산식에 아예 들어가지 않는다.

연도 순서: 가격 갱신 -> 소득·비용·이자·보유/소득세 -> 예정 거래 -> 사망·상속 -> 유동성 해소.
모든 거래는 그 연도까지 관측된 값만 사용한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from functools import cached_property

import numpy as np

from . import mortality, stochastic, tax
from .model import Action, AssetKind, Family, Plan, PriceModel, REAL_ESTATE
from .rulebook import RuleBook

CORP, EQUITY, PORTFOLIO = "FC", "FC_EQ", "PF"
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


def default_correlation(kinds: list[AssetKind]) -> np.ndarray:
    k = len(kinds)
    c = np.eye(k + 1)
    grp = ["re" if x in REAL_ESTATE else "fin" for x in kinds]
    for i in range(k):
        for j in range(i):
            c[i, j] = c[j, i] = CORR_DEFAULT.get((grp[i], grp[j]), CORR_DEFAULT.get((grp[j], grp[i])))
        c[i, k] = c[k, i] = -0.2
    return c


def build_market(fam: Family, n: int, seed: int) -> Market:
    a = fam.assumptions
    rng = np.random.default_rng(seed)
    kinds = [x.kind for x in fam.assets] + [AssetKind.FINANCIAL]
    models = [x.price for x in fam.assets]
    models.append(PriceModel(mu=a.portfolio_mu - a.portfolio_yield, sigma=a.portfolio_sigma))
    corr = np.array(a.correlation) if a.correlation else default_correlation(kinds)
    if corr.shape[0] != len(kinds) + 1:
        raise ValueError(f"상관행렬 크기는 자산 수+2({len(kinds) + 1})여야 한다: 자산, 투자포트폴리오, 금리")
    z = stochastic.correlated_normals(rng, a.horizon, corr, n, a.t_dof)
    index = stochastic.price_paths(models, z[:, :-1], rng)
    rate = stochastic.ou_paths(0.0, 0.0, a.rate_kappa, a.rate_sigma, z[:, -1])
    death = np.full((len(fam.members), n), 10_000)
    half = (n + 1) // 2
    for i, m in enumerate(fam.members):
        u = rng.random(half)
        u = np.concatenate([u, 1 - u])[:n]
        if a.mortality == "fixed":
            if m.id in a.fixed_death_year:
                death[i] = max(1, a.fixed_death_year[m.id])
            continue
        mult = a.stress_multiplier if a.mortality == "stress" else 1.0
        tau = mortality.death_times(m.sex, a.base_year - m.birth_year, -np.log(u), mult)
        death[i] = np.floor(tau).astype(int) + 1
    return Market(index, rate, death, seed, n)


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

    @cached_property
    def tax_total(self) -> np.ndarray:
        return sum(self.tax_nominal.values())


class Simulator:
    def __init__(self, fam: Family, market: Market, rules: RuleBook, check: bool = False,
                 collect_log: bool = False):
        self.fam, self.mk, self.rb, self.check, self.collect = fam, market, rules, check, collect_log
        self.a = fam.assumptions
        self.N, self.T = market.n, self.a.horizon
        self.ids = [m.id for m in fam.members] + [CORP]
        self.e = {k: i for i, k in enumerate(self.ids)}
        self.nm = len(fam.members)
        self.C = self.nm
        self.aids = [x.id for x in fam.assets] + [PORTFOLIO, EQUITY]
        self.x = {k: i for i, k in enumerate(self.aids)}
        self.A = len(self.aids)
        self.PF, self.EQ = self.A - 2, self.A - 1
        self.kind = [x.kind for x in fam.assets] + [AssetKind.FINANCIAL, None]
        self.re = np.array([k in REAL_ESTATE for k in self.kind])
        self.mv0 = np.array([float(x.market_value) for x in fam.assets] + [1.0, 0.0])
        self.tvr = np.array([(x.tax_value or x.market_value) / x.market_value for x in fam.assets] + [1.0, 1.0])
        col = lambda f, pf: np.array([float(f(x)) for x in fam.assets] + [pf, 0.0])
        self.rent0, self.exp0 = col(lambda x: x.annual_rent, 0), col(lambda x: x.annual_expense, 0)
        self.hold0 = col(lambda x: x.annual_holding_tax or 0, 0)
        self.lrate = col(lambda x: x.loan_rate, 0)
        self.yld = col(lambda x: x.income_yield if x.kind == AssetKind.FINANCIAL else 0, self.a.portfolio_yield)
        self.sellc = col(lambda x: x.selling_cost, .003)
        self.disc = col(lambda x: x.forced_sale_discount, .0)
        self.nbl = [x.non_business_land for x in fam.assets] + [False, False]
        self.age0 = np.array([self.a.base_year - m.birth_year for m in fam.members])
        self.kids = [[self.e[c.id] for c in fam.members if m.id in c.parent_ids] for m in fam.members]
        self.par = [[self.e[p] for p in m.parent_ids] for m in fam.members]
        self.sp = [self.e[m.spouse_id] if m.spouse_id else None for m in fam.members]
        self.rel = {(d.id, r.id): fam.relation(d.id, r.id) for d in fam.members for r in fam.members if d.id != r.id}
        self.P = [rules.params(date(self.a.base_year + t, 12, 31)) for t in range(self.T + 1)]

    # ── 상태 ────────────────────────────────────────────────
    def _reset(self, plan: Plan):
        A, E, N = self.A, self.nm + 1, self.N
        z = lambda *s: np.zeros((*s, N))
        self.plan, self.t = plan, 0
        self.units, self.basis, self.acq = z(A, E), z(A, E), z(A, E)
        self.cbasis, self.cacq, self.gift_t = z(A, E), z(A, E), z(A, E) - 99
        self.loan, self.dep, self.cash = z(A, E), z(A, E), z(E)
        self.il, self.due = z(E, E), z(E, self.T + 14)
        self.ilr = np.full((E, E), self.a.family_loan_rate)
        self.sched, self.repaid = z(), z()
        self.short_y = np.zeros(self.T + 1)
        self.alive = np.ones((E, N), bool)
        self.corp_t = np.full(N, 10_000)
        self.paid_in, self.earn, self.nol = z(), z(3), z()
        self.inh_amt, self.inh_tax, self.inh_t = z(E), z(E), z(E) - 99
        self.tax_n: dict[str, np.ndarray] = {}
        self.tax_pv, self.cost, self.tax_year = z(), z(), np.zeros(self.T + 1)
        self.short, self.forced = np.zeros(N, bool), np.zeros(N, bool)
        self.gap = z()
        self.gifts: list[Gift] = []
        self.done = [np.zeros(N, bool) for _ in plan.actions]
        self.log: list[dict] = []
        self.notes: set[str] = set()
        for i, m in enumerate(self.fam.members):
            self.cash[i] = m.cash
        for k, x in enumerate(self.fam.assets):
            for h in x.holdings:
                i = self.e[h.owner_id]
                self.units[k, i], self.loan[k, i], self.dep[k, i] = h.share, h.loan, h.deposit
                self.basis[k, i] = self.cbasis[k, i] = h.acquisition_cost / h.share
                self.acq[k, i] = self.cacq[k, i] = h.acquisition_year - self.a.base_year
        for l in self.fam.family_loans:
            self.il[self.e[l.lender_id], self.e[l.borrower_id]] += l.principal
        for g in sorted(self.fam.prior_gifts, key=lambda g: g.year):
            self._gift_tax(self.e[g.donor_id], self.e[g.donee_id], np.full(N, float(g.amount)),
                           g.year - self.a.base_year, record=True)

    @property
    def p(self):
        return self.P[self.t]

    def mv(self, a: int) -> np.ndarray:
        if a == self.EQ:
            return np.maximum(self._corp_nav(False), 0)
        return self.mv0[a] * self.mk.index[a, self.t]

    def tv(self, a: int) -> np.ndarray:
        if a != self.EQ:
            return self.mv(a) * self.tvr[a]
        nav = self._corp_nav(True)
        gross = sum(self.units[k, self.C] * self.tv(k) for k in range(self.EQ))
        re = sum(self.units[k, self.C] * self.tv(k) for k in range(self.EQ) if self.re[k])
        total = gross + np.maximum(self.cash[self.C], 0)
        ratio = np.divide(re, total, out=np.zeros(self.N), where=total > 0)
        e = (3 * self.earn[0] + 2 * self.earn[1] + self.earn[2]) / 6
        return tax.share_tax_value(nav, e, ratio, self.t - self.corp_t, self.p)

    def _corp_nav(self, for_tax: bool) -> np.ndarray:
        c, val = self.C, (self.tv if for_tax else self.mv)
        gross = sum(self.units[k, c] * val(k) for k in range(self.EQ))
        return (gross + self.cash[c] - self.loan[:, c].sum(0) - self.dep[:, c].sum(0)
                + self.il[c].sum(0) - self.il[:, c].sum(0))

    def consolidated(self) -> np.ndarray:
        gross = sum(self.units[k].sum(0) * self.mv(k) for k in range(self.EQ))
        return (gross + self.cash.sum(0) - self.loan.sum((0, 1)) - self.dep.sum((0, 1))
                - self.due[:, self.t + 1:].sum((0, 1)))

    # ── 기장 ────────────────────────────────────────────────
    def _book(self, kind: str, amount: np.ndarray):
        self.tax_n[kind] = self.tax_n.get(kind, 0) + amount
        self.tax_pv = self.tax_pv + amount * (1 + self.a.discount_rate) ** -self.t
        self.tax_year[self.t] += amount.mean()

    def _pay_tax(self, e: int, kind: str, amount: np.ndarray, installment: str | None = None):
        self._book(kind, amount)
        now = amount
        if installment and self.plan.installment:
            r = self.p["installment"]
            yrs = r[f"{installment}_years"]
            use = (amount > r["min_tax"]) & (self.cash[e] < amount)
            part = np.where(use, amount / (yrs + 1), 0)
            now = amount - part * yrs
            self.due[e, self.t + 1:self.t + 1 + yrs] += part
        self.cash[e] -= now

    def _spend(self, e: int, amount: np.ndarray):
        self.cost = self.cost + amount
        self.cash[e] -= amount

    def _record(self, act: str, src: int | None, dst: int | None, asset: int | None, mask: np.ndarray, **values):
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
    def _move(self, a: int, i: int, j: int, q: np.ndarray, basis: np.ndarray, acq, carry: bool = False):
        old = self.units[a, j]
        new = old + q
        w = np.divide(q, new, out=np.zeros(self.N), where=new > 0)
        cb, ca = (self.cbasis[a, i].copy(), self.cacq[a, i].copy()) if carry else (basis, acq)
        within = self.t - self.gift_t[a, i] < self.p["gift_carryover_basis"]["years"]
        if carry:
            cb, ca = np.where(within, cb, self.basis[a, i]), np.where(within, ca, self.acq[a, i])
        for arr, v in ((self.basis, basis), (self.acq, acq), (self.cbasis, cb), (self.cacq, ca)):
            arr[a, j] = arr[a, j] * (1 - w) + v * w
        if carry:
            self.gift_t[a, j] = np.where(q > 0, self.t, self.gift_t[a, j])
        else:
            self.gift_t[a, j] = np.where((q > 0) & (old <= 1e-12), -99, self.gift_t[a, j])
        self.units[a, i] -= q
        self.units[a, j] = new

    def _cgt(self, a: int, i: int, q: np.ndarray, unit_price: np.ndarray, cost: np.ndarray | float = 0.0):
        """i가 q 단위를 unit_price에 양도할 때의 양도세(법인은 법인세)."""
        if a == self.EQ:
            self.notes.add("비상장주식 양도세는 계산하지 않음")
            return np.zeros(self.N)
        if not self.re[a]:
            return np.zeros(self.N)
        if i == self.C:
            gain = np.maximum(q * (unit_price - self.basis[a, i]) - cost, 0)
            extra = self.p["non_business_land"]["corporate_surcharge"] * 1.1 if self.nbl[a] else 0
            return tax.corporate_tax(gain, self.p) + gain * extra
        f = lambda b, y: tax.capital_gains_tax(q * (unit_price - b) - cost, self.t - y, self.p,
                                               land_non_business=self.nbl[a])
        normal = f(self.basis[a, i], self.acq[a, i])
        within = self.t - self.gift_t[a, i] < self.p["gift_carryover_basis"]["years"]
        return np.where(within, np.maximum(normal, f(self.cbasis[a, i], self.cacq[a, i])), normal)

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
        if record:
            self.gifts.append(Gift(d, r, t, rel[0], amount, base, ded, calc))
        return calc * (1 + sur) * (1 - p["filing_credit"]["rate"])

    # ── 연간 현금흐름 ───────────────────────────────────────
    def _flows(self):
        a, t, p = self.a, self.t, self.p
        infl, dr = (1 + a.inflation) ** t, self.mk.rate[t]
        idx, prev = self.mk.index[:, t], self.mk.index[:, t - 1]
        C, E = self.C, self.nm + 1
        nk = self.EQ
        rent = np.einsum("a,aen->en", (self.rent0 - self.exp0)[:nk] * infl, self.units[:nk])
        hold = np.einsum("a,an,aen->en", self.hold0[:nk], idx, self.units[:nk])
        intr = sum(self.loan[k] * np.maximum(self.lrate[k] + dr, 0) for k in range(self.A))
        yld = np.einsum("a,an,aen->en", (self.yld * self.mv0)[:nk], prev, self.units[:nk])
        fin = np.maximum(self.cash, 0) * np.maximum(a.cash_yield + dr, 0) + yld
        charged = self.il * self.ilr[:, :, None]
        fin_il, pay_il = charged.sum(1), charged.sum(0)
        penalty = np.maximum(-self.cash, 0) * PENALTY_RATE
        self._deemed_loan_gifts()

        # 법인
        size = sum(self.units[k, C] * self.mv(k) for k in range(nk)) + np.maximum(self.cash[C], 0)
        live = (self.corp_t < t) & (size > 5e7)  # 자산이 사실상 없는 법인은 청산·휴면으로 보고 유지비를 멈춘다
        admin = np.where(live, a.corp_annual_cost * infl, 0)
        inc = rent[C] - hold[C] - intr[C] + fin[C] + fin_il[C] - pay_il[C] - admin - penalty[C]
        usable = np.minimum(self.nol, np.maximum(inc, 0))
        self.nol = self.nol - usable + np.maximum(-inc, 0)
        ctax = tax.corporate_tax(inc - usable, p)
        net = inc - ctax
        div = np.clip(net * self.plan.dividend_payout, 0, np.maximum(self.cash[C] + net - a.cash_reserve, 0))
        self.earn = np.stack([net, self.earn[0], self.earn[1]])
        self._book("corporate", ctax)
        self._book("holding", hold[C])
        self.cash[C] += inc - ctax - div
        self.cost = self.cost + admin + intr[C] + penalty[C]

        for i in range(self.nm):
            m = self.fam.members[i]
            on = self.alive[i]
            f = fin[i] + fin_il[i] + div * self.units[self.EQ, i]
            nr = np.maximum(rent[i] - hold[i] - intr[i], 0)
            ti = m.taxable_income * infl * on
            t_rent = tax.income_tax(ti + nr, p) - tax.income_tax(ti, p)
            t_fin = tax.financial_income_tax(f, ti + nr, p)
            self._book("income", t_rent + t_fin)
            self._book("holding", hold[i])
            self.cost = self.cost + intr[i] + penalty[i]
            self.cash[i] += ((m.net_income - m.living_expense) * infl * on + rent[i] - hold[i] - intr[i]
                             + f - pay_il[i] - t_rent - t_fin - penalty[i])

        # 연부연납 회차와 가족 간 대여 상환
        rate = p["installment"]["rate"]
        for e in range(E):
            bal = self.due[e, t:].sum(0)
            self.cash[e] -= self.due[e, t] + bal * rate
            self.cost = self.cost + bal * rate
            owed = self.il[:, e].sum(0)
            if owed.any():
                plan = owed * FAMILY_LOAN_AMORT
                lack = np.maximum(plan - np.maximum(self.cash[e] - a.cash_reserve, 0), 0)
                self._liquidate(self.PF, e, lack)
                pay = np.minimum(plan, np.maximum(self.cash[e] - a.cash_reserve, 0))
                self.sched, self.repaid = self.sched + plan, self.repaid + pay
                share = np.divide(self.il[:, e], owed, out=np.zeros((E, self.N)), where=owed > 0)
                self.il[:, e] -= share * pay
                self.cash += share * pay
                self.cash[e] -= pay
        for k in range(self.A):
            self.loan[k] = np.maximum(self.loan[k], 0)

    def _liquidate(self, a: int, e: int, need: np.ndarray):
        q = np.minimum(need / (self.mv(a) * (1 - self.sellc[a])), self.units[a, e])
        gross = q * self.mv(a)
        self.units[a, e] -= q
        self.cash[e] += gross * (1 - self.sellc[a])
        self.cost = self.cost + gross * self.sellc[a]

    def _deemed_loan_gifts(self):
        f, sc = self.p["free_loan"], self.p["specific_corporation"]
        gaps = np.maximum(f["fair_rate"] - self.ilr, 0)
        if not gaps.any():
            return
        for i in range(self.nm):
            for j in range(self.nm):
                gap = gaps[i, self.C if i == j else j]
                if i != j:
                    b = self.il[i, j] * gap
                    b = np.where(b >= f["threshold"], b, 0)
                    if b.any():
                        self._pay_tax(j, "gift", self._gift_tax(i, j, b, self.t, True))
                elif self.il[i, self.C].any():
                    for s in range(self.nm):
                        if s != i:
                            b = self.il[i, self.C] * gap * self.units[self.EQ, s]
                            b = np.where(b >= sc["threshold"], b, 0)
                            if b.any():
                                self._pay_tax(s, "gift", self._gift_tax(i, s, b, self.t, True))

    # ── 거래 ────────────────────────────────────────────────
    def _act(self, k: int, act: Action):
        trig = act.trigger
        if trig is None:
            if self.t != act.year:
                return
            mask = np.ones(self.N, bool)
        else:
            if not act.year <= self.t <= trig.until:
                return
            level = self.mk.index[self.x[trig.asset_id], self.t]
            mask = (level <= trig.ratio) if trig.op == "<=" else (level >= trig.ratio)
        s = self.e[act.source]
        mask = mask & ~self.done[k] & self.alive[s]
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

    def _acq_tax(self, a: int, value, debt, asset_mv, corp: bool):
        r = self.p["acquisition"]
        if not self.re[a]:
            return np.zeros(self.N)
        if self.kind[a] == AssetKind.HOME:
            x = self.fam.assets[a]
            heavy = x.regulated_area and asset_mv.max() >= r["gift_housing_regulated_min"]
            g = r["gift_housing_regulated"] if heavy else r["gift"]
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
        acq = self._acq_tax(a, net, debt, self.mv(a), False)
        top = np.zeros(self.N)
        if act.donor_pays_tax:
            avail = np.maximum(self.cash[d] - cgt - self.a.cash_reserve, 0) * ok
            for _ in range(25):
                top = np.minimum(self._gift_tax(d, r, net + top, self.t, False) + acq, avail)
        gtax = self._gift_tax(d, r, net + top, self.t, True)
        self.cash[d] -= top
        self.cash[r] += top
        basis = self.tv(a).copy()
        self._move(a, d, r, q, basis, self.t, carry=bool(self.re[a]))
        self._shift_debt(a, d, r, loan, dep)
        self._pay_tax(d, "cgt", cgt)
        self._pay_tax(r, "acquisition", acq)
        self._pay_tax(r, "gift", gtax, "gift")
        self._record("burdened_gift" if debt.any() else "gift_asset", d, r, a, ok, fraction=q, market_value=market,
                     tax_value=val, debt=debt, cash=top, gift_tax=gtax, cgt=cgt, acquisition_tax=acq)
        return ok

    def _do_gift_cash(self, act: Action, d: int, mask):
        r = self.e[act.target]
        amt = np.minimum(act.amount, np.maximum(self.cash[d] - self.a.cash_reserve, 0)) * mask
        ok = amt > 0
        gtax = self._gift_tax(d, r, amt, self.t, True)
        self.cash[d] -= amt
        self.cash[r] += amt
        self._pay_tax(r, "gift", gtax, "gift")
        self._record("gift_cash", d, r, None, ok, market_value=amt, tax_value=amt, cash=amt, gift_tax=gtax)
        return ok

    def _external_sale(self, a, i, q, loan, dep, discount=0.0):
        """외부 매각. (순유입, 세금, 비용)"""
        if self.re[a]:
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
        self._book("corporate" if i == self.C else "cgt", t)
        self.cost = self.cost + cost

    def _do_sell(self, act: Action, i: int, mask):
        a = self.x[act.asset_id]
        mask = mask & (self.units[a, i] > 1e-12)
        q, loan, dep = self._slice(a, i, act.fraction, mask)
        net, t, cost = self._external_sale(a, i, q, loan, dep)
        self._apply_sale(a, i, q, loan, dep, net, t, cost)
        self._record("sell", i, None, a, mask, fraction=q, market_value=q * self.mv(a), debt=loan + dep,
                     cash=net, cgt=t, cost=cost)
        return mask

    def _do_related_sale(self, act: Action, s: int, mask):
        a, b = self.x[act.asset_id], self.e[act.target]
        if b == self.C:
            mask = mask & (self.corp_t <= self.t)
        mask = mask & (self.units[a, s] > 1e-12)
        q, loan, dep = self._slice(a, s, act.fraction, mask)
        market = q * self.tv(a)
        price = market * act.price_ratio
        debt = loan + dep
        unfair = tax.is_unfair_price(market, price, self.p) & mask
        deemed = tax.deemed_low_price_gift(market, price, self.p) * mask if b != self.C else np.zeros(self.N)
        acq = self._acq_tax(a, 0 * price, np.where(unfair, market, price), self.mv(a), b == self.C)
        due = price - debt
        afford = np.maximum(self.cash[b] - acq, 0)
        ok = mask & (due >= 0) & ((afford >= due) if not act.vendor_loan else (self.cash[b] >= acq))
        q, loan, dep, market, price, due, deemed, acq = (v * ok for v in (q, loan, dep, market, price, due, deemed, acq))
        cash = np.minimum(due, np.minimum(afford, act.amount) if act.vendor_loan and act.amount else afford)
        t = self._cgt(a, s, q, np.where(unfair, self.tv(a), self.tv(a) * act.price_ratio))
        gtax = self._gift_tax(s, b, deemed, self.t, True) if deemed.any() else np.zeros(self.N)
        unit = np.divide(price + deemed, q, out=np.zeros(self.N), where=q > 0)
        self._move(a, s, b, q, unit, self.t)
        self._shift_debt(a, s, b, loan, dep)
        self.cash[s] += cash
        self.cash[b] -= cash
        self.il[s, b] += due - cash
        self._set_rate(s, b, act)
        self._pay_tax(s, "corporate" if s == self.C else "cgt", t)
        self._pay_tax(b, "acquisition", acq)
        self._pay_tax(b, "gift", gtax, "gift")
        self._record("related_sale", s, b, a, ok, fraction=q, market_value=q * self.mv(a), tax_value=market,
                     price=price, debt=loan + dep, cash=cash, family_loan=due - cash, cgt=t, gift_tax=gtax,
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
        acq_s = self._acq_tax(b, 0 * va, qb * self.tv(b), self.mv(b), s == self.C)
        acq_o = self._acq_tax(a, 0 * va, qa * self.tv(a), self.mv(a), o == self.C)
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

    def _do_borrow(self, act: Action, i: int, mask):
        """보유 부동산을 담보로 한 금융기관 차입. LTV 한도를 넘으면 실행하지 않는다."""
        a = self.x[act.asset_id]
        room = self.units[a, i] * self.mv(a) * self.a.bridge_ltv - self.loan[a, i] - self.dep[a, i]
        ok = mask & (room >= act.amount)
        self.loan[a, i] += act.amount * ok
        self.cash[i] += act.amount * ok
        self._record("borrow", i, None, a, ok, debt=np.full(self.N, float(act.amount)), cash=np.full(self.N, float(act.amount)))
        return ok

    def _do_family_loan(self, act: Action, l: int, mask):
        b = self.e[act.target]
        if b == self.C:
            mask = mask & (self.corp_t <= self.t)
        amt = np.minimum(act.amount, np.maximum(self.cash[l] - self.a.cash_reserve, 0)) * mask
        self.cash[l] -= amt
        self.cash[b] += amt
        self.il[l, b] += amt
        self._set_rate(l, b, act)
        self._record("family_loan", l, b, None, amt > 0, market_value=amt, cash=amt, family_loan=amt)
        return amt > 0

    def _do_found_corp(self, act: Action, s: int, mask):
        mask = mask & (self.corp_t > self.t)
        for k, v in act.shares.items():
            mask = mask & self.alive[self.e[k]] & (self.cash[self.e[k]] >= v)
        total = sum(act.shares.values())
        for k, v in act.shares.items():
            i = self.e[k]
            self.cash[i] -= v * mask
            self.cash[self.C] += v * mask
            self.units[self.EQ, i] += v / total * mask
            self._record("contribution", i, self.C, self.EQ, mask, market_value=np.full(self.N, float(v)),
                         cash=np.full(self.N, float(v)), fraction=np.full(self.N, v / total))
        self.paid_in = self.paid_in + total * mask
        self.corp_t = np.where(mask, self.t, self.corp_t)
        self._spend(self.C, self.a.corp_setup_cost * mask)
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
        w = np.zeros((self.nm + 1, self.N))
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
        own = [self.units[a, d] * tv[a] for a in range(self.A)]
        debts = self.loan[:, d].sum(0) + self.dep[:, d].sum(0) + self.il[:, d].sum(0) + self.due[d, self.t + 1:].sum(0)
        net = (sum(own) + self.cash[d] + self.il[d].sum(0) - debts) * mask
        fin = (np.maximum(self.cash[d], 0) + sum(own[a] for a in range(self.EQ) if not self.re[a])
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
        r = tax.inheritance_tax(net_estate=net, prior_all=pa, prior_heirs=ph, prior_base=pb, prior_tax=pt,
                                spouse_alive=s_alive & mask, spouse_received=np.maximum(net, 0) * s_share,
                                spouse_legal=legal, spouse_prior_base=psb, n_children=self.alive[kids].sum(0) if kids else z,
                                minor_years=minor, n_elderly=elder, has_descendant=desc, fin_assets=fin, p=self.p)
        rr = self.p["rapid_reinheritance"]
        gone = np.floor(self.t - self.inh_t[d])
        rate = np.where(gone < rr["years"], np.clip(rr["first_year"] - rr["step"] * np.maximum(gone, 0), 0, 1), 0)
        part = np.minimum(np.divide(np.maximum(net, 0), self.inh_amt[d], out=np.zeros(self.N), where=self.inh_amt[d] > 0), 1)
        credit = np.minimum(self.inh_tax[d] * part * rate, r["tax"])
        itax = (r["tax"] - credit) * mask
        re_val = sum((own[a] for a in range(self.EQ) if self.re[a]), z) * mask
        acq = re_val * self.p["acquisition"]["inheritance"]

        cash, il_out, il_in, due = (self.cash[d] * mask, self.il[d] * mask, self.il[:, d] * mask, self.due[d] * mask)
        self.cash[d] -= cash
        self.il[d] -= il_out
        self.il[:, d] -= il_in
        self.due[d] -= due
        take = [(self.units[a, d] * mask, self.loan[a, d] * mask, self.dep[a, d] * mask) for a in range(self.A)]
        for h in range(self.nm):
            s = share[h] * mask
            if h == d or not s.any():
                continue
            for a in range(self.A):
                q, loan, dep = take[a]
                if q.any():
                    self._move(a, d, h, q * s, tv[a], self.t)
                self._shift_debt(a, d, h, loan * s, dep * s)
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
        for i in range(self.nm + 1):
            self.il[i, i] = 0
        if before:
            self._assert_invariant(before, "inheritance")

    # ── 유동성 ──────────────────────────────────────────────
    def _resolve(self):
        need0 = np.maximum(-self.cash, 0).sum(0)
        self.short |= need0 > 1e6
        self.short_y[self.t] = (need0 > 1e6).mean()
        self.gap = np.maximum(self.gap, need0)
        if not (need0 > 0).any():
            return
        order = [self.PF] + [a for a in range(self.PF) if self.kind[a] == AssetKind.FINANCIAL]
        estate = [a for a in range(self.PF) if self.kind[a] == AssetKind.COMMERCIAL]
        estate += [a for a in range(self.PF) if self.kind[a] == AssetKind.LAND]
        for e in range(self.nm + 1):
            for a in order:
                self._cover(a, e)
            if self.plan.bridge_loan:
                for a in estate:
                    need = np.maximum(-self.cash[e], 0)
                    room = self.units[a, e] * self.mv(a) * self.a.bridge_ltv - self.loan[a, e] - self.dep[a, e]
                    draw = np.minimum(need, np.maximum(room, 0))
                    self.loan[a, e] += draw
                    self.cash[e] += draw
            for a in estate:
                hit = self._cover(a, e)
                self.forced |= hit

    def _cover(self, a: int, e: int) -> np.ndarray:
        need = np.maximum(-self.cash[e], 0)
        mask = (need > 1) & (self.units[a, e] > 1e-12)
        if not mask.any():
            return mask
        q, loan, dep = self._slice(a, e, 1.0, mask)
        net, t, cost = self._external_sale(a, e, q, loan, dep, self.disc[a])
        f = np.where(mask & (net > 0), np.minimum(need / np.maximum(net, 1), 1), 0)
        self._apply_sale(a, e, q * f, loan * f, dep * f, net * f, t * f, cost * f)
        return f > 0

    # ── 실행 ────────────────────────────────────────────────
    def run(self, plan: Plan) -> Result:
        self._reset(plan)
        wealth = np.empty((self.T + 1, self.N))
        cash = np.empty(self.T + 1)
        for t in range(self.T + 1):
            self.t = t
            if t:
                self._flows()
            for k, act in enumerate(plan.actions):
                self._act(k, act)
            if t:
                for d in sorted(range(self.nm), key=lambda i: -self.age0[i]):
                    dead = self.alive[d] & (self.mk.death[d] <= t)
                    if dead.any():
                        self._inherit(d, dead)
            self._resolve()
            wealth[t] = self.consolidated()
            cash[t] = self.cash.sum(0).mean()
        ownership = {self.aids[a]: {self.ids[e]: float(self.units[a, e].mean()) for e in range(self.nm + 1)
                                    if self.units[a, e].mean() > 1e-4} for a in range(self.A) if a != self.PF}
        unresolved = np.maximum(-self.cash, 0).sum(0)
        repaid = float(self.repaid.mean() / self.sched.mean()) if self.sched.mean() > 1 else 1.0
        if self.a.settle_at_horizon:
            self._settle()
        return Result(plan, wealth, self.consolidated(), self.tax_n, self.tax_pv, self.tax_year, self.cost,
                      self.short, self.forced, self.gap, unresolved, repaid, self.short_y, cash, ownership, self.log)

    def _settle(self):
        """기간 말에 남은 세금을 확정한다. 생존자가 많다는 이유로 '보유'가 유리해 보이는 착시를 없앤다."""
        C = self.C
        live = self.corp_t <= self.t
        if live.any():
            gain = sum((np.maximum(self.units[a, C] * (self.mv(a) - self.basis[a, C]), 0)
                        for a in range(self.PF) if self.re[a]), np.zeros(self.N))
            extra = sum((np.maximum(self.units[a, C] * (self.mv(a) - self.basis[a, C]), 0)
                         for a in range(self.PF) if self.nbl[a]), np.zeros(self.N))
            ctax = tax.corporate_tax(gain, self.p) + extra * self.p["non_business_land"]["corporate_surcharge"] * 1.1
            self._pay_tax(C, "settle_corporate", ctax * live)
            profit = np.maximum(self._corp_nav(False) - self.paid_in, 0) * live
            for i in range(self.nm):
                self._pay_tax(i, "settle_corporate",
                              tax.financial_income_tax(profit * self.units[self.EQ, i],
                                                       np.full(self.N, float(self.fam.members[i].taxable_income)), self.p))
        order = [i for i in range(self.nm) if self.fam.generation(self.ids[i]) >= 1]
        for d in sorted(order, key=lambda i: -self.age0[i]):
            self._inherit(d, self.alive[d].copy(), "settle_")
