"""수리계획으로 증여 배분을 푸는 모듈. 결과는 후보일 뿐이고, 채택은 항상 전체 시뮬레이터가 정한다.

문제: 맨 윗세대 부부가 가진 자산을 누구에게, 언제(0·10·20년), 얼마나 증여할지와 담보대출을 얼마나 받을지 정한다.
      x[증여자·자산·받는 사람·시점] >= 0 는 처음 보유분 대비 비율이다. 가격·사망 경로를 알기 전에 정하고(비예견성),
      세금은 경로마다 따로 매긴다(시나리오 트리의 표본평균 근사).
누진세와 배우자공제는 과세표준의 볼록 조각선형 함수라 LP로 정확히 옮겨진다.
단순화: 증여세를 낸 돈이 줄어든 효과, 투자수익, 연부연납, 세대생략 외의 할증, 양도세는 넣지 않는다. 그래서 여기서의 최적이
전체 문제의 최적은 아니다.
"""
from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
from scipy import sparse
from scipy.optimize import Bounds, LinearConstraint, milp

from .model import Action, AssetKind, Family, Plan
from .rulebook import RuleBook
from .simulate import Market

EOK = 1e8
MIN_LOT = 1e8          # MIP에서 증여 한 건의 최소 크기
MAX_TRADES = 4
GROSS_UP = 1.35         # 증여자가 세금을 대신 낼 때 늘어나는 세금의 여유분


@dataclass
class Gift:
    donor: str
    holding: int
    donee: str
    year: int


class Program:
    """변수 번호와 제약을 모아 HiGHS로 넘긴다. 금액 단위는 억원."""

    def __init__(self):
        self.c: list[float] = []
        self.ub: list[float] = []
        self.int: list[int] = []
        self.r, self.k, self.v, self.lo, self.hi = [], [], [], [], []
        self.rows = 0

    def var(self, cost=0.0, ub=np.inf, integer=False) -> int:
        self.c.append(cost)
        self.ub.append(ub)
        self.int.append(int(integer))
        return len(self.c) - 1

    def add(self, terms: dict[int, float], lo=-np.inf, hi=np.inf):
        for i, x in terms.items():
            if x:
                self.r.append(self.rows)
                self.k.append(i)
                self.v.append(x)
        self.lo.append(lo)
        self.hi.append(hi)
        self.rows += 1

    def solve(self, cost: np.ndarray | None = None, limit: float = 10.0):
        A = sparse.csr_array((self.v, (self.r, self.k)), shape=(self.rows, len(self.c)))
        return milp(np.array(self.c) if cost is None else cost, constraints=LinearConstraint(A, self.lo, self.hi), integrality=np.array(self.int),
                    bounds=Bounds(0, np.array(self.ub)), options={"time_limit": limit, "mip_rel_gap": 1e-4})


def _merge(*parts: tuple[dict[int, float], float]) -> dict[int, float]:
    out: dict[int, float] = {}
    for terms, w in parts:
        for i, x in terms.items():
            out[i] = out.get(i, 0.0) + w * x
    return out


class GiftModel:
    def __init__(self, fam: Family, rules: RuleBook, mk: Market, donors: list[str], scenarios: int = 32, seed: int = 0):
        self.fam, self.mk = fam, mk
        a = fam.assumptions
        self.T, self.y0 = a.horizon, a.base_year
        from datetime import date
        self.P = [rules.params(date(a.base_year + t, 12, 31)) for t in range(self.T + 1)]
        self.donors = donors
        self.years = [y for y in (0, 10, 20) if y < self.T]
        self.hold = [(x, h) for x in fam.assets for h in x.holdings
                     if h.owner_id in donors and x.is_real_estate and not x.no_transfer and not x.lived_in]
        self.gifts = [Gift(h.owner_id, k, m.id, y) for k, (x, h) in enumerate(self.hold) for m in fam.members for y in self.years
                      if fam.relation(h.owner_id, m.id)[0] == "lineal_ascendant" and (x.recipients is None or m.id in x.recipients)]
        self.S = np.random.default_rng(seed).choice(mk.n, min(scenarios, mk.n), replace=False)
        self.pos = {m.id: i for i, m in enumerate(fam.members)}
        self.ax = {x.id: i for i, x in enumerate(fam.assets)}
        self.other = {d: self._other(d) for d in donors}
        self.debt = {d: sum(h.loan + h.deposit for x in fam.assets for h in x.holdings if h.owner_id == d) / EOK for d in donors}

        self.cash, self.surplus = {}, {}
        for m in (m for m in fam.members if m.id in donors):
            net = sum((x.annual_rent - x.annual_expense - (x.annual_holding_tax or 0)) * h.share - h.loan * x.loan_rate
                      for x in fam.assets for h in x.holdings if h.owner_id == m.id)
            self.cash[m.id] = .9 * (m.cash - a.cash_reserve) / EOK
            self.surplus[m.id] = (m.net_income - m.living_expense + net) / EOK

    def _other(self, d: str) -> float:
        m = next(x for x in self.fam.members if x.id == d)
        fixed = {id(h) for _, h in self.hold}
        nav = self.fam.corp_nav()
        v = m.cash + sum((x.tax_value or x.market_value) * h.share for x in self.fam.assets for h in x.holdings if h.owner_id == d and id(h) not in fixed)
        v += sum(nav[c.id] * h.share for c in self.fam.corporations for h in c.shareholders if h.owner_id == d)
        v += sum(l.principal * ((l.lender_id == d) - (l.borrower_id == d)) for l in self.fam.family_loans)
        return v / EOK

    def value(self, k: int, s: int, t: int, taxable=True) -> float:
        x, h = self.hold[k]
        v = (x.tax_value or x.market_value) if taxable else x.market_value
        return v * h.share / EOK * self.mk.index[self.ax[x.id], t, s]

    def _tax(self, p: Program, base: dict[int, float], minus: float, t: int, cost: float) -> int:
        """u >= 누진세(base - minus). 목적함수나 재원 제약이 u를 끌어내리므로 등호가 된다."""
        b = self.P[t]["inh_gift_brackets"]
        u, cut = p.var(cost), 0.0
        for i, (lo, r) in enumerate(zip(b["lower"], b["rate"])):
            cut += (lo / EOK) * (r - (b["rate"][i - 1] if i else 0))
            p.add(_merge(({u: 1.0}, 1.0), (base, -r)), lo=-r * minus - cut)
        return u

    def build(self, mips: bool = False, shock: float = 0.0, early: bool = False) -> tuple[Program, np.ndarray, list[int]]:
        """shock: 부동산 연 상승률에 더하는 값. early: 사망이 이른 절반의 경로만 쓴다."""
        p, fam, a = Program(), self.fam, self.fam.assumptions
        x = [p.var(ub=1.0) for _ in self.gifts]
        S = self.S
        if early:
            first = np.min([self.mk.death[self.pos[d], S] for d in self.donors], axis=0)
            S = S[np.argsort(first, kind="stable")[: max(4, len(S) // 2)]]
        w = 1 / len(S)
        for k in range(len(self.hold)):
            p.add({x[i]: 1.0 for i, g in enumerate(self.gifts) if g.holding == k}, hi=1.0)
        grow = lambda t: (1 + shock) ** t
        disc = lambda t: (1 + a.discount_rate) ** -t
        borrow = {}
        for k, (asset, h) in enumerate(self.hold):
            room = asset.market_value * h.share * a.bridge_ltv / EOK - (h.loan + h.deposit) / EOK
            if room > .3:
                years = np.minimum(self.mk.death[self.pos[h.owner_id], S], self.T)
                carry = float(np.mean([sum(disc(t) for t in range(1, int(y) + 1)) for y in years])) * asset.loan_rate
                b = borrow[k] = p.var(cost=carry, ub=room)
                full = room / 1.0
                p.add(_merge(({b: 1.0}, 1.0), ({x[i]: full for i, g in enumerate(self.gifts) if g.holding == k and g.year == 0}, 1.0)), hi=full)
        kin = {(g.donor, g.donee): fam.relation(g.donor, g.donee)[1] for g in self.gifts}
        used = {m.id: sum(q.amount for q in fam.prior_gifts if q.donee_id == m.id and q.donor_id in self.donors and self.y0 - q.year < 10) for m in fam.members}
        for si, s in enumerate(S):
            died = {d: int(min(self.mk.death[self.pos[d], s], self.T)) for d in self.donors}
            pay = {(d, y): {} for d in self.donors for y in self.years}
            back: dict[str, dict[int, float]] = {d: {} for d in self.donors}
            for donee in {g.donee for g in self.gifts}:
                gap = max(kin[g.donor, g.donee] for g in self.gifts if g.donee == donee)
                window = 10 if gap == 1 else 5
                for y in self.years:
                    act = [(i, g) for i, g in enumerate(self.gifts) if g.donee == donee and g.year == y and died[g.donor] > y]
                    if not act:
                        continue
                    base = {x[i]: self.value(g.holding, s, y) * grow(y) for i, g in act}
                    ded = self.P[y]["gift_deduction"]["lineal_ascendant_adult"]
                    resident = next(m.tax_residency == "KR" for m in fam.members if m.id == donee)
                    left = max(ded - (used[donee] if y == 0 else 0), 0) / EOK if resident else 0.0
                    # 합산기간 안에 사망하면 증여세는 상속세에서 공제되므로 할증만 비용으로 남는다
                    kept = np.mean([died[g.donor] - y >= window for _, g in act])
                    sur = self.P[y]["generation_skip"]["general"] if gap >= 2 else 0.0
                    credit = 1 - self.P[y]["filing_credit"]["rate"]
                    u = self._tax(p, base, left, y, w * disc(y) * credit * (kept + sur))
                    acq = self.P[y]["acquisition"]["gift"]
                    for i, c in base.items():
                        p.c[i] += w * disc(y) * acq * c
                    givers = {g.donor for _, g in act}
                    part = {d: p.var() for d in givers}  # 부부가 함께 준 증여의 세금을 누가 낼지
                    p.add(_merge(({v: 1.0 for v in part.values()}, 1.0), ({u: 1.0}, -1.0)), lo=0, hi=0)
                    for d in givers:
                        mine = {x[i]: base[x[i]] for i, g in act if g.donor == d}
                        pay[d, y] = _merge((pay[d, y], 1.0), ({part[d]: credit * (1 + sur)}, 1.0), (mine, acq))
                    for i, g in act:
                        if died[g.donor] - y < window:
                            back[g.donor] = _merge((back[g.donor], 1.0), ({x[i]: base[x[i]]}, 1.0))
            # 그때까지 낸 증여세·취득세는 현금, 모은 소득, 대출 안에서 나와야 한다. 세금까지 대신 내주면 그 돈도 증여라 여유를 둔다
            # 대출은 거래 뒤 5년 이자까지 갚을 수 있어야 한다. 사람마다 자기 돈으로 낸다
            for d in self.donors:
                spent: dict[int, float] = {}
                debt = {b: 1 - self.hold[k][0].loan_rate * 6 for k, b in borrow.items() if self.hold[k][1].owner_id == d}
                for y in self.years:
                    if pay[d, y]:
                        spent = _merge((spent, 1.0), (pay[d, y], GROSS_UP))
                        room = self.cash[d] + (y + (5 if self.surplus[d] < 0 else 0)) * self.surplus[d] * (.7 if self.surplus[d] > 0 else 1)
                        p.add(_merge((spent, 1.0), (debt, -1.0)), hi=max(room, 0.0))
            order = sorted(self.donors, key=lambda d: died[d])
            carried: dict[int, float] = {}
            fixed = 0.0
            for j, d in enumerate(order):
                t = died[d]
                rest = {x[i]: -self.value(g.holding, s, t) * grow(t) for i, g in enumerate(self.gifts) if g.donor == d and g.year < t}
                gross = sum(self.value(k, s, t) * grow(t) for k, (_, h) in enumerate(self.hold) if h.owner_id == d)
                debt = {borrow[k]: -1.0 for k, (_, h) in enumerate(self.hold) if h.owner_id == d and k in borrow}
                E = _merge((rest, 1.0), (debt, 1.0), (carried, 1.0))
                e0 = gross + self.other[d] - self.debt[d] + fixed
                q = self.P[t]["inheritance_deduction"]
                partner = next(m.spouse_id for m in fam.members if m.id == d)
                alive = partner in self.donors and j == 0 and died[partner] > t
                net = _merge((E, 1.0), (back[d], 1.0))
                cost, acq = w * disc(t) * (1 - self.P[t]["filing_credit"]["rate"]), self.P[t]["acquisition"]["inheritance"]
                lump, share = q["lump_sum"] / EOK, 0.0
                if alive:
                    n = sum(d in m.parent_ids for m in fam.members)
                    share = 1.5 / (1.5 + n)
                    # base = max(E - 5억 - 30억, (1 - 법정몫)E - 5억): 볼록하므로 두 줄로 나타낸다
                    z = p.var()
                    p.add(_merge(({z: 1.0}, 1.0), (net, -1.0)), lo=e0 - lump - q["spouse_max"] / EOK)
                    p.add(_merge(({z: 1.0}, 1.0), (net, -1.0), (E, share)), lo=e0 * (1 - share) - lump)
                    self._tax(p, {z: 1.0}, 0.0, t, cost)
                    carried, fixed = {i: v * share for i, v in E.items()}, e0 * share
                else:
                    self._tax(p, net, lump - e0, t, cost)
                for i, g in enumerate(self.gifts):
                    if g.donor == d and g.year < t:
                        p.c[x[i]] -= w * disc(t) * acq * self.value(g.holding, s, t) * grow(t)
        if mips:
            ys = []
            for i, g in enumerate(self.gifts):
                v0 = self.value(g.holding, 0, 0)
                y = p.var(ub=1, integer=True)
                p.add({x[i]: 1.0, y: -1.0}, hi=0)
                p.add({x[i]: 1.0, y: -min(1.0, MIN_LOT / EOK / v0)}, lo=0)
                ys.append(y)
            p.add({y: 1.0 for y in ys}, hi=MAX_TRADES)
        return p, np.array(x), [borrow.get(k, -1) for k in range(len(self.hold))]

    def plan(self, sol: np.ndarray, x: np.ndarray, borrow: list[int], pid: str, base: dict) -> Plan:
        acts, left = [], {k: 1.0 for k in range(len(self.hold))}
        for k, b in enumerate(borrow):
            if b >= 0 and sol[b] > .1:
                acts.append(Action(kind="borrow", year=0, source=self.hold[k][1].owner_id, asset_id=self.hold[k][0].id, amount=int(sol[b] * 1.02 * EOK)))
        for i, g in sorted(enumerate(self.gifts), key=lambda z: z[1].year):
            v = float(sol[x[i]])
            if v * self.value(g.holding, 0, 0) < .5:
                continue
            acts.append(Action(kind="gift_asset", year=g.year, source=g.donor, target=g.donee, asset_id=self.hold[g.holding][0].id,
                               fraction=round(min(1.0, v / max(left[g.holding], 1e-9)), 4), assume_debt=True, donor_pays_tax=True))
            left[g.holding] -= v
        return Plan(id=pid, name=pid, actions=acts, **base)


def solve_all(fam: Family, rules: RuleBook, mk: Market, donors: list[str], base: dict) -> list[dict]:
    """확률 LP, 거래 수를 제한한 MIP, 가정 5개에서 후회를 줄이는 강건 최적화. 각 결과의 계획과 증명된 간격을 돌려준다."""
    g = GiftModel(fam, rules, mk, donors)
    if not g.gifts:
        return []
    out = []

    def pack(kind, r, x, b, t, **k):
        if r.x is not None:
            out.append({"method": kind, "plan": g.plan(r.x, x, b, f"M-{kind}", base), "objective": float(r.fun) * EOK, "seconds": round(time.time() - t, 2),
                        "gap": float(getattr(r, "mip_gap", 0) or 0), "variables": len(r.x), **k})

    t = time.time()
    p, x, b = g.build()
    r = p.solve()
    pack("LP", r, x, b, t, constraints=p.rows)
    t = time.time()
    p, x, b = g.build(mips=True)
    r = p.solve(limit=8)
    pack("MIP", r, x, b, t, constraints=p.rows, binaries=int(sum(p.int)))
    t = time.time()
    r, x, b, extra = robust(g)
    pack("ROBUST", r, x, b, t, **extra)
    return out


CASES = [("기본", 0.0, False), ("부동산 연 3%p 덜 오름", -.03, False), ("부동산 연 3%p 더 오름", .03, False), ("상속이 이름", 0.0, True), ("상속이 이르고 가격도 오름", .03, True)]


def robust(g: GiftModel):
    """min_x max_u [비용_u(x) - 최선_u]. 어느 가정이 맞더라도 뒤늦은 후회가 가장 작은 배분."""
    built = [g.build(shock=s, early=e) for _, s, e in CASES]
    best = [float(p.solve().fun) for p, _, _ in built]
    m = Program()
    nx, nb = len(built[0][1]), len(built[0][2])
    theta = m.var(cost=1.0)
    shared = [m.var(ub=1.0) for _ in range(nx)]
    loans = [m.var(ub=built[0][0].ub[b]) if b >= 0 else -1 for b in built[0][2]]
    for (p, x, bs), v in zip(built, best):
        to = {}
        for i in range(len(p.c)):
            if i < nx:
                to[i] = shared[i]
            elif i in bs:
                to[i] = loans[bs.index(i)]
            else:
                to[i] = m.var(ub=p.ub[i])
        for r, k, c in zip(p.r, p.k, p.v):
            m.r.append(m.rows + r)
            m.k.append(to[k])
            m.v.append(c)
        m.lo += p.lo
        m.hi += p.hi
        m.rows += p.rows
        # 상수항은 두 비용에서 같으므로 차이에서 사라진다
        m.add(_merge(({theta: 1.0}, 1.0), ({to[i]: c for i, c in enumerate(p.c) if c}, -1.0)), lo=-v)
    r = m.solve()
    return r, np.array(shared), loans, {"constraints": m.rows, "regret": float(r.fun) * EOK if r.x is not None else None, "cases": [n for n, _, _ in CASES]}


# ── Bayesian optimization ───────────────────────────────────

def matern(a: np.ndarray, b: np.ndarray, ell: float) -> np.ndarray:
    d = np.sqrt(np.maximum(((a[:, None] - b[None]) ** 2).sum(2), 0)) * np.sqrt(5) / ell
    return (1 + d + d * d / 3) * np.exp(-d)


def bayes(f, dim: int, x0: np.ndarray, budget: int = 40, seed: int = 5) -> tuple[np.ndarray, float, int]:
    """[0,1]^dim에서 f를 최대화한다. Gaussian process(Matern 5/2)와 기대개선(EI). f가 None이면 실행할 수 없는 점이다."""
    from scipy.stats import norm, qmc
    rng = np.random.default_rng(seed)
    start = np.vstack([x0[None], np.clip(x0 + rng.normal(0, .12, (4, dim)), 0, 1), qmc.Sobol(dim, seed=seed).random(4)])
    X, Y = [], []
    ask = lambda x: (X.append(x), Y.append(f(x)))
    for x in start:
        ask(x)
    while len(X) < budget:
        ok = [y for y in Y if y is not None]
        if not ok:
            break
        lo, hi = min(ok), max(ok)
        y = np.array([v if v is not None else lo - .1 * (hi - lo + 1e-9) for v in Y])
        m, s = y.mean(), y.std() + 1e-12
        z, A = (y - m) / s, np.array(X)
        fit = []
        for ell in (.15, .3, .6, 1.2):
            K = matern(A, A, ell) + 1e-4 * np.eye(len(A))
            L = np.linalg.cholesky(K)
            al = np.linalg.solve(L.T, np.linalg.solve(L, z))
            fit.append((-.5 * z @ al - np.log(np.diag(L)).sum(), ell, L, al))
        _, ell, L, al = max(fit, key=lambda q: q[0])
        top = A[int(np.argmax(z))]
        C = np.clip(np.vstack([rng.random((800, dim)), top + rng.normal(0, .08, (600, dim)), top + rng.normal(0, .02, (200, dim))]), 0, 1)
        k = matern(C, A, ell)
        mu, v = k @ al, np.linalg.solve(L, k.T)
        sd = np.sqrt(np.maximum(1 - (v ** 2).sum(0), 1e-12))
        u = (mu - z.max() - .01) / sd
        ask(C[int(np.argmax(sd * (u * norm.cdf(u) + norm.pdf(u))))])
    good = [i for i, y in enumerate(Y) if y is not None]
    if not good:
        return x0, -np.inf, len(X)
    i = max(good, key=lambda j: Y[j])
    return X[i], Y[i], len(X)
