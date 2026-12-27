"""고른 방법 하나를 훨씬 많은 미래로 다시 계산한다(최대 50만 경로).

경로를 묶음으로 나눠 메모리를 일정하게 쓰고, 유지 전략과 같은 난수를 쓴다. 기법은 시험 계산에서 실제로 오차를 줄인 것만 쓴다.
    대조변량: 이론 평균을 아는 가격지수와 회귀해 표본 우연을 뺀다
    QMC     : 뒤섞은 Sobol 점 + 주성분 순서. 오차는 독립으로 뒤섞은 묶음 사이의 차이로 잰다
    Bootstrap: 분위수와 CVaR처럼 공식으로 표준오차를 못 내는 값의 구간
"""
from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Callable, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .model import Family, Plan
from .optimize import expected_shortfall
from .rulebook import RuleBook
from .simulate import Market, Simulator, build_market
from .substance import check_plan

BATCH = 10_000
PILOT, REPS = 1024, 16
QMC_BATCH = 8192
KEEP = ("settled", "tax_pv", "shortfall", "forced_sale", "max_gap")


class PrecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    family: Family
    plan: Plan
    paths: int = Field(100_000, ge=2_000, le=500_000)
    seed: int = Field(20270101, ge=0, le=2**31 - 1)
    law_mode: Literal["current", "promulgated"] = "promulgated"


def controls(fam: Family, mk: Market) -> np.ndarray:
    """기대값이 0인 대조변량 [c, n]: 가격지수를 이론 평균으로 나눈 뒤 1을 뺀 값. OU 금리는 대칭 쌍에서 이미 상쇄돼 쓸모가 없다."""
    a, T = fam.assumptions, fam.assumptions.horizon
    out = []
    specs = [(x.price.mu, x.price.mu_se, x.development) for x in fam.assets] + [(a.portfolio_mu - a.portfolio_yield, 0.0, None)]
    for k, (mu, se, dev) in enumerate(specs):
        for t in sorted({max(1, T // 2), T}):
            mean = (1 + mu) ** t * np.exp((se * t) ** 2 / 2)
            if dev and 0 < dev.year - a.base_year <= t:
                mean *= 1 + dev.uplift * dev.probability
            x = mk.index[k, t] / mean - 1
            if x.std() > 1e-9:
                out.append(x)
    return np.array(out)


def pairs(x: np.ndarray) -> np.ndarray:
    h = x.shape[-1] // 2
    return (x[..., :h] + x[..., h:2 * h]) / 2


def regress(y: np.ndarray, c: np.ndarray) -> tuple[float, float, float]:
    """(보정한 평균, 표준오차, 분산을 몇 배 줄였는지). y와 c는 서로 독립인 관측(대칭 쌍 평균)."""
    n = len(y)
    raw = float(y.var(ddof=1))
    if not len(c) or raw <= 0 or n < 20 * (len(c) + 1):
        return float(y.mean()), float(np.sqrt(raw / n)), 1.0
    X = np.vstack([np.ones(n), c]).T
    b = np.linalg.lstsq(X, y, rcond=None)[0]
    e = y - X @ b
    v = float(e @ e / (n - X.shape[1]))
    return float(b[0]), float(np.sqrt(v / n)), raw / v if v > 0 else 1.0


class Runner:
    def __init__(self, req: PrecisionRequest, rb: RuleBook):
        self.fam, self.plan, self.rb, self.seed = req.family, req.plan, rb, req.seed
        self.hold = Plan(id="T-S01", name="현재 구조 유지·상속")
        self.same = not req.plan.actions and all(getattr(req.plan, k) == getattr(self.hold, k) for k in ("spouse_share", "installment", "bridge_loan", "in_kind"))

    def batch(self, tag: int, i: int, n: int, sobol: bool = False) -> dict:
        mk = build_market(self.fam, n, int(np.random.SeedSequence([self.seed, tag, i]).generate_state(1)[0]), sobol)
        out = {"controls": controls(self.fam, mk).astype(np.float32)}
        for name, p in (("hold", self.hold), ("plan", self.plan)):
            if name == "plan" and self.same:
                out[name] = out["hold"]
                continue
            r = Simulator(self.fam, mk, self.rb).run(p)
            out[name] = {k: np.array(getattr(r, k), float) for k in KEEP}
            out.setdefault("w0", float(r.wealth[0].mean()))
        return out


def _quality(x: np.ndarray, w0: float) -> np.ndarray:
    s = x[0]
    var, es = expected_shortfall(w0 - s)
    return np.array([*np.percentile(s, [5, 25, 50, 75, 95]), var, es])


def bootstrap(cols: np.ndarray, w0: float, groups: int | None, n: int = 200, seed: int = 3) -> np.ndarray:
    """cols[0]은 최종 순자산. 대칭 쌍(또는 QMC 묶음)을 통째로 다시 뽑는다."""
    rng = np.random.default_rng(seed)
    N = cols.shape[1]
    if groups:
        g = cols.reshape(len(cols), groups, -1)
        return np.array([_quality(g[:, rng.integers(0, groups, groups)].reshape(len(cols), -1), w0) for _ in range(n)])
    h = N // 2
    two = np.stack([cols[:, :h], cols[:, h:2 * h]], 2)
    return np.array([_quality(two[:, rng.integers(0, h, h)].reshape(len(cols), -1), w0) for _ in range(n)])


def pilot(run: Runner) -> dict:
    """같은 경로 수에서 기법별 오차를 잰다. 유지 전략의 최종 순자산과 두 전략의 차이를 본다."""
    mc = [run.batch(1, i, PILOT) for i in range(REPS)]
    qm = [run.batch(2, i, PILOT, True) for i in range(REPS)]
    pick = {"wealth": lambda b: b["plan"]["settled"], "difference": lambda b: b["plan"]["settled"] - b["hold"]["settled"], "tax": lambda b: b["plan"]["tax_pv"]}
    c = np.concatenate([pairs(b["controls"]) for b in mc], 1).astype(float)
    rows = {}
    for k, f in pick.items():
        if k == "difference" and run.same:
            continue
        y = np.concatenate([f(b) for b in mc])
        plain = float(y.var(ddof=1) / PILOT)                       # 난수만 썼을 때 한 묶음 평균의 분산
        yp = np.concatenate([pairs(f(b)) for b in mc])
        anti = float(yp.var(ddof=1) / (PILOT / 2))
        cv = anti / regress(yp, c)[2]
        q = float(np.var([f(b).mean() for b in qm], ddof=1))
        rows[k] = {"antithetic": plain / anti, "control": plain / cv, "qmc": plain / max(q, 1e-300)}
    return rows


def decompose(fam: Family, rb: RuleBook, seed: int, n: int = 4000) -> list[dict]:
    """불확실성의 출처. 하나씩 껐을 때 90% 구간이 얼마나 좁아지는지 본다. 합이 100%가 되지는 않는다."""
    A = fam.assumptions
    price = lambda **k: fam.model_copy(update={"assets": [a.model_copy(update={"price": a.price.model_copy(update=k)}) for a in fam.assets]})
    still = price(sigma=0.0, jump_intensity=0.0)
    still = still.model_copy(update={"assumptions": A.model_copy(update={"portfolio_sigma": 0.0})})
    mk0 = build_market(fam, n, seed)
    med = {m.id: int(np.median(mk0.death[i])) for i, m in enumerate(fam.members)}
    fixed = fam.model_copy(update={"assumptions": A.model_copy(update={"mortality": "fixed", "fixed_death_year": {k: max(1, v) for k, v in med.items() if v < 10_000}})})
    cases = [("모두 넣음", fam), ("가격의 오르내림", still), ("금리 변화", fam.model_copy(update={"assumptions": A.model_copy(update={"rate_sigma": 0.0})})), ("상속 시점", fixed)]
    if any(a.price.mu_se for a in fam.assets):
        cases.append(("상승률 추정 오차", price(mu_se=0.0)))
    if any(a.price.value_se for a in fam.assets):
        cases.append(("지금 가격의 평가 오차", price(value_se=0.0)))
    out = []
    for name, f in cases:
        r = Simulator(f, build_market(f, n, seed), rb).run(Plan(id="B", name="B"))
        lo, hi = np.percentile(r.settled, [5, 95])
        out.append({"source": name, "width": float(hi - lo), "removed": 0.0 if not out else float(1 - (hi - lo) / out[0]["width"])})
    return out


def refine(req: PrecisionRequest, progress: Callable[[str], None] = lambda s: None) -> dict:
    fam = req.family
    bad = [f.message for f in check_plan(fam, req.plan) if f.level == "reject"]
    if bad:
        raise ValueError(bad[0])
    rb = RuleBook(date(min(fam.assumptions.base_year - 1, date.today().year), 12, 27), req.law_mode)
    run, t0 = Runner(req, rb), time.time()
    progress("오차를 줄이는 기법 시험")
    gains = pilot(run)
    key = "wealth" if run.same else "difference"
    sobol = req.paths >= 16 * QMC_BATCH / 2 and gains[key]["qmc"] > 1.2 * gains[key]["control"]
    size = QMC_BATCH if sobol else min(BATCH, req.paths)
    count = max(8, round(req.paths / size)) if sobol else -(-req.paths // size)
    done = 0
    parts = []
    with ThreadPoolExecutor(max_workers=max(1, min(4, os.cpu_count() or 1))) as ex:
        for b in ex.map(lambda i: run.batch(3, i, size, sobol), range(count)):
            parts.append(b)
            done += size
            progress(f"미래 {done:,} / {count * size:,}가지 계산")
    n, w0 = size * count, parts[0]["w0"]
    ctl = None if sobol else np.concatenate([pairs(p["controls"]) for p in parts], 1).astype(float)

    def estimate(f) -> dict:
        ys = [f(p) for p in parts]
        if sobol:
            m = np.array([y.mean() for y in ys])
            v, se, gain = float(m.mean()), float(m.std(ddof=1) / np.sqrt(len(m))), None
        else:
            v, se, gain = regress(np.concatenate([pairs(y) for y in ys]), ctl)
        return {"mean": v, "se": se, "gain": gain}

    # 대칭 쌍이 앞절반/뒤절반에 오도록 묶음별로 다시 잇는다
    def column(who: str, k: str) -> np.ndarray:
        ys = [p[who][k] for p in parts]
        if sobol:
            return np.concatenate(ys)
        h = size // 2
        return np.concatenate([y[:h] for y in ys] + [y[h:2 * h] for y in ys])

    progress("분위수의 오차 계산")
    out = {}
    for who in ("hold", "plan"):
        s = column(who, "settled")
        q, bs = _quality(s[None], w0), bootstrap(s[None], w0, count if sobol else None)
        lo, hi = np.percentile(bs, [2.5, 97.5], axis=0)
        names = ("p5", "p25", "p50", "p75", "p95", "var95", "es95")
        tax, gap = column(who, "tax_pv"), column(who, "max_gap")
        out[who] = {"wealth": estimate(lambda p, w=who: p[w]["settled"]), "tax": estimate(lambda p, w=who: p[w]["tax_pv"]),
                    "quantiles": {k: {"value": float(q[i]), "lo": float(lo[i]), "hi": float(hi[i])} for i, k in enumerate(names)},
                    "tax_dist": {k: float(np.percentile(tax, v)) for k, v in (("p5", 5), ("p50", 50), ("p95", 95))},
                    "p_shortfall": float(column(who, "shortfall").mean()), "p_forced_sale": float(column(who, "forced_sale").mean()),
                    "max_gap": float(gap.mean()), "max_gap_p99": float(np.percentile(gap, 99)), "max_gap_worst": float(gap.max())}
    d = column("plan", "settled") - column("hold", "settled")
    conv = []
    if not run.same and not sobol:
        ys, h = np.concatenate([pairs(p["plan"]["settled"] - p["hold"]["settled"]) for p in parts]), size // 2
        for m in sorted({int(x) for x in np.geomspace(min(500, len(ys)), len(ys), 14)}):
            v, se, _ = regress(ys[:m], ctl[:, :m])
            conv.append({"paths": 2 * m, "mean": v, "lo": v - 1.96 * se, "hi": v + 1.96 * se})
    elif not run.same:
        m = np.array([(p["plan"]["settled"] - p["hold"]["settled"]).mean() for p in parts])
        for j in range(4, len(m) + 1):
            se = m[:j].std(ddof=1) / np.sqrt(j)
            conv.append({"paths": j * size, "mean": float(m[:j].mean()), "lo": float(m[:j].mean() - 2.5 * se), "hi": float(m[:j].mean() + 2.5 * se)})
    progress("불확실성의 출처 계산")
    return {"paths": n, "seed": req.seed, "method": "qmc" if sobol else "mc", "gains": gains, "seconds": round(time.time() - t0, 1), "same": run.same,
            "w0": w0, "hold": out["hold"], "plan": out["plan"], "difference": None if run.same else {
                "wealth": estimate(lambda p: p["plan"]["settled"] - p["hold"]["settled"]), "tax": estimate(lambda p: p["plan"]["tax_pv"] - p["hold"]["tax_pv"]),
                "p_better": float((d > 0).mean())},
            "convergence": conv, "sources": decompose(fam, rb, req.seed)}
