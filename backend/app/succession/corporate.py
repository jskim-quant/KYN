"""가족법인 자금조달·투자 구조 비교.

같은 투자(K원)를 여러 자금구조로 실행하고, 개인 직접 투자와 비교한다. 수익률은 확률분포로 다룬다.
"""
from __future__ import annotations

from datetime import date

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import tax
from .optimize import pair_stats
from .rulebook import RuleBook


class CorpInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    investment: int = Field(1_000_000_000, gt=0)
    income_yield: float = Field(.04, ge=-.1, le=.5, description="연 임대·배당 수익률 (운영비 차감 후)")
    growth_mu: float = Field(.025, ge=-.3, le=.3)
    growth_sigma: float = Field(.10, ge=0, le=1)
    is_real_estate: bool = True
    horizon: int = Field(15, ge=2, le=30)
    bank_rate: float = Field(.05, ge=0, le=.3)
    bank_years: int = Field(20, ge=1, le=40)
    amortizing: bool = True
    parent_loan_rate: float = Field(0.0, ge=0, le=.3)
    max_bank_ltv: float = Field(.6, ge=0, le=.9)
    child_equity: int = Field(20_000_000, gt=0)
    n_child_shareholders: int = Field(2, ge=1, le=10)
    payout: float = Field(0.0, ge=0, le=1)
    annual_cost: int = Field(12_000_000, ge=0)
    setup_cost: int = Field(5_000_000, ge=0)
    parent_taxable_income: int = Field(70_000_000, ge=0)
    child_taxable_income: int = Field(24_000_000, ge=0)
    parent_marginal_estate_rate: float = Field(.40, ge=0, le=.5, description="부모 상속재산이 1원 늘 때의 상속세율")
    discount_rate: float = Field(.03, ge=0, le=.2)
    required_return: float = Field(.08, ge=0, le=.5)
    small_family_corp: bool = True
    base_year: int = 2027

    @model_validator(mode="after")
    def _equity(self):
        if self.child_equity > self.investment:
            raise ValueError("자녀 출자금이 투자금보다 클 수 없다")
        return self


STRUCTURES = {
    "parent_equity": "부모 전액 출자", "family_equity": "부모·자녀 공동 출자", "child_equity_parent_loan": "자녀 출자 + 부모 대여",
    "child_equity_bank": "자녀 출자 + 은행 차입 + 부모 대여", "parent_equity_bank": "부모 출자 + 은행 차입",
    "personal_parent": "부모 개인이 직접 투자", "personal_gift": "자녀에게 현금 증여 후 개인 투자",
}


def irr(flows: np.ndarray) -> np.ndarray:
    """[t, n] 현금흐름의 IRR (이분법). 총회수액이 투자액보다 적으면 음수다."""
    t = np.arange(flows.shape[0])[:, None]
    lo, hi = np.full(flows.shape[1], -.99), np.full(flows.shape[1], 3.0)
    for _ in range(60):
        mid = (lo + hi) / 2
        up = (flows / (1 + mid) ** t).sum(0) > 0
        lo, hi = np.where(up, mid, lo), np.where(up, hi, mid)
    return (lo + hi) / 2


def _acq(x: CorpInput, p) -> float:
    return x.investment * p["acquisition"]["sale_non_housing"] if x.is_real_estate else 0.0


def _run(x: CorpInput, key: str, V: np.ndarray, rules: RuleBook) -> dict:
    n, T = V.shape[1], x.horizon
    P = [rules.params(date(x.base_year + t, 12, 31)) for t in range(T + 1)]
    D = (1 + x.discount_rate) ** -np.arange(T + 1.0)
    acq = _acq(x, P[0])
    corp = not key.startswith("personal")
    need = x.investment + acq + (x.setup_cost if corp else 0)
    ce = float(x.child_equity)
    bank = min(x.max_bank_ltv * x.investment, need) if key.endswith("bank") else 0.0
    parent_eq = parent_loan = 0.0
    child_eq = 0.0
    taxes = {"acquisition": np.full(n, acq), "gift": np.zeros(n), "corporate": np.zeros(n), "income": np.zeros(n),
             "cgt": np.zeros(n), "exit": np.zeros(n), "estate": np.zeros(n)}
    if key in ("parent_equity", "parent_equity_bank"):
        parent_eq = need - bank
    elif key == "family_equity":
        child_eq, parent_eq = ce, need - ce
    elif key.startswith("child_equity"):
        bank = min(bank, need - ce)
        child_eq, parent_loan = ce, need - ce - bank
    elif key == "personal_parent":
        parent_eq = need
    else:
        child_eq = need
    eq = parent_eq + child_eq
    cs = child_eq / eq
    pv = {k: v.copy() * (D[0] if k == "acquisition" else 1) for k, v in taxes.items()}

    def book(k, v, t):
        taxes[k] = taxes[k] + v
        pv[k] = pv[k] + v * D[t]

    if key == "personal_gift":
        kids = x.n_child_shareholders
        g = P[0]["gift_deduction"]["lineal_ascendant_adult"]
        gross = need / kids
        for _ in range(40):
            gt = float(tax.estate_gift_tax(max(gross - g, 0), P[0])) * (1 - P[0]["filing_credit"]["rate"])
            gross = need / kids + gt
        book("gift", np.full(n, gt * kids), 0)
    cash, loan_b, loan_p = np.zeros(n), np.full(n, bank), np.full(n, parent_loan)
    unlevered = eq + bank + parent_loan
    flows = np.zeros((T + 1, n))
    flows[0] = -eq
    dscr, icr, roe, roa, short = [], [], [], [], np.zeros(n, bool)
    parent_cash, coc = np.zeros(n), []
    nol = np.zeros(n)
    deemed_years = 0
    for t in range(1, T + 1):
        p = P[t]
        noi = V[t - 1] * x.income_yield - (x.annual_cost if corp else 0)
        ib, ip = loan_b * x.bank_rate, loan_p * x.parent_loan_rate
        princ = np.minimum(np.full(n, bank / x.bank_years) if x.amortizing and bank else np.zeros(n), loan_b)
        gap = max(p["free_loan"]["fair_rate"] - x.parent_loan_rate, 0) if corp else 0
        if parent_loan and gap:
            per = loan_p * gap * (cs / x.n_child_shareholders)
            hit = np.where(per >= p["specific_corporation"]["threshold"], per, 0)
            if hit.any():
                deemed_years += 1
                book("gift", tax.estate_gift_tax(hit, p) * x.n_child_shareholders, t)
        pre = noi - ib - ip
        if corp:
            use = np.minimum(nol, np.maximum(pre, 0))
            nol = nol - use + np.maximum(-pre, 0)
            ct = tax.corporate_tax(pre - use, p, x.small_family_corp)
            book("corporate", ct, t)
            net = pre - ct
            if parent_loan:
                ti = tax.financial_income_tax(ip, x.parent_taxable_income, p)
                book("income", ti, t)
                parent_cash += ip - ti
        else:
            k = 1 if key == "personal_parent" else x.n_child_shareholders
            inc = x.parent_taxable_income if k == 1 else x.child_taxable_income
            each = np.maximum(pre, 0) / k
            it = (tax.income_tax(inc + each, p) - tax.income_tax(inc, p) if x.is_real_estate
                  else tax.financial_income_tax(each, inc, p)) * k
            book("income", it, t)
            net = pre - it
        service = ib + ip + princ
        if service.any():
            dscr.append((noi - (ct if corp else it)) / np.maximum(service, 1))
        if (ib + ip).any():
            icr.append(noi / np.maximum(ib + ip, 1))
        roe.append(net / eq)  # 투입 자기자본 기준. 시가 자기자본이 0에 가까운 경로에서 발산하지 않게 한다
        roa.append((net + ib + ip) / (V[t - 1] + np.maximum(cash, 0)))
        cash = cash + net - princ
        loan_b = loan_b - princ
        spare = np.maximum(cash, 0)
        back = np.minimum(loan_p, spare * (1 - x.payout))
        cash, loan_p, parent_cash = cash - back, loan_p - back, parent_cash + back
        div = np.maximum(cash, 0) * x.payout if corp else np.maximum(cash, 0)
        cash = cash - div
        if corp and div.any():
            dt = (tax.financial_income_tax(div * (1 - cs), x.parent_taxable_income, p)
                  + x.n_child_shareholders * tax.financial_income_tax(div * cs / x.n_child_shareholders, x.child_taxable_income, p))
            book("income", dt, t)
            div = div - dt
        flows[t] += div
        coc.append(div / eq)
        short |= cash < -1e4
    p = P[T]
    gain = V[T] - x.investment - acq
    if corp:
        et = tax.corporate_tax(np.maximum(gain, 0), p, x.small_family_corp) if x.is_real_estate or corp else 0
    elif x.is_real_estate:
        k = 1 if key == "personal_parent" else x.n_child_shareholders
        et = k * tax.capital_gains_tax(np.maximum(gain, 0) / k, T, p, land_non_business=False)
    else:
        et = np.zeros(n)
    book("exit" if corp else "cgt", et, T)
    residual = V[T] + cash - et - loan_b
    insolvent = residual < loan_p
    repaid = np.clip(residual, 0, loan_p)
    parent_cash = parent_cash + repaid
    residual = np.maximum(residual - loan_p, 0)
    if corp:
        profit = np.maximum(residual - eq, 0)
        lt = (tax.financial_income_tax(profit * (1 - cs), x.parent_taxable_income, p)
              + x.n_child_shareholders * tax.financial_income_tax(profit * cs / x.n_child_shareholders, x.child_taxable_income, p))
        book("exit", lt, T)
        residual = residual - lt
    flows[T] += residual
    # 부모 몫은 결국 상속재산이다. 한계 상속세율로 평가한다.
    parent_side = (flows[1:].sum(0) * (1 - cs) if corp else (flows[1:].sum(0) if key == "personal_parent" else 0)) + parent_cash
    book("estate", np.maximum(parent_side, 0) * x.parent_marginal_estate_rate, T)
    r_e = irr(flows)
    npv = (flows / (1 + x.required_return) ** np.arange(T + 1)[:, None]).sum(0)
    total = sum(pv.values())
    w = eq + bank + parent_loan
    wacc = (eq * x.required_return + (bank * x.bank_rate + parent_loan * x.parent_loan_rate) * (1 - .22)) / w if corp else None
    # 모든 구조가 같은 가족 자본을 쓴 것으로 맞춘다: 은행 차입으로 덜 낸 돈은 부모가 할인율로 굴리고 상속한다
    carry = (1 + x.discount_rate * (1 - .154)) ** T * (1 - x.parent_marginal_estate_rate)
    family_end = flows[1:].sum(0) + parent_cash - taxes["estate"] + (bank - (taxes["gift"] if key == "personal_gift" else 0)) * carry
    m = lambda a: float(np.mean(a)) if len(a) else None
    ds = np.array(dscr) if dscr else None
    mean, se = pair_stats(family_end)
    return {
        "id": key, "name": STRUCTURES[key], "sources": {"parent_equity": parent_eq, "child_equity": child_eq,
                                                          "parent_loan": parent_loan, "bank_loan": bank},
        "capital_required": unlevered, "ltv0": (bank + parent_loan) / x.investment, "roe": m(roe), "roa": m(roa),
        "irr_mean": m(r_e), "irr_p5": float(np.percentile(r_e, 5)), "irr_p95": float(np.percentile(r_e, 95)),
        "npv": m(npv), "cash_on_cash": m(coc), "wacc": wacc, "dscr_min": float(np.mean(ds.min(0))) if ds is not None else None,
        "p_dscr_below_1": float((ds.min(0) < 1).mean()) if ds is not None else None, "icr": m(icr) if icr else None,
        "p_shortfall": float(short.mean()), "p_insolvent": float(insolvent.mean()), "p_loss": float((flows.sum(0) < 0).mean()),
        "tax_pv": float(total.mean()), "tax_by_type": {k: float(v.mean()) for k, v in pv.items() if v.mean() > 1},
        "family_wealth_end": mean, "family_wealth_se": se, "next_generation_end": float(np.mean(
            flows[1:].sum(0) * cs if corp else (flows[1:].sum(0) if key == "personal_gift" else np.zeros(n)))),
        "deemed_gift_years": deemed_years,
        "warnings": _warn(x, key, parent_loan, deemed_years, bank),
    }


def _warn(x, key, loan, deemed, bank) -> list[str]:
    w = []
    if loan:
        w.append(f"부모 대여 {loan / 1e8:.1f}억: 차용증·이자·원금 상환 기록이 없으면 출자나 증여로 재구성될 수 있다")
        w.append("주주별 증여의제이익이 연 1억원 미만이면 과세하지 않는 기준을 적용했다 (상증세법 제45조의5)")
    if deemed:
        w.append(f"{deemed}개 연도에 특정법인 증여의제가 발생한다")
    if not key.startswith("personal"):
        w.append("과점주주 간주취득세, 대도시 법인 취득세 중과, 건강보험료는 계산하지 않았다")
        if x.is_real_estate and x.small_family_corp:
            w.append("성실신고확인대상 소규모법인 세율(200억 이하 20%)을 적용했다")
    if bank and x.bank_rate > x.income_yield:
        w.append("차입금리가 운영수익률보다 높다. 레버리지는 가격 상승에만 기대는 구조다")
    return w


def compare(x: CorpInput, rules: RuleBook, paths: int = 4000, seed: int = 11) -> dict:
    h = paths // 2
    z = np.random.default_rng(seed).standard_normal((x.horizon, h))
    z = np.concatenate([z, -z], 1)
    d = np.log1p(x.growth_mu) - x.growth_sigma ** 2 / 2
    V = x.investment * np.exp(np.vstack([np.zeros((1, 2 * h)), np.cumsum(d + x.growth_sigma * z, 0)]))
    rows = [_run(x, k, V, rules) for k in STRUCTURES]
    best_corp = max((r for r in rows if not r["id"].startswith("personal")), key=lambda r: r["family_wealth_end"])
    best_person = max((r for r in rows if r["id"].startswith("personal")), key=lambda r: r["family_wealth_end"])

    def gap(g: float) -> float:
        path = x.investment * (1 + g) ** np.arange(x.horizon + 1.0)[:, None] * np.ones((1, 4))
        return _run(x, best_corp["id"], path, rules)["npv"]
    lo, hi = -.2, .3
    breakeven = None
    if gap(lo) < 0 < gap(hi):
        for _ in range(40):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if gap(mid) < 0 else (lo, mid)
        breakeven = (lo + hi) / 2
    diff = best_corp["family_wealth_end"] - best_person["family_wealth_end"]
    noise = 2 * (best_corp["family_wealth_se"] + best_person["family_wealth_se"])
    return {"structures": rows, "best_corporate": best_corp["id"], "best_personal": best_person["id"],
            "corporate_advantage": diff, "corporate_is_better": diff > noise and best_corp["p_insolvent"] < .05,
            "breakeven_growth": breakeven, "note": "모든 구조에서 가족이 투입하는 자본을 같게 맞췄다. 은행 차입으로 덜 낸 돈은 부모가 할인율로 운용하고 상속한다고 본다"}
