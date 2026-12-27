"""공표 통계나 사용자가 붙여 넣은 실거래 자료로 가격·금리 모형을 추정하고, 과거에 써 봤을 때 맞았는지 확인한다.

지가지수는 감정평가를 섞은 지수라 실제보다 매끈하다. AR(1) 평활을 걷어낸 변동성(Geltner)을 함께 낸다.
표본이 수십 개뿐인 연 자료이므로 기대상승률의 추정오차를 반드시 함께 돌려준다.
"""
from __future__ import annotations

import csv
import io
import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml
from scipy import optimize, stats

MIN_YEARS = 8
START = 10  # 전진 검증에서 처음 추정에 쓰는 연수


@lru_cache
def series() -> dict:
    return yaml.safe_load((Path(__file__).parent / "data/kr_series.yaml").read_text(encoding="utf-8"))


def log_returns(key: str) -> tuple[list[int], np.ndarray]:
    s = series()[key]
    ys = sorted(s["values"])
    v = np.array([s["values"][y] for y in ys], float)
    if s["type"] == "percent":
        return ys, np.log1p(v / 100)
    if s["type"] == "rate":
        raise ValueError("금리는 가격이 아니라 rate_fit으로 추정한다")
    return ys[1:], np.diff(np.log(v))


# ── 붙여 넣은 자료 ──────────────────────────────────────────

def _num(x: str) -> float | None:
    x = re.sub(r"[,\s\"원%]", "", x)
    try:
        return float(x)
    except ValueError:
        return None


def parse(text: str) -> dict:
    """'연도, 지수' 두 열, 또는 국토교통부 실거래가 표(계약년월·거래금액·면적 열)를 읽는다. 개별 거래는 저장하지 않는다."""
    delim = "\t" if text.count("\t") > text.count(",") else ","
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        raise ValueError("붙여 넣은 자료가 없다")
    head = next((i for i, r in enumerate(rows[:40]) if any("거래금액" in c for c in r)), None)
    if head is not None:
        h = rows[head]
        find = lambda *w: next((i for x in w for i, c in enumerate(h) if x in c), None)
        ym, amt, area = find("계약년월", "계약일", "거래일"), find("거래금액"), find("계약면적", "대지면적", "전용면적", "거래면적", "면적")
        if ym is None or area is None:
            raise ValueError("실거래 표에서 계약년월과 면적 열을 찾지 못했다")
        by: dict[int, list[float]] = {}
        used = 0
        for r in rows[head + 1:]:
            if len(r) <= max(ym, amt, area):
                continue
            y, a, m = re.match(r"(19|20)\d\d", r[ym]), _num(r[amt]), _num(r[area])
            if y and a and m and a > 0 and m > 0:
                by.setdefault(int(y.group()), []).append(a / m)
                used += 1
        thin = sorted(y for y, v in by.items() if len(v) < 5)
        by = {y: v for y, v in by.items() if len(v) >= 5}
        years = sorted(by)
        level = [float(np.median(by[y])) for y in years]
        spread = float(np.sqrt(np.mean([np.var(np.log(by[y]), ddof=1) for y in years]))) if years else None
        info = {"kind": "transactions", "rows": used, "dropped_years": thin, "within_year_sd": spread}
    else:
        pts = {}
        for r in rows:
            y, v = re.match(r"^(19|20)\d\d", r[0]), _num(r[1]) if len(r) > 1 else None
            if y and v is not None:
                pts[int(y.group())] = v
        years = sorted(pts)
        level = [pts[y] for y in years]
        info = {"kind": "index", "rows": len(years), "dropped_years": [], "within_year_sd": None}
    if len(years) < MIN_YEARS:
        raise ValueError(f"쓸 수 있는 자료가 {len(years)}년뿐이다. 최소 {MIN_YEARS}년이 필요하다")
    if min(level) <= 0:
        raise ValueError("지수나 가격은 0보다 커야 한다. 변동률이 아니라 지수를 넣어야 한다")
    gaps = np.diff(years)
    if gaps.max() > 1:
        raise ValueError(f"중간에 빠진 해가 있다: {[y for y in range(years[0], years[-1]) if y not in years]}")
    return {**info, "years": years, "level": level}


# ── 추정 ────────────────────────────────────────────────────

def block_bootstrap(r: np.ndarray, stat, n: int = 2000, seed: int = 11, block: int | None = None) -> np.ndarray:
    """원형 블록 부트스트랩. 해마다 이어지는 움직임(자기상관)을 깨지 않고 다시 뽑는다."""
    T = len(r)
    b = block or max(2, round(T ** (1 / 3)))
    rng = np.random.default_rng(seed)
    start = rng.integers(0, T, (n, -(-T // b)))
    idx = ((start[:, :, None] + np.arange(b)) % T).reshape(n, -1)[:, :T]
    return np.array([stat(x) for x in r[idx]])


def smoothing(r: np.ndarray) -> float:
    """1차 자기상관. 음수는 평활이 아니므로 0으로 둔다."""
    x = r - r.mean()
    return float(np.clip((x[1:] @ x[:-1]) / (x @ x), 0, .8))


def unsmoothed_sd(r: np.ndarray, phi: float) -> float:
    """r_t = phi r_{t-1} + (1-phi) r*_t 이면 sd(r*) = sd(r) sqrt((1+phi)/(1-phi)). 첫해 자료를 버리지 않는다."""
    return float(r.std(ddof=1) * np.sqrt((1 + phi) / (1 - phi)))


def _trend_ar(r: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """추세 주위 평균회귀 회귀식의 (계수, 잔차). r은 [n] 또는 [표본, n]."""
    r = np.atleast_2d(r)
    n = r.shape[1]
    x = np.concatenate([np.zeros((len(r), 1)), np.cumsum(r, 1)[:, :-1]], 1)
    X = np.stack([np.ones_like(r), np.broadcast_to(np.arange(n), r.shape), x], 2)
    b = np.linalg.solve(np.einsum("sni,snj->sij", X, X), np.einsum("sni,sn->si", X, r)[..., None])[..., 0]
    return b, r - np.einsum("sni,si->sn", X, b)


def reversion_p(r: np.ndarray, n: int = 2000, seed: int = 12) -> float:
    """평균회귀가 없는데도 이만큼 뚜렷하게 보일 확률. 짧은 자료에서는 우연히 평균회귀처럼 보이기 쉬워 모의실험으로 구한다."""
    gain = lambda x, e: np.log(np.atleast_2d(x).var(1) / (e ** 2).mean(1))
    z = np.random.default_rng(seed).standard_normal((n, len(r)))
    return float((gain(z, _trend_ar(z)[1]) >= gain(r, _trend_ar(r)[1])[0]).mean())


def _aicc(ll: float, k: int, n: int) -> float:
    return 2 * k - 2 * ll + (2 * k * (k + 1) / (n - k - 1) if n > k + 1 else np.inf)


def _jump_nll(p: np.ndarray, r: np.ndarray) -> float:
    m, s, lam, jm, js = p[0], np.exp(p[1]), np.exp(p[2]), p[3], np.exp(p[4])
    k = np.arange(7)
    w = stats.poisson.pmf(k, lam)
    d = stats.norm.pdf(r[:, None], m + k * jm, np.sqrt(s * s + k * js * js))
    return -float(np.log(np.maximum(d @ w, 1e-300)).sum())


def models(r: np.ndarray) -> list[dict]:
    """같은 수익률 자료의 가능도로 세 모형을 비교한다. AICc가 낮을수록 낫다."""
    n = len(r)
    m, s = r.mean(), r.std()
    out = [{"kind": "gbm", "ll": float(stats.norm.logpdf(r, m, s).sum()), "k": 2, "params": {"sigma": float(s)}}]
    b, e = (v[0] for v in _trend_ar(r))
    p = reversion_p(r)
    if -1 < b[2] < 0 and p < .05:
        kap = -np.log1p(b[2])
        sig = e.std() * np.sqrt(2 * kap / (1 - np.exp(-2 * kap)))
        out.append({"kind": "mean_reverting", "ll": float(stats.norm.logpdf(e, 0, e.std()).sum()), "k": 4, "params": {"sigma": float(sig), "kappa": float(kap)}, "p_value": p})
    best = None
    for lam in (.05, .15, .4):
        for jm in (-2 * s, 2 * s):
            f = optimize.minimize(_jump_nll, [np.median(r), np.log(s * .6), np.log(lam), jm, np.log(s)], args=(r,), method="L-BFGS-B",
                                  bounds=[(m - 5 * s, m + 5 * s), (np.log(s * .1), np.log(2 * s)), (np.log(1 / (2 * n)), 0), (-10 * s, 10 * s), (np.log(s * .3), np.log(5 * s))])
            best = f if best is None or f.fun < best.fun else best
    p = best.x
    out.append({"kind": "jump", "ll": -float(best.fun), "k": 5, "params": {"sigma": float(np.exp(p[1])), "jump_intensity": float(np.exp(p[2])), "jump_mean": float(p[3]), "jump_sd": float(np.exp(p[4]))}})
    for q in out:
        q["aicc"] = _aicc(q["ll"], q["k"], n)
    return sorted(out, key=lambda q: q["aicc"])


def walk_forward(r: np.ndarray, start: int = START, level: float = .9) -> dict | None:
    """그해까지의 자료만으로 다음 해를 예측하고 실제와 비교한다. 구간은 모수 불확실성을 넣은 t 예측분포다."""
    if len(r) < start + 5:
        return None
    rows = []
    for t in range(start, len(r)):
        h = r[:t]
        phi = smoothing(h)
        mid = h.mean() + phi * (h[-1] - h.mean())
        sd = np.sqrt(((h[1:] - h.mean() - phi * (h[:-1] - h.mean())) ** 2).sum() / max(t - 3, 1))
        s = sd * np.sqrt(1 + 1 / t)
        q = stats.t.ppf((1 + level) / 2, t - 2)
        flat = np.sqrt((h ** 2).mean())
        rows.append((mid, mid - q * s, mid + q * s, r[t], stats.t.logpdf((r[t] - mid) / s, t - 2) - np.log(s), stats.norm.logpdf(r[t], 0, flat)))
    a = np.array(rows)
    hit = (a[:, 3] >= a[:, 1]) & (a[:, 3] <= a[:, 2])
    n = len(a)
    return {"n": n, "coverage": float(hit.mean()), "target": level, "rows": np.expm1(a[:, :4]).round(5).tolist(),
            "p_value": float(stats.binomtest(int(hit.sum()), n, level).pvalue),
            "mae": float(np.abs(a[:, 3] - a[:, 0]).mean()), "mae_flat": float(np.abs(a[:, 3]).mean()),
            "log_score_gain": float((a[:, 4] - a[:, 5]).mean())}


def fit(years: list[int], r: np.ndarray) -> dict:
    """years는 r의 각 수익률이 끝나는 해."""
    phi = smoothing(r)
    raw, sigma = float(r.std(ddof=1)), unsmoothed_sd(r, phi)
    boot = block_bootstrap(r, np.mean)
    # 평활을 걷어낸 변동성은 평균의 표준오차에도 반영한다. 블록 부트스트랩과 비교해 큰 쪽
    se = max(float(boot.std(ddof=1)), sigma / np.sqrt(len(r)))
    vol = block_bootstrap(r, lambda x: x.std(ddof=1)) * sigma / raw if raw > 0 else np.zeros(1)
    ms = models(r)
    return {"years": [years[0], years[-1]], "n": len(r), "mu": float(np.expm1(r.mean() + sigma ** 2 / 2)), "mu_se": round(float(se), 5),
            "mu_ci": np.expm1(np.percentile(boot, [2.5, 97.5]) + sigma ** 2 / 2).tolist(),
            "sigma_raw": raw, "sigma": sigma, "sigma_ci": np.percentile(vol, [2.5, 97.5]).tolist(), "smoothing": phi,
            "models": ms, "best_model": ms[0]["kind"], "clear_winner": bool(len(ms) > 1 and ms[1]["aicc"] - ms[0]["aicc"] > 2),
            "history": [{"year": y, "change": float(np.expm1(v))} for y, v in zip(years, r)], "backtest": walk_forward(r)}


def fit_series(key: str) -> dict:
    s = series()[key]
    ys, r = log_returns(key)
    return {"source": {k: s[k] for k in ("name", "source", "url", "note")}, **fit(ys, r)}


def fit_text(text: str) -> dict:
    p = parse(text)
    r = np.diff(np.log(p["level"]))
    return {"source": {"name": "붙여 넣은 실거래 자료" if p["kind"] == "transactions" else "붙여 넣은 지수", "source": "사용자 입력", "url": None,
                       "note": f"거래 {p['rows']}건을 해마다 ㎡당 중앙값으로 묶었다. 거래된 물건의 구성이 바뀐 영향은 걷어내지 못한다" if p["kind"] == "transactions" else None},
            "dropped_years": p["dropped_years"], "within_year_sd": p["within_year_sd"], **fit(p["years"][1:], r)}


# ── 금리와 거시 요인 ────────────────────────────────────────

def rate_fit() -> dict:
    """연말 기준금리로 Vasicek과 CIR을 최대가능도로 맞춘다."""
    v = series()["base_rate"]["values"]
    ys = sorted(v)
    x = np.array([v[y] for y in ys]) / 100
    a, b = x[:-1], x[1:]

    def vas(p):
        k, th, s = np.exp(p[0]), p[1], np.exp(p[2])
        d = np.exp(-k)
        return -stats.norm.logpdf(b, th + (a - th) * d, s * np.sqrt((1 - d * d) / (2 * k))).sum()

    def cir(p):
        k, th, s = np.exp(p[0]), np.exp(p[1]), np.exp(p[2])
        c = 2 * k / (s * s * (1 - np.exp(-k)))
        ll = np.log(2 * c) + stats.ncx2.logpdf(2 * c * b, 4 * k * th / (s * s), 2 * c * a * np.exp(-k))
        return -float(np.where(np.isfinite(ll), ll, -1e3).sum())

    bd = [(np.log(.02), np.log(3)), (.002, .08), (np.log(.001), np.log(.1))]
    o = optimize.minimize(vas, [np.log(.3), .025, np.log(.01)], bounds=bd)
    c = optimize.minimize(cir, [np.log(.3), np.log(.025), np.log(.06)], method="Nelder-Mead", options={"maxiter": 4000, "xatol": 1e-6, "fatol": 1e-8})
    n = len(a)
    ok, oth, os_ = np.exp(o.x[0]), o.x[1], np.exp(o.x[2])
    ck, cth, cs = np.exp(c.x)
    return {"source": {k: series()["base_rate"][k] for k in ("name", "source", "url", "note")}, "n": n, "now": float(x[-1]), "last_year": ys[-1],
            "ou": {"kappa": float(ok), "theta": float(oth), "sigma": float(os_), "aicc": _aicc(-float(o.fun), 3, n)},
            "cir": {"kappa": float(ck), "theta": float(cth), "sigma": float(cs), "aicc": _aicc(-float(c.fun), 3, n), "feller": bool(2 * ck * cth > cs * cs)}}


def macro_fit() -> dict:
    """땅값·주가·금리 변화의 상관. 겹치는 해만 쓰고 부트스트랩으로 범위를 낸다."""
    ly, lr = log_returns("land")
    ky, kr = log_returns("kospi")
    v = series()["base_rate"]["values"]
    dr = {y: v[y] - v[y - 1] for y in v if y - 1 in v}
    years = sorted(set(ly) & set(ky) & set(dr))
    L, K = dict(zip(ly, lr)), dict(zip(ky, kr))
    X = np.array([[L[y], K[y], dr[y]] for y in years])
    c = np.corrcoef(X.T)
    idx = np.random.default_rng(5).integers(0, len(X), (2000, len(X)))
    bs = np.array([np.corrcoef(X[i].T) for i in idx])
    lo, hi = np.percentile(bs, [2.5, 97.5], axis=0)
    pack = lambda m: {"land_stock": float(m[0, 1]), "land_rate": float(m[0, 2]), "stock_rate": float(m[1, 2])}
    return {"years": [years[0], years[-1]], "n": len(years), "corr": pack(c), "lo": pack(lo), "hi": pack(hi)}
