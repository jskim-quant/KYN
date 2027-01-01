"""시도별 가격·공실 추정. 공표 통계가 있으면 쓰고, 없으면 보수적인 상수를 쓰되 가정이라고 적는다.

통계로 알 수 있는 것은 시도 평균이다. 시군구와 개별 물건이 평균에서 벗어나는 폭은 불확실성으로 더한다.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import yaml

from . import calibrate
from .model import AssetKind

FILE = Path(__file__).parent / "data" / "kr_regions.yaml"
NATION = "전국"
CAPITAL_AREA = {"서울", "경기", "인천"}
OWN_VOL = .05          # 개별 물건의 고유 변동. 물건 단위 자료가 없어 정한 가정
QUARTER = .674         # 표준정규 25% 지점
FALLBACK_DISTRICT = (1.12, 1.00)  # 시군구 자료를 모으지 않은 시도는 관측된 시도 중 가장 큰 값(울산)을 쓴다


@lru_cache
def data() -> dict:
    return yaml.safe_load(FILE.read_text(encoding="utf-8"))


def names() -> list[str]:
    return [k for k in data()["regions"] if k != NATION]


def _returns(region: str, key: str) -> tuple[list[int], np.ndarray]:
    d = data()
    v = d["regions"][region][key]
    first = d[f"{key}_first"]
    pts = [(first + i, x) for i, x in enumerate(v) if x is not None]
    if key == "land":
        return [y for y, _ in pts], np.log1p(np.array([x for _, x in pts]) / 100)
    if region == "제주":
        pts = pts[1:]  # 2003년 값만 다음 해와 이어지지 않아 뺀다
    return [y for y, _ in pts[1:]], np.diff(np.log([x for _, x in pts]))


@lru_cache
def _fit(region: str, key: str) -> dict:
    years, r = _returns(region, key)
    phi = calibrate.smoothing(r)
    sigma = calibrate.unsmoothed_sd(r, phi)
    boot = calibrate.block_bootstrap(r, np.mean, 1000)
    return {"years": [years[0], years[-1]], "n": len(r), "mean": float(r.mean()), "sigma": sigma,
            "se": max(float(boot.std(ddof=1)), sigma / np.sqrt(len(r))), "worst": float(np.expm1(r.min())), "best": float(np.expm1(r.max())),
            "worst_year": years[int(r.argmin())]}


@lru_cache
def _pooled(region: str, key: str) -> tuple[float, dict]:
    """시도 평균을 전체 시도 평균 쪽으로 당긴다(empirical Bayes). 자료가 짧고 오차가 큰 시도일수록 더 당겨진다."""
    f = _fit(region, key)
    fits = [_fit(k, key) for k in names()]
    m = np.array([x["mean"] for x in fits])
    between = max(float(m.var(ddof=1) - np.mean([x["se"] ** 2 for x in fits])), 0.0)
    w = between / (between + f["se"] ** 2)
    return w * f["mean"] + (1 - w) * float(m.mean()), f


def estimate(region: str, kind: str) -> dict:
    """한 자산에 넣을 가격 모형과 공실 모형. basis에는 숫자마다 범위·출처·신뢰도를 적는다."""
    d = data()
    if region not in d["regions"] or region == NATION:
        raise ValueError(f"등록되지 않은 시도다: {region}")
    if kind not in {AssetKind.LAND, AssetKind.HOME, AssetKind.COMMERCIAL}:
        raise ValueError("지역 자료는 토지, 주택, 상가에만 쓴다")
    row, key = d["regions"][region], "home" if kind == AssetKind.HOME else "land"
    center, f = _pooled(region, key)
    known = "district" in row
    gap, own = (x / 100 for x in (row.get("district") or FALLBACK_DISTRICT))
    se = float(np.hypot(f["se"], gap))
    sigma = float(np.sqrt(f["sigma"] ** 2 + own ** 2 + OWN_VOL ** 2))
    drift = center - QUARTER * se
    years = f"{f['years'][0]}~{f['years'][1]}년"
    basis = []

    def add(name, value, low, high, source, trust, unit="%"):
        basis.append({"name": name, "value": value, "low": low, "high": high, "source": source, "confidence": trust, "unit": unit})

    what = "전국주택가격동향조사 주택종합 매매지수" if key == "home" else "전국지가변동률조사"
    com = row["commercial"]
    if kind == AssetKind.COMMERCIAL:  # 상가 매매지수가 없다. 땅값과 최근 1년 자본수익률 중 낮은 쪽
        recent = np.log1p(com["capital"] / 100)
        drift = min(drift, recent)
        add("가격 상승률", drift, min(recent, center - 1.96 * se), center + 1.96 * se,
            f"{what} {years}, 상업용부동산 임대동향조사 자본수익률({d['commercial_as_of']}까지 1년) 중 낮은 쪽", "낮음")
    else:
        add("가격 상승률", drift, center - 1.96 * se, center + 1.96 * se, f"{what} {years}. 평균보다 낮은 하위 25% 지점", "보통" if f["n"] >= 20 else "낮음")
    add("한 해 변동성", sigma, f["sigma"], sigma * 1.3, f"{what} {years}, 평활을 걷어낸 값에 시군구와 물건별 변동을 더함", "보통" if f["n"] >= 20 else "낮음")
    add("시군구 차이", gap, 0.0, 2 * gap, "전국지가변동률조사 2016~2025년 시군구 평균" if known else "이 시도의 시군구 자료를 모으지 않아 다른 시도 중 가장 큰 값을 씀", "보통" if known else "가정")
    add("물건별 변동", OWN_VOL, .03, .10, "물건 단위 자료가 없어 정한 값", "가정")
    vac = None
    if kind == AssetKind.COMMERCIAL:
        lo, hi, now = (com[k] / 100 for k in ("vacancy_low", "vacancy_high", "vacancy"))
        vac = {"now": now, "mean": hi, "sd": round((hi - lo) / 4 * .6, 4), "speed": .2}
        add("공실률", now, lo, hi, f"상업용부동산 임대동향조사 중대형 상가 ({d['commercial_as_of']}). 앞으로는 관측된 가장 높은 값으로 다가간다고 봄", "보통")
        add("임대 순수익률", com["income"] / 100, com["income"] / 100 * .8, com["income"] / 100 * 1.2, f"상업용부동산 임대동향조사 소득수익률 1년 합 ({d['commercial_as_of']})", "보통")
    discount = (.15 if region == "서울" else .20 if region in CAPITAL_AREA else .25) + (.05 if kind == AssetKind.LAND else 0)
    add("급매 할인", discount, discount - .05, discount + .10, "지역별 거래량과 경매 낙찰가율 자료를 모으지 않아 정한 값", "가정")
    add("개발 가능성", 0.0, 0.0, 0.0, "확인된 개발계획을 직접 넣지 않으면 오르지 않는다고 봄", "가정")
    return {"region": region, "kind": str(getattr(kind, "value", kind)),
            "price": {"kind": "gbm", "mu": round(float(np.expm1(drift + sigma ** 2 / 2)), 4), "sigma": round(sigma, 4), "mu_se": round(se, 4),
                      "source": f"{region} {what} {years}"[:100]},
            "vacancy": vac, "forced_sale_discount": round(discount, 2), "basis": basis,
            "worst": {"year": f["worst_year"], "change": f["worst"]}, "url": d["url"], "source": d["source"]}


def history(region: str | None, kind: str, years: list[int]) -> list[float] | None:
    """그 해들의 실제 변동률. 시도가 없거나 자료가 없는 해가 있으면 전국 값을 쓴다."""
    key = "home" if kind == AssetKind.HOME else "land"
    for r in (region, NATION):
        if r in data()["regions"]:
            got = dict(zip(*_returns(r, key)))
            if all(y in got for y in years):
                return [float(np.expm1(got[y])) for y in years]
    return None
