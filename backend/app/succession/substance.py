"""경제적 실질과 법적 제약 검증.

reject        : 후보에서 제외
expert_review : 계산은 하되 전문가 검토 없이는 추천하지 않음
info          : 결과를 읽을 때 알아야 할 조건
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .model import Action, AssetKind, Family, Plan, equity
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


CAPITAL = {"capital_increase", "contribute", "capital_reduction", "merge"}


def check_action(fam: Family, act: Action, corps: frozenset[str] = frozenset({CORP}), owners: dict[str, set[str]] = {}) -> list[Finding]:
    """corps는 이 거래 시점까지 존재할 수 있는 법인 id, owners는 새 법인의 주주다."""
    out: list[Finding] = []
    corps = corps | {c.id for c in fam.corporations}
    assets, members = {a.id: a for a in fam.assets}, {m.id: m for m in fam.members}
    add = lambda *a: out.append(Finding(*a))
    known = set(members) | corps
    if act.source not in known or (act.target and act.target not in known) or set(act.shares) - known:
        return [Finding("reject", "UNKNOWN_PARTY", "등록되지 않은 거래 당사자다")]
    if act.source == act.target and act.kind != "capital_reduction":
        return [Finding("reject", "SELF_DEAL", "자기 자신과의 거래다")]
    needs_target = act.kind in {"gift_asset", "gift_cash", "related_sale", "exchange", "family_loan", "corp_gift"} | CAPITAL
    if needs_target and not act.target:
        return [Finding("reject", "NO_TARGET", "거래 상대방이 없다")]
    if act.kind in CAPITAL:
        if act.target not in corps or (act.kind == "merge" and act.source not in corps):
            return [Finding("reject", "NOT_A_CORP", "증자·감자·합병은 법인에만 할 수 있다")]
        out += _check_capital(act)
    if act.kind in {"family_loan", "borrow"} and act.source in corps:
        return [Finding("reject", "CORP_LENDING", "법인이 가족이나 다른 법인에 빌려주는 거래(가지급금)는 인정이자 과세를 계산하지 않아 지원하지 않는다", "법인세법 제52조, 제28조")]
    if act.kind in {"gift_asset", "gift_cash"} and corps & {act.source, act.target}:
        return [Finding("reject", "CORP_GIFT", "법인과의 증여는 지원하지 않는다", "법인세법 자산수증이익")]
    if act.repeat > 1 and act.kind not in {"gift_cash", "corp_gift", "invest"}:
        return [Finding("reject", "REPEAT", "해마다 되풀이하는 것은 현금 증여, 법인 증여, 투자만 된다")]
    if act.kind == "corp_gift":
        if act.target not in corps or act.source not in members:
            return [Finding("reject", "NOT_A_CORP", "가족이 법인에 주는 거래만 계산한다")]
        add("expert_review", "CORP_GIFT_TAX", "법인에 그냥 준 돈에는 법인세가 붙고, 주주 몫의 이익이 1년에 1억원 이상이면 증여세도 붙는다. 기준 아래로 해마다 나누는 것이 하나의 증여로 보일 수 있다", "상증세법 제45조의5, 제43조, 국세기본법 제14조")
    if act.kind == "gift_cash" and act.repeat > 1:
        add("info", "ANNUITY", "해마다 줄 돈을 미리 약정하면 받을 돈 전부를 한 번에 증여한 것으로 평가할 수 있다. 해마다 따로 정하고 이체한다", "상증세법 제65조")
    for aid in filter(None, (act.asset_id, act.other_asset_id)):
        a = assets.get(aid)
        if a is None:
            if aid in {equity(c) for c in corps} and act.kind in {"gift_asset", "related_sale", "contribute"}:
                if act.kind == "related_sale":
                    add("info", "SHARE_SALE", "비상장주식 양도다. 양도소득세 20~25%와 증권거래세 0.35%를 계산했다", "소득세법 제104조")
                continue
            return [Finding("reject", "UNKNOWN_ASSET", f"자산 {aid}를 찾을 수 없다")]
        year = fam.assumptions.base_year + act.year
        if a.kind == AssetKind.BUSINESS:
            add("reject", "BUSINESS", f"{a.name}: 사업만 떼어 옮기는 거래(사업양수도·분할)는 지원하지 않는다. 주식이나 합병으로 옮긴다")
        if a.no_transfer:
            add("reject", "PROTECTED_TRANSFER", f"{a.name}: 사용자가 이전을 금지했다")
        if a.recipients is not None and act.kind in {"gift_asset", "related_sale", "exchange", "contribute"} and act.target not in a.recipients \
                and not (owners.get(act.target) and owners[act.target] <= set(a.recipients)):
            add("reject", "RECIPIENT", f"{a.name}: 받을 사람으로 정하지 않은 상대에게 넘기는 거래다")
        if a.no_sale and act.kind in {"sell", "related_sale", "exchange"}:
            add("reject", "PROTECTED_SALE", f"{a.name}: 사용자가 매각을 금지했다")
        if a.min_hold_until and year < a.min_hold_until:
            add("reject", "MIN_HOLD", f"{a.name}: 최소 보유기간({a.min_hold_until}년) 전이다")
        if a.lived_in and act.kind in {"sell", "related_sale", "exchange"}:
            add("reject", "HOME", f"{a.name}: 살고 있는 집을 처분하는 거래는 지원하지 않는다", "소득세법 제89조")
        elif a.kind == AssetKind.HOME and act.kind in {"related_sale", "exchange"}:
            add("reject", "HOME", f"{a.name}: 가족끼리 집을 사고파는 거래는 다주택 취득세 중과를 계산하지 못해 지원하지 않는다", "지방세법 제13조의2")
    if act.kind == "related_sale":
        if act.price_ratio <= .95:
            add("expert_review", "LOW_PRICE", "시가보다 5% 이상 낮은 특수관계인 거래: 양도가액이 시가로 재계산된다", "소득세법 제101조")
        if act.price_ratio > 1.05:
            add("reject", "HIGH_PRICE", "고가 양수는 양도자 증여이익 계산이 구현되지 않았다", "상증세법 제35조")
        if act.target in corps and act.price_ratio != 1:
            add("reject", "CORP_PRICE", "법인에 대한 시가 외 거래는 법인세·주주 증여의제 이중 쟁점이 있다", "상증세법 제45조의5")
        if act.vendor_loan:
            add("expert_review", "VENDOR_LOAN", "매매대금을 대여로 처리하면 실제 상환 기록이 없을 때 증여로 재구성될 수 있다", "상증세법 제44조, 제45조")
        else:
            add("info", "PROOF_OF_FUNDS", "매수인의 자금출처와 대금 지급 기록이 필요하다", "상증세법 제45조")
    if act.kind == "exchange":
        add("expert_review", "EXCHANGE", "양쪽 모두 양도로 과세된다. 감정평가와 교환 목적의 소명이 필요하다", "소득세법 제88조")
    if act.kind == "family_loan":
        if act.loan_rate is not None and act.loan_rate < .046:
            add("expert_review", "LOW_RATE", "적정이자율(4.6%)보다 낮은 대여: 이익이 기준금액 미만이어도 원금 상환 실질이 없으면 원금 전체가 증여로 판단될 수 있다", "상증세법 제41조의4, 제45조의5")
        add("info", "LOAN_DOCS", "차용증, 이자 이체, 원금 상환 기록이 필요하다", "상증세법 제41조의4")
    if act.assume_debt:
        add("info", "DEBT_PROOF", "수증자가 채무를 실제로 인수하고 상환해야 부담부증여로 인정된다", "상증세법 제47조")
    if act.kind == "found_corp":
        if act.target and (act.target in members or act.target in assets or act.target in {c.id for c in fam.corporations}):
            add("reject", "DUPLICATE_ID", "이미 쓰는 id로 법인을 세울 수 없다")
        if not act.shares or min(act.shares.values()) <= 0:
            add("reject", "NO_SHAREHOLDER", "출자자와 납입금이 필요하다")
        add("expert_review", "CORP", "주주 자금출처, 과점주주 간주취득세, 대도시 중과, 가업 실질을 확인해야 한다")
    t = members.get(act.target or "")
    if t and act.kind.startswith("gift") and t.tax_residency != "KR":
        add("expert_review", "NONRESIDENT", f"{t.name}: 비거주자 수증자라 증여재산공제를 0원으로 계산했다", "상증세법 제53조")
        if t.tax_residency == "DE":
            add("expert_review", "DE_GIFT_TAX", f"{t.name}: 독일 거주자는 해외 재산을 증여받아도 독일 증여세 대상이 될 수 있다. "
                "독일 세액은 이 결과에 들어 있지 않다", "ErbStG § 2")
    return out


def _check_capital(act: Action) -> list[Finding]:
    out = []
    add = lambda *a: out.append(Finding(*a))
    if act.kind == "capital_increase":
        if not act.shares or min(act.shares.values()) <= 0:
            add("reject", "NO_SHAREHOLDER", "청약자와 납입금이 필요하다")
        add("info", "RIGHTS_ISSUE", "주주총회·이사회 결의, 신주인수권 배제 사유, 납입 자금출처 기록이 필요하다", "상법 제418조")
    if act.kind in {"capital_increase", "contribute"} and act.price_ratio != 1:
        add("expert_review", "UNEQUAL_ISSUE", "평가액과 다른 발행가다. 균등배정분을 넘긴 주식의 이익은 금액 기준 없이 증여로 과세된다", "상증세법 제39조")
    if act.kind == "contribute":
        add("expert_review", "CONTRIBUTION", "현물출자는 검사인·감정인 조사가 필요하고 출자자에게 양도세가 바로 생긴다. 지주회사 과세이연(조특법 제38조의2)은 적용하지 않았다", "상법 제422조")
    if act.kind == "capital_reduction":
        if act.price_ratio > 1:
            add("reject", "HIGH_REDUCTION", "평가액보다 비싸게 소각하는 감자는 의제배당과 증여의 구분이 필요해 지원하지 않는다", "상증세법 제39조의2")
        elif act.price_ratio < 1 and act.source != act.target:
            add("expert_review", "UNEQUAL_REDUCTION", "일부 주주의 주식만 싸게 소각하면 남은 주주에게 증여로 과세된다. 2027년부터 자기주식 취득에도 같은 규정이 적용된다", "상증세법 제39조의2")
        add("info", "CREDITOR", "주주총회 특별결의와 채권자 보호절차(1개월 이상)가 필요하다", "상법 제438조, 제439조")
    if act.kind == "merge":
        if act.price_ratio != 1:
            add("expert_review", "UNFAIR_MERGER", "공정한 비율이 아닌 합병이다. 이익을 본 대주주에게 증여세가, 법인에 부당행위계산 부인이 문제된다", "상증세법 제38조, 법인세법 제52조")
        add("expert_review", "MERGER", ("적격합병을 가정했다. 1년 이상 사업 계속, 합병대가 80% 이상 주식, 사업 계속, 근로자 80% 승계와 3년 사후관리를 모두 확인해야 한다"
            if act.qualified else "비적격합병으로 계산했다. 소멸법인 자산의 양도차익과 주주 의제배당이 한꺼번에 과세된다"), "법인세법 제44조")
    return out


def check_plan(fam: Family, plan: Plan) -> list[Finding]:
    founded = frozenset(a.target or CORP for a in plan.actions if a.kind == "found_corp")
    # 받을 사람으로 정한 가족만 주주인 새 법인은 그 사람들이 받는 것으로 본다
    owners = {a.target or CORP: set(a.shares) for a in plan.actions if a.kind == "found_corp"}
    out = [f for a in plan.actions for f in check_action(fam, a, founded | {CORP}, owners)]
    born = {a.target or CORP: a.year for a in plan.actions if a.kind == "found_corp"}
    gone = {a.source: a.year for a in plan.actions if a.kind == "merge"}
    for a in plan.actions:
        used = {x for x in (a.source, a.target, *a.shares) if x} - {m.id for m in fam.members}
        for c in used:
            late = c not in born and c not in {x.id for x in fam.corporations}
            if late or (c in born and a.year < born[c]) or (c in gone and (a.year > gone[c] or (a.year == gone[c] and a.kind == "invest"))):
                out.append(Finding("reject", "CORP_MISSING", f"{c}: 설립 전이거나 합병으로 없어진 법인을 거래에 썼다"))
    out += _partial_sales(fam, plan)
    split = {}
    for a in plan.actions:
        if a.kind == "family_loan" and a.loan_rate is not None and a.loan_rate < .046 and a.target not in {m.id for m in fam.members}:
            split.setdefault(a.source, set()).add(a.target)
    if any(len(v) > 1 for v in split.values()):
        out.append(Finding("expert_review", "LOAN_SPLIT", "한 사람이 여러 법인에 저리로 나눠 빌려준다. 증여의제 기준금액을 피하려는 분할로 보일 수 있다", "국세기본법 제14조, 상증세법 제45조의5"))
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
    estate = {a.id: a for a in fam.assets if a.is_real_estate}
    for aid, wait in plan.sell_after.items():
        a = estate.get(aid)
        if a is None or wait < 0 or any(h.owner_id not in {m.id for m in fam.members} for h in a.holdings):
            out.append(Finding("reject", "HEIR_SALE", f"{aid}: 가족이 직접 가진 부동산만 물려받은 뒤 팔 수 있다"))
        elif a.no_sale:
            out.append(Finding("reject", "PROTECTED_SALE", f"{a.name}: 사용자가 매각을 금지했다"))
        elif wait == 0:
            out.append(Finding("info", "HEIR_SALE_SOON", f"{a.name}: 상속 뒤 6개월 안에 팔면 판 값이 상속재산의 시가가 된다. 양도차익은 거의 없지만 상속세를 시가로 낸다", "상증세법 시행령 제49조, 소득세법 시행령 제163조 제9항"))
        else:
            out.append(Finding("info", "HEIR_SALE_LATER", f"{a.name}: 상속받은 사람의 취득가액은 상속 때 평가액이다. 평가를 낮게 받으면 상속세는 줄고 팔 때 양도세가 늘어난다", "소득세법 시행령 제163조 제9항"))
    years = fam.assumptions
    for g in plan.actions:
        for s in plan.actions:
            if g.kind == "gift_asset" and s.kind == "sell" and g.asset_id == s.asset_id and g.target == s.source \
                    and 0 <= s.year - g.year < 10:
                out.append(Finding("info", "CARRYOVER", "증여 후 10년 안에 팔면 증여자의 취득가액으로 양도세를 계산한다", "소득세법 제97조의2"))
    if years.horizon < max([a.year + a.repeat - 1 for a in plan.actions], default=0):
        out.append(Finding("reject", "BEYOND_HORIZON", "분석 기간 이후의 거래다"))
    uniq = {(f.level, f.code, f.message): f for f in out}
    return list(uniq.values())


def _partial_sales(fam: Family, plan: Plan) -> list[Finding]:
    """부동산을 남에게 팔려면 그해 거래가 끝났을 때 가족에게 남은 지분이 없어야 한다. 공동소유자는 함께 팔아야 한다."""
    estate = {a.id: a for a in fam.assets if a.is_real_estate}
    left = {k: {h.owner_id: h.share for h in a.holdings} for k, a in estate.items()}
    out = []
    for y in sorted({a.year for a in plan.actions}):
        sold = set()
        for a in (x for x in plan.actions if x.year == y and x.asset_id in estate):
            q = left[a.asset_id].get(a.source, 0) * a.fraction
            if a.kind == "sell":
                sold.add(a.asset_id)
            elif a.kind in {"gift_asset", "related_sale", "exchange", "contribute"}:
                left[a.asset_id][a.target] = left[a.asset_id].get(a.target, 0) + q
            else:
                continue
            left[a.asset_id][a.source] = left[a.asset_id].get(a.source, 0) - q
        out += [Finding("reject", "PARTIAL_SALE", f"{estate[k].name}: 지분이나 일부만 남에게 파는 거래다. 살 사람을 찾기 어려워 후보에서 뺐다")
                for k in sorted(sold) if sum(left[k].values()) > 1e-6]
    return out


def check_result(plan: Plan, r: Result, bench: Result) -> list[Finding]:
    out = []
    if max(r.unsupported.values(), default=0) > .01:
        out.append(Finding("reject", "UNSUPPORTED_TAX", " / ".join(r.unsupported) + ". 이 경우의 법인세와 증여의제를 계산하지 못한다", "법인세법 제52조, 상증세법 제45조의5"))
    planned = [a for a in plan.actions if a.trigger is None]
    for i, a in enumerate(planned):
        p = [x["probability"] for x in r.log if x["t"] == a.year and x["from"] == a.source
             and (x["to"] == a.target or a.target is None) and _same(a, x)]
        if a.kind == "capital_reduction" and a.source == a.target:
            p = [x["probability"] for x in r.log if x["t"] == a.year and x["kind"] == a.kind and x["to"] == a.target]
        if r.log and a.kind != "found_corp" and max(p, default=0) < min(MIN_EXECUTION, .9 * _alive(r, a)):
            out.append(Finding("reject", "UNFUNDED", f"{a.year}년 차 {a.kind}: 자금이나 소유 지분이 모자라 실행되지 않는 경로가 많다"))
        if a.repeat > 1 and a.amount and r.log:  # 해마다 주기로 한 돈이 처음 몇 해부터 떨어지면 할 수 있는 계획이 아니다
            n = min(a.repeat, 5)
            paid = sum(x["probability"] * x["market_value"] for x in r.log if a.year <= x["t"] < a.year + n and x["from"] == a.source and x["to"] == a.target and x["kind"] == a.kind)
            if paid < .7 * n * a.amount * min(1, _alive(r, a)):
                out.append(Finding("reject", "UNFUNDED", f"{a.year}년 차부터 해마다 줄 돈이 모자라 처음 {n}년도 채우지 못한다"))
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


def _same(a: Action, x: dict) -> bool:
    """기록이 바로 이 거래의 것인지. 같은 사람 사이의 다른 증여와 헷갈리지 않게 한다."""
    kinds = {"gift_asset": {"gift_asset", "burdened_gift"}}.get(a.kind, {a.kind})
    return x["kind"] in kinds and (not a.asset_id or x["asset"] == a.asset_id)


def _alive(r: Result, a: Action) -> float:
    return getattr(r, "alive_at", {}).get((a.source, a.target, a.year), 1.0)
