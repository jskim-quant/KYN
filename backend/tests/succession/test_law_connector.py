"""법령 API 연결기. 성공 응답은 공식 활용가이드의 응답 항목으로 만든 합성 XML이고, 실패 응답은 실제로 받은 문구다."""
import json
import urllib.parse
from datetime import date

import pytest

from app.succession import law_connector as lc
from app.succession.rulebook import RuleBook

LAW, ON = "상속세 및 증여세법", date(2026, 12, 27)
RULES = RuleBook(ON).rules
FAIL = ("<Response><result>사용자 정보 검증에 실패하였습니다.</result><msg>OPEN API 호출 시 사용자 검증을 위하여 "
        "정확한 서버장비의 IP주소 및 도메인주소를 등록해 주세요.</msg></Response>").encode()


def server(texts, rows=(("111", "20260102"), ("222", "20270101"))):
    """texts[MST] = {(조, 가지): 내용}"""
    calls = []

    def get(url):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        calls.append((u.path.rsplit("/", 1)[1], q))
        if u.path.endswith("lawSearch.do"):
            body = "".join(f"<law id='{i}'><법령일련번호>{m}</법령일련번호><법령명한글>{n}</법령명한글><시행일자>{d}</시행일자>"
                           f"<공포일자>20251001</공포일자><공포번호>1</공포번호></law>"
                           for i, (m, d, n) in enumerate([(m, d, LAW) for m, d in rows] + [("999", "20990101", LAW + " 시행령")]))
            return f"<LawSearch>{body}</LawSearch>".encode()
        arts = "".join(f"<조문단위><조문번호>{a}</조문번호><조문가지번호>{b}</조문가지번호><조문여부>조문</조문여부><조문제목>t</조문제목>"
                       f"<조문내용>{t}</조문내용></조문단위>" for (a, b), t in texts[q["MST"]].items())
        head = "<조문단위><조문번호>26</조문번호><조문여부>전문</조문여부><조문내용>제3장</조문내용></조문단위>"
        return f"<법령><조문>{head}{arts}</조문></법령>".encode()
    get.calls = calls
    return get


def test_search_then_body_by_mst(tmp_path):
    get = server({"111": {(26, ""): "가"}, "222": {(26, ""): "가", (39, "2"): "나"}})
    d = lc.update(LAW, tmp_path, ON, RULES, get=get, key="K")
    assert d["first"] and d["effective"] == "20260102"
    assert get.calls[0][0] == "lawSearch.do" and get.calls[0][1]["nw"] == "2,3"
    assert get.calls[1][1]["MST"] == "111" and get.calls[1][1]["efYd"] == "20260102"
    up = d["upcoming"][0]
    assert up["effective"] == "20270101" and up["added"] == ["제39조의2"]
    assert up["rules"] == ["capital_reduction"]  # 시행 예정 조문이 어느 규칙을 건드리는지 알려 준다


def test_change_detection_points_to_rules(tmp_path):
    one = (("111", "20260102"),)
    run = lambda t: lc.update(LAW, tmp_path, ON, RULES, get=server({"111": {(26, ""): t, (53, ""): "x"}}, one), key="K")
    run("가")
    assert run("가")["changed"] == [] and len(list(tmp_path.glob("*.json"))) == 1
    d = run("나")
    assert d["changed"] == ["제26조"] and "inh_gift_brackets" in d["rules"] and "gift_deduction" not in d["rules"]


def test_article_ranges_are_matched():
    assert "inheritance_deduction" in lc.rules_using(LAW, ["제22조"], RULES)
    assert "merger" in lc.rules_using("법인세법", ["제44조의3"], RULES)
    assert "intercorporate_dividend" not in lc.rules_using("소득세법", ["제18조의2"], RULES)


def test_real_failure_response_is_explained(capsys):
    assert lc.main(["check"], get=lambda u: FAIL, key="MY-SECRET") == 1
    out = capsys.readouterr().out
    assert "공인 IP" in out and "MY-SECRET" not in out


def test_non_xml_and_missing_law_are_reported():
    with pytest.raises(lc.LawApiError, match="XML이 아닌"):
        lc.versions(LAW, get=lambda u: b"<!doctype html><html><body>x<br></body></html>", key="K")
    with pytest.raises(lc.LawApiError, match="같은 이름"):
        lc.versions("없는법", get=server({}), key="K")


def test_missing_key(monkeypatch, tmp_path):
    monkeypatch.delenv("LAW_GO_KR_OC", raising=False)
    monkeypatch.setattr(lc, "ENV_FILE", tmp_path / ".env")
    with pytest.raises(lc.MissingKey):
        lc.versions(LAW)
    (tmp_path / ".env").write_text("OTHER=1\nLAW_GO_KR_OC=abc  # 메모\n")
    assert lc.api_key() == "abc"


def test_key_is_never_stored(tmp_path, monkeypatch):
    monkeypatch.setattr(lc, "SNAPSHOTS", tmp_path)
    monkeypatch.setattr(lc, "LAWS", [LAW])
    assert lc.main(["update"], get=server({"111": {(26, ""): "가"}, "222": {(26, ""): "나"}}), key="MY-SECRET", folder=tmp_path, on=ON) == 0
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 2 and all("MY-SECRET" not in f.read_text(encoding="utf-8") for f in files)
    assert lc.status(tmp_path)["report"]["laws"][0]["upcoming"][0]["rules"]
