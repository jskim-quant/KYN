"""PHASE 5: 근거 없는 숫자와 조문을 만들지 않는 설명 계층과 목적별 전략."""
from datetime import date

import pytest

from app.succession import advisor, tax
from app.succession.advisor import Ask, answer, grounded, mask
from app.succession.frontier import LENSES, lens
from app.succession.model import Action, Plan
from app.succession.rulebook import RuleBook

E8 = 10 ** 8
on = date(2027, 6, 1)
ask = lambda q, **k: answer(Ask(question=q, on=on), **k)
P = RuleBook(date(2026, 12, 27)).params(on)


def test_amounts_are_read_the_korean_way():
    assert advisor.amounts("3억 5천만원과 12억, 5000만 원") == [350_000_000, 1_200_000_000, 50_000_000]
    assert advisor.amounts("1억5000만원") == [150_000_000] and advisor.money(-350_000_000) == "-3억 5,000만원"


def test_calculated_answers_come_from_the_tax_engine():
    a = ask("자녀에게 5억 5천만원 증여하면 세금 얼마?")
    assert a["status"] == "answered" and advisor.money(float(tax.estate_gift_tax(5 * E8, P)) * .97) in a["text"]
    b = ask("손자에게 5억 5천만원 증여하면 세금 얼마?")
    assert advisor.money(float(tax.estate_gift_tax(5 * E8, P)) * 1.3 * .97) in b["text"] and "generation_skip" in [e["rule_id"] for e in b["evidence"]]
    assert "0원" in ask("배우자에게 6억 증여하면 증여세 얼마")["text"]
    assert ask("배우자 없고 자녀 1명, 상속세 10억이면 얼마")["rows"][-1]["value"] == advisor.money((5 * E8 * .2 - 1e7) * .97)


@pytest.mark.parametrize("q,status", [("상속세 20억 얼마", "need_info"), ("증여하면 세금 얼마나 나와", "need_info"), ("재단 세우면 절세되나요", "unsupported"), ("독일 증여세는 얼마", "unsupported"),
                                      ("오늘 저녁 뭐 먹지", "need_law"), ("이 전략 추천 이유", "need_info")])
def test_says_so_when_it_cannot_answer(q, status):
    a = ask(q)
    assert a["status"] == status and a["label"] == advisor.STATUS[status]


@pytest.mark.parametrize("q,rule", [("증여 공제 한도 알려줘", "gift_deduction"), ("연부연납 몇 년까지 돼요", "installment"), ("무이자로 빌려줘도 되는 금액", "free_loan"), ("상속세 언제까지 신고해", "filing_deadlines"),
                                    ("비상장주식은 어떻게 평가해", "unlisted_share_valuation"), ("부모님 모시고 살면 공제", "cohabiting_home"), ("회사를 물려줄 때 공제", "family_business"), ("종부세 토지 세율", "comprehensive_land"), ("합병 취득세율", "merger_acquisition")])
def test_search_finds_the_right_rule(q, rule):
    assert ask(q)["evidence"][0]["rule_id"] == rule


def test_year_in_the_question_picks_that_years_law():
    now, later = answer(Ask(question="비사업용 토지 중과")), answer(Ask(question="비사업용 토지 2028년 중과"))
    rate = lambda a: next(r["value"] for r in a["rows"] if r["name"] == "더 붙는 세율")
    assert (rate(now), rate(later)) == ("10%", "20%") and any("2028-01-01" in b for b in now["basis"])


def test_every_number_in_a_lookup_comes_from_the_rule_file():
    rb = RuleBook(date.today())
    for r in rb.rules:
        a = advisor._lookup(advisor.TOPIC[r.rule_id], rb, on)
        assert a["evidence"], r.rule_id
    assert set(advisor.TOPIC) == {r.rule_id for r in rb.rules}


def test_language_model_cannot_invent_numbers_or_articles():
    assert grounded("세금은 1,000만원이에요", "낼 증여세 1000만원") and not grounded("세율은 35%예요", "세율 30%") and not grounded("제99조에 따라", "제53조")
    base = ask("자녀에게 1억 증여하면 세금 얼마")
    lie = ask("자녀에게 1억 증여하면 세금 얼마", polish=lambda p: "세금은 777만원이고 제123조를 따라요.")
    assert lie["text"] == base["text"] and not lie["polished"]
    good = ask("자녀에게 1억 증여하면 세금 얼마", polish=lambda p: "공제를 빼고 나면 " + base["text"])
    assert good["polished"] and good["text"].startswith("공제를")
    assert ask("자녀에게 1억 증여하면 세금 얼마", polish=lambda p: 1 / 0)["text"] == base["text"]


def test_names_are_masked_before_leaving(monkeypatch):
    hidden, back = mask("홍길동이 홍길에게 3억", ["홍길", "홍길동"])
    assert "홍길" not in hidden and set(back.values()) == {"홍길동", "홍길"}
    monkeypatch.setenv("KYN_LLM_URL", "https://api.example.com")
    with pytest.raises(ValueError):
        ask("증여 공제 한도")


def _pt(i, n=1, review=(), **m):
    base = {"tax": 5e8, "wealth": 1e9, "worst": 1e9, "short_hi": .01, "cvar99": 0, "tax_saved": 1e8, "kept": .5, "balance": .5, "deals": n}
    return {"id": i, "plan": Plan(id=i, name=i, actions=[Action(kind="gift_cash", year=y, source="GF", target="P1", amount=E8) for y in range(n)]), "m": base | m, "hard": [], "review": list(review)}


def test_each_purpose_picks_its_own_plan():
    pts = [_pt("tax", 3, tax=1e8, short_hi=.04, balance=.1), _pt("keep", 3, kept=1.0), _pt("even", 3, balance=.95), _pt("easy", 1, tax=6e8), _pt("calm", 3, short_hi=.001), _pt("rich", 3, wealth=2e9),
           _pt("unclear", 1, ["확인 필요"], tax=0, kept=1, balance=1, short_hi=0)]
    got = {k: lens(pts, k, .05, {"cvar99": 1e9})["id"] for k in LENSES}
    assert got == {"growth": "rich", "tax": "tax", "liquidity": "calm", "estate": "keep", "balance": "even", "simple": "easy"}
    assert lens([_pt("a", balance=None)], "balance", .05, {"cvar99": 0}) is None


def test_report_and_answers_never_borrow_another_plans_numbers():
    """가정 시험과 순서 비교는 reference_id 전략의 값이다. 다른 전략을 설명하면서 쓰면 안 된다."""
    import inspect

    from app.succession import report
    plan = lambda i: {"id": i, "status": "beneficial", "name": i, "steps": [], "metrics": {}}
    r = {"plans": [plan("H"), plan("A"), plan("B")], "benchmark_id": "H", "recommendations": [], "meta": {"generated_at": "2026-12-27", "scenario_id": "s", "rule_version": "v"}, "reference_id": "B",
         "robustness": [{"case": "기본", "wealth_vs_hold": 9e8, "tax_vs_hold": -9e8}], "frontier": {"chosen": {}, "points": [{"id": "A", "models": [{"case": "상승률 -3%p", "wealth_gain": 1e8, "tax_saved": 2e8}]}]}}
    say = lambda i: advisor._result("가정이 바뀌면 어때", r, i)
    assert "1억원" in say("A")["rows"][0]["value"] and "9억원" in say("B")["rows"][0]["value"] and say("H")["status"] == "cannot_compute"
    assert 'r.get("reference_id") == chosen' in inspect.getsource(report.build_pdf)
