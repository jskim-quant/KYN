"""전략 생성, 조합 탐색, 2단계 선택.

1단계: 실행 가능하고 순자산을 줄이지 않는 전략 중 생애주기 기대 총세금(현재가치)이 최소인 것을 찾는다.
2단계: 최소 세금 + 허용범위 안에서 E[최종 순자산] - lambda*ES - eta*E[자금부족]을 최대화한다.
탐색은 작은 표본(탐색용 seed)으로 하고, 선택과 보고는 별도 seed의 표본으로 한다.
Beam search라 전역 최적은 증명되지 않는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from itertools import permutations
from time import time
from typing import Callable

import numpy as np

from .model import Action, AssetKind, Family, Plan, Trigger, equity
from . import design, mathopt
from .rulebook import RuleBook
from .simulate import CORP, Market, Result, Simulator, build_market
from .substance import FUNDING_CODES, Finding, check_plan, check_result

EOK = 1e8


@dataclass(frozen=True)
class Settings:
    paths: int = 4000
    search_paths: int = 400
    beam: int = 6
    depth: int = 3
    pool: int = 18
    seed: int = 20270101
    tax_tolerance: float = 0.05
    risk_aversion: float = 0.25
    liquidity_aversion: float = 0.5
    min_benefit: float = 0.005


@dataclass
class Evaluated:
    plan: Plan
    result: Result
    metrics: dict
    findings: list[Finding] = field(default_factory=list)

    @property
    def rejected(self) -> bool:
        return any(f.level == "reject" for f in self.findings)


def pair_stats(x: np.ndarray) -> tuple[float, float]:
    """Antithetic 쌍 평균으로 계산한 평균과 표준오차. 쌍을 무시하면 표준오차가 틀린다."""
    h = len(x) // 2
    y = (x[:h] + x[h:2 * h]) / 2
    return float(x.mean()), float(y.std(ddof=1) / np.sqrt(h))


def expected_shortfall(loss: np.ndarray, alpha: float = .95) -> tuple[float, float]:
    var = float(np.quantile(loss, alpha))
    return var, float(loss[loss >= var].mean())


def measure(r: Result, bench: Result, s: Settings) -> dict:
    w0 = float(bench.wealth[0].mean())
    var, es = expected_shortfall(w0 - r.settled)
    mw, se = pair_stats(r.settled)
    mt, tse = pair_stats(r.tax_pv)
    dw, dwse = pair_stats(r.settled - bench.settled)
    dt, dtse = pair_stats(r.tax_pv - bench.tax_pv)
    q = lambda x: {k: float(np.percentile(x, v)) for k, v in (("p5", 5), ("p25", 25), ("p50", 50), ("p75", 75), ("p95", 95))}
    gap = float(r.max_gap.mean())
    return {
        "wealth_mean": mw, "wealth_se": se, "wealth": q(r.settled), "tax_pv": mt, "tax_pv_se": tse,
        "tax_dist": q(r.tax_pv), "tax_nominal": float(r.tax_total.mean()),
        "tax_by_type": {k: float(v.mean()) for k, v in r.tax_nominal.items() if v.mean() > 1},
        "cost": float(r.cost.mean()), "var95": var, "es95": es, "max_gap": gap,
        "max_gap_p95": float(np.percentile(r.max_gap, 95)),
        "p_shortfall": float(r.shortfall.mean()), "p_forced_sale": float(r.forced_sale.mean()),
        "wealth_vs_hold": dw, "wealth_vs_hold_se": dwse, "tax_vs_hold": dt, "tax_vs_hold_se": dtse,
        "p_better_than_hold": float((r.settled > bench.settled).mean()),
        "utility": mw - s.risk_aversion * max(es, 0) - s.liquidity_aversion * gap,
    }


STEP = {"borrow": 0, "sell": 1, "found_corp": 2, "contribute": 2.3, "capital_increase": 2.5, "merge": 2.7, "capital_reduction": 2.9, "exchange": 3, "gift_asset": 4, "gift_cash": 5, "corp_gift": 5.2, "repay": 5.5, "family_loan": 6,
        "related_sale": 7, "invest": 9}


def order(acts: list[Action]) -> list[Action]:
    """같은 해 안에서는 재원 조달 -> 이전 -> 잔여 현금 투자 순서로 실행한다."""
    return sorted(acts, key=lambda a: (a.year, STEP[a.kind]))


# ── 후보 생성 ───────────────────────────────────────────────

def _owners(fam: Family):
    """구성원이 직접 가진 자산 지분. 법인 소유분은 법인 거래로만 움직인다."""
    people = {m.id for m in fam.members}
    for a in fam.assets:
        for h in a.holdings:
            if h.owner_id in people:
                yield a, h


def whole_sale(a, year: int = 0) -> list[Action]:
    """소유자 전원이 함께 부동산 전부를 남에게 파는 거래."""
    return [Action(kind="sell", year=year, source=h.owner_id, asset_id=a.id) for h in a.holdings] + [
        Action(kind="invest", year=year, source=h.owner_id) for h in a.holdings]


def _stakes(fam: Family):
    """(법인, 구성원 주주, 지분의 시가 순자산)"""
    people, nav = {m.id for m in fam.members}, fam.corp_nav()
    for c in fam.corporations:
        for h in c.shareholders:
            if h.owner_id in people:
                yield c, h, nav[c.id] * h.share


def _mergeable(fam: Family):
    """(소멸, 존속) 후보. 완전자회사가 아니면 작은 쪽을 없앤다."""
    nav = fam.corp_nav()
    for i, a in enumerate(fam.corporations):
        for b in fam.corporations[i + 1:]:
            small, big = sorted((a, b), key=lambda c: nav[c.id])
            if any(h.owner_id == small.id for h in big.shareholders):
                small, big = big, small
            if nav[small.id] > 0:
                yield small, big


def _donees(fam: Family, donor: str):
    for m in fam.members:
        if m.id != donor and fam.relation(donor, m.id)[0] in {"lineal_ascendant", "spouse"}:
            yield m, fam.relation(donor, m.id)


def generate_atoms(fam: Family) -> list[list[Action]]:
    T, atoms = fam.assumptions.horizon, []
    years = [y for y in (0, 1, 5, 10) if y < T]
    for a, h in _owners(fam):
        if fam.generation(h.owner_id) == 0 or not a.is_real_estate or a.no_transfer:
            continue
        value = a.market_value * h.share
        for m, (rel, gap) in _donees(fam, h.owner_id):
            targets = (6 * EOK,) if rel == "spouse" else (1.5 * EOK, 4 * EOK) if gap >= 2 else (3 * EOK, 6 * EOK, 10 * EOK)
            for v in {min(1.0, round(x / value, 3)) for x in targets}:
                for y in years:
                    if y == 1:
                        continue
                    atoms.append([Action(kind="gift_asset", year=y, source=h.owner_id, target=m.id, asset_id=a.id,
                                         fraction=v, assume_debt=True, donor_pays_tax=rel != "spouse")])
            if h.loan + h.deposit > 0 and rel == "lineal_ascendant":
                atoms.append([Action(kind="gift_asset", year=0, source=h.owner_id, target=m.id, asset_id=a.id,
                                     fraction=1, assume_debt=True)])
        if a.kind != AssetKind.HOME:  # 증여세와 취득세를 낼 돈. 담보 한도의 절반과 전부
            room = value * fam.assumptions.bridge_ltv - h.loan - h.deposit
            atoms += [[Action(kind="borrow", year=y, source=h.owner_id, asset_id=a.id, amount=int(room * f))]
                      for y in years[:2] for f in (.25, .5, .95) if room * f >= .3 * EOK]
        if not a.lived_in and not a.no_sale:
            if h is a.holdings[0]:  # 남에게는 통째로만 판다. 공동소유면 함께 판다
                atoms += [whole_sale(a, y) for y in years]
            for m, (rel, gap) in _donees(fam, h.owner_id):
                if rel != "lineal_ascendant" or a.kind == AssetKind.HOME:  # 주택 가족매매는 취득세 중과를 계산하지 않아 뺀다
                    continue
                for v in {min(1.0, round(x / value, 3)) for x in (3 * EOK, 6 * EOK, 12 * EOK)}:
                    for ratio in (1.0, .75):  # 저가 양수도는 차액 과세 기준(제35조) 안쪽도 함께 본다
                        atoms.append([Action(kind="related_sale", year=0, source=h.owner_id, target=m.id, asset_id=a.id, fraction=v,
                                             price_ratio=ratio, vendor_loan=True, bank_loan=int(value * v)),
                                      Action(kind="invest", year=0, source=h.owner_id)])
    d0 = _elder(fam)
    young = _next(fam, d0, 2) or _next(fam, d0, 1)
    if young:
        for x in (5, 10, 15):
            atoms.append([Action(kind="found_corp", year=0, source=young[0], shares={i: 5_000_000 for i in young}),
                          Action(kind="family_loan", year=0, source=d0, target=CORP, amount=int(x * EOK), loan_rate=0),
                          Action(kind="invest", year=0, source=CORP)])
    for c, h, value in _stakes(fam):
        if fam.generation(h.owner_id) == 0 or value < EOK:
            continue
        for m, (rel, gap) in _donees(fam, h.owner_id):
            for v in {min(1.0, round(x / value, 3)) for x in ((6 * EOK,) if rel == "spouse" else (3 * EOK, 8 * EOK))}:
                for y in (0, 5):
                    if y < T:
                        atoms.append([Action(kind="gift_asset", year=y, source=h.owner_id, target=m.id, asset_id=equity(c.id),
                                             fraction=v, donor_pays_tax=rel != "spouse")])
    for c in fam.corporations:
        for m in fam.members:
            if fam.generation(m.id) <= 1 and m.cash >= .5 * EOK:
                for ratio in (.7, 1.0):
                    atoms.append([Action(kind="capital_increase", year=0, source=m.id, target=c.id, price_ratio=ratio,
                                         shares={m.id: int(m.cash * .6)})])
    for small, big in _mergeable(fam):
        atoms.append([Action(kind="merge", year=0, source=small.id, target=big.id)])
    for d in fam.members:
        if fam.generation(d.id) == 0 or d.cash < .3 * EOK:
            continue
        for m, (rel, gap) in _donees(fam, d.id):
            if rel == "lineal_ascendant":
                for y in years:
                    if y != 1:
                        atoms.append([Action(kind="gift_cash", year=y, source=d.id, target=m.id, amount=int(.5 * EOK))])
    return atoms


def _elder(fam: Family) -> str:
    worth = {m.id: m.cash for m in fam.members}
    for a, h in _owners(fam):
        worth[h.owner_id] += a.market_value * h.share - h.loan - h.deposit
    for _, h, v in _stakes(fam):
        worth[h.owner_id] += v
    top = max(fam.generation(m.id) for m in fam.members)
    return max((m.id for m in fam.members if fam.generation(m.id) == top), key=lambda i: worth[i])


def _next(fam: Family, donor: str, gap: int) -> list[str]:
    return [m.id for m in fam.members if fam.relation(donor, m.id) == ("lineal_ascendant", gap)]


def template_plans(fam: Family) -> list[Plan]:
    """문서의 S01~S15를 이 가족에 맞춰 구체화한다. 가족 구성에 맞지 않는 전략은 만들지 않는다."""
    d, T = _elder(fam), fam.assumptions.horizon
    kids, grand = _next(fam, d, 1), _next(fam, d, 2)
    sp = next(m.spouse_id for m in fam.members if m.id == d)
    re = sorted(((a, h) for a, h in _owners(fam) if h.owner_id == d and a.is_real_estate
                 and a.kind != AssetKind.HOME and not a.no_transfer), key=lambda x: -x[0].market_value * x[1].share)
    P: list[Plan] = []
    add = lambda code, name, acts=(), **k: P.append(Plan(id=f"T-{code}", code=code, name=name, actions=list(acts), **k))
    add("S01", "현재 구조 유지·상속")
    add("S02", "상속 + 배우자공제 한도 활용", spouse_share="deduction_max")
    add("S15a", "상속 + 연부연납 없이 즉시 납부", installment=False)
    add("S15b", "상속 + 연부연납 + 담보대출", bridge_loan=True)
    add("S15c", "상속 + 물납", in_kind=True)
    _corporate_templates(fam, add, d, kids, grand)
    if not re:
        return [p for p in P if p.actions or p.code in {"S01", "S02", "S15a", "S15b", "S15c"}]
    main, h = re[0]
    val = main.market_value * h.share
    frac = lambda x: min(1.0, round(x / val, 3))
    g = lambda to, x, y=0, **k: Action(kind="gift_asset", year=y, source=d, target=to, asset_id=main.id,
                                       fraction=frac(x), assume_debt=True, **k)
    if kids:
        k = kids[0]
        add("S03", f"{main.name} 즉시 증여 (자녀, 10억 상당)", [g(k, 10 * EOK, donor_pays_tax=True)])
        if T > 5:
            add("S04", f"{main.name} 5년 후 증여 (자녀, 10억 상당)", [g(k, 10 * EOK, 5, donor_pays_tax=True)])
        if T > 10:
            add("S05", "10년 단위 분할 증여", [g(k, 6 * EOK, 0, donor_pays_tax=True), g(k, 6 * EOK, 10, donor_pays_tax=True)])
        debt = [(a, x) for a, x in _owners(fam) if x.loan + x.deposit > 0 and x.owner_id in {d, sp}
                and a.kind != AssetKind.HOME and not a.no_transfer]
        if debt:
            add("S08", "부담부증여 (자녀)", [Action(kind="gift_asset", year=0, source=x.owner_id, target=k, asset_id=a.id,
                                              assume_debt=True, donor_pays_tax=True) for a, x in debt])
        add("S09", "가족 간 2억 무이자 대여 (이익 연 1천만원 미만)", [
            Action(kind="borrow", year=0, source=d, asset_id=main.id, amount=int(2.5 * EOK)),
            Action(kind="family_loan", year=0, source=d, target=k, amount=int(2 * EOK), loan_rate=0),
            Action(kind="invest", year=0, source=k)] if val * .4 > h.loan + h.deposit + 2.5 * EOK else [])
        ex = [(a, x) for a, x in _owners(fam) if x.owner_id in kids and a.id != main.id and a.is_real_estate
              and a.kind != AssetKind.HOME and not a.no_transfer]
        if ex:
            a, x = ex[0]
            add("X01", f"{main.name}와 {a.name} 등가교환", [Action(kind="exchange", year=0, source=d, target=x.owner_id,
                asset_id=main.id, fraction=frac(a.market_value * x.share), other_asset_id=a.id)])
    if sp:
        add("S06", "배우자 6억 우선 이전", [Action(kind="gift_asset", year=0, source=d, target=sp, asset_id=main.id, fraction=frac(6 * EOK))])
    if grand:
        add("S07", "손자녀 4억 상당 세대생략 증여", [g(grand[0], 4 * EOK, donor_pays_tax=True)])
        if len(grand) > 1:
            add("S07b", "손자녀 전원 4억씩 세대생략 증여", [g(x, 4 * EOK, donor_pays_tax=True) for x in grand])
    for a, x in re:  # 자녀가 현금·은행 대출·부모에게 진 빚으로 지분을 산다
        if kids and not a.no_sale:
            v = a.market_value * x.share
            add("X02", f"{a.name} 일부를 자녀에게 매매 (대출과 분할 상환)", [Action(kind="related_sale", year=0, source=d, target=kids[0], asset_id=a.id,
                fraction=min(1.0, round(6 * EOK / v, 3)), vendor_loan=True, bank_loan=int(v)), Action(kind="invest", year=0, source=d)])
            break
    alone = [(a, x) for a, x in re if not a.no_sale and x.share == 1]
    if alone:
        main = alone[0][0]
        sale = [Action(kind="sell", year=0, source=d, asset_id=main.id), Action(kind="invest", year=0, source=d)]
        add("S10", f"{main.name} 매각 후 현금 증여·투자", sale[:1] + [
            Action(kind="gift_cash", year=0, source=d, target=x, amount=int(1.5 * EOK)) for x in kids + grand] + sale[1:])
        heirs = grand or kids
        if heirs:
            contrib = {x: 5_000_000 for x in heirs}
            head = [Action(kind="found_corp", year=0, source=heirs[0], shares=contrib)]
            add("S11", "자녀·손자녀 법인 + 매각대금 10억 무이자 대여 투자", [
                Action(kind="sell", year=0, source=d, asset_id=main.id, fraction=1), *head,
                Action(kind="family_loan", year=0, source=d, target=CORP, amount=int(10 * EOK), loan_rate=0),
                Action(kind="invest", year=0, source=CORP), Action(kind="invest", year=0, source=d)])
            if grand and kids:
                add("S12", "자녀 지주회사 + 손자녀 투자법인으로 나눠 매각대금 투자", [
                    Action(kind="sell", year=0, source=d, asset_id=main.id, fraction=1),
                    Action(kind="found_corp", year=0, source=kids[0], target="HC", shares={x: 10_000_000 for x in kids}),
                    Action(kind="found_corp", year=0, source=grand[0], target="IC", shares=contrib),
                    Action(kind="family_loan", year=0, source=d, target="HC", amount=int(8 * EOK), loan_rate=0),
                    Action(kind="family_loan", year=0, source=d, target="IC", amount=int(8 * EOK), loan_rate=0),
                    *[Action(kind="invest", year=0, source=x) for x in ("HC", "IC", d)]])
            rent = [(a, x) for a, x in _owners(fam) if a.kind == AssetKind.COMMERCIAL and not a.no_transfer and not a.no_sale
                    and fam.generation(x.owner_id) >= 1]
            rent = [(a, x) for a, x in rent if a.id != main.id]
            if rent:
                a0 = rent[0][0]
                own = [x for a, x in rent if a.id == a0.id]
                add("S11b", f"법인이 {a0.name} 매수 (대금 대여)", [*head,
                    Action(kind="sell", year=0, source=d, asset_id=main.id),
                    Action(kind="family_loan", year=0, source=d, target=CORP, amount=int(a0.market_value * .06)),
                    *[Action(kind="related_sale", year=0, source=x.owner_id, target=CORP, asset_id=a0.id, vendor_loan=True, loan_rate=.02, amount=1) for x in own]])
        if grand and kids:
            add("S13", f"{main.name} 매각 + 손자녀 증여 + 대여", [
                Action(kind="sell", year=0, source=d, asset_id=main.id),
                *[Action(kind="gift_cash", year=0, source=d, target=x, amount=int(2 * EOK)) for x in grand],
                Action(kind="family_loan", year=0, source=d, target=kids[0], amount=int(2 * EOK), loan_rate=0),
                Action(kind="invest", year=0, source=kids[0]), Action(kind="invest", year=0, source=d)])
    main = re[0][0]
    to = (grand or kids or [None])[0]
    if to:
        for op, ratio, label in (("<=", 1.0, "가격 하락 시"), (">=", 1.2, "20% 상승 시")):
            add(f"S14{'a' if op == '<=' else 'b'}", f"조건부 증여: {main.name} {label} 실행", [
                g(to, 4 * EOK, 1, donor_pays_tax=True).model_copy(update={
                    "trigger": Trigger(asset_id=main.id, op=op, ratio=ratio, until=min(10, T))})])
    return [p for p in P if p.actions or p.code in {"S01", "S02", "S15a", "S15b", "S15c"}]


def _corporate_templates(fam: Family, add, d: str, kids: list[str], grand: list[str]):
    """이미 있는 법인을 이용한 구조. 증자·감자·합병·지주회사 전환."""
    cash = {m.id: m.cash for m in fam.members}
    stakes = sorted((x for x in _stakes(fam) if x[1].owner_id == d), key=lambda x: -x[2])
    young = [x for x in kids + grand if cash[x] >= 3e7]
    for c, h, value in stakes[:1]:
        eq, heirs = equity(c.id), (kids or grand)
        if heirs:
            give = lambda f: [Action(kind="gift_asset", year=0, source=d, target=x, asset_id=eq, fraction=f, donor_pays_tax=True) for x in heirs[:1]]
            add("C01", f"{c.name} 주식 10억 상당 증여 (자녀)", give(min(1.0, round(10 * EOK / value, 3))))
            add("C02", f"{c.name} 주식 10년 간격 분할 증여", [a.model_copy(update={"year": y}) for y in (0, 10) if y < fam.assumptions.horizon
                                                      for a in give(min(1.0, round(5 * EOK / value, 3)))])
        if young:
            subs = {x: int(cash[x] * .7) for x in young}
            add("C03", f"{c.name} 제3자배정 증자 (자녀·손자녀, 평가액 발행)", [
                Action(kind="capital_increase", year=0, source=young[0], target=c.id, shares=subs)])
            add("C04", f"{c.name} 저가 증자 (평가액의 60%)", [
                Action(kind="capital_increase", year=0, source=young[0], target=c.id, shares=subs, price_ratio=.6)])
        if c.cash > 2 * EOK:
            f = min(.5, round(.6 * c.cash / value, 3))
            add("C05", f"{c.name} 유상감자 ({next(m.name for m in fam.members if m.id == d)} 주식 소각)", [
                Action(kind="capital_reduction", year=0, source=d, target=c.id, fraction=f)])
        if young:
            add("C08", f"지주회사 설립 후 {c.name} 주식 현물출자", [
                Action(kind="found_corp", year=0, source=young[0], target="HC", shares={x: int(cash[x] * .5) for x in young}),
                Action(kind="contribute", year=0, source=d, target="HC", asset_id=eq, fraction=1)])
    for i, (small, big) in enumerate(list(_mergeable(fam))[:2]):
        n = "" if i == 0 else "b"
        add(f"C06{n}", f"적격합병: {small.name} → {big.name}", [Action(kind="merge", year=0, source=small.id, target=big.id)])
        if i == 0:
            add("C07", f"비적격합병: {small.name} → {big.name}", [Action(kind="merge", year=0, source=small.id, target=big.id, qualified=False)])


# ── 탐색 ────────────────────────────────────────────────────

class Optimizer:
    def __init__(self, fam: Family, rules: RuleBook | None = None, settings: Settings = Settings()):
        self.fam, self.s = fam, settings
        self.rules = rules or RuleBook(date(fam.assumptions.base_year - 1, 12, 27))
        self.search_mk = build_market(fam, settings.search_paths, settings.seed)
        self.mk = build_market(fam, settings.paths, settings.seed + 1)
        self.evaluations = 0
        self.base = {}
        self.pruned: dict[str, int] = {}
        self.big: Result | None = None
        self.lead: dict | None = None  # 미세 조정 전 가장 나은 조합
        self.trace: list[dict] = []  # 탐색 단계마다 만든 조합 수와 그때까지 가장 나은 값

    def _simulate(self, plan: Plan, mk: Market) -> Result:
        self.evaluations += 1
        r = Simulator(self.fam, mk, self.rules, collect_log=True).run(plan)
        ids = {m.id: i for i, m in enumerate(self.fam.members)}
        live = lambda x, y: mk.death[ids[x]] >= max(y, 1) if x in ids else np.ones(mk.n, bool)
        r.alive_at = {(a.source, a.target, a.year): float((live(a.source, a.year) & (live(a.target, a.year) if a.target else True)).mean())
                      for a in plan.actions}
        return r

    def _screen(self, plan: Plan) -> bool:
        bad = [f.code for f in check_plan(self.fam, plan) if f.level == "reject"]
        for c in set(bad):
            self.pruned[c] = self.pruned.get(c, 0) + 1
        return not bad

    def _score(self, plan: Plan, bench: Result, keep_unfunded: bool = False):
        if not self._screen(plan):
            return None
        r = self._simulate(plan, self.search_mk)
        bad = {f.code for f in check_result(plan, r, bench) if f.level == "reject"}
        for c in bad:
            self.pruned[c] = self.pruned.get(c, 0) + 1
        if bad and not (keep_unfunded and bad <= FUNDING_CODES):
            return None
        m = measure(r, bench, self.s)
        loss = max(-m["wealth_vs_hold"], 0)
        return {"plan": plan, "tax": m["tax_pv"] + 2 * loss, "utility": m["utility"], "funded": not bad}

    def _log(self, step: str, tried: int, passed: list[dict]):
        ok = [x for x in passed if x["funded"]]
        self.trace.append({"step": step, "tried": tried, "passed": len(ok), "best_utility": max((x["utility"] for x in ok), default=None),
                           "best_tax": min((x["tax"] for x in ok), default=None)})

    def search(self) -> list[Plan]:
        bench = self._simulate(Plan(id="B", name="B"), self.search_mk)
        cfgs = [dict(spouse_share=s, bridge_loan=b) for s in ("legal", "deduction_max", "none") for b in (False, True)]
        scored = [x for c in cfgs if (x := self._score(Plan(id="c", name="c", **c), bench))]
        cfg = max(scored, key=lambda x: x["utility"])["plan"]
        base = self.base = dict(spouse_share=cfg.spouse_share, bridge_loan=cfg.bridge_loan)
        singles = [(a, x) for a in generate_atoms(self.fam)
                   if (x := self._score(Plan(id="s", name="s", actions=order(a), **base), bench, True))]

        def top(items, n, key=lambda i: i):
            a = sorted(items, key=lambda i: key(i)["tax"])[: (n + 1) // 2]
            b = sorted(items, key=lambda i: -key(i)["utility"])
            return a + [i for i in b if i not in a][: n - len(a)]

        # 단독으로는 재원이 없는 거래도 조합에서는 쓸모가 있다. 재원 조달 거래는 따로 자리를 보장한다.
        fund = [i for i in singles if i[0][0].kind in {"sell", "borrow"} and i[0][0].year == 0]
        rest = [i for i in singles if i not in fund]
        nf = max(2, self.s.pool // 3)
        pool = [a for a, _ in top(rest, self.s.pool - nf, lambda i: i[1]) + top(fund, nf, lambda i: i[1])]
        beam = top([x for _, x in singles], self.s.beam)
        self._log("거래 하나", len(generate_atoms(self.fam)), [x for _, x in singles])
        seen, archive = set(), [x for x in beam if x["funded"]]
        for _ in range(self.s.depth - 1):
            grown, tried = [], 0
            for b in beam:
                for a in pool:
                    acts = order([*b["plan"].actions, *a])
                    key = "|".join(sorted(v.model_dump_json() for v in acts))
                    if key in seen or len({v.model_dump_json() for v in acts}) < len(acts):
                        continue
                    seen.add(key)
                    tried += 1
                    x = self._score(Plan(id="b", name="b", actions=acts, **base), bench, True)
                    if x:
                        grown.append(x)
            if not grown:
                break
            beam = top(grown, self.s.beam)
            archive += top([x for x in grown if x["funded"]], self.s.beam * 2)
            self._log(f"거래 {_ + 2}개 조합", tried, grown)
        # 이산 후보에서 고른 해를 금액·지분·시점의 연속 공간에서 다시 다듬는다
        lead = {id(x): x for x in (max(archive, key=lambda i: i["utility"]), min(archive, key=lambda i: i["tax"]))} if archive else {}
        self.lead = max(archive, key=lambda i: i["utility"], default=None)
        tuned = [self.refine(x, bench, key) for x, key in zip(lead.values(), (lambda i: i["utility"], lambda i: -i["tax"]))]
        archive += [x for x in tuned if all(x["plan"].actions != y["plan"].actions for y in archive)]
        picks = top(archive, 10)
        plans = []
        for i, x in enumerate(picks):
            plans.append(x["plan"].model_copy(update={"id": f"O-{i + 1:02d}", "code": "OPT",
                                                      "name": describe(self.fam, x["plan"])}))
        # 조건부 버전: 가장 좋은 증여 조합의 시점을 가격 조건으로 바꾼다
        for p in plans[:4]:
            gifts = [a for a in p.actions if a.kind == "gift_asset"]
            if not gifts:
                continue
            g = gifts[0]
            trig = g.model_copy(update={"year": 1, "trigger": Trigger(
                asset_id=g.asset_id, op="<=", ratio=1.05, until=min(self.fam.assumptions.horizon, 10))})
            plans.append(p.model_copy(update={"id": f"{p.id}c", "code": "S14", "name": f"{p.name} (증여는 가격 조건 충족 시)",
                                              "actions": [trig if a is g else a for a in p.actions]}))
        return plans

    def refine(self, start: dict, bench: Result, key, budget: int = 48) -> dict:
        """좌표별 패턴 탐색. 한 번에 한 거래의 지분·금액·시점만 바꾸고, 나아지지 않으면 보폭을 줄인다."""
        best, step, tried, passed = start, .4, 0, [start]
        while tried < budget and step > .04:
            moved = False
            for i, a in enumerate(best["plan"].actions):
                if a.trigger or a.kind in {"invest", "sell", "found_corp"}:
                    continue
                opts = []
                for m in (1 + step, 1 / (1 + step)):
                    if a.asset_id and a.kind != "borrow":
                        opts.append({"fraction": round(min(1.0, a.fraction * m), 4), **({"bank_loan": int(a.bank_loan * m)} if a.bank_loan else {})})
                    elif a.amount:
                        opts.append({"amount": int(a.amount * m)})
                if step > .2:
                    opts += [{"year": y} for y in (a.year - 2, a.year + 2) if 0 <= y < self.fam.assumptions.horizon]
                for change in opts:
                    if tried >= budget or all(getattr(a, k) == v for k, v in change.items()):
                        continue
                    tried += 1
                    acts = [x.model_copy(update=change) if j == i else x for j, x in enumerate(best["plan"].actions)]
                    x = self._score(best["plan"].model_copy(update={"actions": order(acts)}), bench)
                    if x:
                        passed.append(x)
                        if key(x) > key(best) * (1 + 1e-6 * (1 if key(best) > 0 else -1)):
                            best, moved = x, True
                            break
                if moved:
                    break
            if not moved:
                step /= 2
        self._log("금액·지분·시점 미세 조정", tried, passed)
        return best

    def repair(self, plan: Plan, bench: Result) -> dict | None:
        """수리계획의 답은 단순화한 문제의 답이다. 실제 시뮬레이터에서 실행되는 가장 큰 규모로 줄인다."""
        best = None
        givers = {a.source for a in plan.actions}
        views = [plan.actions, [a for a in plan.actions if a.year == 0]] + ([[a for a in plan.actions if a.source == g] for g in sorted(givers)] if len(givers) > 1 else [])
        for part in views:
            for k in (1.0, .85, .7, .55, .4, .25) if part else ():
                acts = [a.model_copy(update={"fraction": round(a.fraction * k, 4)}) if a.kind == "gift_asset" else a.model_copy(update={"amount": int(a.amount * k)}) for a in part]
                x = self._score(plan.model_copy(update={"actions": order(acts)}), bench)
                if x and (best is None or x["utility"] > best["utility"]):
                    best = x
        return best

    def confirm(self, x: dict) -> dict | None:
        """작은 표본에서는 통과했지만 최종 표본에서 걸리는 계획은 규모를 줄여 다시 본다."""
        self.big = self.big or self._simulate(Plan(id="B", name="B"), self.mk)
        for k in (1.0, .9, .75, .6, .45):
            acts = [a.model_copy(update={"fraction": round(a.fraction * k, 4)}) if a.kind == "gift_asset" and k < 1 else a for a in x["plan"].actions]
            p = x["plan"].model_copy(update={"actions": acts})
            if not any(f.level == "reject" for f in check_result(p, self._simulate(p, self.mk), self.big)):
                return {**x, "plan": p}
        return None

    def bayes(self, start: dict, bench: Result, budget: int = 48) -> tuple[dict, int]:
        """가장 나은 조합의 금액과 시점을 Gaussian process로 다시 찾는다. 미세 조정과 같은 횟수를 쓴다."""
        acts, last, memo = start["plan"].actions, min(self.fam.assumptions.horizon - 1, 12), {}
        slots = [(i, "size") for i, a in enumerate(acts) if a.kind not in {"invest", "sell", "found_corp"} and not a.trigger and (a.asset_id or a.amount)]
        slots += [(i, "year") for i, a in enumerate(acts) if a.kind in {"gift_asset", "gift_cash"} and not a.trigger]
        slots = slots[:8]
        if not slots:
            return start, 0

        def plan(u) -> Plan:
            new = list(acts)
            for v, (i, what) in zip(u, slots):
                a = new[i]
                if what == "year":
                    new[i] = a.model_copy(update={"year": int(round(v * last))})
                elif a.asset_id and a.kind != "borrow":
                    m = 4 ** (2 * v - 1)
                    new[i] = a.model_copy(update={"fraction": round(min(1.0, a.fraction * m), 4), **({"bank_loan": int(a.bank_loan * m)} if a.bank_loan else {})})
                else:
                    new[i] = a.model_copy(update={"amount": int(a.amount * 4 ** (2 * v - 1))})
            return start["plan"].model_copy(update={"actions": order(new)})

        def f(u):
            x = self._score(plan(u), bench)
            memo[tuple(u)] = x
            return x["utility"] if x else None

        x0 = np.array([.5 if w == "size" else min(acts[i].year / last, 1.0) for i, w in slots])
        u, _, tried = mathopt.bayes(f, len(slots), x0, budget)
        found = memo.get(tuple(u))
        return (found if found and found["utility"] > start["utility"] else start), tried

    def lab(self, bench: Result) -> tuple[list[Plan], list[dict]]:
        """같은 문제를 다른 최적화 기법으로 풀어 후보를 더한다. 채택 여부는 다른 후보와 똑같이 최종 표본으로 정한다."""
        elder = _elder(self.fam)
        sp = next(m.spouse_id for m in self.fam.members if m.id == elder)
        plans, rows = [], []
        n0 = self.evaluations
        for r in mathopt.solve_all(self.fam, self.rules, self.search_mk, [d for d in (elder, sp) if d], self.base):
            t = time()
            x = self.repair(r["plan"], bench) if r["plan"].actions else None
            row = {k: r[k] for k in ("method", "gap", "variables", "constraints", "seconds")} | {k: r[k] for k in ("binaries", "regret", "cases") if k in r}
            row |= {"model_tax": None if r["method"] == "ROBUST" else r["objective"], "plan_id": None}
            x = x and self.confirm(self.refine(x, bench, lambda i: i["utility"], 24))
            if x:
                plans.append(x["plan"].model_copy(update={"id": f"M-{r['method']}", "code": "OPT", "name": describe(self.fam, x["plan"])}))
                row["plan_id"] = plans[-1].id
            row |= {"evaluations": self.evaluations - n0, "seconds": round(row["seconds"] + time() - t, 1)}
            n0 = self.evaluations
            rows.append(row)
        if self.lead:
            t = time()
            x, tried = self.bayes(self.lead, bench)
            x = self.confirm(x) or self.lead
            plans.append(x["plan"].model_copy(update={"id": "M-BAYES", "code": "OPT", "name": describe(self.fam, x["plan"])}))
            rows.append({"method": "BAYES", "plan_id": "M-BAYES", "evaluations": tried, "seconds": round(time() - t, 1)})
        return plans, rows

    def fund(self, plan: Plan, bench: Result) -> Plan:
        """세금 재원이 없는 계획에 매각이나 담보대출을 붙여 본다. 가능한 것 중 효용이 가장 높은 것을 쓴다."""
        if not self._screen(plan):
            return plan
        bad = {f.code for f in check_result(plan, self._simulate(plan, self.search_mk), bench) if f.level == "reject"}
        if not bad or not bad <= FUNDING_CODES:
            return plan
        first = min(a.year for a in plan.actions)
        payers = {a.source for a in plan.actions} | {a.target for a in plan.actions if a.target}
        best = None
        names = {m.id: m.name for m in self.fam.members}
        for a, h in _owners(self.fam):
            if h.owner_id not in payers or not a.is_real_estate or a.kind == AssetKind.HOME:
                continue
            tries = [(Action(kind="borrow", year=first, source=h.owner_id, asset_id=a.id, amount=int(x * EOK)),
                      f"{names[h.owner_id]} {a.name} 담보대출 {x}억") for x in (1, 2, 4)]
            tries = [([act], text) for act, text in tries]
            if not a.no_sale and not a.no_transfer and h is a.holdings[0] and a.id not in {x.asset_id for x in plan.actions}:
                tries.append((whole_sale(a, first), f"{a.name} 매각"))
            for acts, text in tries:
                p = plan.model_copy(update={"actions": order([*acts, *(x for x in plan.actions if x not in acts)]), "name": f"{plan.name} [재원: {text}]"})
                x = self._score(p, bench)
                if x and (best is None or x["utility"] > best["utility"]):
                    best = x
        return best["plan"] if best else plan

    def evaluate(self, plan: Plan, bench: Result) -> Evaluated:
        f = check_plan(self.fam, plan)
        if any(x.level == "reject" for x in f):
            return Evaluated(plan, bench, {}, f)
        r = self._simulate(plan, self.mk)
        return Evaluated(plan, r, measure(r, bench, self.s), f + check_result(plan, r, bench))

    def run(self, extra: list[Plan] = (), late: Callable[[], list[Plan]] = list) -> dict:
        """extra는 재원까지 붙여 보는 사용자 계획, late는 탐색이 끝난 뒤에 받는 다른 엔진의 답이다."""
        bench = self._simulate(Plan(id="T-S01", code="S01", name="현재 구조 유지·상속"), self.mk)
        small = self._simulate(Plan(id="B", name="B"), self.search_mk)
        plans = [self.fund(p, small) for p in template_plans(self.fam)] + list(extra)
        t, n = time(), self.evaluations
        found = self.search()
        beam = {"method": "BEAM", "evaluations": self.evaluations - n, "seconds": round(time() - t, 1)}
        extra_plans, methods = self.lab(small)
        ev = [self.evaluate(p, bench) for p in plans + found + extra_plans + late()]
        beam["plan_id"] = max((e for e in ev if not e.rejected and e.plan.id.startswith("O-")), key=lambda e: e.metrics["utility"], default=ev[0]).plan.id
        methods = [beam, *methods]
        elder = _elder(self.fam)
        rows, info = design.compare(self, bench, small, elder, _next(self.fam, elder, 1), _next(self.fam, elder, 2))
        ev += [s.evaluated for s in rows]
        ok = [e for e in ev if not e.rejected]
        hold = next(e for e in ok if e.plan.code == "S01")
        nw0 = hold.result.wealth[0].mean()

        def worth_it(e: Evaluated) -> bool:
            m = e.metrics
            need = self.s.min_benefit * nw0
            return m["wealth_vs_hold"] - 2 * m["wealth_vs_hold_se"] > need and m["tax_vs_hold"] < 0

        sound = [e for e in ok if e.metrics["wealth_vs_hold"] >= 0 or e is hold]
        stage1 = min(sound, key=lambda e: e.metrics["tax_pv"])
        limit = stage1.metrics["tax_pv"] * (1 + self.s.tax_tolerance)
        near = [e for e in sound if e.metrics["tax_pv"] <= limit]
        stage2 = max(near, key=lambda e: e.metrics["utility"])
        corp_ids = {c.id for c in self.fam.corporations}
        corp = lambda e: any(a.kind == "found_corp" or a.target in corp_ids or (a.asset_id or "").endswith("_EQ") for a in e.plan.actions)
        cond = lambda e: any(a.trigger for a in e.plan.actions)
        pick = lambda xs, key: max(xs, key=key) if xs else None
        slots = {
            "max_tax_saving": stage1,
            "balanced": stage2,
            "conservative": min(ok, key=lambda e: (e.metrics["es95"] + self.s.liquidity_aversion * e.metrics["max_gap"])),
            "family_corporation": pick([e for e in ok if corp(e)], lambda e: e.metrics["utility"]),
            "personal_only": pick([e for e in ok if not corp(e) and e is not hold], lambda e: e.metrics["utility"]),
            "conditional": pick([e for e in ok if cond(e)], lambda e: e.metrics["utility"]),
        }
        ok_worth = {e.plan.id: worth_it(e) for e in ok}
        rules = self.rules.params(date(self.fam.assumptions.base_year, 12, 31))
        corporate = design.report(rows, info, slots["personal_only"], hold, ok_worth, nw0, rules, self.fam.assumptions.corp_annual_cost)
        front = pareto([e for e in ok])
        return {"benchmark": hold, "evaluated": ev, "slots": slots, "pareto": front,
                "corporate": corporate, "worth_it": ok_worth, "stage1_limit": limit,
                "evaluations": self.evaluations, "pruned": self.pruned, "trace": self.trace, "methods": methods}

    def order_sensitivity(self, plan: Plan) -> list[dict]:
        """같은 거래들의 실행 연도를 서로 바꿨을 때의 결과."""
        core = [a for a in plan.actions if a.kind != "invest"]
        years = [a.year for a in core]
        if len(set(years)) < 2:
            return []
        bench = self._simulate(Plan(id="B", name="B"), self.search_mk)
        out, seen = [], set()
        for perm in permutations(years):
            if perm in seen or len(seen) >= 24:
                continue
            seen.add(perm)
            moved = [a.model_copy(update={"year": y}) for a, y in zip(core, perm)]
            when = {}
            for a in moved:
                if a.kind in {"sell", "found_corp"}:
                    when[(a.target or CORP) if a.kind == "found_corp" else a.source] = a.year
            inv = [a.model_copy(update={"year": when.get(a.source, a.year)}) for a in plan.actions if a.kind == "invest"]
            p = plan.model_copy(update={"actions": order(moved + inv)})
            r = self._simulate(p, self.search_mk)
            if any(f.level == "reject" for f in check_result(p, r, bench)):
                continue
            out.append({"order": [f"{self.fam.assumptions.base_year + a.year}년 {label(self.fam, a)}" for a in p.actions if a.kind != "invest"],
                        "is_current": perm == tuple(years), "tax_pv": float(r.tax_pv.mean()),
                        "wealth": float(r.settled.mean())})
        return sorted(out, key=lambda x: x["tax_pv"])[:6]

    def robustness(self, plan: Plan, n: int = 1000) -> list[dict]:
        """가정이 틀렸을 때도 보유보다 나은지 본다. 같은 시나리오의 보유 전략과 비교한다."""
        A = self.fam.assumptions
        price = lambda d: {"assets": [a.model_copy(update={"price": a.price.model_copy(update={"mu": a.price.mu + d})})
                                      for a in self.fam.assets]}
        ass = lambda **k: {"assumptions": A.model_copy(update=k)}
        cases = [("기본 가정", {}, None), ("부동산 상승률 -3%p", price(-.03), None), ("부동산 상승률 +3%p", price(.03), None),
                 ("조기 상속 (사망력 2배)", ass(mortality="stress"), None),
                 ("분석기간 내 사망 없음", ass(mortality="fixed", fixed_death_year={}), None),
                 ("투자수익률 -2%p", ass(portfolio_mu=A.portfolio_mu - .02), None),
                 ("꼬리 의존 (t-copula, 자유도 4)", ass(t_dof=4.0), None),
                 ("현행법 유지 (2028 개정 미반영)", {}, "current")]
        rows = []
        for name, patch, mode in cases:
            fam = self.fam.model_copy(update=patch)
            rb = RuleBook(self.rules.as_of, mode) if mode else self.rules
            sim = Simulator(fam, build_market(fam, n, self.s.seed + 2), rb)
            h, r = sim.run(Plan(id="B", name="B")), sim.run(plan)
            dw, se = pair_stats(r.settled - h.settled)
            rows.append({"case": name, "wealth_vs_hold": dw, "se": se, "tax_vs_hold": float((r.tax_pv - h.tax_pv).mean())})
        return rows


def pareto(items: list[Evaluated]) -> list[str]:
    v = np.array([[e.metrics["tax_pv"], -e.metrics["wealth_mean"], e.metrics["es95"], e.metrics["max_gap"]] for e in items])
    keep = []
    for i, e in enumerate(items):
        dominated = ((v <= v[i]).all(1) & (v < v[i]).any(1)).any()
        if not dominated:
            keep.append(e.plan.id)
    return keep


VERB = {"gift_asset": "증여", "gift_cash": "현금증여", "sell": "매각", "related_sale": "가족매매", "exchange": "교환",
        "family_loan": "대여", "found_corp": "법인설립", "invest": "투자", "borrow": "담보대출", "repay": "대출 상환", "corp_gift": "현금 증여", "capital_increase": "증자",
        "contribute": "현물출자", "capital_reduction": "주식소각(감자)", "merge": "합병"}
NEW_CORPS = {CORP: "가족법인", "HC": "지주회사", "IC": "투자법인"}


def corp_names(fam: Family, plans: list[Plan] = ()) -> dict[str, str]:
    """법인과 법인 지분의 표시 이름. 계획에서 새로 세우는 법인까지 포함한다."""
    n = {c.id: c.name for c in fam.corporations}
    for p in plans:
        for a in p.actions:
            if a.kind == "found_corp":
                n.setdefault(a.target or CORP, NEW_CORPS.get(a.target or CORP, a.target))
    n.setdefault(CORP, NEW_CORPS[CORP])
    return n | {equity(k): f"{v} 주식" for k, v in n.items()}


def label(fam: Family, a: Action) -> str:
    corp = corp_names(fam) | NEW_CORPS | {equity(k): f"{v} 주식" for k, v in NEW_CORPS.items()}
    names = {m.id: m.name for m in fam.members} | corp
    asset = {x.id: x.name for x in fam.assets} | corp
    at = "" if a.price_ratio == 1 else f" (평가액의 {a.price_ratio * 100:.0f}%)"
    if a.kind == "found_corp":
        return f"{names.get(a.target or CORP, a.target)} 설립 ({', '.join(names.get(k, k) for k in a.shares)} 출자)"
    if a.kind == "capital_increase":
        return f"{names.get(a.target, a.target)} 증자 {sum(a.shares.values()) / EOK:.1f}억: {', '.join(names.get(k, k) for k in a.shares)}{at}"
    if a.kind == "capital_reduction":
        who = "전 주주 균등" if a.source == a.target else names[a.source]
        return f"{names.get(a.target, a.target)} 감자: {who} 주식 {a.fraction * 100:.0f}% 소각{at}"
    if a.kind == "merge":
        return f"{'적격' if a.qualified else '비적격'}합병: {names.get(a.source, a.source)} → {names.get(a.target, a.target)}{'' if a.price_ratio == 1 else f' (공정비율의 {a.price_ratio * 100:.0f}%)'}"
    what = f"{asset.get(a.asset_id, '')} {'' if a.fraction == 1 else f'보유분의 {a.fraction * 100:.0f}% '}" if a.asset_id else f"{a.amount / EOK:.1f}억 " if a.amount else ""
    if a.kind == "invest":
        return f"{names.get(a.source, a.source)} 남은 현금을 금융자산에 투자"
    if a.kind == "related_sale":
        what += f"(시가의 {a.price_ratio * 100:.0f}%) " if a.price_ratio != 1 else ""
    who = names.get(a.source, a.source) + (f"→{names.get(a.target, a.target)}" if a.target else "")
    return f"{who} {'해마다 ' if a.repeat > 1 else ''}{what}{VERB[a.kind]}{f' ({a.repeat}년 동안)' if a.repeat > 1 else ''}"


def heir_sales(fam: Family, plan: Plan) -> list[str]:
    names = {a.id: a.name for a in fam.assets}
    return [f"{names.get(k, k)}: 물려받은 뒤 {'6개월 안에' if v == 0 else f'{v}년째에'} 매각" for k, v in plan.sell_after.items()]


def describe(fam: Family, plan: Plan) -> str:
    return " + ".join(f"{fam.assumptions.base_year + a.year}년 {label(fam, a)}" for a in plan.actions if a.kind != "invest") + "".join(f" + {x}" for x in heir_sales(fam, plan)) or "보유"
