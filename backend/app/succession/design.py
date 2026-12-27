"""가족법인을 만든다면 주주를 누구로, 몇 개로, 얼마를 빌려줄지 비교한다.

모든 구조가 같은 자산을 팔아 재원을 만든다. 구조마다 대여금은 따로 고른다(탐색 표본).
최종 숫자는 보고용 표본으로 다시 계산하고, 법인 없이 하는 최선의 전략과 비교한다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import Action, AssetKind, Family, Plan

EOK = 1e8
CAPITAL = 10_000_000
LOANS = (3, 5, 10, 15, 20, 30)


@dataclass
class Corp:
    name: str
    weights: dict[str, float]  # 주주 -> 지분율


@dataclass
class Structure:
    key: str
    title: str
    corps: list[Corp]
    loan: float = 0
    asset: str | None = None  # 법인이 사는 부동산
    evaluated: object = None
    reason: str = ""
    extra: dict = field(default_factory=dict)


def _even(xs: list[str]) -> dict[str, float]:
    return {x: 1 / len(xs) for x in xs}


def structures(fam: Family, elder: str, kids: list[str], grand: list[str]) -> list[Structure]:
    name = {m.id: m.name for m in fam.members}
    taken = set(name.values()) | {a.name for a in fam.assets} | {c.name for c in fam.corporations}

    def corp(label: str, weights: dict[str, float]) -> Corp:
        n, i = label, 2
        while n in taken:
            n, i = f"{label} {i}", i + 1
        taken.add(n)
        return Corp(n, weights)

    out: list[Structure] = []
    if kids:
        out.append(Structure("kids", "자녀가 주주인 법인 1개", [corp("자녀 법인", _even(kids))]))
    if grand:
        out.append(Structure("grand", "손자녀가 주주인 법인 1개", [corp("손자녀 법인", _even(grand))]))
    if kids and grand:
        for w in (.2, .5, .8):
            mix = {k: w / len(kids) for k in kids} | {g: (1 - w) / len(grand) for g in grand}
            out.append(Structure(f"mix{w * 100:.0f}", f"자녀 {w * 100:.0f}%, 손자녀 {100 - w * 100:.0f}% 공동 법인 1개", [corp(f"공동 법인 {w * 10:.0f}대{10 - w * 10:.0f}", mix)]))
        out.append(Structure("layers", "자녀 법인과 손자녀 법인 따로", [corp("자녀 세대 법인", _even(kids)), corp("손자녀 세대 법인", _even(grand))]))
    for key, label, xs in (("each_grand", "손자녀마다", grand), ("each_kid", "자녀마다", kids)):
        if 2 <= len(xs) <= 4:
            out.append(Structure(key, f"{label} 법인 1개씩 (모두 {len(xs)}개)", [corp(f"{name[x]} 법인", {x: 1.0}) for x in xs]))
    by = {m.id: m for m in fam.members}
    homes = [[k, *[g for g in grand if k in by[g].parent_ids]] for k in kids]
    if 2 <= len(homes) <= 4 and any(len(h) > 1 for h in homes):
        out.append(Structure("homes", f"자녀 집안마다 법인 1개씩 (모두 {len(homes)}개)", [corp(f"{name[h[0]]} 집안 법인", _even(h)) for h in homes]))
    out.append(Structure("elder", f"{name[elder]} 본인이 주주인 법인 1개", [corp(f"{name[elder]} 1인 법인", {elder: 1.0})]))
    return out


def _sell(a) -> list[Action]:
    """남에게는 통째로만 판다. 공동소유면 모두 함께 판다."""
    return [Action(kind="sell", year=0, source=h.owner_id, asset_id=a.id) for h in a.holdings]


def _found(fam: Family, elder: str, s: Structure) -> list[Action]:
    """자본금이 없는 주주에게는 납입금을 먼저 증여한다. 증여 기록은 증여세 합산에 그대로 들어간다."""
    cash = {m.id: m.cash for m in fam.members}
    need: dict[str, int] = {}
    found = []
    for c in s.corps:
        shares = {k: max(1, round(CAPITAL * w)) for k, w in c.weights.items()}
        for k, v in shares.items():
            need[k] = need.get(k, 0) + v
        found.append(Action(kind="found_corp", year=0, source=next(iter(shares)), target=c.name, shares=shares))
    gifts = [Action(kind="gift_cash", year=0, source=elder, target=k, amount=v) for k, v in need.items() if k != elder and cash[k] < v]
    return gifts + found


def _cash_plan(fam: Family, elder: str, s: Structure, sale: list[Action], loan: float) -> list[Action]:
    heads = sum(len(c.weights) for c in s.corps)
    lend = [Action(kind="family_loan", year=0, source=elder, target=c.name, amount=int(loan * len(c.weights) / heads), loan_rate=0) for c in s.corps]
    return [*sale, *_found(fam, elder, s), *lend, *[Action(kind="invest", year=0, source=x) for x in (*[c.name for c in s.corps], elder)]]


def compare(opt, bench, small, elder: str, kids: list[str], grand: list[str]) -> tuple[list[Structure], dict | None]:
    """bench는 보고용 표본, small은 탐색용 표본의 보유 전략이다."""
    fam: Family = opt.fam
    me = next(m for m in fam.members if m.id == elder)
    if not kids and not grand:
        return [], None
    mine = [(a, h) for a in fam.assets for h in a.holdings if h.owner_id == elder and a.is_real_estate and a.kind != AssetKind.HOME]
    sellable = sorted((x for x in mine if not x[0].no_sale and not x[0].no_transfer), key=lambda x: -x[0].market_value * x[1].share)
    sales = [([], me.cash * .8, "가진 현금")] if me.cash >= 3.5 * EOK else []
    for a, h in sellable[:3]:
        sales.append((_sell(a), me.cash * .5 + (a.market_value * h.share - h.loan - h.deposit) * .95, f"{a.name} 매각"))
    # 빌려서 투자하는 구조는 위험이 크다. 팔 자산도 현금도 없을 때만 담보대출을 재원으로 본다
    for a, h in [] if sales else sorted((x for x in mine if not x[0].no_transfer), key=lambda x: -x[0].market_value * x[1].share)[:2]:
        room = a.market_value * h.share * fam.assumptions.bridge_ltv - h.loan - h.deposit
        if room * .95 >= LOANS[0] * EOK:
            sales.append(([Action(kind="borrow", year=0, source=elder, asset_id=a.id, amount=int(room * .95))], room * .95, f"{a.name} 담보대출"))
    make = lambda s, acts: Plan(id="d", name=s.title, code="CORP", actions=acts, **opt.base)
    all_ = structures(fam, elder, kids, grand)

    def best_loan(s: Structure, sale, room):
        found = [(x, l) for l in LOANS if l * EOK <= room and (x := opt._score(make(s, _cash_plan(fam, elder, s, sale, l * EOK)), small))]
        return max(found, key=lambda x: x[0]["utility"], default=None)

    # 재원: 대표 구조 하나로 무엇을 팔지 정하고 모든 구조에 똑같이 쓴다
    probe = next((s for s in all_ if s.key == "grand"), all_[0])
    tried = [(r, sale) for sale in sales if (r := best_loan(probe, sale[0], sale[1]))]
    if not tried:
        return [], {"reason": "법인에 넣을 돈을 만들 수 없어요. 팔아도 되는 자산이 있거나 현금이 3억 5천만원 이상이어야 비교할 수 있어요."}
    _, (sale, room, text) = max(tried, key=lambda x: x[0][0]["utility"])

    for s in all_:
        hit = best_loan(s, sale, room)
        # 통과한 금액이 없으면 넣을 수 있는 가장 큰 금액의 결과와 이유를 보여 준다
        s.loan = (hit[1] if hit else max((l for l in LOANS if l * EOK <= room), default=LOANS[0])) * EOK
        s.evaluated = opt.evaluate(make(s, _cash_plan(fam, elder, s, sale, s.loan)), bench)
    alone = Structure("none", f"법인 없이 {me.name} 명의로 투자", [])
    alone.evaluated = opt.evaluate(make(alone, [*sale, Action(kind="invest", year=0, source=elder)]), bench)

    ok = [s for s in all_ if not s.evaluated.rejected]
    single = max((s for s in ok if len(s.corps) == 1 and s.key != "elder"), key=lambda s: s.evaluated.metrics["utility"], default=None)
    # 임대 부동산을 법인이 사는 경우. 받을 사람을 정한 자산은 그 사람들이 주주인 법인이 산다
    if single:
        name = {m.id: m.name for m in fam.members}
        young = [*kids, *grand]
        for a, h in sorted((x for x in mine if x[0].kind == AssetKind.COMMERCIAL and not x[0].no_sale and not x[0].no_transfer), key=lambda x: -x[0].market_value)[:3]:
            c, title = single.corps[0], f"{single.title}, {a.name} 매수"
            if a.recipients is not None:
                allowed = [x for x in young if x in a.recipients]
                if not allowed:
                    continue
                c = Corp(f"{a.name} 법인", _even(allowed))
                title = f"{'·'.join(name[x] for x in allowed)}이 주주인 법인이 {a.name} 매수"
            s = Structure(f"buy_{a.id}", title, [Corp(c.name, c.weights)], asset=a.id)
            value = a.market_value * h.share
            funds = [[]] + [_sell(o) for o, _ in sellable if o.id != a.id][:3] + [
                [Action(kind="borrow", year=0, source=elder, asset_id=o.id, amount=int(value * .2))] for o, _ in mine if o.id != a.id and not o.no_transfer][:2]
            trial = []
            for part in (.07, .15):
                deal = [Action(kind="family_loan", year=0, source=elder, target=c.name, amount=int(value * part)),
                        Action(kind="related_sale", year=0, source=elder, target=c.name, asset_id=a.id, vendor_loan=True, loan_rate=.02)]
                trial += [(make(s, [*x, *_found(fam, elder, s), *deal, Action(kind="invest", year=0, source=elder)]), part) for x in funds]
            hit = max(((r, part) for p, part in trial if (r := opt._score(p, small))), key=lambda r: r[0]["utility"], default=None)
            s.evaluated = opt.evaluate(hit[0]["plan"] if hit else trial[-1][0], bench)
            s.loan = value * (1 + (hit[1] if hit else trial[-1][1]))
            all_.append(s)
    for i, s in enumerate([alone, *all_]):
        e = s.evaluated
        e.plan = e.plan.model_copy(update={"id": f"D-{i:02d}"})
        if e.rejected:
            s.reason = next(f.message for f in e.findings if f.level == "reject")
    return [alone, *all_], {"funding": text}


def report(rows: list[Structure], info: dict | None, personal, hold, worth: dict, nw0: float, params: dict, annual_cost: int) -> dict | None:
    """화면과 보고서용 요약. 최선의 법인 구조를 법인 없는 최선의 전략과 비교한다."""
    if info is None:
        return None
    if not rows:
        return {"verdict": "unavailable", "reason": info["reason"], "rows": []}
    fair, limit = params["free_loan"]["fair_rate"], params["specific_corporation"]["threshold"]
    score = lambda s: s.evaluated.metrics["utility"]
    corp = [s for s in rows if s.corps and not s.evaluated.rejected]
    good = [s for s in corp if worth.get(s.evaluated.plan.id)]
    best = max(good or corp, key=score, default=None)
    ref = personal or hold
    out = []
    for s in rows:
        e, m = s.evaluated, s.evaluated.metrics
        heads = sum(len(c.weights) for c in s.corps) or 1
        lend = lambda c: s.loan if s.asset else s.loan * len(c.weights) / heads
        out.append({
            "key": s.key, "title": s.title, "plan_id": e.plan.id, "count": len(s.corps), "asset": s.asset, "loan": s.loan if s.corps else 0,
            "status": "rejected" if e.rejected else "beneficial" if worth.get(e.plan.id) else "not_beneficial", "reason": s.reason,
            "corps": [{"name": c.name, "loan": lend(c), "shareholders": [{"id": k, "share": w} for k, w in c.weights.items()]} for c in s.corps],
            "annual_cost": len(s.corps) * annual_cost,
            # 무이자·저리 대여로 주주 한 사람이 1년에 얻는 이익. 기준금액 이상이면 증여로 과세된다
            "deemed": 0 if s.asset else max((lend(c) * fair * w for c in s.corps for k, w in c.weights.items()), default=0),
            "metrics": None if e.rejected else {k: m[k] for k in ("tax_vs_hold", "wealth_vs_hold", "p_shortfall", "utility")}})
    if best is None:
        return {"verdict": "unavailable", "reason": "모든 법인 구조가 자금이나 실질 요건을 통과하지 못했어요.", "rows": out, "funding": info["funding"]}
    b, p = best.evaluated.metrics, ref.metrics
    near = .005 * nw0
    diff = b["utility"] - p["utility"]
    verdict = "corporation" if diff > near and best in good else "similar" if abs(diff) <= near and best in good else "personal"
    return {"verdict": verdict, "best": best.evaluated.plan.id, "personal": ref.plan.id, "funding": info["funding"], "deemed_limit": limit,
            "wealth_vs_personal": b["wealth_vs_hold"] - p["wealth_vs_hold"], "tax_vs_personal": b["tax_vs_hold"] - p["tax_vs_hold"],
            "close": [s.evaluated.plan.id for s in corp if s is not best and abs(score(s) - score(best)) <= near], "rows": out}
