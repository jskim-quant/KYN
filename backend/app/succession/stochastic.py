"""실제확률측도 P에서의 다중 자산 경로 생성.

장래 자산이전 전략의 기대성과는 P에서 평가한다. 토지나 비상장 가족법인에 유일한 위험중립측도가
있다고 가정하지 않으며, Q는 거래 가능한 자산의 검증용 함수(risk_neutral_paths)에만 쓴다.
"""
from __future__ import annotations

import numpy as np
from scipy import stats
from scipy.stats import qmc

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


def pca_rotation(steps: int) -> np.ndarray:
    """브라운 경로의 분산을 큰 것부터 담는 직교 회전. QMC의 앞쪽 차원이 경로의 큰 모양을 정하게 한다."""
    _, _, vt = np.linalg.svd(np.tril(np.ones((steps, steps))))
    return vt.T


def sobol_normals(steps: int, k: int, extra: int, n: int, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """뒤섞은 Sobol 점 -> ([steps, k, n] 독립 정규, [extra, n] 균등). 점의 앞 차원을 extra(사망 등)와 큰 주성분에 쓴다."""
    u = qmc.Sobol(extra + steps * k, scramble=True, seed=seed).random(n)
    u = np.clip(u, 1e-12, 1 - 1e-12).T
    g = stats.norm.ppf(u[extra:]).reshape(steps, k, n)
    return np.einsum("ts,skn->tkn", pca_rotation(steps), g), u[:extra]


def correlated_normals(rng: np.random.Generator, steps: int, corr: np.ndarray, n: int,
                       t_dof: float | None = None, base: np.ndarray | None = None) -> np.ndarray:
    """[steps, k, n] 표준정규 주변분포. t_dof가 있으면 의존구조만 Student-t copula."""
    k = corr.shape[0]
    if base is not None:
        z = np.einsum("ij,sjn->sin", cholesky_psd(corr), base)
        return _t_copula(z, rng, t_dof) if t_dof else z
    half = (n + 1) // 2
    z = np.einsum("ij,sjn->sin", cholesky_psd(corr), rng.standard_normal((steps, k, half)))
    if t_dof:
        z = _t_copula(z, rng, t_dof)
    return np.concatenate([z, -z], axis=2)[:, :, :n]


def _t_copula(z: np.ndarray, rng: np.random.Generator, dof: float) -> np.ndarray:
    w = rng.chisquare(dof, (z.shape[0], 1, z.shape[2])) / dof
    return stats.norm.ppf(np.clip(stats.t.cdf(z / np.sqrt(w), dof), 1e-12, 1 - 1e-12))


def price_paths(models: list[PriceModel], z: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """초기값 1로 정규화한 가격지수 [k, steps+1, n]. mu는 모든 모형에서 연 기대성장률이다."""
    steps, k, n = z.shape
    half = (n + 1) // 2
    out = np.ones((k, steps + 1, n))
    for i, m in enumerate(models):
        e = rng.standard_normal(half)  # 추정오차가 0이어도 뽑아 다른 난수의 순서를 지킨다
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


def cir_paths(x0: float, theta: float, kappa: float, sigma: float, z: np.ndarray) -> np.ndarray:
    """dX = kappa(theta - X)dt + sigma sqrt(X) dW. 정확한 조건부 평균·분산에 맞춘 Andersen QE. [steps+1, n], 항상 0 이상.

    한 해에 난수 하나만 쓰고 z에 대해 단조이므로 가격과의 상관이 유지된다.
    """
    steps, n = z.shape
    d = np.exp(-kappa)
    x = np.empty((steps + 1, n))
    x[0] = x0
    for t in range(steps):
        m = theta + (x[t] - theta) * d
        v = sigma ** 2 * ((x[t] * d * (1 - d) + theta * (1 - d) ** 2 / 2) / kappa if kappa > 0 else x[t])
        psi = v / np.maximum(m, 1e-300) ** 2
        c = 2 / np.maximum(psi, 1e-12)
        b2 = np.maximum(c - 1 + np.sqrt(c) * np.sqrt(np.maximum(c - 1, 0)), 0)
        quad = m / (1 + b2) * (np.sqrt(b2) + z[t]) ** 2
        p = np.clip((psi - 1) / (psi + 1), 0, 1 - 1e-12)
        u = stats.norm.cdf(z[t])
        tail = np.where(u <= p, 0.0, np.log((1 - p) / np.maximum(1 - u, 1e-300)) * m / (1 - p))
        x[t + 1] = np.where(psi <= 1.5, quad, tail)
    return x


def factor_correlation(groups: list[str], macro) -> np.ndarray:
    """자산 i의 충격 = sqrt(몫) * 요인 + sqrt(1 - 몫) * 고유 충격. 마지막 줄은 금리 요인 자체다."""
    F = np.array([[1, macro.land_stock, macro.land_rate], [macro.land_stock, 1, macro.stock_rate], [macro.land_rate, macro.stock_rate, 1]])
    B = np.zeros((len(groups) + 1, 3))
    for i, g in enumerate(groups):
        B[i, 0 if g == "re" else 1] = np.sqrt(macro.land_share if g == "re" else macro.stock_share)
    B[-1, 2] = 1
    c = B @ F @ B.T
    np.fill_diagonal(c, 1)
    return validate_correlation(c)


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
