"""스트레스 시험. 정한 충격이 온다면 어떻게 되는지만 계산하고, 그 일이 일어날 확률은 붙이지 않는다.

충격은 전략을 실행한 뒤인 2년 차에 온다. 같은 경로에 충격만 덧씌워 전략과 현재 구조를 함께 비교한다.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

import numpy as np

from . import calibrate, regions
from .model import AssetKind, Family, REAL_ESTATE
from .rulebook import RuleBook
from .simulate import Market, Simulator, build_market

WHEN = 2


@dataclass(frozen=True)
class Shock:
    key: str
    name: str
    group: str                      # historical / hypothetical / combined
    estate: float = 0.0             # 부동산 가격 변화율
    stock: float = 0.0
    rate: float = 0.0               # 금리 상승폭
    rent: float = 0.0
    frozen: int = 0                 # 팔 수 없는 햇수
    refuse: int = 0                 # 대출이 막힌 햇수
    earlier: int = 0                # 상속이 빨라지는 햇수
    law: bool = False
    undeveloped: bool = False
    replay: tuple[int, ...] = ()    # 그 해들의 실제 변동을 그대로 되풀이
    note: str = ""


HYPOTHETICAL = [
    Shock("estate", "부동산 가격 30% 하락", "hypothetical", estate=-.3), Shock("stock", "주식 40% 하락", "hypothetical", stock=-.4),
    Shock("rate", "대출금리 3%p 상승", "hypothetical", rate=.03), Shock("rent", "임대수입 30% 감소", "hypothetical", rent=-.3),
    Shock("frozen", "부동산 2년간 매각 불가", "hypothetical", frozen=2), Shock("early", "상속이 10년 빨라짐", "hypothetical", earlier=10),
    Shock("law", "공제 절반으로 축소, 세율 5%p 인상", "hypothetical", law=True, note="실제 개정안이 아니라 만든 가정"),
    Shock("development", "토지 개발 무산", "hypothetical", undeveloped=True), Shock("refuse", "대출 연장과 차환 3년간 거절", "hypothetical", refuse=3),
]
COMBINED = [
    Shock("credit_crunch", "부동산 30% 하락 + 금리 3%p 상승 + 대출 거절", "combined", estate=-.3, rate=.03, refuse=3),
    Shock("crisis", "복합위기: 부동산·주식 하락, 금리 상승, 임대 감소, 매각·대출 막힘", "combined", estate=-.3, stock=-.4, rate=.03, rent=-.3, frozen=2, refuse=3),
    Shock("crisis_early", "복합위기 + 상속 10년 빨라짐", "combined", estate=-.3, stock=-.4, rate=.03, rent=-.3, frozen=2, refuse=3, earlier=10),
]
HISTORICAL = [
    Shock("h1998", "1998~2000년 재현 (외환위기)", "historical", replay=(1998, 1999, 2000), note="그해 기준금리 자료가 없어 금리는 바꾸지 않음"),
    Shock("h2008", "2008~2010년 재현 (금융위기)", "historical", replay=(2008, 2009, 2010)),
    Shock("h2022", "2022~2024년 재현 (금리 급등)", "historical", replay=(2022, 2023, 2024)),
]
WORST = COMBINED[1]


class LaterLaw(RuleBook):
    """충격이 오는 해부터만 규칙이 바뀐다."""
    def __init__(self, rb: RuleBook, start: int):
        super().__init__(rb.as_of, "hypothetical" if rb.mode != "current" else "current")
        self.inner, self.start, self._later = rb, start, {}

    def params(self, on: date):
        p = self.inner.params(on)
        if on.year < self.start:
            return p
        if on not in self._later:
            d = p["inheritance_deduction"]
            half = {k: d[k] // 2 for k in ("basic", "per_child", "elderly", "lump_sum", "spouse_min", "spouse_max", "financial_cap")}
            b = p["inh_gift_brackets"]
            self._later[on] = {**p, "inheritance_deduction": {**d, **half}, "inh_gift_brackets": {**b, "rate": [x + .05 for x in b["rate"]]}}
        return self._later[on]


def _history(key: str, years) -> list[float] | None:
    v = calibrate.series()[key]["values"]
    if not all(y in v and y - 1 in v for y in years):
        return None
    return [v[y] / v[y - 1] - 1 if key == "kospi" else (v[y] - v[y - 1]) / 100 for y in years]


def shocked(fam: Family, mk: Market, s: Shock) -> Market:
    index, rate, death, rent = mk.index.copy(), mk.rate.copy(), mk.death.copy(), mk.rent
    T = fam.assumptions.horizon
    t = min(WHEN, T)
    kinds = [a.kind for a in fam.assets] + [AssetKind.FINANCIAL]
    if s.undeveloped:
        calm = fam.model_copy(update={"assets": [a.model_copy(update={"development": None}) for a in fam.assets]})
        index = build_market(calm, mk.n, mk.seed).index.copy()
    for k, kind in enumerate(kinds):
        hit = s.estate if kind in REAL_ESTATE else s.stock if kind in {AssetKind.FINANCIAL, AssetKind.BUSINESS} else 0
        index[k, t:] *= 1 + hit
        if s.replay:
            a = fam.assets[k] if k < len(fam.assets) else None
            past = regions.history(a.region, kind, list(s.replay)) if kind in REAL_ESTATE else _history("kospi", s.replay)
            for i, r in enumerate(past or []):
                if t + i <= T:  # 그해 변동률을 통째로 바꾸고 그 뒤는 원래 변동률을 잇는다
                    index[k, t + i:] *= (1 + r) * index[k, t + i - 1] / index[k, t + i]
    margin = np.where(np.arange(T + 1) >= t, s.rate, 0.0)  # 대출금리만 오른다. 예금 이자가 늘어 이득을 보는 효과는 넣지 않는다
    if s.replay:
        for i, d in enumerate(_history("base_rate", s.replay) or []):
            rate[t + i:] += d
    if s.rent:
        rent = np.ones((len(fam.assets), T + 1, mk.n)) if rent is None else rent.copy()
        rent[:, t:] *= 1 + s.rent
    if s.earlier:
        death = np.maximum(death - s.earlier, 1)
    return replace(mk, index=index, rate=rate, death=death, rent=rent, margin=margin, frozen=(t, t + s.frozen) if s.frozen else None,
                   refuse=(t, t + s.refuse) if s.refuse else None)


def applies(fam: Family, s: Shock) -> bool:
    return not s.undeveloped or any(a.development for a in fam.assets)


def outcome(fam: Family, mk: Market, rb: RuleBook, plan, df: float) -> dict:
    r = Simulator(fam, mk, rb).run(plan)
    return {"wealth": float(r.settled.mean()) * df, "tax": float(r.tax_pv.mean()), "short": float(r.shortfall.mean()),
            "forced": float(r.forced_sale.mean()), "insolvent": float((r.unresolved > 1e6).mean()), "gap": float(r.max_gap.mean())}


def run(fam: Family, mk: Market, rb: RuleBook, s: Shock, plan, df: float) -> dict:
    law = LaterLaw(rb, fam.assumptions.base_year + WHEN) if s.law else rb
    return outcome(fam, shocked(fam, mk, s), law, plan, df)


# ── 거꾸로 묻기 ─────────────────────────────────────────────

def _bisect(f, lo: float, hi: float, steps: int = 7) -> tuple[str, float | None]:
    """f는 lo에서 거짓, hi에서 참이 되는 조건. 단조라고 보고 경계를 찾는다."""
    if f(lo):
        return "already", lo
    if not f(hi):
        return "never", hi
    for _ in range(steps):
        mid = (lo + hi) / 2
        lo, hi = (lo, mid) if f(mid) else (mid, hi)
    return "found", hi


def reverse(fam: Family, mk: Market, rb: RuleBook, plan, hold, df: float, elder: int) -> list[dict]:
    """어디까지 나빠져야 전략이 무너지는지. 기준은 절반 넘는 경로에서 일어나는 것이다."""
    go = lambda s, p=plan: run(fam, mk, rb, s, p, df)
    base = go(Shock("", "", ""))
    out = []

    def add(key, question, unit, res, sign=1.0):
        out.append({"key": key, "question": question, "unit": unit, "status": res[0], "value": None if res[1] is None else sign * res[1]})

    add("rate", "대출금리가 얼마나 오르면 절반 넘는 경우에 돈이 모자라나", "%p", _bisect(lambda x: go(Shock("", "", "", rate=x))["short"] > .5, 0, .15))
    add("estate", "부동산이 얼마나 떨어지면 절반 넘는 경우에 빚을 못 갚나", "%", _bisect(lambda x: go(Shock("", "", "", estate=-x))["insolvent"] > .5, 0, .9), -1)
    T = fam.assumptions.horizon

    def fails(year: float) -> bool:  # year년 차에 상속이 일어나면 절세가 되는가
        d = mk.death.copy()
        d[elder] = int(year)
        m = replace(mk, death=d)
        return outcome(fam, m, rb, plan, df)["tax"] >= outcome(fam, m, rb, hold, df)["tax"]

    bad = [y for y in range(1, T + 1) if fails(y)]
    # 절세가 계속되기 시작하는 해를 찾는다
    out.append({"key": "death", "question": f"{fam.members[elder].name}의 상속이 언제보다 이르면 절세가 안 되나", "unit": "년", "status": "never" if not bad else "already" if max(bad) == T else "found",
                "value": None if not bad else max(bad) + 1})
    lose = lambda x: (lambda k: go(k)["wealth"] < go(k, hold)["wealth"])(Shock("", "", "", stock=0.0)) if x == 0 else _drag(fam, mk, rb, plan, hold, df, x)
    add("return", "투자수익률이 해마다 얼마나 낮아지면 지금 구조보다 손해인가", "%p", _bisect(lose, 0, .12), -1)
    for r in out:
        r["base_short"] = base["short"]
    return out


def _drag(fam: Family, mk: Market, rb: RuleBook, plan, hold, df: float, x: float) -> bool:
    index = mk.index.copy()
    index[-1] *= ((1 - x) ** np.arange(index.shape[1]))[:, None]
    m = replace(mk, index=index)
    return outcome(fam, m, rb, plan, df)["wealth"] < outcome(fam, m, rb, hold, df)["wealth"]
