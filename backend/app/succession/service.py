"""API와 보고서가 함께 쓰는 분석 결과 조립. 여기서 새 숫자를 만들지 않는다."""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Callable, Literal, Optional

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from . import ENGINE_VERSION
from .model import AssetKind, Family, Plan
from .mortality import SOURCE as LIFE_TABLE
from .optimize import Evaluated, Optimizer, Settings, describe, label
from .rulebook import RuleBook
from .simulate import CORP, EQUITY, PORTFOLIO

SLOTS = {
    "max_tax_saving": "합법적 절세 효과 최대화", "balanced": "절세·자산성장 균형", "conservative": "보수적 자산보존",
    "family_corporation": "가족법인 활용", "personal_only": "법인 없이 개인 중심", "conditional": "시장 상황에 따른 조건부 승계",
}
RULES_BY_KIND = {
    "gift_asset": ["inh_gift_brackets", "gift_deduction", "generation_skip", "acquisition"],
    "burdened_gift": ["inh_gift_brackets", "gift_deduction", "generation_skip", "acquisition", "capital_gains", "non_business_land"],
    "gift_cash": ["inh_gift_brackets", "gift_deduction", "generation_skip"],
    "sell": ["capital_gains", "non_business_land", "income_brackets", "gift_carryover_basis"],
    "related_sale": ["capital_gains", "unfair_transaction", "low_price_transfer", "acquisition"],
    "exchange": ["capital_gains", "non_business_land", "acquisition"],
    "family_loan": ["free_loan", "specific_corporation"], "contribution": ["corporate_income", "unlisted_share_valuation"],
    "inheritance": ["inh_gift_brackets", "inheritance_deduction", "prior_gift_addback", "rapid_reinheritance", "installment"],
    "borrow": [], "invest": ["financial_income"],
}
LIMITATIONS = [
    "세법 규칙은 전문매체·국세청 자료로 교차 확인했고 법령 원문 대조와 세무사 검토는 끝나지 않았다.",
    "1세대1주택 비과세·다주택 중과, 배당세액공제, 가업상속공제, 동거주택공제, 물납은 계산하지 않는다.",
    "종합부동산세·재산세는 입력한 보유세가 자산가격에 비례해 변한다고 가정한다.",
    "분석기간 말에 생존한 부모·조부모는 그 시점에 상속이 일어난다고 보고 남은 세금을 확정한다.",
    "토지가 비사업용인지, 자산의 세법상 평가액이 얼마인지는 사용자 입력을 따른다.",
    "Beam search 결과라 전역 최적해임을 증명하지 못한다.",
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


def balance_sheet(fam: Family) -> dict:
    rows = {m.id: {"id": m.id, "name": m.name, "cash": m.cash, "real_estate": 0, "financial": 0, "loans": 0,
                   "deposits": 0, "family_receivable": 0, "family_payable": 0} for m in fam.members}
    for a in fam.assets:
        for h in a.holdings:
            r = rows[h.owner_id]
            r["real_estate" if a.is_real_estate else "financial"] += round(a.market_value * h.share)
            r["loans"] += h.loan
            r["deposits"] += h.deposit
    for l in fam.family_loans:
        rows[l.lender_id]["family_receivable"] += l.principal
        rows[l.borrower_id]["family_payable"] += l.principal
    for r in rows.values():
        r["net_worth"] = (r["cash"] + r["real_estate"] + r["financial"] + r["family_receivable"]
                          - r["loans"] - r["deposits"] - r["family_payable"])
    keys = ("cash", "real_estate", "financial", "loans", "deposits")
    total = {k: sum(r[k] for r in rows.values()) for k in keys}
    total["eliminated_family_loans"] = sum(l.principal for l in fam.family_loans)
    total["net_worth"] = total["cash"] + total["real_estate"] + total["financial"] - total["loans"] - total["deposits"]
    return {"members": list(rows.values()), "consolidated": total}


def input_warnings(fam: Family) -> list[str]:
    out = []
    for a in fam.assets:
        if a.tax_value is None:
            out.append(f"{a.name}: 세법상 평가액이 없어 시가로 계산했다. 감정평가나 시가인정 여부에 따라 세액이 달라진다")
        if a.is_real_estate and a.annual_holding_tax is None:
            out.append(f"{a.name}: 보유세가 입력되지 않아 총세금에 들어 있지 않다")
        if a.kind == AssetKind.LAND:
            out.append(f"{a.name}: {'비사업용' if a.non_business_land else '사업용'} 토지로 계산했다. 판정이 바뀌면 양도세가 크게 달라진다")
        if a.kind == AssetKind.HOME:
            out.append(f"{a.name}: 주택 매각 양도세는 지원하지 않아 매각 전략에서 뺐다")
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
            "config": {"spouse_share": e.plan.spouse_share, "installment": e.plan.installment, "bridge_loan": e.plan.bridge_loan}}


def _trigger(fam: Family, a) -> Optional[str]:
    if not a.trigger:
        return None
    n = next(x.name for x in fam.assets if x.id == a.trigger.asset_id)
    y = fam.assumptions.base_year
    word = "이하" if a.trigger.op == "<=" else "이상"
    return f"{y + a.year}~{y + a.trigger.until}년 중 {n} 가격이 기준연도의 {a.trigger.ratio * 100:.0f}% {word}가 되는 첫 해"


def _detail(e: Evaluated, fam: Family, rb: RuleBook) -> dict:
    r, y0 = e.result, fam.assumptions.base_year
    q = np.percentile(r.wealth, [5, 25, 50, 75, 95], axis=1)
    edges = [{**x, "rules": RULES_BY_KIND.get(x["kind"], [])} for x in r.log if x["kind"] != "inheritance"]
    return {"fan": [{"year": y0 + t, "p5": q[0, t], "p25": q[1, t], "p50": q[2, t], "p75": q[3, t], "p95": q[4, t],
                     "mean": r.wealth[t].mean()} for t in range(r.wealth.shape[0])],
            "tax_by_year": [{"year": y0 + t, "tax": float(v)} for t, v in enumerate(r.tax_by_year)],
            "cash": [{"year": y0 + t, "cash": float(v)} for t, v in enumerate(r.cash_mean)],
            "shortfall_by_year": [{"year": y0 + t, "p": float(v)} for t, v in enumerate(r.short_by_year)],
            "ownership_end": r.ownership_end, "transactions": edges}


def analyze(req: AnalyzeRequest, progress: Callable[[str], None] = lambda s: None) -> dict:
    fam = req.family
    as_of = date(min(fam.assumptions.base_year - 1, date.today().year), 12, 27)
    rb = RuleBook(as_of, req.law_mode, req.law_overrides)
    size = dict(search_paths=200, beam=4, depth=2, pool=10) if req.depth == "quick" else {}
    s = Settings(paths=req.paths, seed=req.seed, tax_tolerance=req.tax_tolerance, risk_aversion=req.risk_aversion,
                 liquidity_aversion=req.liquidity_aversion, **size)
    progress("전략 생성과 조합 탐색")
    opt = Optimizer(fam, rb, s)
    res = opt.run(req.custom_plans)
    hold, slots = res["benchmark"], res["slots"]
    best = slots["balanced"]
    progress("민감도와 거래 순서 분석")
    robust = opt.robustness(best.plan) if best is not hold else []
    sequence = opt.order_sensitivity(best.plan)
    detail = {hold.plan.id: _detail(hold, fam, rb)}
    for e in slots.values():
        if e and e.plan.id not in detail:
            detail[e.plan.id] = _detail(e, fam, rb)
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
                 | {CORP: "가족법인", EQUITY: "법인지분", PORTFOLIO: "투자포트폴리오"},
        "benchmark_id": hold.plan.id,
        "recommendations": [{"slot": k, "title": SLOTS[k], "plan_id": e.plan.id if e else None,
                             "verdict": _verdict(e, hold, res["worth_it"])} for k, e in slots.items()],
        "plans": [_row(e, fam, res["worth_it"]) for e in res["evaluated"]], "pareto": res["pareto"], "detail": detail,
        "robustness": robust, "sequence": sequence, "rules": rb.citations(),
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
