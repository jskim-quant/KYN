"""법제처 공식 서버 연결. 응답 모양은 2026-12-28에 실제로 받은 것을 줄인 것이다."""
import json
from datetime import date

import pytest

from app.succession import advisor
from app.succession import law_connector as lc
from app.succession.rulebook import RuleBook

LAW, ON = "상속세 및 증여세법", date(2026, 12, 28)
RULES = RuleBook(ON).rules
NOW = {"시행일자": "20260102", "공포일자": "20251001", "공포번호": "21065", "mst": "276123"}
NEXT = {"시행일자": "20270101", "공포일자": "20261222", "공포번호": "22150", "mst": "292827"}


def server(texts, later=(NEXT,), name=None):
    """texts[(조, 시행일)] = 본문. 그날 이전의 가장 최근 문구를 준다."""
    calls = []

    def get(body):
        q = json.loads(body)["params"]
        a = q["arguments"]
        calls.append((q["name"], a))
        if q["name"] == "get_law_info":
            out = {"안내": "x", "법령명": name or a["law_name"], "현행_시행본": NOW, "시행예정": list(later)}
        else:
            have = sorted((d, t) for (n, d), t in texts.items() if n == a["no"] and d <= a["date"])
            v = max((x for x in (NOW, *later) if x["시행일자"] <= a["date"]), key=lambda x: x["시행일자"])
            out = {"적용버전": v, "조문_원문": {"조문": lc.label(a["no"]), "제목": "제목", "본문": f"{lc.label(a['no'])}(제목)", "항": [{"항번호": "①", "내용": f"① {have[-1][1]}", "호": [{"호번호": "1.", "내용": "1. 호"}]}]}} if have else {"결과": "없음", "적용버전": v}
        return json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}}, ensure_ascii=False).encode()
    get.calls = calls
    return get


class R:
    def __init__(self, i, law, art):
        self.rule_id, self.law_name, self.article_number = i, law, art


def test_references_are_read_from_every_rule():
    got = {r.rule_id: lc.refs(r) for r in RULES}
    assert all(got.values())
    assert (LAW + " 시행령", "29의2") in got["capital_reduction"] and (LAW, "39의2") in got["capital_reduction"]
    assert got["filing_deadlines"] == {(LAW, "67"), (LAW, "68"), ("소득세법", "105"), ("지방세법", "20")}
    assert got["share_transfer"] == {("소득세법", "104"), ("증권거래세법", "8")}
    assert got["merger"] == {("법인세법", x) for x in ("44", "44의2", "44의3")}
    assert (LAW, "21") in got["inheritance_deduction"] and all(law != "상증세법" for v in got.values() for law, _ in v)


def test_current_and_promulgated_text_are_stored_once_per_change(monkeypatch):
    monkeypatch.setattr(lc, "EXTRA", {})
    get = server({("26", "20260102"): "가", ("53", "20260102"): "나", ("53", "20270101"): "다", ("99", "20270101"): "새 조"})
    x = lc.collect([R("a", LAW, "제26조, 제53조"), R("b", LAW, "제99조")], ON, pause=0, get=get)
    assert [(a["no"], a["from"]) for a in x["articles"]] == [("26", "20260102"), ("53", "20260102"), ("53", "20270101"), ("99", "20270101")]
    assert x["articles"][0]["text"] == "제26조(제목)\n① 가\n1. 호"
    assert {k for _, a in get.calls for k in a} == {"law_name", "date", "no"}  # 법령 이름, 날짜, 조 번호 말고는 보내지 않는다


def test_only_changed_articles_point_to_their_rules(monkeypatch):
    monkeypatch.setattr(lc, "EXTRA", {})
    rules = [R("a", LAW, "제26조"), R("b", LAW, "제53조")]
    base = lc.collect(rules, ON, pause=0, get=server({("26", "20260102"): "가", ("53", "20260102"): "나", ("53", "20270101"): "다"}))
    assert lc.drift(base, base, rules) == []
    later = lc.collect(rules, date(2027, 2, 1), pause=0, get=server({("26", "20260102"): "가", ("53", "20260102"): "나", ("53", "20270101"): "다"}))
    assert lc.drift(base, later, rules) == []  # 예정된 개정이 시행된 것은 이미 맞춰 본 문구다
    new = lc.collect(rules, ON, pause=0, get=server({("26", "20260102"): "가", ("26", "20270101"): "바뀜", ("53", "20260102"): "나"}))
    assert [(d["article"], d["effective"], d["rules"]) for d in lc.drift(base, new, rules)] == [("제26조", "20270101", ["a"])]


def test_unchanged_law_is_not_downloaded_again(monkeypatch):
    monkeypatch.setattr(lc, "EXTRA", {})
    rules, texts = [R("a", LAW, "제26조")], {("26", "20260102"): "가"}
    old = lc.collect(rules, ON, pause=0, get=server(texts))
    get = server(texts)
    assert lc.collect(rules, ON, pause=0, old=old, get=get)["articles"] == old["articles"] and len(get.calls) == 1


@pytest.mark.parametrize("raw,msg", [(b"<html>", "형식"), (b'{"error":{"message":"no"}}', "이해하지"), (b'{"result":{"content":[]}}', "형식"),
                                     (json.dumps({"result": {"content": [{"text": '{"결과":"확인 불가"}'}]}}).encode(), "지금은")])
def test_bad_answers_are_not_stored_as_law(raw, msg):
    with pytest.raises(lc.LawApiError, match=msg):
        lc.versions(LAW, get=lambda b: raw)


def test_another_law_with_a_similar_name_is_refused():
    with pytest.raises(lc.LawApiError, match="같은 이름"):
        lc.versions("민법", get=server({}, name="난민법"))


def test_failure_keeps_the_last_good_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(lc, "FRESH", tmp_path / "s" / "law_text.json")
    monkeypatch.setattr(lc, "BASE", tmp_path / "none.json")
    monkeypatch.setattr(lc, "EXTRA", {})
    monkeypatch.setattr(lc, "_rules", lambda: [R("a", LAW, "제26조")])
    good = lc.update(pause=0, get=server({("26", "20260102"): "가"}))
    assert good["articles"] == 1 and not good["error"]
    bad = lc.update(pause=0, get=lambda b: b"x")
    assert bad["error"] and bad["articles"] == 1 and not bad["running"]


def test_daily_check_runs_again_when_rules_point_elsewhere(monkeypatch, tmp_path):
    monkeypatch.setattr(lc, "FRESH", tmp_path / "law_text.json")
    monkeypatch.setattr(lc, "BASE", tmp_path / "none.json")
    monkeypatch.setattr(lc, "EXTRA", {})
    rules = [R("a", LAW, "제26조")]
    monkeypatch.setattr(lc, "_rules", lambda: rules)
    get = server({("26", "20260102"): "가", ("53", "20260102"): "나"})
    assert lc.main(["auto"], get=get) == 0 and len(get.calls) > 1
    n = len(get.calls)
    assert lc.main(["auto"], get=get) == 0 and len(get.calls) == n
    rules.append(R("b", LAW, "제53조"))
    assert lc.main(["auto"], get=get) == 0 and len(get.calls) > n


def test_answers_quote_the_text_in_force_on_that_day(monkeypatch):
    rows = [{"law": LAW, "no": "53", "title": "증여재산 공제", "from": d, "number": "1", "text": t, "hash": t} for d, t in (("20260102", "옛 문구"), ("20280101", "새 문구"))]
    monkeypatch.setattr(lc, "stored", lambda: {"articles": rows, "laws": [], "checked_at": ""})
    monkeypatch.setattr(lc, "stamp", lambda: -1.0)
    say = lambda on: next(e["note"] for e in advisor.answer(advisor.Ask(question="증여 공제 한도", on=on))["evidence"] if e["rule_id"] is None)
    assert say(date(2027, 6, 1)) == "옛 문구" and say(date(2028, 6, 1)) == "새 문구"
    advisor.corpus.cache_clear()
