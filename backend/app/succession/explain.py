"""확률 모형과 최적화 과정을 화면에 보여 주기 위한 요약. 실제 계산에 쓴 표본과 기록만 정리하고 새로 가정하지 않는다."""
from __future__ import annotations

import numpy as np

from .model import Family

SAMPLES = 24
BINS = 28


def _fan(x: np.ndarray) -> dict:
    """x는 [t, n]"""
    q = np.percentile(x, [5, 50, 95], axis=1)
    return {"p5": q[0].tolist(), "p50": q[1].tolist(), "p95": q[2].tolist(), "samples": x[:, :SAMPLES].T.round(4).tolist()}


def wealth_bins(results: list) -> np.ndarray:
    lo = min(float(np.percentile(r.settled, .5)) for r in results)
    hi = max(float(np.percentile(r.settled, 99.5)) for r in results)
    return np.linspace(lo, hi if hi > lo else lo + 1, BINS + 1)


def histogram(settled: np.ndarray, bins: np.ndarray) -> list[float]:
    """양 끝을 벗어난 경로는 끝 칸에 넣어 확률의 합이 1이 되게 한다."""
    return (np.histogram(np.clip(settled, bins[0], bins[-1]), bins)[0] / len(settled)).tolist()


def convergence(a: np.ndarray, b: np.ndarray) -> list[dict]:
    """경로 수를 늘려 갈 때 (전략 - 유지) 평균과 95% 신뢰구간. 대조변수 쌍 평균을 한 관측값으로 센다."""
    d, half = a - b, len(a) // 2
    pair = (d[:half] + d[half:2 * half]) / 2
    out = []
    for n in sorted({int(x) for x in np.geomspace(25, half, 14)} if half > 25 else {half}):
        x = pair[:n]
        se = float(x.std(ddof=1) / np.sqrt(n)) if n > 1 else 0.0
        out.append({"paths": 2 * n, "mean": float(x.mean()), "lo": float(x.mean() - 1.96 * se), "hi": float(x.mean() + 1.96 * se)})
    return out


def market_view(fam: Family, mk, corr: np.ndarray) -> dict:
    a = fam.assumptions
    models = [(x.id, x.name, x.market_value, x.price.model_dump(), x.development.model_dump() if x.development else None) for x in fam.assets]
    models.append(("PF", "투자포트폴리오", 1, {"kind": "gbm", "mu": a.portfolio_mu - a.portfolio_yield, "sigma": a.portfolio_sigma, "mu_se": 0}, None))
    alive = lambda i: [float((mk.death[i] > t).mean()) for t in range(a.horizon + 1)]
    return {
        "years": [a.base_year + t for t in range(a.horizon + 1)],
        "assets": [{"id": i, "name": n, "value": v, "params": p, "development": d, **_fan(mk.index[k])} for k, (i, n, v, p, d) in enumerate(models)],
        "rate": {"kappa": a.rate_kappa, "sigma": a.rate_sigma, "kind": a.rate_model, "now": a.rate_now, "mean": a.rate_mean, **_fan(mk.rate)},
        "correlation": np.round(corr, 3).tolist(), "t_dof": a.t_dof, "macro": a.macro.model_dump() if a.macro else None,
        "survival": [{"id": m.id, "name": m.name, "p": alive(i)} for i, m in enumerate(fam.members)],
        "mortality": a.mortality,
    }
