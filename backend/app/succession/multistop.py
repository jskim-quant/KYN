"""여러 번에 나눠 넘기는 시점 문제(Multiple Stopping).

자산을 M조각으로 나눠 해마다 몇 조각을 넘길지 정한다. 상태는 (연차, 가격, 최근 10년의 증여 이력, 남은 조각)이다.
    J_t(h, m, S) = min_j { 증여비용(h, j, S) + E_P[ 사망하면 상속비용, 아니면 J_{t+1}(h', m - j, S') ] }
증여세는 10년 합산, 상속세는 합산기간 안의 증여를 더한다. 과거 증여 당시의 가격은 상태에 넣을 수 없어
처음 가격과 지금 가격을 잇는 브라운 다리의 기대값으로 근사한다. 그래서 정책의 가치는 실제 가격 이력을 쓴 전진 모의실험으로 다시 잰다.
"""
from __future__ import annotations

from itertools import combinations_with_replacement

import numpy as np

from . import tax
from .mortality import annual_death_probability
from .rulebook import RuleBook
from .stopping import StoppingInput, _Costs

WINDOW = 10


class Tranches:
    def __init__(self, x: StoppingInput, rules: RuleBook, m: int = 4, grid: int = 81):
        self.x, self.M, self.T = x, m, x.horizon
        self.c = _Costs(x, rules)
        self.D = (1 + x.discount_rate) ** -np.arange(self.T + 1.0)
        q = annual_death_probability(x.donor_sex, x.donor_age, self.T)
        self.hazard = q / np.concatenate([[1.0], 1 - np.cumsum(q)])[:-1]
        self.drift = np.log1p(x.mu) - x.sigma ** 2 / 2
        back = self.c.P[0]["prior_gift_addback"]
        self.back = back["heir_years"] if x.donee_is_heir else back["non_heir_years"]
        self.s = x.asset_value * np.exp(np.linspace(-1, 1, grid) * 5 * x.sigma * np.sqrt(self.T) + .5 * self.drift * self.T)
        # 증여 이력: ages[a] = a년 전에 넘긴 조각 수
        self.states = [(h, r) for k in range(m + 1) for h in combinations_with_replacement(range(WINDOW), k) for r in range(m - k + 1)]
        self.index = {v: i for i, v in enumerate(self.states)}
        self.H = np.array([np.bincount(h, minlength=WINDOW) if h else np.zeros(WINDOW, int) for h, _ in self.states])
        self.R = np.array([r for _, r in self.states])

    def past(self, t: int, s: np.ndarray) -> np.ndarray:
        """a년 전 가격의 기대값 [age, grid]. 기준연도 이전은 없으므로 0."""
        out = np.zeros((WINDOW, len(s)))
        l0 = np.log(self.x.asset_value)
        for a in range(min(WINDOW - 1, t) + 1):
            u = t - a
            out[a] = np.exp(l0 + (u / t if t else 1) * (np.log(s) - l0) + (self.x.sigma ** 2 * u * a / t / 2 if t else 0))
        return out

    def deduction(self, t: int) -> float:
        x = self.x
        used = x.deduction_used if t < x.deduction_reset_year else 0
        return max(self.c.P[t]["gift_deduction"]["lineal_ascendant_adult"] - used, 0) if x.donee_resident else 0

    def gift(self, t: int, before, new):
        """이미 준 before에 new를 더 줄 때 늘어나는 증여세와 취득세."""
        p, d = self.c.P[t], self.deduction(t)
        extra = tax.estate_gift_tax(np.maximum(before + new - d, 0), p) - tax.estate_gift_tax(np.maximum(before - d, 0), p)
        sur = p["generation_skip"]["general"] if self.x.generation_gap >= 2 else 0
        return extra * (1 + sur) * (1 - p["filing_credit"]["rate"]) + new * p["acquisition"]["gift"]

    def death(self, t: int, held, prior):
        """남은 자산과 합산할 증여 때문에 늘어나는 상속세와 취득세."""
        c, b = self.c, float(self.x.other_estate)
        base = np.maximum(prior - self.deduction(t), 0)
        first = c.estate_tax(t, b + held, prior, base, tax.estate_gift_tax(base, c.P[t]))
        return np.maximum(first - c.estate_tax(t, b + held), 0) + c.death(t, held)

    def solve(self, once: bool = False) -> tuple[np.ndarray, list[np.ndarray]]:
        """(시작 상태의 비용 함수, 연차별 결정표 [state, grid]). once면 남은 것을 한꺼번에만 넘길 수 있다."""
        x, M, s, G = self.x, self.M, self.s, len(self.s)
        lg = np.log(s)
        xi, wi = np.polynomial.hermite_e.hermegauss(15)
        wi = wi / wi.sum()
        step = lg[:, None] + self.drift + x.sigma * xi
        pos = np.clip(np.interp(step, lg, np.arange(G)), 0, G - 1 - 1e-9)
        lo, f = pos.astype(int), pos - pos.astype(int)
        ev = lambda J: ((J[:, lo] * (1 - f) + J[:, lo + 1] * f) @ wi)

        def dead(t):
            """t년에 사망. 이력의 나이는 사망 시점 기준"""
            return self.D[t] * self.death(t, np.outer(self.R / M, s), self.H[:, :self.back] @ self.past(t, s)[:self.back] / M)

        # 결정 뒤 상태 -> 다음 해 결정 전 상태 (나이 한 살씩, 10년이 지나면 이력에서 빠짐)
        older = np.array([self.index[tuple(a + 1 for a in h if a + 1 < WINDOW), r] for h, r in self.states])
        policy: list[np.ndarray] = [None] * (self.T + 1)
        J = None
        for t in range(self.T, -1, -1):
            if t == self.T:
                cont = dead(t)
            else:
                D1 = dead(t + 1)[older]
                cont = self.hazard[t] * ev(D1) + (1 - self.hazard[t]) * ev(J[older])
            before = self.H[:, 1:] @ self.past(t, s)[1:] / M
            best, act = np.full((len(self.states), G), np.inf), np.zeros((len(self.states), G), np.int8)
            for j in range(M + 1):
                ok = np.array([0 not in h and r >= j and (not once or j in (0, r)) for h, r in self.states])
                i = np.flatnonzero(ok)
                if not len(i):
                    continue
                after = np.array([self.index[tuple([0] * j + list(self.states[k][0])), self.states[k][1] - j] for k in i])
                v = cont[after] + (self.D[t] * self.gift(t, before[i], np.broadcast_to(j / M * s, (len(i), G))) if j else 0)
                better = v < best[i] - 1e-6
                best[i] = np.where(better, v, best[i])
                act[i] = np.where(better, j, act[i])
            J, policy[t] = np.where(np.isfinite(best), best, 0), act
        return J[self.index[(), M]], policy

    def simulate(self, choose, S: np.ndarray, u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """정책을 실제 가격 이력으로 실행한다. choose(t, 이력[age, n], 남은 조각, 가격) -> 조각 수."""
        n = S.shape[1]
        ages, left = np.zeros((WINDOW, n), int), np.full(n, self.M)
        value, cost, given = np.zeros((WINDOW, n)), np.zeros(n), np.zeros((self.T + 1, n))
        live = np.ones(n, bool)
        for t in range(self.T + 1):
            j = np.where(live, np.minimum(choose(t, ages, left, S[t]), left), 0)
            new = j / self.M * S[t]
            cost += self.D[t] * np.where(j > 0, self.gift(t, value[1:].sum(0), new), 0)
            ages[0], value[0], left, given[t] = j, new, left - j, j / self.M
            if t == self.T:
                cost += np.where(live, self.D[t] * self.death(t, left / self.M * S[t], value[:self.back].sum(0)), 0)
                break
            ages, value = np.vstack([np.zeros((1, n), int), ages[:-1]]), np.vstack([np.zeros((1, n)), value[:-1]])
            die = live & (u[t] < self.hazard[t])
            cost += np.where(die, self.D[t + 1] * self.death(t + 1, left / self.M * S[t + 1], value[:self.back].sum(0)), 0)
            live &= ~die
        return cost, given

    def rule(self, policy):
        lg = np.log(self.s)
        w = (self.M + 1) ** np.arange(WINDOW)
        code = {int(self.H[i] @ w) * (self.M + 1) + int(self.R[i]): i for i in range(len(self.states))}
        keys = np.array(sorted(code))
        rank = np.array([code[k] for k in keys])

        def choose(t, ages, left, s):
            i = rank[np.searchsorted(keys, (w @ ages) * (self.M + 1) + left)]
            g = np.clip(np.rint(np.interp(np.log(s), lg, np.arange(len(lg)))), 0, len(lg) - 1).astype(int)
            return policy[t][i, g]
        return choose


def solve_split(x: StoppingInput, rules: RuleBook, m: int = 4, paths: int = 20_000, seed: int = 17) -> dict:
    g = Tranches(x, rules, m)
    J, many = g.solve()
    J1, single = g.solve(once=True)
    half = paths // 2
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((g.T, half))
    z = np.concatenate([z, -z], 1)
    S = x.asset_value * np.exp(np.vstack([np.zeros((1, 2 * half)), np.cumsum(g.drift + x.sigma * z, 0)]))
    u = rng.random((g.T, 2 * half))
    even = {t: k for t, k in ((0, m - m // 2), (10, m // 2)) if t <= g.T}
    runs = {"now": lambda t, a, l, s: np.full_like(l, m if t == 0 else 0), "never": lambda t, a, l, s: np.zeros_like(l),
            "decade": lambda t, a, l, s: np.full_like(l, even.get(t, 0)), "once": g.rule(single), "split": g.rule(many)}
    out, given = {}, None
    for k, f in runs.items():
        c, v = g.simulate(f, S, u)
        pair = (c[:half] + c[half:]) / 2
        out[k] = {"cost": float(c.mean()), "se": float(pair.std(ddof=1) / np.sqrt(half))}
        if k == "split":
            given = v
    # 가격이 처음 전망대로 갈 때 따르는 길과, 그 길에서 가격이 달라졌을 때의 결정
    lg, ages, left, plan = np.log(g.s), np.zeros((WINDOW, 1), int), np.array([m]), []
    choose = g.rule(many)
    for t in range(g.T + 1):
        mid = x.asset_value * (1 + x.mu) ** t
        opts = [{"ratio": float(k), "share": float(choose(t, ages, left, np.array([mid * k]))[0] / m)} for k in (.7, .85, 1.0, 1.15, 1.3)]
        j = choose(t, ages, left, np.array([mid]))
        plan.append({"year": x.base_year + t, "price": float(mid / x.asset_value), "share": float(j[0] / m), "left": float((left - j)[0] / m), "if_price": opts,
                     "mean_share": float(given[t].mean()), "probability": float((given[t] > 0).mean())})
        ages[0], left = j, left - j
        ages = np.vstack([np.zeros((1, 1), int), ages[:-1]])
    at = lambda f: float(np.interp(np.log(x.asset_value), lg, f))
    return {"tranches": m, "states": len(g.states), "dp": {"split": at(J), "once": at(J1)}, "policies": out, "plan": plan,
            "limits": ["조각은 처음 자산을 똑같이 나눈 것이다", "과거 증여 때의 가격은 지금 가격에서 되짚은 기대값으로 근사해 정책을 세우고, 비용은 실제 가격으로 다시 계산한다"]}
