"""API와 보고서가 함께 쓰는 분석 결과 조립. 여기서 새 숫자를 만들지 않는다."""
from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from typing import Callable, Literal, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from . import ENGINE_VERSION, explain
from . import frontier
from .model import AssetKind, Family, Plan
from .mortality import SOURCE as LIFE_TABLE
from .optimize import Evaluated, Optimizer, Settings, corp_names, describe, label
from .rulebook import RuleBook
from .simulate import PORTFOLIO, Simulator, build_market, correlation

SLOTS = {
    "max_tax_saving": "합법적 절세 효과 최대화", "balanced": "절세·자산성장 균형", "conservative": "보수적 자산보존",
    "family_corporation": "가족법인 활용", "personal_only": "법인 없이 개인 중심", "conditional": "시장 상황에 따른 조건부 승계",
}
RULES_BY_KIND = {
    "gift_asset": ["inh_gift_brackets", "gift_deduction", "generation_skip", "acquisition"],
    "burdened_gift": ["inh_gift_brackets", "gift_deduction", "generation_skip", "acquisition", "capital_gains", "non_business_land"],
    "gift_cash": ["inh_gift_brackets", "gift_deduction", "generation_skip"],
    "sell": ["capital_gains", "non_business_land", "income_brackets", "gift_carryover_basis"],
    "related_sale": ["capital_gains", "share_transfer", "unfair_transaction", "low_price_transfer", "acquisition"],
    "exchange": ["capital_gains", "non_business_land", "acquisition"],
    "family_loan": ["free_loan", "specific_corporation"], "contribution": ["corporate_income", "unlisted_share_valuation"],
    "capital_increase": ["capital_increase", "unlisted_share_valuation", "capital_registration"],
    "contribute": ["capital_increase", "unlisted_share_valuation", "share_transfer", "capital_gains", "acquisition"],
    "capital_reduction": ["capital_reduction", "unlisted_share_valuation", "financial_income"],
    "merge": ["merger", "merger_gift", "merger_acquisition", "unlisted_share_valuation"],
    "inheritance": ["inh_gift_brackets", "inheritance_deduction", "prior_gift_addback", "rapid_reinheritance", "installment", "family_business", "cohabiting_home"],
    "payment_in_kind": ["payment_in_kind"],
    "corp_gift": ["corporate_income", "specific_corporation", "prior_gift_addback"],
    "heir_sell": ["capital_gains", "non_business_land", "income_brackets"],
    "borrow": [], "repay": [], "invest": ["financial_income"],
}
LIMITATIONS = [
    "세법 규칙은 법령 원문과 숫자를 대조했지만(규칙 표의 '원문 대조'), 세무사 검토를 받은 규칙은 없다. 시행령이 아직 없는 2027년 이후 개정은 달라질 수 있다.",
    "합병: 적격 요건은 사용자가 고른 가정이다. 승계 결손금은 쓰지 않고, 분할·포괄적 주식교환·지주회사 과세이연은 계산하지 않는다.",
    "법인이 주주로서 불균등 증자·감자·합병의 이익을 주고받는 구조는 계산하지 못해 후보에서 뺀다.",
    "자본거래의 평가는 보충적 평가액을 쓴다. 실제 신고에는 감정·유사매매 가액이 우선할 수 있다.",
    "가업상속공제와 동거주택공제는 사용자가 요건을 갖췄다고 입력한 경우에만 적용하고, 공제 뒤 사후관리 위반으로 추징되는 세금은 계산하지 않는다.",
    "물납은 요건이 맞으면 허가된다고 가정한다. 실제로는 세무서장이 거절할 수 있다.",
    "물려받은 뒤 파는 계획은 공동상속인이 모두 동의하고 6개월 안에 시가로 팔린다고 가정한다. 비사업용 토지 판정의 상속 예외(5년 안 양도 등)는 반영하지 않아 그만큼 세금이 많게 나올 수 있다.",
    "법인에 해마다 주는 돈은 법인세, 주주별 1억원 기준, 5년 안 상속재산 합산을 계산한다. 나눠 준 것을 하나로 보는 과세와 주식 평가에 미치는 영향은 계산하지 않는다.",
    "주택을 가족끼리 사고파는 거래, 일시적 2주택·상속주택 특례, 1주택 재산세 특례세율은 계산하지 않는다.",
    "공익법인·재단 출연은 계산하지 않아 비교에 들어 있지 않다.",
    "보유세는 입력값이 있으면 그 값을, 없으면 공시가격으로 재산세와 종합부동산세를 계산한다. 공시가격은 시장가격과 같은 비율로 변한다고 가정하고 세부담 상한은 반영하지 않는다.",
    "분석기간 말에 생존한 부모·조부모는 그 시점에 상속이 일어난다고 보고 남은 세금을 확정한다.",
    "토지가 비사업용인지, 자산의 세법상 평가액이 얼마인지는 사용자 입력을 따른다.",
    "대출 심사는 담보 한도, 임대수입 배율, 소득 대비 상환액으로 만든 모형이다. 실제 승인과 금리는 은행마다 다르다.",
    "지역 자료는 시도 평균이다. 동네와 물건의 차이는 불확실성으로만 넣었고, 급매 할인은 자료가 없어 정한 가정이다.",
    "스트레스 시험은 충격이 왔을 때의 결과이고 그 일이 일어날 확률이 아니다.",
    "여러 최적화 기법을 함께 쓰지만 전체 문제의 전역 최적해임을 증명하지는 못한다. LP와 MIP의 증명은 단순화한 증여 배분 문제에만 해당한다.",
    "해외 거주자의 외국 세금(예: 독일 증여세)은 계산하지 않고 경고만 한다.",
]


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    family: Family
    paths: int = Field(4000, ge=200, le=20_000)
    depth: Literal["quick", "standard"] = "standard"
    seed: int = Field(20270101, ge=0, le=2**31 - 1)
    tax_tolerance: float = Field(.05, ge=0, le=.5)
    risk_aversion: float = Field(.25, ge=0, le=5)
    liquidity_aversion: float = Field(.5, ge=0, le=5)
    law_mode: Literal["current", "promulgated", "hypothetical"] = "promulgated"
    law_overrides: dict[str, dict[str, float | bool | list[float]]] = {}
    custom_plans: list[Plan] = Field([], max_length=5)
    engine: Literal["classic", "frontier"] = Field("classic", description="frontier는 확률적 다목적 최적화로 추천을 정하는 방식. 기존 엔진은 비교 기준")
    shortfall: float = Field(.05, ge=0, le=1, description="허용하는 유동성 부족 확률")


def balance_sheet(fam: Family) -> dict:
    rows = {m.id: {"id": m.id, "name": m.name, "cash": m.cash, "real_estate": 0, "financial": 0, "loans": 0,
                   "deposits": 0, "family_receivable": 0, "family_payable": 0, "corporate_equity": 0} for m in fam.members}
    nav = fam.corp_nav()
    corps = {c.id: {"id": c.id, "name": c.name, "cash": c.cash, "real_estate": 0, "financial": 0, "business": 0, "loans": 0,
                    "deposits": 0, "family_payable": 0, "corporate_equity": 0, "net_worth": round(nav[c.id]),
                    "shareholders": {h.owner_id: h.share for h in c.shareholders}} for c in fam.corporations}
    for c in fam.corporations:
        for h in c.shareholders:
            (rows.get(h.owner_id) or corps[h.owner_id])["corporate_equity"] += round(nav[c.id] * h.share)
    for a in fam.assets:
        for h in a.holdings:
            r = rows.get(h.owner_id) or corps[h.owner_id]
            r["real_estate" if a.is_real_estate else a.kind.value] += round(a.market_value * h.share)
            r["loans"] += h.loan
            r["deposits"] += h.deposit
    for l in fam.family_loans:
        rows[l.lender_id]["family_receivable"] += l.principal
        (rows.get(l.borrower_id) or corps[l.borrower_id])["family_payable"] += l.principal
    for r in rows.values():
        r["net_worth"] = (r["cash"] + r["real_estate"] + r["financial"] + r["family_receivable"] + r["corporate_equity"]
                          - r["loans"] - r["deposits"] - r["family_payable"])
    keys = ("cash", "real_estate", "financial", "loans", "deposits")
    total = {k: sum(r[k] for r in [*rows.values(), *corps.values()]) for k in keys}
    total["business"] = sum(c["business"] for c in corps.values())
    total["eliminated_corporate_equity"] = sum(r["corporate_equity"] for r in [*rows.values(), *corps.values()])
    total["eliminated_family_loans"] = sum(l.principal for l in fam.family_loans)
    total["net_worth"] = total["cash"] + total["real_estate"] + total["financial"] + total["business"] - total["loans"] - total["deposits"]
    return {"members": list(rows.values()), "corporations": list(corps.values()), "consolidated": total}


def input_warnings(fam: Family) -> list[str]:
    out = []
    for a in fam.assets:
        if a.tax_value is None:
            out.append(f"{a.name}: 세법상 평가액이 없어 시가로 계산했다. 감정평가나 시가인정 여부에 따라 세액이 달라진다")
        if a.is_real_estate and a.annual_holding_tax is None and not (a.official_price or a.official_building):
            out.append(f"{a.name}: 보유세와 공시가격이 없어 보유세가 총세금에 들어 있지 않다")
        if a.tax_value is None and (a.appraisal_value or a.official_price):
            out.append(f"{a.name}: 상속세와 증여세에는 감정평가액이나 공시가격을 쓰지 않았다. 쓰려면 세법상 평가액 칸에 직접 넣어야 한다")
        if a.development:
            out.append(f"{a.name}: 개발 완료 때 가격이 {a.development.uplift * 100:+.0f}% 바뀔 확률을 {a.development.probability * 100:.0f}%로 본 사용자 가정이다")
        if a.kind == AssetKind.LAND:
            out.append(f"{a.name}: {'비사업용' if a.non_business_land else '사업용'} 토지로 계산했다. 판정이 바뀌면 양도세가 크게 달라진다")
        if a.kind == AssetKind.HOME:
            if a.lived_in:
                out.append(f"{a.name}: 살고 있는 집이라 파는 방법에서 뺐다")
            if a.regulated_area and not a.resided_years:
                out.append(f"{a.name}: 조정대상지역인데 거주한 햇수가 0년이다. 1주택 비과세를 받지 못하는 것으로 계산했다")
            if a.cohabit_heir:
                out.append(f"{a.name}: 동거주택 공제는 10년 동안 1세대 1주택으로 함께 살았고 자녀가 무주택이라는 입력을 그대로 믿고 계산했다")
        if a.kind == AssetKind.BUSINESS and a.tax_value is None:
            out.append(f"{a.name}: 사업의 순자산(장부) 평가액이 없어 시가를 그대로 썼다. 비상장주식 평가액이 실제보다 커질 수 있다")
    for c in fam.corporations:
        if c.succession:
            out.append(f"{c.name}: 가업상속공제를 받으면 10년 동안(경영 30년 미만이면 더 길게) 업종, 지분, 고용을 지켜야 하고 어기면 세금을 돌려내야 한다")
            out.append(f"{c.name}: 전문기술 심사와 상속인 종사 기간은 시행령이 나온 뒤 다시 확인이 필요하다" if c.succession.qualified else f"{c.name}: 대상 업종과 심사 요건을 확인하지 않아 가업상속공제를 적용하지 않았다")
        if not any(c.past_net_income):
            out.append(f"{c.name}: 최근 3년 순손익이 0이다. 비상장주식 평가의 순손익가치가 빠진다")
        if not c.sme:
            out.append(f"{c.name}: 중소기업이 아니라고 입력해 최대주주 주식 20% 할증을 적용했다")
    for m in fam.members:
        if m.tax_residency != "KR":
            out.append(f"{m.name}: 세법상 거주지 {m.tax_residency}. 증여재산공제를 배제했고 현지 세금은 계산하지 않았다")
    return out


def _row(e: Evaluated, fam: Family, worth: dict) -> dict:
    review = [f.dict() for f in e.findings]
    status = "rejected" if e.rejected else "benchmark" if e.plan.code == "S01" else (
        "beneficial" if worth.get(e.plan.id) else "not_beneficial")
    return {"id": e.plan.id, "code": e.plan.code, "name": e.plan.name, "status": status,
            "needs_expert": any(f["level"] == "expert_review" for f in review), "findings": review, "metrics": e.metrics,
            "steps": [{"year": fam.assumptions.base_year + a.year, "text": label(fam, a),
                       "trigger": _trigger(fam, a)} for a in e.plan.actions],
            "plan": e.plan.model_dump(mode="json"), "config": {"spouse_share": e.plan.spouse_share, "installment": e.plan.installment, "bridge_loan": e.plan.bridge_loan, "in_kind": e.plan.in_kind,
                                                                           "invest_weight": e.plan.invest_weight, "dividend_payout": e.plan.dividend_payout,
                                                                           "sell_after": [{"asset": k, "name": next(a.name for a in fam.assets if a.id == k), "years": v} for k, v in e.plan.sell_after.items()]}}


def _trigger(fam: Family, a) -> Optional[str]:
    if not a.trigger:
        return None
    n = next(x.name for x in fam.assets if x.id == a.trigger.asset_id)
    y = fam.assumptions.base_year
    word = "이하" if a.trigger.op == "<=" else "이상"
    return f"{y + a.year}~{y + a.trigger.until}년 중 {n} 가격이 기준연도의 {a.trigger.ratio * 100:.0f}% {word}가 되는 첫 해"


def _after(fam: Family, rb: RuleBook, plan: Plan) -> dict:
    """상속이 섞이지 않게 아무도 사망하지 않는 경로에서 거래만 실행한 직후의 소유구조."""
    alive = fam.model_copy(update={"assumptions": fam.assumptions.model_copy(update={"mortality": "fixed", "fixed_death_year": {}})})
    return Simulator(alive, build_market(alive, 200, 7), rb).run(plan).ownership_after


def _still(fam: Family, horizon: int = 1) -> Family:
    """가격·소득·이자를 멈추고 아무도 사망하지 않는 가족. 거래와 세금만의 효과를 본다."""
    return fam.model_copy(update={
        "members": [m.model_copy(update={"net_income": 0, "taxable_income": 0, "living_expense": 0}) for m in fam.members],
        "assets": [a.model_copy(update={"annual_rent": 0, "annual_expense": 0, "annual_holding_tax": 0, "loan_rate": 0.0, "income_yield": 0.0,
                                        "price": a.price.model_copy(update={"kind": "gbm", "mu": 0.0, "sigma": 0.0, "mu_se": 0.0})}) for a in fam.assets],
        "assumptions": fam.assumptions.model_copy(update={
            "horizon": horizon, "mortality": "fixed", "fixed_death_year": {}, "rate_sigma": 0.0, "cash_yield": 0.0, "inflation": 0.0,
            "corp_annual_cost": 0, "settle_at_horizon": False, "cash_reserve": 0})})


def snapshot(fam: Family) -> dict:
    """오늘의 상태만으로 낼 세금. 가격·소득·이자를 0으로 멈추고 한 사람씩 사망한 경우와, 한 자산씩 판 경우를 따로 계산한다."""
    rb = RuleBook(date(min(fam.assumptions.base_year - 1, date.today().year), 12, 27))
    still = _still(fam)
    plan = Plan(id="now", name="now", installment=False)
    sheet = balance_sheet(fam)
    worth = {m["id"]: m for m in sheet["members"]}
    deaths = []
    for m in fam.members:
        if not any(m.id in x.parent_ids for x in fam.members):
            continue
        one = still.model_copy(update={"assumptions": still.assumptions.model_copy(update={"fixed_death_year": {m.id: 1}})})
        sim = Simulator(one, build_market(one, 2, 1), rb, explain=True)
        r = sim.run(plan)
        steps = next((x["rows"] for x in sim.steps if x["kind"] == "inheritance"), None)
        t = float(np.mean(r.tax_nominal.get("inheritance", 0)))
        liquid = max(0.0, float(worth[m.id]["cash"] + worth[m.id]["financial"]))
        both = t
        if m.spouse_id:  # 배우자공제로 미뤄진 세금까지 보려면 두 번째 상속을 함께 봐야 한다
            two = still.model_copy(update={"assumptions": still.assumptions.model_copy(update={"horizon": 2, "fixed_death_year": {m.id: 1, m.spouse_id: 2}})})
            both = float(np.mean(Simulator(two, build_market(two, 2, 1), rb).run(plan).tax_nominal.get("inheritance", 0)))
        deaths.append({"id": m.id, "spouse_id": m.spouse_id, "tax_both": both, "name": m.name, "estate": worth[m.id]["net_worth"], "tax": t,
                       "acquisition": float(np.mean(r.tax_nominal.get("acquisition", 0))), "liquid": liquid, "gap": max(0.0, t - liquid), "steps": steps})
    sim = Simulator(still, build_market(still, 2, 1), rb)
    sim.run(plan.model_copy(update={"id": "sale"}))
    sim._reset(plan)
    sales = []
    for a in fam.assets:
        for h in a.holdings:
            i, k = sim.e[h.owner_id], sim.x[a.id]
            if a.kind == AssetKind.BUSINESS or i >= sim.nm:
                continue
            q = sim.units[k, i]
            sales.append({"asset": a.id, "owner": h.owner_id, "value": a.market_value * h.share, "tax": float(sim._cgt(k, i, q, sim.mv(k)).mean())})
    return {"base_year": fam.assumptions.base_year, "balance_sheet": sheet, "deaths": deaths, "sales": sales, "projection": projection(fam, rb), "warnings": input_warnings(fam)}


def projection(fam: Family, rb: RuleBook, paths: int = 600) -> dict:
    """아무 거래도 하지 않을 때의 순자산과 현금흐름. 최소 20년을 본다."""
    far = fam.model_copy(update={"assumptions": fam.assumptions.model_copy(update={"horizon": max(20, fam.assumptions.horizon)})})
    sim = Simulator(far, build_market(far, paths, 7), rb, track=True)
    r = sim.run(Plan(id="hold", name="hold"))
    y0, T, n = fam.assumptions.base_year, far.assumptions.horizon, sim.nm + len(fam.corporations)
    q = np.percentile(r.wealth, [5, 25, 50, 75, 95], axis=1)
    known = sum(sim.flow.values(), np.zeros((T + 1, sim.E)))
    opening = np.array([m.cash for m in fam.members] + [c.cash for c in fam.corporations], float)
    flows = []
    for t in range(1, T + 1):
        before = sim.cash_by[t - 1] if t > 1 else np.concatenate([opening, np.zeros(sim.E - n)])
        moved = sim.cash_by[t] - before - known[t]  # 자산을 사고판 돈, 상속으로 옮겨 간 현금
        flows.append({"t": t, "opening": before[:n].tolist(), "closing": sim.cash_by[t][:n].tolist(),
                      "items": {k: v[t][:n].tolist() for k, v in sim.flow.items() if np.abs(v[:, :n]).max() > 1} | {"moved": moved[:n].tolist()}})
    return {"paths": paths, "ids": sim.ids[:n],
            "fan": [{"year": y0 + t, "p5": q[0, t], "p25": q[1, t], "p50": q[2, t], "p75": q[3, t], "p95": q[4, t], "mean": r.wealth[t].mean()} for t in range(T + 1)],
            "p_shortfall": float(r.shortfall.mean()), "flows": flows}


def _today(fam: Family, rb: RuleBook, plan: Plan) -> tuple[Optional[dict], list[dict]]:
    """오늘 가격 그대로 계획한 거래만 했을 때 (개인별 순자산, 거래별 세금 계산 과정). 가격 조건이 붙은 계획은 정할 수 없어 비운다."""
    if any(a.trigger for a in plan.actions):
        return None, []
    one = _still(fam, max((a.year + a.repeat - 1 for a in plan.actions), default=0) + 1)
    sim = Simulator(one, build_market(one, 2, 7), rb, explain=True)
    worth = sim.run(plan).worth_after
    return worth, [x for x in sim.steps if x["kind"] != "inheritance"]


def _detail(e: Evaluated, fam: Family, rb: RuleBook) -> dict:
    r, y0 = e.result, fam.assumptions.base_year
    worth, steps = _today(fam, rb, e.plan)
    q = np.percentile(r.wealth, [5, 25, 50, 75, 95], axis=1)
    edges = [{**x, "rules": RULES_BY_KIND.get(x["kind"], [])} for x in r.log if x["kind"] != "inheritance"]
    return {"fan": [{"year": y0 + t, "p5": q[0, t], "p25": q[1, t], "p50": q[2, t], "p75": q[3, t], "p95": q[4, t],
                     "mean": r.wealth[t].mean()} for t in range(r.wealth.shape[0])],
            "tax_by_year": [{"year": y0 + t, "tax": float(v)} for t, v in enumerate(r.tax_by_year)],
            "cash": [{"year": y0 + t, "cash": float(v)} for t, v in enumerate(r.cash_mean)],
            "shortfall_by_year": [{"year": y0 + t, "p": float(v)} for t, v in enumerate(r.short_by_year)],
            "ownership_end": r.ownership_end, "ownership_after": _after(fam, rb, e.plan), "worth_after": worth, "steps": steps, "transactions": edges}


def analyze(req: AnalyzeRequest, progress: Callable[[str], None] = lambda s: None) -> dict:
    fam = req.family
    as_of = date(min(fam.assumptions.base_year - 1, date.today().year), 12, 27)
    rb = RuleBook(as_of, req.law_mode, req.law_overrides)
    front = waiting = None
    if req.engine == "frontier":
        core = frontier.Frontier(frontier.FrontierRequest(family=fam, depth=req.depth, seed=req.seed % (2**31 - 10), law_mode=req.law_mode, shortfall=req.shortfall), progress)
        fam = core.fam  # 심사 모형을 넣은 같은 가족으로 기존 엔진도 비교한다
        side = ThreadPoolExecutor(1)
        waiting = side.submit(core.result)  # 새 엔진은 다른 프로세스에서 계산하므로 기존 엔진과 함께 돌린다
        side.shutdown(wait=False)
    size = dict(search_paths=200, beam=4, depth=2, pool=10) if req.depth == "quick" or waiting else {}
    s = Settings(paths=req.paths, seed=req.seed, tax_tolerance=req.tax_tolerance, risk_aversion=req.risk_aversion,
                 liquidity_aversion=req.liquidity_aversion, **size)
    if not waiting:
        progress("전략 생성과 조합 탐색")
    opt = Optimizer(fam, rb, s)
    found = lambda: [Plan.model_validate(p["plan"]) for p in waiting.result()["points"] if "stress" in p and p["id"] != "HOLD"]
    res = opt.run(req.custom_plans, found if waiting else list)
    front = waiting and waiting.result()
    hold, slots = res["benchmark"], res["slots"]
    best = slots["balanced"]
    progress("민감도와 거래 순서 분석")
    robust = opt.robustness(best.plan) if best is not hold else []
    sequence = opt.order_sensitivity(best.plan)
    detail = {hold.plan.id: _detail(hold, fam, rb)}
    for e in res["evaluated"]:
        if not e.rejected and e.plan.id not in detail:
            detail[e.plan.id] = _detail(e, fam, rb)
    valid = [e for e in res["evaluated"] if not e.rejected]
    bins = explain.wealth_bins([e.result for e in valid])
    for e in valid:
        detail[e.plan.id]["hist"] = explain.histogram(e.result.settled, bins)
        detail[e.plan.id]["convergence"] = explain.convergence(e.result.settled, hold.result.settled) if e is not hold else []
    a = fam.assumptions
    corr = correlation(fam)
    body = json.dumps(req.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    out = {
        "meta": {"engine_version": ENGINE_VERSION, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "scenario_id": hashlib.sha256((body + rb.fingerprint()).encode()).hexdigest()[:12],
                 "rule_version": rb.fingerprint(), "rules_as_of": rb.as_of.isoformat(), "law_mode": req.law_mode,
                 "paths": s.paths, "seed": s.seed, "evaluations": res["evaluations"], "pruned": res["pruned"],
                 "stage1_limit": res["stage1_limit"], "tax_tolerance": s.tax_tolerance,
                 "professional_review": "없음", "synthetic": fam.synthetic, "life_table": LIFE_TABLE},
        "family": fam.model_dump(mode="json"), "balance_sheet": balance_sheet(fam),
        "names": {m.id: m.name for m in fam.members} | {a.id: a.name for a in fam.assets}
                 | corp_names(fam, [e.plan for e in res["evaluated"]]) | {PORTFOLIO: "투자포트폴리오"},
        "benchmark_id": hold.plan.id,
        "frontier": front,
        "recommendations": [{"slot": k, "title": SLOTS[k], "plan_id": e.plan.id if e else None,
                             "verdict": _verdict(e, hold, res["worth_it"])} for k, e in slots.items()],
        "plans": [_row(e, fam, res["worth_it"]) for e in res["evaluated"]], "pareto": res["pareto"], "corporate": res["corporate"], "detail": detail,
        "model": {**explain.market_view(fam, opt.mk, corr), "bins": bins.tolist(), "trace": res["trace"], "methods": res["methods"], "search_paths": s.search_paths,
                  "risk_aversion": s.risk_aversion, "liquidity_aversion": s.liquidity_aversion, "min_benefit": s.min_benefit},
        "reference_id": best.plan.id, "robustness": robust, "sequence": sequence, "rules": rb.citations(),
        "filing": rb.params(date(fam.assumptions.base_year, 12, 31))["filing_deadlines"],
        "input_warnings": input_warnings(fam), "limitations": LIMITATIONS,
    }
    return json.loads(json.dumps(out, default=float))


def _verdict(e: Optional[Evaluated], hold: Evaluated, worth: dict) -> str:
    if e is None:
        return "이 가족의 조건에서 제약을 통과한 후보가 없다"
    if e is hold:
        return "보유보다 나은 후보가 없다"
    if worth.get(e.plan.id):
        return "보유보다 유리"
    if e.metrics["wealth_vs_hold"] < 0:
        return "비추천: 보유보다 최종 순자산이 적다"
    return "비추천: 보유 대비 실익이 작거나 세금이 줄지 않는다"
