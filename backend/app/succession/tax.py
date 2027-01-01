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


def capital_gains_tax(gain: Array, held_years: Array, p: dict, *, land_non_business: bool, steps: dict | None = None,
                      basic_used: Array = 0.0, rate_years: Array | None = None) -> Array:
    """토지·건물(주택 제외) 양도소득세 + 지방소득세. 주택은 home_gains_tax가 맡는다.
    rate_years는 단기 세율을 정하는 보유기간이다. 상속받은 자산은 피상속인이 취득한 날부터 센다(소득세법 제104조 제2항 제1호)."""
    c, nb = p["capital_gains"], p["non_business_land"]
    gain = np.maximum(np.asarray(gain, float), 0.0)
    years = np.floor(np.asarray(held_years, float))
    ltd = np.where(years >= c["ltd_start"], np.minimum(c["ltd_per_year"] * years, c["ltd_cap"]), 0.0)
    extra = 0.0
    if land_non_business:
        extra = nb["surcharge"]
        if not nb["ltd_allowed"]:
            ltd = np.zeros_like(ltd)
    basic = np.maximum(c["basic_deduction"] - np.asarray(basic_used), 0.0)
    base = np.maximum(gain * (1 - ltd) - basic, 0.0)
    general = income_tax(base, p, extra)
    local = 1 + p["income_brackets"]["local_rate"]
    brief = years if rate_years is None else np.floor(np.asarray(rate_years, float))
    short = np.where(brief < 1, c["under_1y"], np.where(brief < 2, c["under_2y"], 0.0)) * base * local
    out = np.maximum(general, short)
    if steps is not None:
        steps.update(gain=gain, exempt=0.0, relief=gain * ltd, basic=basic, base=base, surcharge=extra, tax=out, short=short > general)
    return out


def home_gains_tax(gain: Array, price: Array, part: Array, held: Array, resided: Array, homes: Array, regulated: bool, p: dict,
                   steps: dict | None = None, basic_used: Array = 0.0, rate_years: Array | None = None) -> Array:
    """주택 양도소득세 + 지방소득세. price는 주택 전체 가격, part는 파는 지분, homes는 1세대의 주택 수."""
    h = p["housing_cgt"]
    gain, price = np.maximum(np.asarray(gain, float), 0.0), np.maximum(np.asarray(price, float), 1.0)
    y, r = np.floor(np.asarray(held, float)), np.floor(np.asarray(resided, float))
    one = np.asarray(homes) <= 1
    free = one & (y >= h["min_hold"]) & ((r >= h["min_reside"]) | (not regulated))
    taxable = np.where(free, gain * np.maximum(price - h["exempt_price"], 0) / price, gain)
    extra = np.where(~one & regulated, np.where(np.asarray(homes) >= 3, h["surcharge"][1], h["surcharge"][0]), 0.0)
    best = np.minimum(h["hold_rate"] * y, h["hold_cap"]) + np.minimum(h["reside_rate"] * r, h["reside_cap"])
    usual = np.maximum(np.where(y >= 3, np.minimum(h["other_hold_rate"] * y, h["other_hold_cap"]), 0),
                       np.where(r >= 2, np.minimum(h["other_reside_rate"] * r, h["other_reside_cap"]), 0))
    relief = np.where(y >= 3, np.where(one & (r >= 2), best, usual), 0.0) * taxable
    if h["relief_cap"]:
        relief = np.minimum(relief, h["relief_cap"] * np.asarray(part, float))
    relief = np.where(extra > 0, 0.0, relief)
    basic = np.where(free & (r >= h["long_years"]) & (price <= h["long_price"]), h["long_deduction"], p["capital_gains"]["basic_deduction"])
    basic = np.maximum(basic - np.asarray(basic_used), 0.0)
    base = np.maximum(taxable - relief - basic, 0.0)
    b = p["income_brackets"]
    general = progressive(base, b["lower"], b["rate"]) + base * extra
    brief = y if rate_years is None else np.floor(np.asarray(rate_years, float))
    short = np.where(brief < 1, h["under_1y"], np.where(brief < 2, h["under_2y"], 0.0)) * base
    out = np.maximum(general, short) * (1 + b["local_rate"])
    if steps is not None:
        steps.update(gain=gain, exempt=gain - taxable, relief=relief, basic=basic, base=base, surcharge=extra, tax=out, short=short > general)
    return out


def property_tax(kind: str, value: Array, p: dict) -> Array:
    """재산세 + 지방교육세 + 도시지역분. 주택은 한 채 전체 공시가격, 토지·건축물은 소유자의 몫."""
    r = p["property_tax"]
    base = np.maximum(np.asarray(value, float), 0.0) * (r["home_ratio"] if kind == "home" else r["land_ratio"])
    rate = r[kind]
    main = progressive(base, rate["lower"], rate["rate"]) if isinstance(rate, dict) else base * rate
    return main * (1 + r["education"]) + (base * r["urban"] if kind != "farm" else 0.0)


def comprehensive_home_tax(value: Array, deduction: Array, heavy_ratio: Array, heavy_rate: Array, credit: Array, p: dict) -> Array:
    """개인 주택분 종합부동산세 + 농어촌특별세. value는 그 사람이 가진 공시가격 합계."""
    c = p["comprehensive_home"]
    base = np.maximum(np.asarray(value, float) - deduction, 0) * np.where(heavy_ratio, c["ratio_heavy"], c["ratio"])
    tax = np.where(heavy_rate, progressive(base, c["lower"], c["rate_heavy"]), progressive(base, c["lower"], c["rate"]))
    tax = np.maximum(tax - _paid_property_tax("home", base, p), 0)
    cut = tax * np.minimum(credit, c["credit_rate_cap"])
    if c["credit_cap"]:
        cut = np.minimum(cut, c["credit_cap"])
    return (tax - cut) * (1 + c["rural"])


def _paid_property_tax(kind: str, base: Array, p: dict) -> Array:
    """종부세 과세표준에 이미 매겨진 재산세. 최고 구간 세율로 근사한다."""
    r = p["property_tax"]
    return base * (r["home_ratio"] if kind == "home" else r["land_ratio"]) * r[kind]["rate"][-1]


def comprehensive_land_tax(kind: str, value: Array, p: dict) -> Array:
    c = p["comprehensive_land"]
    r = c[kind]
    base = np.maximum(np.asarray(value, float) - r["deduction"], 0) * c["ratio"]
    return np.maximum(progressive(base, r["lower"], r["rate"]) - _paid_property_tax(kind, base, p), 0) * (1 + c["rural"])


def family_business_cap(years: Array, p: dict) -> Array:
    """경영연수에 따른 가업상속공제 한도. 요건 연수에 못 미치면 0이다."""
    r, y = p["family_business"], np.floor(np.asarray(years, float))
    if r["per_year"]:
        cap = np.minimum(y * r["per_year"], r["max_cap"])
    else:
        i = np.searchsorted(np.array(r["tiers"]), y, side="right") - 1
        cap = np.array(r["caps"], float)[np.maximum(i, 0)]
    return np.where(y >= r["min_years"], cap, 0.0)


def corporate_tax(income: Array, p: dict, small_family: bool = True) -> Array:
    c = p["corporate_income"]
    rate = c["small_family_rate"] if small_family else c["rate"]
    return progressive(income, c["lower"], rate) * (1 + c["local_rate"])


def financial_income_tax(fin: Array, other: Array, p: dict, dividend: Array = 0.0) -> Array:
    """이자·배당 추가 세액. 2천만원 이하는 원천징수로 종결, 초과분은 비교과세.
    dividend는 fin 가운데 국내 법인 배당이다. 2천만원을 넘는 부분은 가산(Gross-up)하고 같은 금액을 세액에서 뺀다."""
    f = p["financial_income"]
    local = 1 + p["income_brackets"]["local_rate"]
    fin, other = np.maximum(fin, 0.0), np.maximum(other, 0.0)
    flat = fin * f["withholding"] * local
    over = np.maximum(fin - f["threshold"], 0.0)
    up = np.minimum(over, np.maximum(dividend, 0.0)) * p["dividend_credit"]["gross_up"]
    comp = f["threshold"] * f["withholding"] * local + income_tax(other + over + up, p) - income_tax(other, p) - up * local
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


def share_transfer_tax(gain: Array, held_years: Array, p: dict, sme: bool = True, steps: dict | None = None,
                       basic_used: Array = 0.0) -> Array:
    """대주주가 가족에게 비상장주식을 넘길 때의 양도소득세 + 지방소득세."""
    r = p["share_transfer"]
    basic = np.maximum(p["capital_gains"]["basic_deduction"] - np.asarray(basic_used), 0.0)
    base = np.maximum(np.asarray(gain, float) - basic, 0.0)
    t = progressive(base, r["lower"], r["rate"])
    short = np.zeros(np.shape(t), bool) if sme else np.broadcast_to(np.asarray(held_years) < 1, np.shape(t))
    out = np.where(short, base * r["short_non_sme"], t) * (1 + p["income_brackets"]["local_rate"])
    if steps is not None:
        steps.update(gain=np.maximum(gain, 0), exempt=0.0, relief=0.0, basic=basic, base=base, surcharge=0.0, tax=out, short=short)
    return out


def stack_gains(old: dict | None, s: dict, p: dict, shares: bool = False) -> tuple[Array, dict]:
    """같은 해에 먼저 판 것과 합산한 추가 세액 (소득세법 제104조 제5항). (이번에 더 낼 세금, 합산 뒤 상태)

    합산 과세표준에 기본세율을 적용한 세액과, 같은 세율을 쓰는 자산끼리 묶어 계산한 세액의 합계 중 큰 쪽이 그해 세금이다.
    """
    t, local = p["share_transfer"] if shares else p["income_brackets"], 1 + p["income_brackets"]["local_rate"]
    zero = np.zeros(np.shape(s["tax"]))
    old = old or {"groups": {}, "total": zero, "short": zero, "basic": zero, "paid": zero}
    short, extra = np.broadcast_to(s["short"], zero.shape), np.broadcast_to(np.asarray(s["surcharge"], float), zero.shape)
    groups = dict(old["groups"])
    for x in np.unique(extra):
        groups[float(x)] = groups.get(float(x), zero) + np.where((extra == x) & ~short, s["base"], 0.0)
    total, brief = old["total"] + s["base"], old["short"] + np.where(short, s["tax"], 0.0)
    each = sum(((progressive(b, t["lower"], t["rate"]) + b * x) * local for x, b in groups.items()), zero) + brief
    due = np.maximum(progressive(total, t["lower"], t["rate"]) * local, each)
    used = old["basic"] + np.minimum(np.broadcast_to(s["basic"], zero.shape), np.maximum(s["gain"] - s["exempt"] - s["relief"], 0))
    return np.maximum(due - old["paid"], 0.0), {"groups": groups, "total": total, "short": brief, "basic": used, "paid": np.maximum(due, old["paid"])}


def pick_gains(mask: Array, a: dict, b: dict | None) -> dict:
    """mask인 경로는 a, 아니면 b의 상태."""
    zero = np.zeros(np.shape(a["total"]))
    b = b or {"groups": {}, "total": zero, "short": zero, "basic": zero, "paid": zero}
    out = {k: np.where(mask, a[k], b[k]) for k in ("total", "short", "basic", "paid")}
    return out | {"groups": {x: np.where(mask, a["groups"].get(x, zero), b["groups"].get(x, zero)) for x in {*a["groups"], *b["groups"]}}}


def dividend_exclusion(share: Array, p: dict) -> Array:
    """내국법인이 받은 배당의 익금불산입률."""
    r = p["intercorporate_dividend"]
    i = np.searchsorted(np.array(r["min_share"]), np.asarray(share, float) + 1e-9, side="right") - 1
    return np.array(r["exclusion"])[np.maximum(i, 0)]


def inheritance_tax(*, net_estate: Array, prior_all: Array, prior_heirs: Array, prior_base: Array,
                    prior_tax: Array, spouse_alive: Array, spouse_received: Array,
                    spouse_legal: Array, spouse_prior_base: Array, n_children: Array,
                    minor_years: Array, n_elderly: Array, has_descendant: Array,
                    fin_assets: Array, p: dict, special: Array = 0.0) -> dict[str, Array]:
    """상속세 산출. 반환값에 계산 단계별 중간값을 모두 담는다. special은 가업상속공제와 동거주택공제의 합이다."""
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
    ded = np.minimum(base_ded + spouse + fin + special, cap)
    base = np.maximum(taxable_value - ded, 0.0)
    gross = estate_gift_tax(base, p)
    credit = np.minimum(prior_tax, gross * np.divide(prior_base, base, out=np.zeros_like(base), where=base > 0))
    credit = np.minimum(credit, gross)
    net = (gross - credit) * (1 - p["filing_credit"]["rate"])
    return {"taxable_value": taxable_value, "base_deduction": base_ded, "spouse_deduction": spouse,
            "financial_deduction": fin, "special_deduction": special + np.zeros_like(base), "deduction_cap": cap, "deduction": ded, "tax_base": base,
            "gross_tax": gross, "gift_tax_credit": credit, "tax": net}
