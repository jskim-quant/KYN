"""계산 결과와 규칙 DB만 근거로 답하는 설명 계층.

숫자와 조문은 여기서 만들지 않는다. 답에 들어가는 모든 값은 세금 엔진, 분석 결과, 규칙 파일, 저장된 법령 원문 가운데 하나에서 온다.
근거가 없으면 답을 지어내지 않고 상태를 돌려준다.

말을 다듬는 언어모델은 선택이다(KYN_LLM_URL). 이 컴퓨터 안의 주소만 받고, 이름과 금액을 가린 뒤 보내며,
돌아온 글에 근거에 없는 숫자나 조문이 하나라도 있으면 버리고 원래 답을 쓴다.
"""
from __future__ import annotations

import json
import math
import os
import re
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from . import law_connector, tax
from .rulebook import RuleBook

EOK = 100_000_000
STATUS = {"answered": "답변", "need_info": "추가 정보 필요", "need_law": "법령 확인 필요", "need_expert": "전문가 검토 필요", "cannot_compute": "계산 불가", "unsupported": "미지원 기능"}
CHECKED = {"official_verified": "전문가 검토", "text_checked": "법령 원문 대조", "secondary_checked": "2차 자료 확인", "pending_review": "출처 미확인"}
TOPIC = {  # 규칙마다 사람들이 쓰는 말. 검색에만 쓴다
    "inh_gift_brackets": "상속세 증여세 세율 구간 누진 몇 퍼센트", "gift_deduction": "증여재산공제 증여 공제 한도 면제 비과세 5천만원 6억 배우자 자녀 부모 혼인 출산 결혼 10년",
    "generation_skip": "세대생략 할증 손자 손녀 손자녀 조부모 할아버지", "filing_credit": "신고세액공제 기한 내 신고 3퍼센트", "inheritance_deduction": "상속공제 일괄공제 배우자공제 기초공제 인적공제 금융재산공제 상속세 면제 한도",
    "prior_gift_addback": "사전증여 합산 10년 5년 미리 증여 사망 전", "rapid_reinheritance": "단기재상속 연이어 상속 두 번", "installment": "연부연납 나눠 내기 분납 가산금 상속세 할부",
    "low_price_transfer": "저가양수도 싸게 팔기 시세보다 낮게 자녀에게 매매 30퍼센트 3억", "free_loan": "무이자 대여 빌려주기 차용증 가족 간 대출 이자 4.6 적정이자율 2억 1700", "specific_corporation": "특정법인 일감 가족법인 증여의제 법인에 대여",
    "unlisted_share_valuation": "비상장주식 평가 순자산가치 순손익가치 법인 주식 가치", "income_brackets": "종합소득세 소득세 세율", "capital_gains": "양도소득세 양도세 장기보유특별공제 기본공제 팔 때 매각",
    "non_business_land": "비사업용 토지 나대지 농지 중과 2028", "gift_carryover_basis": "이월과세 증여 후 매각 취득가액 10년", "unfair_transaction": "부당행위계산 특수관계인 거래 시가 5퍼센트",
    "acquisition": "취득세 등기 증여 취득세 상속 취득세", "financial_income": "금융소득종합과세 이자 배당 2천만원", "corporate_income": "법인세 세율 가족법인", "controlling_share_premium": "최대주주 할증 20퍼센트",
    "intercorporate_dividend": "배당 익금불산입 법인 간 배당", "capital_increase": "증자 제3자배정 불균등", "capital_reduction": "감자 주식소각 불균등", "merger_gift": "합병 이익 증여", "merger": "합병 적격합병", "merger_acquisition": "합병 취득세",
    "share_transfer": "주식 양도세 대주주 증권거래세", "capital_registration": "등록면허세 증자 설립", "filing_deadlines": "신고 기한 언제까지 납부 기한 상속세 신고 증여세 신고 6개월 3개월", "housing_cgt": "1주택 비과세 12억 다주택 중과 집 팔 때 주택 양도세",
    "property_tax": "재산세 보유세", "comprehensive_home": "종합부동산세 종부세 주택", "comprehensive_land": "종합부동산세 종부세 토지", "family_business": "가업상속공제 가업승계 회사 물려주기", "cohabiting_home": "동거주택 상속공제 부모 모시고",
    "payment_in_kind": "물납 부동산으로 세금 내기", "dividend_credit": "배당세액공제 배당 그로스업",
}
NOT_BUILT = {"재단": "공익법인·재단 출연", "공익법인": "공익법인·재단 출연", "인적분할": "법인 분할", "물적분할": "법인 분할", "신탁": "신탁", "보험": "생명보험을 이용한 상속세 재원", "가업승계 증여특례": "가업승계 증여세 과세특례",
             "창업자금": "창업자금 증여특례", "독일": "독일 상속·증여세", "erbschaft": "독일 상속·증여세", "가상자산": "가상자산 과세", "코인": "가상자산 과세"}


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=2, max_length=500)
    on: date | None = Field(None, description="기준일. 비우면 오늘")
    job_id: str | None = Field(None, max_length=80)
    plan_id: str | None = Field(None, max_length=40)


# ── 검색 ────────────────────────────────────────────────────

def grams(text: str) -> list[str]:
    """한국어는 조사가 붙어 단어가 달라지므로 글자 두 개씩 겹쳐 센다."""
    out = []
    for w in re.findall(r"[가-힣]+|[a-zA-Z]+|\d+", text.lower()):
        out += [w[i:i + 2] for i in range(len(w) - 1)] if re.match(r"[가-힣]", w) and len(w) > 1 else [w]
    return out


class Index:
    """BM25 색인."""
    def __init__(self, docs: list[dict]):
        self.docs = docs
        self.tf = [Counter(grams(d["search"])) for d in docs]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / max(len(docs), 1)
        n = Counter(g for t in self.tf for g in t)
        self.idf = {g: math.log(1 + (len(docs) - c + .5) / (c + .5)) for g, c in n.items()}

    def search(self, text: str, k: int = 4, floor: float = 4.0, weight: Callable[[dict], float] = lambda d: 1.0) -> list[tuple[float, dict]]:
        q = Counter(grams(text))
        known = sum(self.idf.get(g, 0) for g in q)
        rows = []
        for d, t, n in zip(self.docs, self.tf, self.len):
            s = sum(self.idf[g] * t[g] * 2.5 / (t[g] + 1.5 * (.25 + .75 * n / self.avg)) for g in q if g in t)
            rows.append((s * weight(d), d))
        rows.sort(key=lambda x: -x[0])
        return [(s, d) for s, d in rows[:k] if s >= floor and s >= rows[0][0] * .45 and known > 0]


def _describe(params: dict) -> str:
    """규칙 값을 읽을 수 있게. 뜻은 note에 있고 여기서는 값을 그대로 보인다."""
    def show(v):
        if isinstance(v, bool) or v is None:
            return {True: "예", False: "아니오", None: "없음"}[v]
        if isinstance(v, (int, float)):
            return money(v) if abs(v) >= 1e5 else f"{v * 100:g}%" if 0 < abs(v) < 1 else f"{v:g}"
        return ", ".join(show(x) for x in v) if isinstance(v, list) else str(v)
    return "; ".join(f"{PARAM.get(k, k)} {show(v)}" for k, v in params.items() if not isinstance(v, dict))


PARAM = {"lower": "구간 시작", "rate": "세율", "spouse": "배우자", "lineal_ascendant_adult": "부모·조부모가 성년 자녀에게", "lineal_ascendant_minor": "부모·조부모가 미성년 자녀에게", "lineal_descendant": "자녀가 부모에게",
         "other_relative": "그 밖의 친족", "marriage_birth_bonus": "혼인·출산 추가", "marriage_window_years": "혼인 전후(년)", "aggregation_years": "합산 기간(년)", "general": "일반", "minor_over": "미성년자가 큰 금액을 받을 때", "minor_threshold": "그 기준 금액",
         "basic": "기초공제", "per_child": "자녀 한 명", "minor_per_year": "미성년 1년마다", "elderly": "65세 이상 한 명", "lump_sum": "일괄공제", "spouse_min": "배우자공제 최소", "spouse_max": "배우자공제 최대", "financial_rate": "금융재산공제 비율",
         "financial_floor": "금융재산공제 최소", "financial_cap": "금융재산공제 최대", "cap_threshold": "종합한도 기준", "heir_years": "상속인에게 준 증여(년)", "non_heir_years": "상속인이 아닌 사람에게 준 증여(년)", "first_year": "첫해 공제율", "step": "해마다 줄어드는 폭", "years": "기간(년)",
         "min_tax": "최소 세액", "inheritance_years": "상속세(년)", "gift_years": "증여세(년)", "collateral_ratio": "담보 배율", "ratio": "비율 기준", "amount": "금액 기준", "fair_rate": "적정이자율", "threshold": "기준 금액", "holding_ratio": "지분 기준",
         "basic_deduction": "기본공제", "ltd_start": "장기보유공제 시작(년)", "ltd_per_year": "해마다", "ltd_cap": "한도", "under_1y": "1년 미만 세율", "under_2y": "2년 미만 세율", "surcharge": "더 붙는 세율", "ltd_allowed": "장기보유공제 적용", "corporate_surcharge": "법인 추가과세",
         "share_years": "주식(년)", "gift_months": "증여세 신고(개월)", "inheritance_months": "상속세 신고(개월)", "inheritance_months_abroad": "상속세 신고, 외국 거주(개월)", "cgt_months": "양도세 신고(개월)", "cgt_burdened_gift_months": "부담부증여 양도세(개월)",
         "share_cgt_months_after_half": "주식 양도세, 반기 말부터(개월)", "acquisition_gift_months": "증여 취득세(개월)", "acquisition_paid_days": "유상취득 취득세(일)", "local_rate": "지방소득세", "withholding": "원천징수", "sale_non_housing": "매매(주택 외)", "sale_housing": "매매(주택)",
         "gift": "증여", "inheritance": "상속", "gift_housing_regulated": "조정대상지역 주택 증여", "gift_housing_regulated_min": "그 기준 금액", "corporate_housing": "법인의 주택 취득", "small_family_rate": "소규모 가족법인 세율", "qualified": "적격합병", "home_ratio": "공정시장가액비율(주택)", "land_ratio": "공정시장가액비율(토지)", "gross_up": "배당 가산율", "earnings_weight": "순손익가치 비중", "asset_weight": "순자산가치 비중", "capitalization_rate": "환원율", "nav_floor": "순자산가치 하한", "cap": "한도", "max_cap": "최대 한도", "min_years": "최소 기간(년)", "exempt_price": "비과세 가격", "min_hold": "최소 보유(년)", "min_reside": "최소 거주(년)"}


def money(v: float) -> str:
    sign, a = "-" if v < 0 else "", abs(round(v))
    e, m = divmod(a, EOK)
    m = round(m / 10_000)
    if m == 10_000:
        e, m = e + 1, 0
    return sign + (" ".join(filter(None, (f"{e:,}억" if e else "", f"{m:,}만" if m else ""))) or "0") + "원"


@lru_cache(maxsize=4)
def corpus(as_of: date, stamp: float) -> Index:
    rb, docs = RuleBook(as_of), []
    for r in rb.rules:
        docs.append({"kind": "rule", "rule": r, "title": f"{r.law_name} {r.article_number}",
                     "search": " ".join([TOPIC.get(r.rule_id, "")] * 2 + [r.law_name, r.article_number, r.note])})
    for x in statutes(as_of).values():
        docs.append({"kind": "article", "law": x["law"], "no": x["no"], "x": x, "title": f"{x['law']} {law_connector.label(x['no'])}({x['title']})", "search": f"{x['title']} {x['title']} {x['text']}"})
    return Index(docs)


def index(as_of: date) -> Index:
    return corpus(as_of, law_connector.stamp())


def statutes(on: date) -> dict[tuple[str, str], dict]:
    """on에 시행되는 조문 원문. 첫 버전보다 앞선 날짜면 그 조는 뺀다."""
    out, day = {}, on.strftime("%Y%m%d")
    for a in (law_connector.stored() or {}).get("articles", []):
        k = (a["law"], a["no"])
        if a["from"] <= day and (k not in out or out[k]["from"] <= a["from"]):
            out[k] = a
    return {k: a for k, a in out.items() if a["text"]}


def quote(a: dict) -> dict:
    """원문 인용. 글자를 바꾸지 않는다."""
    d = a["from"]
    return {"rule_id": None, "law": a["law"], "article": f"{law_connector.label(a['no'])}({a['title']})", "effective_from": f"{d[:4]}-{d[4:6]}-{d[6:]}", "effective_to": None, "status": "original", "checked": "법제처 원문",
            "source_url": "https://www.law.go.kr/법령/" + a["law"].replace(" ", "") + "/" + law_connector.label(a["no"]), "note": a["text"], "values": ""}


# ── 답 ──────────────────────────────────────────────────────

def reply(status: str, text: str, *, evidence: list[dict] = (), rows: list[dict] = (), ask: list[str] = (), basis: list[str] = ()) -> dict:
    return {"status": status, "label": STATUS[status], "text": text, "evidence": list(evidence), "rows": list(rows), "ask": list(ask), "basis": list(basis), "polished": False}


def cite(r) -> dict:
    return {"rule_id": r.rule_id, "law": r.law_name, "article": r.article_number, "effective_from": r.effective_from.isoformat(), "effective_to": r.effective_to.isoformat() if r.effective_to else None,
            "status": r.validation_status, "checked": CHECKED[r.validation_status], "source_url": r.source_url, "note": r.note, "values": _describe(r.parameters)}


NUM = r"(\d[\d,]*(?:\.\d+)?)"


def amounts(q: str) -> list[int]:
    """질문 속 금액. '3억 5천만원', '5000만 원', '12억'을 원으로 바꾼다."""
    out = []
    for m in re.finditer(rf"{NUM}\s*억(?:\s*{NUM}\s*(천만|백만|만|천)?)?|{NUM}\s*(천만|백만|만)\s*원?", q):
        n = lambda x: float(x.replace(",", ""))
        unit = {"천만": 1e7, "백만": 1e6, "만": 1e4, "천": 1e7, None: 0}
        out.append(int(round(n(m[1]) * EOK + (n(m[2]) * unit[m[3]] if m[2] else 0) if m[1] else n(m[4]) * unit[m[5]])))
    return out


def _gift(q: str, rb: RuleBook, on: date) -> dict | None:
    if not re.search(r"증여", q) or not re.search(r"얼마|세금|증여세|계산", q) or re.search(r"공제.{0,6}(얼마|한도)|한도.{0,4}(얼마|는)|면제", q):
        return None
    x = amounts(q)
    if not x:
        return reply("need_info", "증여세를 계산하려면 금액이 필요해요.", ask=["얼마를 증여하나요?", "누가 누구에게 주나요?"])
    p = rb.params(on)
    g = p["gift_deduction"]
    grand = bool(re.search(r"손자|손녀|손주|조부|조모|할아버지|할머니", q))
    kid = bool(re.search(r"미성년", q)) or any(int(a) < 19 for a in re.findall(r"(\d{1,2})\s*(?:살|세)(?!대)", q))
    if re.search(r"배우자|아내|남편|부부", q):
        who, limit, grand = "배우자", g["spouse"], False
    elif re.search(r"자녀|아들|딸|부모|아버지|어머니|아이", q) or grand:
        who, limit = ("손자녀" if grand else "자녀"), g["lineal_ascendant_minor"] if kid else g["lineal_ascendant_adult"]
        if re.search(r"(자녀|아들|딸)(가|이).{0,8}(부모|아버지|어머니)", q):
            who, limit, grand = "부모", g["lineal_descendant"], False
    else:
        return reply("need_info", "받는 사람과의 관계에 따라 공제가 달라져요.", ask=["배우자, 자녀, 손자녀 중 누구에게 주나요?", "받는 사람이 성년인가요?"], evidence=[cite(rb.rule("gift_deduction", on))])
    amount, base = x[0], max(x[0] - limit, 0)
    gross = float(tax.estate_gift_tax(base, p))
    s = p["generation_skip"]
    skip = gross * (s["minor_over"] if kid and amount > s["minor_threshold"] else s["general"]) if grand else 0.0
    out = (gross + skip) * (1 - p["filing_credit"]["rate"])
    rows = [("증여한 금액", amount), ("증여재산공제", -min(limit, amount)), ("과세표준", base), ("산출세액", gross)] + ([("세대생략 할증", skip)] if skip else []) + [("신고세액공제", -(gross + skip) * p["filing_credit"]["rate"]), ("낼 증여세", out)]
    ids = ["inh_gift_brackets", "gift_deduction", *(["generation_skip"] if grand else []), "filing_credit"]
    return reply("answered", f"{'미성년 ' if kid else ''}{who}에게 {money(amount)}을 증여하면 증여세는 {money(out)}이에요.", rows=[{"name": a, "value": money(b)} for a, b in rows], evidence=[cite(rb.rule(i, on)) for i in ids],
                 basis=["10년 안에 같은 쪽(부모·조부모는 한 묶음)에서 받은 증여가 없다고 봤어요. 있으면 세금이 늘어요.", "받는 사람이 한국 거주자이고 기한 안에 신고한다고 봤어요.", *(["부모가 살아 있어 세대생략 할증이 붙는다고 봤어요."] if grand else []), "부동산이면 취득세가 따로 붙어요."])


def _inherit(q: str, rb: RuleBook, on: date) -> dict | None:
    if not re.search(r"상속세", q) or not re.search(r"얼마|계산", q) or re.search(r"공제.{0,4}얼마|한도|면제|언제|기한", q):
        return None
    x = amounts(q)
    if not x:
        return reply("need_info", "상속세를 계산하려면 재산 금액이 필요해요.", ask=["빚을 뺀 상속재산이 얼마인가요?", "배우자가 있나요?", "자녀가 몇 명인가요?"])
    kids = next((int(k) for k in re.findall(r"자녀\s*(\d+)\s*명|(\d+)\s*명의?\s*자녀", q) for k in k if k), None)
    said = re.search(r"배우자|아내|남편", q)
    if said is None or kids is None:
        return reply("need_info", "배우자가 있는지, 자녀가 몇 명인지에 따라 공제가 크게 달라져요.", ask=[*(["배우자가 있나요, 없나요?"] if said is None else []), *(["자녀가 몇 명인가요?"] if kids is None else [])], evidence=[cite(rb.rule("inheritance_deduction", on))])
    spouse = not re.search(r"(배우자|아내|남편)(는|은|가|이|도)?\s*(없|사망|돌아가)", q)
    p, one = rb.params(on), lambda v: np.array([float(v)])
    if not kids and spouse:
        return reply("need_info", "자녀가 없으면 배우자가 부모와 함께 상속받을 수도 있어 계산이 달라져요.", ask=["돌아가신 분의 부모님이 살아 계신가요?"])
    legal = 1.5 / (1.5 + kids) if spouse else 0.0
    r = tax.inheritance_tax(net_estate=one(x[0]), prior_all=one(0), prior_heirs=one(0), prior_base=one(0), prior_tax=one(0), spouse_alive=np.array([spouse]), spouse_received=one(x[0] * legal), spouse_legal=one(legal), spouse_prior_base=one(0),
                            n_children=one(kids), minor_years=one(0), n_elderly=one(0), has_descendant=np.array([kids > 0]), fin_assets=one(0), p=p)
    v = {k: float(a[0]) for k, a in r.items()}
    rows = [("상속재산 (빚을 뺀 금액)", x[0]), ("일괄공제 또는 기초·인적공제", -v["base_deduction"])] + ([("배우자공제", -v["spouse_deduction"])] if spouse else []) + [("과세표준", v["tax_base"]), ("산출세액", v["gross_tax"]), ("신고세액공제", v["tax"] - v["gross_tax"]), ("낼 상속세", v["tax"])]
    return reply("answered", f"{'배우자와 ' if spouse else ''}자녀 {kids}명이 {money(x[0])}을 상속받으면 상속세는 {money(v['tax'])}이에요.", rows=[{"name": a, "value": money(b)} for a, b in rows], evidence=[cite(rb.rule(i, on)) for i in ("inheritance_deduction", "inh_gift_brackets", "filing_credit")],
                 basis=[*(["배우자가 법정상속분만큼 받는다고 봤어요."] if spouse else []), "10년 안의 사전증여, 금융재산, 65세 이상·미성년 자녀는 없다고 봤어요.", "가족·자산에 입력하면 이 조건까지 넣어 계산해요."])


def _result(q: str, r: dict, plan_id: str | None) -> dict | None:
    """이미 계산한 분석 결과에 대한 질문."""
    plans = {p["id"]: p for p in r["plans"]}
    hold = plans[r["benchmark_id"]]
    f = r.get("frontier")
    pid = plan_id if plan_id in plans else next((i for i in (f or {}).get("chosen", {}).values() if i in plans), None) or next((x["plan_id"] for x in r["recommendations"] if x["plan_id"]), hold["id"])
    p, m, b = plans[pid], plans[pid]["metrics"], hold["metrics"]
    src = f"{r['meta']['generated_at'][:10]} 분석 {r['meta']['scenario_id']}, 규칙 {r['meta']['rule_version']}"
    pc = lambda v: f"{v * 100:.1f}%" if 0 < v < .1 else f"{v * 100:.0f}%"
    if p["status"] == "rejected":
        return reply("cannot_compute", "이 방법은 제약을 지키지 못해 결과를 쓸 수 없어요.", basis=[src])
    if re.search(r"민감|상승률|금리|바뀌면|틀리면", q):
        pt = next((x for x in (f or {}).get("points", []) if x["id"] == pid), None)
        cases = [(x["case"], x["wealth_gain"], -x["tax_saved"]) for x in (pt or {}).get("models", [])] or ([(x["case"], x["wealth_vs_hold"], x["tax_vs_hold"]) for x in r["robustness"]] if r.get("reference_id") == pid else [])
        if cases:
            return reply("answered", "가정을 하나씩 바꿨을 때 그대로 둘 때와의 차이예요.", rows=[{"name": c, "value": f"순자산 {money(w)}, 세금 {money(t)}"} for c, w, t in cases], basis=[src])
        return reply("cannot_compute", "이 방법은 가정을 바꾼 시험을 하지 않았어요.", ask=["추천 목록에 있는 방법을 고르면 볼 수 있어요."], basis=[src])
    if re.search(r"단점|위험|나쁜|실패|걱정|최악|스트레스|위기", q):
        pt = next((x for x in (f or {}).get("points", []) if x["id"] == pid), None)
        rows = [("돈이 모자랄 확률", pc(m["p_shortfall"])), ("부동산을 급히 팔 확률", pc(m["p_forced_sale"])), ("운이 나쁜 5%의 마지막 순자산", money(m["wealth"]["p5"]))]
        worst = sorted((s for s in (pt or {}).get("stress", []) if s["applies"]), key=lambda s: -s["loss"])[:3]
        rows += [(f"{s['name']}일 때 순자산 감소", money(s["loss"])) for s in worst]
        bad = [x["case"] for x in (pt or {}).get("models", []) if x["tax_saved"] < 0]
        text = f"이 방법에서 돈이 모자랄 확률은 {pc(m['p_shortfall'])}이고, 그대로 두면 {pc(b['p_shortfall'])}예요."
        text += f" 가정이 ‘{bad[0]}’으로 바뀌면 세금이 오히려 늘어요." if bad else ""
        return reply("answered", text, rows=[{"name": a, "value": v} for a, v in rows], basis=[src, "위기 상황에는 일어날 확률을 붙이지 않았어요."])
    if re.search(r"비교|차이|대안|다른 방법", q):
        ids = list(dict.fromkeys([pid, *[x["plan_id"] for x in r["recommendations"] if x["plan_id"]], hold["id"]]))[:6]
        rows = [{"name": plans[i]["name"] if i != hold["id"] else "그대로 두기", "value": f"세금 {money(plans[i]['metrics']['tax_pv'])}, 순자산 {money(plans[i]['metrics']['wealth_mean'])}, 돈이 모자랄 확률 {pc(plans[i]['metrics']['p_shortfall'])}"} for i in ids]
        return reply("answered", f"{len(ids)}가지를 같은 미래 {r['meta']['paths']:,}가지로 비교했어요.", rows=rows, basis=[src])
    if re.search(r"왜|이유|추천|설명|장점|근거|좋은|요약|알려", q):
        rules = {x["rule_id"]: x for x in r["rules"]}
        used = list(dict.fromkeys(i for t in r["detail"].get(pid, {}).get("transactions", []) for i in t["rules"]))
        ev = [{"rule_id": i, "law": rules[i]["law"], "article": rules[i]["article"], "effective_from": rules[i]["effective_from"], "effective_to": rules[i]["effective_to"], "status": rules[i]["status"], "checked": CHECKED[rules[i]["status"]], "source_url": rules[i]["source_url"], "note": rules[i]["note"], "values": ""} for i in used if i in rules]
        if pid == hold["id"]:
            return reply("answered", f"그대로 두면 평생 낼 세금은 {money(b['tax_pv'])}, 마지막 순자산은 평균 {money(b['wealth_mean'])}이에요.", basis=[src])
        return reply("answered", f"그대로 둘 때보다 세금이 평균 {money(-m['tax_vs_hold'])} 줄고 마지막 순자산이 {money(m['wealth_vs_hold'])} 늘어요. 미래 100가지 중 {m['p_better_than_hold'] * 100:.0f}가지에서 더 나았어요.",
                     rows=[{"name": f"{s['year']}년", "value": s["text"]} for s in p["steps"]], evidence=ev, basis=[src, "가정한 값의 결과이지 전망이 아니에요."])
    return None


def _missing(q: str, r: dict | None) -> dict | None:
    if not re.search(r"부족한 정보|더 넣어|추가로 필요|무엇을 입력|빠진", q):
        return None
    return reply("answered" if r else "need_info", "결과를 더 정확하게 하려면 이것들을 채워 주세요." if r else "먼저 가족과 자산을 넣고 계산해 주세요.", ask=list(r["input_warnings"]) if r else ["가족 구성원과 자산"])


def answer(ask: Ask, result: dict | None = None, polish: Callable[[str], str] | None = None) -> dict:
    q = ask.question.strip()
    year = next((int(y) for y in re.findall(r"(20[2-4]\d)\s*년", q) if int(y) >= date.today().year), None)
    on = ask.on or (date(year, 12, 31) if year else date.today())
    rb = RuleBook(date.today())
    out = _missing(q, result)
    low = q.lower()
    gap = next((v for k, v in NOT_BUILT.items() if k in low), None)
    if out is None and gap:
        out = reply("unsupported", f"아직 계산하지 못하는 주제예요: {gap}. 결과에 0원으로 넣지도 않았어요.", basis=["전문가에게 직접 물어보세요."])
    about = re.search(r"이 (방법|전략|계획|결과)|추천|왜|비교|대안|스트레스|최악|위기|우리|요약|민감", q)
    if out is None and about and result:
        out = _result(q, result, ask.plan_id)
    out = out or _gift(q, rb, on) or _inherit(q, rb, on)
    if out is None and about and not result and re.search(r"이 (방법|전략|계획|결과)|추천", q):
        out = reply("need_info", "아직 계산한 결과가 없어요. 전략에서 ‘줄일 방법 찾기’를 먼저 눌러 주세요.")
    if out is None:
        out = _lookup(q, rb, on)
    return _polish(out, result, polish or _local_llm())


def _lookup(q: str, rb: RuleBook, on: date) -> dict:
    # 세금 이름을 말했으면 그 세금의 규칙을 앞세운다
    said = [t for w, t in (("증여", "gift"), ("상속", "inherit"), ("양도", "cgt"), ("취득", "acqui"), ("법인", "corp")) if w in q]
    fits = lambda d: 1.6 if d["kind"] == "rule" and any(t in d["rule"].tax_type for t in said) else 1.0
    hits = index(on).search(q, weight=fits if len(said) == 1 else lambda d: 1.0)
    rules, seen = [], set()
    for _, d in hits:
        if d["kind"] == "rule" and d["rule"].rule_id not in seen:
            seen.add(d["rule"].rule_id)
            try:
                rules.append(rb.rule(d["rule"].rule_id, on))
            except LookupError:
                rules.append(d["rule"])
    law = statutes(on)
    arts = [d["x"] for _, d in hits if d["kind"] == "article"][:2]
    if rules:  # 규칙을 찾았으면 그 규칙이 가리키는 조문을 먼저 보인다
        arts = [law[k] for k in sorted(law_connector.refs(rules[0]), key=lambda k: (k[0], [int(n) for n in k[1].split("의")])) if k in law][:4] or arts
    texts = [quote(a) for a in arts]
    if not rules and not arts:
        return reply("need_law", "가지고 있는 규칙과 법령에서 근거를 찾지 못해 답하지 않을게요.", ask=["세금 이름이나 거래(증여, 매매, 상속)를 넣어 다시 물어봐 주세요."], basis=["국가법령정보센터(law.go.kr)에서 직접 확인할 수 있어요."])
    top = rules[0] if rules else None
    later = [r for r in rb.rules if top and r.rule_id == top.rule_id and r.effective_from > on]
    note = lambda r: r.note if r.note.endswith((".", "요")) or not r.note else r.note + "."
    status = "answered" if (arts and not top) or (top and top.validation_status in {"text_checked", "official_verified"}) else "need_law" if top and top.validation_status == "pending_review" else "answered"
    text = f"{on.year}년 {top.law_name} {top.article_number} 기준이에요." if top else f"관련 조문은 {arts[0]['law']} {law_connector.label(arts[0]['no'])}({arts[0]['title']})이에요. 근거에서 원문을 볼 수 있어요."
    rows = [{"name": PARAM[k], "value": _describe({k: v}).removeprefix(PARAM[k] + " ")} for k, v in top.parameters.items() if k in PARAM and v is not None] if top else []
    basis = [note(top)] if top and top.note else []
    basis += [f"{r.effective_from.isoformat()}부터 이렇게 바뀌어요: {_describe({k: v for k, v in r.parameters.items() if top.parameters.get(k) != v})}." for r in later]
    if top and top.validation_status in {"secondary_checked", "pending_review"}:
        basis.append("이 규칙의 숫자는 법령 원문과 아직 맞춰 보지 못했어요. 쓰기 전에 원문을 확인해 주세요.")
    if not arts:
        basis.append("이 조문의 원문은 아직 받지 못했어요. 설정에서 ‘지금 확인’을 눌러 주세요.")
    return reply(status, text, rows=rows, evidence=[*map(cite, rules[:1 if texts else 3]), *texts], basis=basis)


# ── 말 다듬기 (선택) ────────────────────────────────────────

def _tokens(text: str) -> set[str]:
    """검사할 값: 숫자(쉼표 제거)와 조문 번호."""
    return {re.sub(r"[,\s]", "", x) for x in re.findall(r"제\s*\d+\s*조(?:의\s*\d+)?|\d[\d,]*(?:\.\d+)?", text)}


def grounded(text: str, evidence: str) -> bool:
    return _tokens(text) <= _tokens(evidence)


def mask(text: str, names: list[str]) -> tuple[str, dict[str, str]]:
    """이름을 가린다. 긴 이름부터 바꿔 일부만 남지 않게 한다."""
    back = {}
    for i, n in enumerate(sorted({x for x in names if x and len(x) > 1}, key=len, reverse=True)):
        if n in text:
            back[f"[{chr(65 + i % 26)}{i // 26 or ''}]"] = n
            text = text.replace(n, f"[{chr(65 + i % 26)}{i // 26 or ''}]")
    return text, back


def _polish(out: dict, result: dict | None, llm: Callable[[str], str] | None) -> dict:
    if not llm or out["status"] != "answered":
        return out
    facts = out["text"] + "\n" + "\n".join(f"{r['name']}: {r['value']}" for r in out["rows"]) + "\n" + "\n".join(out["basis"])
    names = list((result or {}).get("names", {}).values())
    hidden, back = mask(facts, names)
    try:
        said = llm("아래 사실만 써서 한국어 해요체로 두세 문장으로 설명해라. 숫자와 조문을 새로 쓰거나 바꾸지 마라.\n\n" + hidden)
    except Exception:
        return out
    if not said or not grounded(said, hidden) or len(said) > 1200:
        return out  # 근거에 없는 숫자나 조문이 있으면 버린다
    for k, v in back.items():
        said = said.replace(k, v)
    return {**out, "text": said.strip(), "polished": True}


def _local_llm() -> Callable[[str], str] | None:
    url = os.getenv("KYN_LLM_URL")
    if not url:
        return None
    if urllib.parse.urlparse(url).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("KYN_LLM_URL은 이 컴퓨터 안의 주소여야 한다. 가족 재무정보를 밖으로 보내지 않는다")

    def call(prompt: str) -> str:  # OpenAI 호환 주소(Ollama, llama.cpp 등)
        body: dict[str, Any] = {"model": os.getenv("KYN_LLM_MODEL", "local"), "messages": [{"role": "user", "content": prompt}], "temperature": 0}
        req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", json.dumps(body).encode(), {"content-type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=40) as r:
            return json.load(r)["choices"][0]["message"]["content"]
    return call
