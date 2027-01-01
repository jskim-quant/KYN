"""사망 시점 모형.

국가데이터처 2025년 생명표의 연령별 원자료에 접근하지 못해, 공표된 60세·80세 기대여명에
Gompertz 사망력 lambda(x) = a*exp(b*x)를 맞춘 근사를 쓴다. 65세 기대여명은 검증용으로 남겨 둔다.
개인의 사망 시점을 예측하는 모형이 아니다.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy.integrate import quad
from scipy.optimize import brentq

SOURCE = {"name": "국가데이터처 2025년 생명표 (2026-12-09 공표)",
          "url": "https://mods.go.kr/boardDownload.es?bid=208&list_no=448236&seq=4",
          "method": "60세·80세 기대여명에 맞춘 Gompertz 근사"}
LIFE_EXPECTANCY = {"M": {60: 24.0, 65: 19.8, 80: 8.8}, "F": {60: 28.6, 65: 23.9, 80: 11.0}}


def survival(a: float, b: float, x: float, t):
    return np.exp(-a / b * np.exp(b * x) * np.expm1(b * np.asarray(t, float)))


def expectancy(a: float, b: float, x: float) -> float:
    return quad(lambda t: float(survival(a, b, x, t)), 0, 120 - x, limit=200)[0]


@lru_cache
def gompertz(sex: str) -> tuple[float, float]:
    e = LIFE_EXPECTANCY[sex]

    def a_for(b: float) -> float:
        return np.exp(brentq(lambda la: expectancy(np.exp(la), b, 60) - e[60], -25, -3))

    b = brentq(lambda v: expectancy(a_for(v), v, 80) - e[80], 0.04, 0.25)
    return float(a_for(b)), float(b)


def death_times(sex: str, age: float, exp1: np.ndarray, multiplier: float = 1.0) -> np.ndarray:
    """tau = inf{t : 누적위험(t) >= E}, E ~ Exp(1)."""
    a, b = gompertz(sex)
    return np.log1p(exp1 / multiplier * b / (a * np.exp(b * age))) / b


def annual_death_probability(sex: str, age: float, years: int, multiplier: float = 1.0) -> np.ndarray:
    """기준 시점 생존 조건에서 각 연차에 사망할 확률."""
    a, b = gompertz(sex)
    s = survival(a, b, age, np.arange(years + 1)) ** multiplier
    return s[:-1] - s[1:]
