"""실제확률측도 P에서의 다중 자산 경로 생성.

장래 자산이전 전략의 기대성과는 P에서 평가한다. 토지나 비상장 가족법인에 유일한 위험중립측도가
있다고 가정하지 않으며, Q는 거래 가능한 자산의 검증용 함수(risk_neutral_paths)에만 쓴다.
"""
from __future__ import annotations

import numpy as np
from scipy import stats

from .model import PriceModel


def validate_correlation(c: np.ndarray, tol: float = 1e-8) -> np.ndarray:
    c = np.asarray(c, float)
    if c.ndim != 2 or c.shape[0] != c.shape[1]:
        raise ValueError("상관행렬은 정사각행렬이어야 한다")
    if not np.allclose(c, c.T, atol=1e-10) or not np.allclose(np.diag(c), 1):
        raise ValueError("상관행렬은 대칭이고 대각원소가 1이어야 한다")
    if np.linalg.eigvalsh(c).min() < -tol:
        raise ValueError("상관행렬이 양의 준정부호(PSD)가 아니다")
    return c


def cholesky_psd(c: np.ndarray) -> np.ndarray:
    """PSD(특이행렬 포함)에서도 LL' = C인 인수."""
    w, v = np.linalg.eigh(validate_correlation(c))
    return v * np.sqrt(np.clip(w, 0, None))


def correlated_normals(rng: np.random.Generator, steps: int, corr: np.ndarray, n: int,
                       t_dof: float | None = None) -> np.ndarray:
    """[steps, k, n] 표준정규 주변분포. t_dof가 있으면 의존구조만 Student-t copula."""
    k = corr.shape[0]
    half = (n + 1) // 2
    z = np.einsum("ij,sjn->sin", cholesky_psd(corr), rng.standard_normal((steps, k, half)))
    if t_dof:
        w = rng.chisquare(t_dof, (steps, 1, half)) / t_dof
        u = stats.t.cdf(z / np.sqrt(w), t_dof)
        z = stats.norm.ppf(np.clip(u, 1e-12, 1 - 1e-12))
    return np.concatenate([z, -z], axis=2)[:, :, :n]


def price_paths(models: list[PriceModel], z: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """초기값 1로 정규화한 가격지수 [k, steps+1, n]. mu는 모든 모형에서 연 기대성장률이다."""
    steps, k, n = z.shape
    half = (n + 1) // 2
    out = np.ones((k, steps + 1, n))
    for i, m in enumerate(models):
        e = rng.standard_normal(half)
        mu = np.log1p(m.mu) + m.mu_se * np.concatenate([e, -e])[:n]
        if m.kind == "mean_reverting":
            decay = np.exp(-m.kappa)
            sd = m.sigma * np.sqrt((1 - decay ** 2) / (2 * m.kappa)) if m.kappa > 0 else m.sigma
            x = np.zeros(n)
            for t in range(steps):
                x = x * decay + sd * z[t, i]
                var = (m.sigma ** 2 * (1 - np.exp(-2 * m.kappa * (t + 1))) / (2 * m.kappa)
                       if m.kappa > 0 else m.sigma ** 2 * (t + 1))
                out[i, t + 1] = np.exp(mu * (t + 1) + x - var / 2)
            continue
        drift = mu - m.sigma ** 2 / 2
        inc = drift + m.sigma * z[:, i]
        if m.kind == "jump" and m.jump_intensity > 0:
            comp = m.jump_intensity * (np.exp(m.jump_mean + m.jump_sd ** 2 / 2) - 1)
            cnt = rng.poisson(m.jump_intensity, (steps, n))
            inc = inc - comp + cnt * m.jump_mean + np.sqrt(cnt) * m.jump_sd * rng.standard_normal((steps, n))
        out[i, 1:] = np.exp(np.cumsum(inc, axis=0))
    return out


def ou_paths(x0: float, theta: float, kappa: float, sigma: float, z: np.ndarray) -> np.ndarray:
    """dX = kappa(theta - X)dt + sigma dW의 정확한 이산화. [steps+1, n]"""
    steps, n = z.shape
    d = np.exp(-kappa)
    sd = sigma * (np.sqrt((1 - d * d) / (2 * kappa)) if kappa > 0 else 1.0)
    x = np.empty((steps + 1, n))
    x[0] = x0
    for t in range(steps):
        x[t + 1] = theta + (x[t] - theta) * d + sd * z[t]
    return x


def risk_neutral_paths(s0: float, r: float, q: float, sigma: float, steps: int, dt: float, n: int,
                       rng: np.random.Generator) -> np.ndarray:
    """Q에서의 GBM. 배당을 재투자한 할인 누적이익 e^{-(r-q)t}S_t가 마팅게일이다."""
    z = rng.standard_normal((steps, n // 2))
    z = np.concatenate([z, -z], axis=1)
    x = np.cumsum((r - q - sigma ** 2 / 2) * dt + sigma * np.sqrt(dt) * z, axis=0)
    return s0 * np.exp(np.vstack([np.zeros((1, z.shape[1])), x]))


def martingale_test(m: np.ndarray, basis: np.ndarray | None = None) -> float:
    """E[M_t - M_s | F_s] = 0의 표본검정. F_s-가측 기저와의 직교성 중 최대 |z|를 반환."""
    worst = 0.0
    for t in range(1, m.shape[0]):
        inc = m[t] - m[t - 1]
        s = m[t - 1] if basis is None else basis[t - 1]
        for g in (np.ones_like(s), (s - s.mean()) / (s.std() + 1e-300)):
            v = inc * g
            if v.std() > 1e-14:
                worst = max(worst, abs(v.mean()) / (v.std() / np.sqrt(len(v))))
    return worst


def ito_integral(h: np.ndarray, dw: np.ndarray) -> np.ndarray:
    """I_T = sum H_{t_i}(W_{t_{i+1}} - W_{t_i}). h[i]는 dw[i] 이전 정보만 써야 한다(적응성)."""
    if h.shape != dw.shape:
        raise ValueError("피적분과정과 증분의 크기가 다르다")
    return (h * dw).sum(axis=0)
