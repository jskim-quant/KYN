"""결정론적 세액 함수. 모든 인자는 스칼라나 numpy 배열을 받고, 원 단위로 계산한다.

누진세의 누적세액은 구간 하한과 세율에서 직접 계산한다. 누진공제액을 손으로 입력하면
'누적세액'과 '누진공제액'을 혼동하기 쉽고, 실제로 기존 backend 세율표가 그 오류를 갖고 있었다.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

import numpy as np

Array = Any


@lru_cache(maxsize=256)
def _table(lower: tuple, rate: tuple):
    lo, r = np.array(lower, float), np.array(rate, float)
    cum = np.concatenate([[0.0], np.cumsum(np.diff(lo) * r[:-1])])
    return lo, r, cum


def progressive(base: Array, lower: list, rate: list, extra: float = 0.0) -> Array:
    lo, r, cum = _table(tuple(lower), tuple(x + extra for x in rate))
    b = np.maximum(np.asarray(base, float), 0.0)
    i = np.searchsorted(lo, b, side="left") - 1
    i = np.maximum(i, 0)
    return cum[i] + (b - lo[i]) * r[i]


def estate_gift_tax(base: Array, p: dict) -> Array:
    b = p["inh_gift_brackets"]
    return progressive(base, b["lower"], b["rate"])


def income_tax(base: Array, p: dict, extra: float = 0.0) -> Array:
    """종합소득세 + 지방소득세."""
    b = p["income_brackets"]
    return progressive(base, b["lower"], b["rate"], extra) * (1 + b["local_rate"])


def capital_gains_tax(gain: Array, held_years: Array, p: dict, *, land_non_business: bool) -> Array:
    """부동산 양도소득세 + 지방소득세. 주택 비과세·다주택 중과는 지원하지 않는다."""
    c, nb = p["capital_gains"], p["non_business_land"]
    gain = np.maximum(np.asarray(gain, float), 0.0)
    years = np.floor(np.asarray(held_years, float))
    ltd = np.where(years >= c["ltd_start"], np.minimum(c["ltd_per_year"] * years, c["ltd_cap"]), 0.0)
    extra = 0.0
    if land_non_business:
        extra = nb["surcharge"]
        if not nb["ltd_allowed"]:
            ltd = np.zeros_like(ltd)
    base = np.maximum(gain * (1 - ltd) - c["basic_deduction"], 0.0)
    general = income_tax(base, p, extra)
    local = 1 + p["income_brackets"]["local_rate"]
    short = np.where(years < 1, c["under_1y"], np.where(years < 2, c["under_2y"], 0.0)) * base * local
    return np.maximum(general, short)


def corporate_tax(income: Array, p: dict, small_family: bool = True) -> Array:
    c = p["corporate_income"]
    rate = c["small_family_rate"] if small_family else c["rate"]
    return progressive(income, c["lower"], rate) * (1 + c["local_rate"])


def financial_income_tax(fin: Array, other: Array, p: dict) -> Array:
    """이자·배당 추가 세액. 2천만원 이하는 원천징수로 종결, 초과분은 비교과세."""
    f = p["financial_income"]
    local = 1 + p["income_brackets"]["local_rate"]
    fin, other = np.maximum(fin, 0.0), np.maximum(other, 0.0)
    flat = fin * f["withholding"] * local
    comp = (f["threshold"] * f["withholding"] * local
            + income_tax(other + np.maximum(fin - f["threshold"], 0.0), p) - income_tax(other, p))
    return np.where(fin <= f["threshold"], flat, np.maximum(comp, flat))


def deemed_low_price_gift(market: Array, price: Array, p: dict) -> Array:
    """§35: 특수관계인 간 저가양수 증여이익."""
    r = p["low_price_transfer"]
    cut = np.minimum(np.asarray(market, float) * r["ratio"], r["amount"])
    gap = np.asarray(market, float) - price
    return np.where(gap >= cut, np.maximum(gap - cut, 0.0), 0.0)


def is_unfair_price(market: Array, price: Array, p: dict) -> Array:
    """소득세법 §101: 특수관계인 저가양도면 양도가액을 시가로 본다."""
    r = p["unfair_transaction"]
    gap = np.asarray(market, float) - price
    return (gap > 0) & ((gap >= r["amount"]) | (gap >= np.asarray(market, float) * r["ratio"]))


def share_tax_value(nav: Array, earnings: Array, re_ratio: Array, age: Array, p: dict, stock_ratio: Array = 0.0) -> Array:
    """비상장주식 보충적 평가 (지분 100% 기준). earnings = 최근 3년 가중평균 순손익."""
    v = p["unlisted_share_valuation"]
    nav = np.maximum(nav, 0.0)
    earn = np.maximum(earnings, 0.0) / v["capitalization_rate"]
    we, wa = v["earnings_weight"], v["asset_weight"]
    normal = (we * earn + wa * nav) / (we + wa)
    heavy = (wa * earn + we * nav) / (we + wa)
    mixed = np.maximum(np.where(re_ratio >= v["re_heavy_ratio"], heavy, normal), v["nav_floor"] * nav)
    heavy_assets = (re_ratio >= v["nav_only_ratio"]) | (np.asarray(stock_ratio) >= v["nav_only_ratio"])
    if v.get("nav_only_if_lower"):
        mixed = np.where(heavy_assets, np.maximum(mixed, nav), mixed)
        return np.where(age < v["nav_only_age"], nav, mixed)
    return np.where(heavy_assets | (age < v["nav_only_age"]), nav, mixed)


def share_transfer_tax(gain: Array, held_years: Array, p: dict, sme: bool = True) -> Array:
    """대주주가 가족에게 비상장주식을 넘길 때의 양도소득세 + 지방소득세."""
    r = p["share_transfer"]
    base = np.maximum(np.asarray(gain, float) - p["capital_gains"]["basic_deduction"], 0.0)
    t = progressive(base, r["lower"], r["rate"])
    if not sme:
        t = np.where(np.asarray(held_years) < 1, base * r["short_non_sme"], t)
    return t * (1 + p["income_brackets"]["local_rate"])


def dividend_exclusion(share: Array, p: dict) -> Array:
    """내국법인이 받은 배당의 익금불산입률."""
    r = p["intercorporate_dividend"]
    i = np.searchsorted(np.array(r["min_share"]), np.asarray(share, float) + 1e-9, side="right") - 1
    return np.array(r["exclusion"])[np.maximum(i, 0)]


def inheritance_tax(*, net_estate: Array, prior_all: Array, prior_heirs: Array, prior_base: Array,
                    prior_tax: Array, spouse_alive: Array, spouse_received: Array,
                    spouse_legal: Array, spouse_prior_base: Array, n_children: Array,
                    minor_years: Array, n_elderly: Array, has_descendant: Array,
                    fin_assets: Array, p: dict) -> dict[str, Array]:
    """상속세 산출. 반환값에 계산 단계별 중간값을 모두 담는다."""
    d = p["inheritance_deduction"]
    taxable_value = np.maximum(net_estate, 0.0) + prior_all
    personal = (d["basic"] + d["per_child"] * n_children + d["minor_per_year"] * minor_years
                + d["elderly"] * n_elderly)
    sole_spouse = spouse_alive & ~has_descendant
    base_ded = np.where(sole_spouse, personal, np.maximum(personal, d["lump_sum"]))
    limit = np.minimum(np.maximum((np.maximum(net_estate, 0) + prior_heirs) * spouse_legal
                                  - spouse_prior_base, 0.0), d["spouse_max"])
    spouse = np.where(spouse_alive, np.maximum(np.minimum(spouse_received, limit), d["spouse_min"]), 0.0)
    fin_assets = np.maximum(fin_assets, 0.0)
    fin = np.where(fin_assets <= d["financial_floor"], fin_assets,
                   np.clip(fin_assets * d["financial_rate"], d["financial_floor"], d["financial_cap"]))
    cap = np.where(taxable_value > d["cap_threshold"], np.maximum(taxable_value - prior_base, 0.0),
                   taxable_value)
    ded = np.minimum(base_ded + spouse + fin, cap)
    base = np.maximum(taxable_value - ded, 0.0)
    gross = estate_gift_tax(base, p)
    credit = np.minimum(prior_tax, gross * np.divide(prior_base, base, out=np.zeros_like(base), where=base > 0))
    credit = np.minimum(credit, gross)
    net = (gross - credit) * (1 - p["filing_credit"]["rate"])
    return {"taxable_value": taxable_value, "base_deduction": base_ded, "spouse_deduction": spouse,
            "financial_deduction": fin, "deduction_cap": cap, "deduction": ded, "tax_base": base,
            "gross_tax": gross, "gift_tax_credit": credit, "tax": net}
