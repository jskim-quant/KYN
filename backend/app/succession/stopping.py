"""최적 이전 시점: 유한기간 Optimal Stopping.

한 자산을 한 사람에게 한 번 증여하는 문제다. 상태는 (연차, 자산가격, 증여자 생존)이고 비용은 세금의 현재가치다.
    J_t(S) = min{ 증여비용 g_t(S),  E_P[ 사망 시 상속비용 또는 J_{t+1} | S_t = S ] }
동적계획법(Gauss-Hermite 구적)으로 풀고, 회귀 기반 LSMC로 독립 검산한다.
여러 자산·반복 증여는 이 모듈이 아니라 optimize.py의 조합 탐색이 다룬다.
"""
from __future__ import annotations

from datetime import date

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from . import tax
from .mortality import annual_death_probability
from .rulebook import RuleBook


class StoppingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_value: int = Field(gt=0)
    other_estate: int = Field(ge=0, description="이 자산을 뺀 증여자의 순재산")
    mu: float = Field(.05, ge=-.3, le=.3)
    sigma: float = Field(.10, gt=0, le=1)
    donor_sex: str = Field(pattern="^[MF]$")
    donor_age: int = Field(ge=30, le=105)
    donee_is_heir: bool = True
    generation_gap: int = Field(1, ge=1, le=3)
    donee_resident: bool = True
    spouse_alive: bool = True
    spouse_outlives_years: int = Field(8, ge=0, le=40, description="배우자가 더 사는 기간 (2차 상속 시점)")
    n_children: int = Field(1, ge=0, le=10)
    deduction_used: int = Field(0, ge=0, description="이미 쓴 직계존속 공제액")
    deduction_reset_year: int = Field(0, ge=0, le=20, description="공제가 다시 생기는 연차")
    horizon: int = Field(15, ge=2, le=30)
    discount_rate: float = Field(.03, ge=0, le=.2)
    base_year: int = 2027


def lsmc(payoff: np.ndarray, state: np.ndarray, discount: float, degree: int = 4) -> tuple[float, np.ndarray]:
    """max 문제의 Longstaff-Schwartz. payoff[t,n], state[t,n]. 회귀에는 F_t 정보만 쓴다."""
    T = payoff.shape[0] - 1
    cash, when = payoff[T].copy(), np.full(payoff.shape[1], T)
    for t in range(T - 1, -1, -1):
        cash = cash * discount
        if t == 0:
            stop = np.full(payoff.shape[1], payoff[0].mean() > cash.mean())
        else:
            itm = payoff[t] > 0
            stop = np.zeros(payoff.shape[1], bool)
            if itm.sum() > degree * 10:
                x = state[t, itm]
                b = np.vander((x - x.mean()) / (x.std() + 1e-12), degree + 1)
                cont = b @ np.linalg.lstsq(b, cash[itm], rcond=None)[0]
                stop[itm] = payoff[t, itm] > cont
        cash, when = np.where(stop, payoff[t], cash), np.where(stop, t, when)
    return float(cash.mean()), when


class _Costs:
    def __init__(self, x: StoppingInput, rules: RuleBook):
        self.x = x
        self.P = [rules.params(date(x.base_year + t, 12, 31)) for t in range(x.horizon + 1)]
        self.legal = 1.5 / (1.5 + x.n_children) if x.spouse_alive else 0.0

    def estate_tax(self, t: int, net, gift=0.0, base=0.0, calc=0.0, second=False):
        x = self.x
        spouse, legal = (False, 0.0) if second else (x.spouse_alive, self.legal)
        net = np.asarray(net, float)
        z = np.zeros_like(net)
        r = tax.inheritance_tax(
            net_estate=net, prior_all=z + gift, prior_heirs=z + (gift if x.donee_is_heir else 0), prior_base=z + base,
            prior_tax=z + calc, spouse_alive=z + spouse > 0, spouse_received=net * legal,
            spouse_legal=z + legal, spouse_prior_base=z, n_children=z + x.n_children, minor_years=z, n_elderly=z,
            has_descendant=z + x.n_children > 0, fin_assets=z, p=self.P[t])
        return r["tax"]

    def gift(self, t: int, s):
        """(증여세 본세 산출, 과세표준, 할증·신고공제 반영 증여세 + 취득세)"""
        x, p = self.x, self.P[t]
        g = p["gift_deduction"]
        left = g["lineal_ascendant_adult"] - (x.deduction_used if t < x.deduction_reset_year else 0)
        ded = np.minimum(s, max(left, 0) if x.donee_resident else 0)
        base = s - ded
        calc = tax.estate_gift_tax(base, p)
        sur = p["generation_skip"]["general"] if x.generation_gap >= 2 else 0
        return calc, base, calc * (1 + sur) * (1 - p["filing_credit"]["rate"]) + s * p["acquisition"]["gift"]

    def death(self, t: int, s):
        """보유 중 사망했을 때 이 자산 때문에 늘어나는 상속세 + 상속 취득세."""
        x, b = self.x, float(self.x.other_estate)
        first = self.estate_tax(t, b + s) - self.estate_tax(t, b) + s * self.P[t]["acquisition"]["inheritance"]
        if not x.spouse_alive:
            return first
        # 배우자가 받은 몫은 배우자 사망 때 배우자공제 없이 다시 과세된다
        k, w = x.spouse_outlives_years, self.legal
        grown = s * w * (1 + x.mu) ** k
        second = (self.estate_tax(t, b * w + grown, second=True) - self.estate_tax(t, b * w, second=True)
                  + grown * self.P[t]["acquisition"]["inheritance"])
        return first + second * (1 + x.discount_rate) ** -k


def solve(x: StoppingInput, rules: RuleBook, paths: int = 20_000, seed: int = 7) -> dict:
    c, T = _Costs(x, rules), x.horizon
    D = (1 + x.discount_rate) ** -np.arange(T + 1.0)
    q = annual_death_probability(x.donor_sex, x.donor_age, T)
    alive = np.concatenate([[1.0], 1 - np.cumsum(q)])
    hazard = q / alive[:-1]
    drift = np.log1p(x.mu) - x.sigma ** 2 / 2
    look = rules.params(date(x.base_year, 12, 31))["prior_gift_addback"]
    window = look["heir_years"] if x.donee_is_heir else look["non_heir_years"]
    b = float(x.other_estate)

    def gift_cost(t, s):
        """지금 증여하는 비용 + 합산기간 내 사망 시 추가 상속세의 기대값."""
        calc, base, now = c.gift(t, s)
        total = D[t] * now
        for u in range(t + 1, min(t + window, T + 1)):
            extra = np.maximum(c.estate_tax(u, np.full_like(s, b), s, base, calc) - c.estate_tax(u, np.full_like(s, b)), 0)
            total = total + D[u] * q[u - 1] / alive[t] * extra
        return total

    grid = x.asset_value * np.exp(np.linspace(-1, 1, 241) * 5 * x.sigma * np.sqrt(T)
                                  + 0.5 * drift * T)
    lg = np.log(grid)
    xi, wi = np.polynomial.hermite_e.hermegauss(21)
    wi = wi / wi.sum()
    step = lg[:, None] + drift + x.sigma * xi
    ev = lambda f: (np.interp(step, lg, f)) @ wi

    J = D[T] * c.death(T, grid)
    J = np.minimum(J, gift_cost(T, grid))
    never = D[T] * c.death(T, grid)
    stop = [J < D[T] * c.death(T, grid)]
    for t in range(T - 1, -1, -1):
        dead = D[t + 1] * c.death(t + 1, grid)
        wait = hazard[t] * ev(dead) + (1 - hazard[t]) * ev(J)
        never = hazard[t] * ev(dead) + (1 - hazard[t]) * ev(never)
        g = gift_cost(t, grid)
        stop.insert(0, g <= wait)
        J = np.minimum(g, wait)
    s0 = np.array([float(x.asset_value)])
    at = lambda f: float(np.interp(np.log(x.asset_value), lg, f))
    now_cost = float(gift_cost(0, s0)[0])

    # 정책을 새 경로에서 전진 실행: 가격 경로를 미리 보지 않는다
    rng = np.random.default_rng(seed)
    half = paths // 2
    z = rng.standard_normal((T, half))
    z = np.concatenate([z, -z], 1)
    S = x.asset_value * np.exp(np.vstack([np.zeros((1, 2 * half)), np.cumsum(drift + x.sigma * z, 0)]))
    u = rng.random((T, 2 * half))
    cost, when = np.zeros(2 * half), np.full(2 * half, -1)
    live = np.ones(2 * half, bool)
    for t in range(T + 1):
        go = live & (np.interp(np.log(S[t]), lg, stop[t].astype(float)) > .5)
        if go.any():
            cost[go], when[go] = gift_cost(t, S[t, go]), t
        live &= ~go
        if t == T:
            cost[live] = D[T] * c.death(T, S[T, live])
            break
        die = live & (u[t] < hazard[t])
        if die.any():
            cost[die] = D[t + 1] * c.death(t + 1, S[t + 1, die])
        live &= ~die

    # LSMC 독립 검산: 사망위험을 조건부 기대값으로 적분한 비용의 부호를 바꿔 max 문제로 푼다
    val = -D[T] * np.minimum(c.death(T, S[T]), gift_cost(T, S[T]) / D[T])
    for t in range(T - 1, -1, -1):
        y = hazard[t] * -D[t + 1] * c.death(t + 1, S[t + 1]) + (1 - hazard[t]) * val
        g = -gift_cost(t, S[t])
        if t == 0:
            val = np.maximum(g, y.mean())
        else:
            r = np.log(S[t])
            B = np.vander((r - r.mean()) / r.std(), 6)
            fit = B @ np.linalg.lstsq(B, y, rcond=None)[0]
            val = np.where(g >= fit, g, y)

    ratio = grid / x.asset_value
    rule = []
    for t in range(T + 1):
        spread = 2.6 * x.sigma * np.sqrt(max(t, 1))
        centre = drift * t
        view = np.abs(np.log(ratio) - centre) <= spread
        idx = np.flatnonzero(stop[t] & view)
        lo, hi = (float(ratio[idx[0]]), float(ratio[idx[-1]])) if len(idx) else (None, None)
        share = float(np.mean(when == t))
        full = len(idx) == view.sum()
        rule.append({"t": t, "year": x.base_year + t, "gift_if_ratio_from": lo, "gift_if_ratio_to": hi,
                     "always": bool(full), "never": len(idx) == 0, "exercise_probability": share})
    se = float(((cost[:half] + cost[half:]) / 2).std(ddof=1) / np.sqrt(half))
    return {
        "cost_gift_now": now_cost, "cost_never_gift": at(never), "cost_optimal": at(J),
        "saving_vs_now": max(now_cost - at(J), 0.0), "saving_vs_never": max(at(never) - at(J), 0.0),
        "gift_now_is_optimal": bool(np.interp(np.log(x.asset_value), lg, stop[0].astype(float)) > .5),
        "policy_simulation": {"mean": float(cost.mean()), "se": se},
        "lsmc_check": float(-val.mean()), "p_gift_exercised": float((when >= 0).mean()),
        "expected_year": float(x.base_year + when[when >= 0].mean()) if (when >= 0).any() else None, "rule": rule,
        "limits": ["한 자산을 한 번에 증여하는 문제만 푼다", "수증자 이후 세대의 세금과 납세 재원은 고려하지 않는다",
                   "배우자는 증여자보다 정해진 기간만큼 더 산다고 가정한다"],
    }
