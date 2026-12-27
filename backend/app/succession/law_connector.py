"""국가법령정보 공동활용 OPEN API 연결.

하는 일: 법령 검색 -> 법령일련번호(MST) 확인 -> 조문 본문 저장 -> 이전 저장본과 비교 -> 영향받는 규칙 표시.
하지 않는 일: 규칙 파일(kr.yaml)은 자동으로 고치지 않는다. 조문이 바뀌면 사람이 검토하고 새 버전을 추가한다.

준비 (한 번)
  1. open.law.go.kr에서 OPEN API를 신청하고, 마이페이지에 이 프로그램을 돌릴 컴퓨터의 공인 IP를 등록한다.
  2. 인증값(OC)을 backend/.env에 LAW_GO_KR_OC=... 한 줄로 적거나 환경변수로 준다. .env는 git에 올라가지 않는다.

사용 (backend 폴더에서)
  python -m app.succession.law_connector check    연결만 확인
  python -m app.succession.law_connector update   전체 수집과 비교

상태: 요청 방식과 응답 항목은 공식 활용가이드를 따랐고, 인증 실패 응답은 실제로 받아 확인했다.
      성공 응답은 인증값이 없어 실제로 받아 보지 못했다. 합성 XML로만 시험했다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

BASE = "https://www.law.go.kr/DRF/"
LAWS = ["상속세 및 증여세법", "상속세 및 증여세법 시행령", "소득세법", "소득세법 시행령", "법인세법", "법인세법 시행령",
        "지방세법", "증권거래세법"]
SNAPSHOTS = Path(__file__).parent / "snapshots"
ENV_FILE = Path(__file__).parents[2] / ".env"


class LawApiError(RuntimeError):
    pass


class MissingKey(LawApiError):
    pass


class NotRegistered(LawApiError):
    pass


def api_key() -> str | None:
    if os.getenv("LAW_GO_KR_OC"):
        return os.environ["LAW_GO_KR_OC"].strip()
    if ENV_FILE.exists():
        m = re.search(r"^\s*LAW_GO_KR_OC\s*=\s*['\"]?([^'\"\s#]+)", ENV_FILE.read_text(encoding="utf-8"), re.M)
        return m.group(1) if m else None
    return None


def _http(url: str) -> bytes:
    for wait in (1, 3, None):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or wait is None:
                raise LawApiError(f"법령 서버가 요청을 거부했다 (HTTP {e.code})") from None
        except OSError as e:
            if wait is None:
                raise LawApiError(f"법령 서버에 연결하지 못했다: {getattr(e, 'reason', type(e).__name__)}") from None
        time.sleep(wait)
    raise AssertionError


def call(service: str, params: dict, get: Callable[[str], bytes] = _http, key: str | None = None) -> ET.Element:
    """인증값은 어떤 예외 메시지나 저장본에도 남기지 않는다."""
    key = key or api_key()
    if not key:
        raise MissingKey("인증값이 없다. open.law.go.kr에서 신청한 뒤 backend/.env에 LAW_GO_KR_OC=... 를 적는다")
    raw = get(f"{BASE}{service}?{urllib.parse.urlencode({'OC': key, 'type': 'XML', **params}, safe=',')}")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise LawApiError("법령 서버가 XML이 아닌 응답을 보냈다. 점검 중이거나 신청하지 않은 API일 수 있다") from None
    text = " ".join(filter(None, (root.findtext("result"), root.findtext("msg"))))
    if "검증" in text or "인증" in text:
        raise NotRegistered("인증에 실패했다. 인증값(OC)이 맞는지, 지금 쓰는 컴퓨터의 공인 IP가 open.law.go.kr 마이페이지에 등록됐는지 확인한다. "
                            f"서버 응답: {text}")
    return root


def versions(law: str, **kw) -> list[dict]:
    """이름이 정확히 같은 법령의 시행일별 목록 (시행 예정 포함), 최신 시행일부터."""
    root = call("lawSearch.do", {"target": "eflaw", "query": law, "nw": "2,3", "display": 100, "sort": "efdes"}, **kw)
    same = lambda a: "".join((a or "").split()) == "".join(law.split())
    rows = [{"mst": n.findtext("법령일련번호"), "effective": n.findtext("시행일자"), "promulgated": n.findtext("공포일자"),
             "number": n.findtext("공포번호"), "state": n.findtext("현행연혁코드")} for n in root.iter("law") if same(n.findtext("법령명한글"))]
    rows = [r for r in rows if r["mst"] and r["effective"]]
    if not rows:
        raise LawApiError(f"{law}: 검색 결과에 같은 이름의 법령이 없다")
    return sorted(rows, key=lambda r: (r["effective"], r["promulgated"] or ""), reverse=True)


def choose(rows: list[dict], on: date) -> tuple[dict, list[dict]]:
    """(on에 시행 중인 버전, 그 뒤 시행 예정 버전들)"""
    today = on.strftime("%Y%m%d")
    now = [r for r in rows if r["effective"] <= today]
    if not now:
        raise LawApiError("시행 중인 버전을 찾지 못했다")
    return now[0], [r for r in rows if r["effective"] > today]


def fetch(law: str, version: dict, **kw) -> dict:
    root = call("lawService.do", {"target": "eflaw", "MST": version["mst"], "efYd": version["effective"]}, **kw)
    articles = {}
    for node in root.iter("조문단위"):
        if (node.findtext("조문여부") or "조문") != "조문":
            continue
        no, sub = (node.findtext("조문번호") or "").strip(), (node.findtext("조문가지번호") or "").strip()
        text = " ".join(" ".join(t.split()) for t in node.itertext() if t.strip())
        articles[f"제{no}조" + (f"의{sub}" if sub and sub != "0" else "")] = {
            "title": node.findtext("조문제목"), "effective": node.findtext("조문시행일자"),
            "hash": hashlib.sha256(text.encode()).hexdigest()[:16], "text": text}
    if not articles:
        raise LawApiError(f"{law}: 응답에서 조문을 찾지 못했다. 응답 형식이 활용가이드와 다르다")
    return {"law": law, **version, "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": f"{BASE}lawService.do?target=eflaw&MST={version['mst']}&efYd={version['effective']}", "articles": articles}


def diff(old: dict | None, new: dict) -> dict:
    a, b = (old or {}).get("articles", {}), new["articles"]
    return {"law": new["law"], "effective": new.get("effective"), "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "changed": sorted(k for k in set(a) & set(b) if a[k]["hash"] != b[k]["hash"])}


def rules_using(law: str, articles: list[str], rules: list) -> list[str]:
    """바뀐 조문을 근거로 쓰는 규칙 id. 법과 시행령을 한 줄에 적은 규칙은 둘 다 걸리게 해 놓치지 않는다."""
    base, wanted, out = law.replace(" 시행령", ""), set(articles), set()
    for r in rules:
        if base not in r.law_name and r.law_name not in law:
            continue
        nums = {f"제{m.group(1)}조" + (f"의{m.group(2)}" if m.group(2) else "") for m in re.finditer(r"제(\d+)조(?:의(\d+))?", r.article_number)}
        span = re.search(r"제(\d+)조~제(\d+)조", r.article_number)
        if span:
            nums |= {a for a in wanted if int(span.group(1)) <= int(re.search(r"\d+", a).group()) <= int(span.group(2))}
        if nums & wanted:
            out.add(r.rule_id)
    return sorted(out)


def _stored(folder: Path, law: str) -> list[Path]:
    return sorted(folder.glob(f"{law.replace(' ', '')}_[0-9]*.json"))


def update(law: str, folder: Path = SNAPSHOTS, on: date | None = None, rules: list | None = None, **kw) -> dict:
    """현행과 시행 예정 버전을 저장하고, 직전 저장본(현행) 및 예정 버전과의 차이를 돌려준다."""
    if rules is None:
        from .rulebook import RuleBook
        rules = RuleBook(on or date.today()).rules
    now, later = choose(versions(law, **kw), on or date.today())
    folder.mkdir(parents=True, exist_ok=True)
    stored = _stored(folder, law)
    before = json.loads(stored[-1].read_text(encoding="utf-8")) if stored else None
    current = fetch(law, now, **kw)
    d = diff(before, current) if before else {"law": law, "effective": now["effective"], "added": [], "removed": [], "changed": [], "first": True}
    d["rules"] = rules_using(law, d["changed"] + d["removed"] + d["added"], rules)
    d["upcoming"] = []
    for v in later:
        f = diff(current, fetch(law, v, **kw))
        f["number"], f["rules"] = v["number"], rules_using(law, f["changed"] + f["removed"] + f["added"], rules)
        d["upcoming"].append(f)
    if not before or d["added"] or d["removed"] or d["changed"]:
        stamp = f"{now['effective']}_{current['retrieved_at'].replace(':', '').replace('+0000', 'Z')}"
        (folder / f"{law.replace(' ', '')}_{stamp}.json").write_text(json.dumps(current, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def status(folder: Path = SNAPSHOTS) -> dict:
    report = folder / "report.json"
    return {"configured": bool(api_key()), "report": json.loads(report.read_text(encoding="utf-8")) if report.exists() else None}


def main(argv: list[str], **kw) -> int:
    cmd = argv[0] if argv else "check"
    try:
        if cmd == "check":
            now, later = choose(versions(LAWS[0], **kw), date.today())
            print(f"연결됨. {LAWS[0]} 현행 시행일 {now['effective']}, 시행 예정 {len(later)}건")
        elif cmd == "update":
            rows = []
            for law in LAWS:
                d = update(law, **kw)
                rows.append(d)
                print(f"{law} (시행 {d['effective']}): " + ("첫 저장" if d.get("first") else f"바뀐 조문 {len(d['changed'])}개"))
                for u in [d, *d["upcoming"]]:
                    if u["rules"]:
                        print(f"  검토할 규칙 [시행 {u['effective']}]: {', '.join(u['rules'])}")
            SNAPSHOTS.mkdir(parents=True, exist_ok=True)
            (SNAPSHOTS / "report.json").write_text(json.dumps(
                {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "laws": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
        else:
            print("사용법: check 또는 update")
            return 2
    except LawApiError as e:
        print(f"실패: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
