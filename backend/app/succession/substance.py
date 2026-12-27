"""경제적 실질과 법적 제약 검증.

reject        : 후보에서 제외
expert_review : 계산은 하되 전문가 검토 없이는 추천하지 않음
info          : 결과를 읽을 때 알아야 할 조건
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import Action, AssetKind, Family, Plan
from .simulate import CORP, Result

MIN_EXECUTION = 0.5
MIN_REPAYMENT = 0.7
FUNDING_CODES = {"TAX_FUNDING_GAP", "UNFUNDED"}


@dataclass(frozen=True)
class Finding:
    level: str
    code: str
    message: str
    law: str = ""

    def dict(self):
        return asdict(self)


def check_action(fam: Family, act: Action) -> list[Finding]:
    out: list[Finding] = []
    assets, members = {a.id: a for a in fam.assets}, {m.id: m for m in fam.members}
    add = lambda *a: out.append(Finding(*a))
    known = set(members) | {CORP}
    if act.source not in known or (act.target and act.target not in known):
        return [Finding("reject", "UNKNOWN_PARTY", "등록되지 않은 거래 당사자다")]
    if act.source == act.target:
        return [Finding("reject", "SELF_DEAL", "자기 자신과의 거래다")]
    needs_target = act.kind in {"gift_asset", "gift_cash", "related_sale", "exchange", "family_loan"}
    if needs_target and not act.target:
        return [Finding("reject", "NO_TARGET", "거래 상대방이 없다")]
    if act.kind in {"gift_asset", "gift_cash"} and CORP in (act.source, act.target):
        return [Finding("reject", "CORP_GIFT", "법인과의 증여는 지원하지 않는다", "법인세법 자산수증이익")]
    for aid in filter(None, (act.asset_id, act.other_asset_id)):
        a = assets.get(aid)
        if a is None:
            if aid in {"FC_EQ"} and act.kind == "gift_asset":
                continue
            return [Finding("reject", "UNKNOWN_ASSET", f"자산 {aid}를 찾을 수 없다")]
        year = fam.assumptions.base_year + act.year
        if a.no_transfer:
            add("reject", "PROTECTED_TRANSFER", f"{a.name}: 사용자가 이전을 금지했다")
        if a.no_sale and act.kind in {"sell", "related_sale", "exchange"}:
            add("reject", "PROTECTED_SALE", f"{a.name}: 사용자가 매각을 금지했다")
        if a.min_hold_until and year < a.min_hold_until:
            add("reject", "MIN_HOLD", f"{a.name}: 최소 보유기간({a.min_hold_until}년) 전이다")
        if a.kind == AssetKind.HOME and act.kind in {"sell", "related_sale", "exchange"}:
            add("reject", "HOME", f"{a.name}: 실거주 주택 처분은 주거 안정과 1세대1주택 과세 때문에 지원하지 않는다", "소득세법 제89조")
    if act.kind == "related_sale":
        if act.price_ratio <= .95:
            add("expert_review", "LOW_PRICE", "시가보다 5% 이상 낮은 특수관계인 거래: 양도가액이 시가로 재계산된다", "소득세법 제101조")
        if act.price_ratio > 1.05:
            add("reject", "HIGH_PRICE", "고가 양수는 양도자 증여이익 계산이 구현되지 않았다", "상증세법 제35조")
        if act.target == CORP and act.price_ratio != 1:
            add("reject", "CORP_PRICE", "법인에 대한 시가 외 거래는 법인세·주주 증여의제 이중 쟁점이 있다", "상증세법 제45조의5")
        if act.vendor_loan:
            add("expert_review", "VENDOR_LOAN", "매매대금을 대여로 처리하면 실제 상환 기록이 없을 때 증여로 재구성될 수 있다", "상증세법 제44조, 제45조")
        else:
            add("info", "PROOF_OF_FUNDS", "매수인의 자금출처와 대금 지급 기록이 필요하다", "상증세법 제45조")
    if act.kind == "sell" and assets[act.asset_id].kind != AssetKind.FINANCIAL and (
            act.fraction < 1 or len(assets[act.asset_id].holdings) > 1):
        add("info", "PARTIAL_SALE", "지분이나 일부만 파는 거래다. 지분 할인을 가정했고 실제 매수자와 가격은 확인이 필요하다")
    if act.kind == "exchange":
        add("expert_review", "EXCHANGE", "양쪽 모두 양도로 과세된다. 감정평가와 교환 목적의 소명이 필요하다", "소득세법 제88조")
    if act.kind == "family_loan":
        if act.loan_rate is not None and act.loan_rate < .046:
            add("expert_review", "LOW_RATE", "적정이자율(4.6%)보다 낮은 대여: 이익이 기준금액 미만이어도 원금 상환 실질이 없으면 원금 전체가 증여로 판단될 수 있다", "상증세법 제41조의4, 제45조의5")
        add("info", "LOAN_DOCS", "차용증, 이자 이체, 원금 상환 기록이 필요하다", "상증세법 제41조의4")
    if act.assume_debt:
        add("info", "DEBT_PROOF", "수증자가 채무를 실제로 인수하고 상환해야 부담부증여로 인정된다", "상증세법 제47조")
    if act.kind == "found_corp":
        add("expert_review", "CORP", "주주 자금출처, 과점주주 간주취득세, 대도시 중과, 가업 실질을 확인해야 한다")
    t = members.get(act.target or "")
    if t and act.kind.startswith("gift") and t.tax_residency != "KR":
        add("expert_review", "NONRESIDENT", f"{t.name}: 비거주자 수증자라 증여재산공제를 0원으로 계산했다", "상증세법 제53조")
        if t.tax_residency == "DE":
            add("expert_review", "DE_GIFT_TAX", f"{t.name}: 독일 거주자는 해외 재산을 증여받아도 독일 증여세 대상이 될 수 있다. "
                "독일 세액은 이 결과에 들어 있지 않다", "ErbStG § 2")
    return out


def check_plan(fam: Family, plan: Plan) -> list[Finding]:
    out = [f for a in plan.actions for f in check_action(fam, a)]
    moves: dict[str, list[tuple[int, str, str]]] = {}
    for a in plan.actions:
        if a.asset_id and a.target and a.kind in {"gift_asset", "related_sale", "exchange"}:
            moves.setdefault(a.asset_id, []).append((a.year, a.source, a.target))
        if a.kind == "exchange" and a.other_asset_id:
            moves.setdefault(a.other_asset_id, []).append((a.year, a.target, a.source))
    for aid, seq in moves.items():
        seq.sort()
        for i, (_, s, _) in enumerate(seq):
            if any(t == s for _, _, t in seq[i + 1:]):
                out.append(Finding("reject", "CIRCULAR", f"{aid}: 원소유자에게 되돌아오는 순환 거래다", "국세기본법 제14조"))
    loans = [(a.source, a.target) for a in plan.actions if a.kind == "family_loan"]
    if any((t, s) in loans for s, t in loans):
        out.append(Finding("reject", "CIRCULAR_LOAN", "서로 돈을 빌려주는 순환 대여다", "국세기본법 제14조"))
    years = fam.assumptions
    for g in plan.actions:
        for s in plan.actions:
            if g.kind == "gift_asset" and s.kind == "sell" and g.asset_id == s.asset_id and g.target == s.source \
                    and 0 <= s.year - g.year < 10:
                out.append(Finding("info", "CARRYOVER", "증여 후 10년 안에 팔면 증여자의 취득가액으로 양도세를 계산한다", "소득세법 제97조의2"))
    if years.horizon < max([a.year for a in plan.actions], default=0):
        out.append(Finding("reject", "BEYOND_HORIZON", "분석 기간 이후의 거래다"))
    uniq = {(f.level, f.code, f.message): f for f in out}
    return list(uniq.values())


def check_result(plan: Plan, r: Result, bench: Result) -> list[Finding]:
    out = []
    planned = [a for a in plan.actions if a.trigger is None]
    for i, a in enumerate(planned):
        p = [x["probability"] for x in r.log if x["t"] == a.year and x["from"] == a.source
             and (x["to"] == a.target or a.target is None)]
        if r.log and a.kind != "found_corp" and max(p, default=0) < min(MIN_EXECUTION, .9 * _alive(r, a)):
            out.append(Finding("reject", "UNFUNDED", f"{a.year}년 차 {a.kind}: 자금이나 소유 지분이 모자라 실행되지 않는 경로가 많다"))
    for y in sorted({a.year for a in planned}):
        extra = r.short_by_year[y:y + 6] - bench.short_by_year[y:y + 6]
        if extra.max() > .1:
            out.append(Finding("reject", "TAX_FUNDING_GAP", f"{y}년 차 거래의 세금(분납 포함)을 낼 현금이 {y + int(extra.argmax())}년 차에 모자란다. 재원 조달 거래가 함께 있어야 한다"))
            break
    if r.loan_repayment < MIN_REPAYMENT:
        out.append(Finding("reject", "LOAN_NOT_REPAID", "차입자의 소득으로 대여금을 갚지 못한다. 실질이 증여로 판단될 위험이 크다", "상증세법 제44조"))
    if (r.unresolved > 1e6).mean() > (bench.unresolved > 1e6).mean() + .05:
        out.append(Finding("reject", "INSOLVENT", "자산을 팔아도 해소되지 않는 현금 부족이 남는다"))
    if r.settled.mean() < bench.settled.mean() and r.tax_pv.mean() < bench.tax_pv.mean():
        out.append(Finding("info", "TAX_CUT_BY_LOSS", "세금은 줄지만 가족 순자산도 준다. 절세 성과로 인정하지 않는다"))
    return out


def _alive(r: Result, a: Action) -> float:
    return getattr(r, "alive_at", {}).get((a.source, a.target, a.year), 1.0)
