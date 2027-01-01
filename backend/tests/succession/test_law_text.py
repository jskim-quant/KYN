"""규칙의 숫자가 함께 배포한 법령 원문(rules/law_text.json)에 실제로 적혀 있는지 본다."""
import json
import re
from datetime import date

import pytest

from app.succession import law_connector as lc
from app.succession.rulebook import RuleBook

TEXT = json.loads(lc.BASE.read_text(encoding="utf-8"))
RB = RuleBook(date(2026, 12, 28))


def law(name, no, on):
    rows = [a for a in TEXT["articles"] if a["law"] == name and a["no"] == no and a["from"] <= on]
    return re.sub(r"[ \n│,]", "", max(rows, key=lambda a: a["from"])["text"])


def pct(r):
    n = round(r * 1000, 4)
    return {f"100분의{n / 10:g}", f"1천분의{n:g}", f"1000분의{n:g}", f"1만분의{n * 10:g}", f"{n / 10:g}퍼센트"}


def won(v):
    e, m = divmod(int(v), 100_000_000)
    c, m = divmod(m // 10_000, 1000)
    tail = {""} if not (c or m) else {(f"{c}천" if c else "") + (f"{m}" if m else "") + "만", f"{c * 1000 + m}만"}
    return {(f"{e}억" if e else "") + t + "원" for t in tail}


S, D = "상속세 및 증여세법", " 시행령"
CHECK = [  # 규칙, 기준일, 법령, 조, 비율, 금액
    ("inh_gift_brackets", "20270101", S, "26", lambda p: p["rate"], lambda p: p["lower"][1:]),
    ("installment", "20270101", S, "71", lambda p: [], lambda p: [p["min_tax"]]),
    ("installment", "20270101", "국세기본법 시행규칙", "19의3", lambda p: [p["rate"]], lambda p: []),
    ("installment", "20270101", "국세징수법", "18", lambda p: [p["collateral_ratio"]], lambda p: []),
    ("low_price_transfer", "20270101", S + D, "26", lambda p: [p["ratio"]], lambda p: [p["amount"]]),
    ("free_loan", "20270101", "법인세법 시행규칙", "43", lambda p: [p["fair_rate"]], lambda p: []),
    ("free_loan", "20270101", S + D, "31의4", lambda p: [], lambda p: [p["threshold"]]),
    ("specific_corporation", "20270101", S, "45의5", lambda p: [p["holding_ratio"]], lambda p: []),
    ("specific_corporation", "20270101", S + D, "34의5", lambda p: [], lambda p: [p["threshold"]]),
    ("unlisted_share_valuation", "20270101", S + " 시행규칙", "17", lambda p: [p["capitalization_rate"]], lambda p: []),
    ("income_brackets", "20270101", "소득세법", "55", lambda p: p["rate"], lambda p: p["lower"][1:-1]),
    ("capital_gains", "20270101", "소득세법", "104", lambda p: [p["under_1y"], p["under_2y"]], lambda p: []),
    ("capital_gains", "20270101", "소득세법", "95", lambda p: [p["ltd_start"] * p["ltd_per_year"], p["ltd_cap"]], lambda p: []),
    ("capital_gains", "20270101", "소득세법", "103", lambda p: [], lambda p: [p["basic_deduction"]]),
    ("non_business_land", "20270101", "소득세법", "104", lambda p: [.06 + p["surcharge"], .45 + p["surcharge"]], lambda p: []),
    ("non_business_land", "20280101", "소득세법", "104", lambda p: [.06 + p["surcharge"], .45 + p["surcharge"]], lambda p: []),
    ("non_business_land", "20280101", "법인세법", "55의2", lambda p: [p["corporate_surcharge"]], lambda p: []),
    ("unfair_transaction", "20270101", "소득세법 시행령", "167", lambda p: [p["ratio"]], lambda p: [p["amount"]]),
    ("financial_income", "20270101", "소득세법", "129", lambda p: [p["withholding"]], lambda p: []),
    ("financial_income", "20270101", "소득세법", "14", lambda p: [], lambda p: [p["threshold"]]),
    ("housing_cgt", "20270101", "소득세법", "104", lambda p: [*p["surcharge"], p["under_1y"], p["under_2y"]], lambda p: []),
    ("housing_cgt", "20270101", "소득세법", "103", lambda p: [], lambda p: [p["long_deduction"], p["long_price"]]),
    ("housing_cgt", "20280101", "소득세법", "104", lambda p: p["surcharge"], lambda p: []),
    ("housing_cgt", "20280101", "소득세법", "95", lambda p: [p["reside_rate"] * 2, p["reside_cap"], p["hold_cap"], p["other_hold_cap"], p["other_reside_cap"]], lambda p: [p["relief_cap"]]),
    ("housing_cgt", "20290101", "소득세법", "95", lambda p: [p["reside_rate"] * 2, p["reside_cap"], p["other_reside_cap"]], lambda p: [p["relief_cap"]]),
    ("property_tax", "20270101", "지방세법", "111", lambda p: [p["farm"], p["other"], p["building"], *p["home"]["rate"], *p["aggregate"]["rate"], *p["separate"]["rate"]], lambda p: [*p["home"]["lower"][1:], *p["aggregate"]["lower"][1:], *p["separate"]["lower"][1:]]),
    ("property_tax", "20270101", "지방세법", "112", lambda p: [p["urban"]], lambda p: []),
    ("property_tax", "20270101", "지방세법 시행령", "109", lambda p: [p["land_ratio"], p["home_ratio"]], lambda p: []),
    ("comprehensive_home", "20260101", "종합부동산세법", "9", lambda p: [*p["rate"], *p["rate_heavy"], p["corporate"], p["corporate_heavy"], *p["hold_credit"], *p["age_credit"]], lambda p: p["lower"][1:]),
    ("comprehensive_home", "20270101", "종합부동산세법", "9", lambda p: [*p["rate"], *p["rate_heavy"], p["corporate"], p["corporate_heavy"], *p["hold_credit"], *p["reside_credit"]], lambda p: [*p["lower"][1:], p["credit_cap"]]),
    ("comprehensive_home", "20280101", "종합부동산세법", "9", lambda p: [*p["rate"], p["corporate"], *p["reside_credit"]], lambda p: [p["credit_cap"]]),
    ("comprehensive_home", "20270101", "종합부동산세법", "8", lambda p: [p["ratio"]], lambda p: [p["one_resident"], p["one_absent"], p["joint_resident"], p["joint_absent"]]),
    ("comprehensive_land", "20270101", "종합부동산세법", "14", lambda p: [*p["aggregate"]["rate"], *p["separate"]["rate"]], lambda p: [*p["aggregate"]["lower"][1:], *p["separate"]["lower"][1:]]),
    ("comprehensive_land", "20280101", "종합부동산세법", "14", lambda p: p["aggregate"]["rate"], lambda p: []),
    ("comprehensive_land", "20280101", "종합부동산세법", "13", lambda p: [], lambda p: [p["aggregate"]["deduction"], p["separate"]["deduction"]]),
    ("family_business", "20270101", S, "18의2", lambda p: [], lambda p: p["caps"]),
    ("family_business", "20270701", S, "18의2", lambda p: [], lambda p: [p["per_year"]]),
    ("dividend_credit", "20261228", "소득세법", "17", lambda p: [p["gross_up"]], lambda p: []),
    ("dividend_credit", "20270101", "소득세법", "17", lambda p: [p["gross_up"]], lambda p: []),
    ("payment_in_kind", "20270101", S, "73", lambda p: [], lambda p: [p["min_tax"]]),
    ("cohabiting_home", "20270101", S, "23의2", lambda p: [], lambda p: [p["cap"]]),
    ("capital_registration", "20270101", "지방세법", "28", lambda p: [p["rate"] / 1.2], lambda p: []),
]


@pytest.mark.parametrize("rid,on,name,no,rates,sums", CHECK, ids=[f"{c[0]}-{c[1]}-{c[2][:4]}{c[3]}" for c in CHECK])
def test_numbers_are_written_in_the_law(rid, on, name, no, rates, sums):
    t = law(name, no, on)
    p = RB.rule(rid, date(int(on[:4]), int(on[4:6]), int(on[6:]))).parameters
    assert [r for r in rates(p) if not any(x in t for x in pct(r))] == []
    assert [v for v in sums(p) if not any(x in t for x in won(v))] == []


def test_acquisition_rates_are_rebuilt_from_the_statutes():
    """취득세 + 지방교육세(지방세법 제151조) + 농어촌특별세(표준세율 2%로 계산한 취득세의 10%, 농특세법 제5조)."""
    t = law("지방세법", "11", "20270101")
    assert all(x in t for x in ("1천분의28", "1천분의35", "1천분의40", "1천분의30")) and "1천분의20" in law("지방세법", "151", "20270101") and "1천분의20을말한다" in law("지방세법", "6", "20270101")
    std, edu, rural = .02, .20, .10
    a = RB.rule("acquisition", date(2027, 1, 1)).parameters
    full = lambda r: r + (r - std) * edu + std * rural
    assert full(.04) == pytest.approx(a["sale_non_housing"]) and full(.035) == pytest.approx(a["gift"]) and full(.028) == pytest.approx(a["inheritance"])
    assert .03 + .03 * .5 * edu + std * rural == pytest.approx(a["sale_housing"])
    heavy = .04 + std * 4
    assert heavy + (.04 - std) * edu + (std + std * 4) * rural == pytest.approx(a["gift_housing_regulated"]) == pytest.approx(a["corporate_housing"])
    m = RB.rule("merger_acquisition", date(2027, 1, 1)).parameters
    assert full(.04) == pytest.approx(m["general"])
    assert (.04 - std) + (.04 - std) * edu + max(std - std, 0) * rural == pytest.approx(m["qualified"])


def test_shipped_text_covers_every_rule_and_has_not_drifted():
    have = {(a["law"], a["no"]) for a in TEXT["articles"]}
    assert {k for r in RB.rules for k in lc.refs(r)} <= have
    assert lc.drift(TEXT, TEXT) == []
    assert all(a["hash"] == lc.digest(a["text"]) for a in TEXT["articles"] if a["text"])


def test_only_home_given_to_family_is_not_surcharged():
    import numpy as np

    from app.succession.demo import demo_family
    from app.succession.simulate import Simulator, build_market
    fam = demo_family()
    d = fam.model_dump()
    d["assets"].append({**d["assets"][0], "id": "HOME", "name": "집", "kind": "home", "market_value": 10 ** 9, "tax_value": 10 ** 9, "non_business_land": False, "regulated_area": True})
    fam = type(fam).model_validate(d)
    s = Simulator(fam, build_market(fam, 2, 1), RuleBook(date(2027, 1, 1)))
    s.run(__import__("app.succession.model", fromlist=["Plan"]).Plan(id="x", name="x"))
    a, v = s.x["HOME"], np.full(2, 1e9)
    assert s._acq_tax(a, v, 0 * v, v, False)[0] == pytest.approx(1e9 * .134)
    assert s._acq_tax(a, v, 0 * v, v, False, np.array([True, False])).tolist() == pytest.approx([1e9 * .04, 1e9 * .134])
