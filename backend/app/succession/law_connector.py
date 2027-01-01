"""법제처 공식 서버(OPEN LAW MCP)에서 규칙의 근거 조문을 받아 온다. 인증키와 로그인이 필요 없다.

하는 일: 규칙이 가리키는 조문을 현행본과 공포된 시행예정본마다 받는다 -> 저장한다 -> 규칙을 맞춰 본 기준 원문(rules/law_text.json)과 비교한다
         -> 달라진 조문을 근거로 쓰는 규칙을 알려 준다.
하지 않는 일: 규칙 파일(kr.yaml)은 자동으로 고치지 않는다. 사람이 새 버전을 추가한다.

보내는 것은 법령 이름, 조 번호, 날짜뿐이다. 가족 정보와 질문은 보내지 않는다.

사용 (backend 폴더에서)
  python -m app.succession.law_connector check    연결 확인
  python -m app.succession.law_connector update   조문 수집과 비교
  python -m app.succession.law_connector auto     마지막 확인이 하루 넘었거나 규칙이 가리키는 조문이 바뀌었을 때만 update
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

URL = "https://www.law.go.kr/lawmcp"
SHORT = {"상증세법": "상속세 및 증여세법"}
# 규칙에는 없지만 점검표와 질문하기에서 쓰는 조문
EXTRA = {"상속세 및 증여세법": ["45", "47", "60", "61", "65", "66"], "소득세법": ["94", "97", "104의3"], "국세기본법": ["14"], "민법": ["1112"]}
BASE = Path(__file__).parent / "rules" / "law_text.json"    # 규칙을 맞춰 볼 때 쓴 원문. git에 들어간다
FRESH = Path(__file__).parent / "snapshots" / "law_text.json"  # 이 컴퓨터에서 마지막으로 받은 원문. git에 넣지 않는다
ARTICLE = re.compile(r"제(\d+)조(?:의(\d+))?")
UNTIL = 4  # 앞으로 몇 년 안에 시행될 개정까지 볼지


class LawApiError(RuntimeError):
    pass


def _http(body: bytes) -> bytes:
    req = urllib.request.Request(URL, body, {"content-type": "application/json", "accept": "application/json, text/event-stream"})
    for wait in (1, 3, None):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or wait is None:
                raise LawApiError(f"법령 서버가 요청을 거부했다 (HTTP {e.code})") from None
        except OSError as e:
            if wait is None:
                raise LawApiError(f"법령 서버에 연결하지 못했다: {getattr(e, 'reason', type(e).__name__)}") from None
        time.sleep(wait)
    raise AssertionError


def tool(name: str, args: dict, get: Callable[[bytes], bytes] = _http) -> dict:
    raw = get(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}, ensure_ascii=False).encode())
    try:
        x = json.loads(raw)
        if "error" in x:
            raise LawApiError(f"법령 서버가 요청을 이해하지 못했다: {x['error'].get('message', '')[:120]}")
        r = x["result"]
        out = r.get("structuredContent") or json.loads(r["content"][0]["text"])
        if r.get("isError") or not isinstance(out, dict):
            raise ValueError
    except (ValueError, KeyError, IndexError, TypeError):
        raise LawApiError("법령 서버의 응답 형식이 달라졌다") from None
    if "확인 불가" in str(out.get("결과", "")):
        raise LawApiError("법령 서버가 지금은 조회하지 못한다. 잠시 뒤 다시 확인한다")
    return out


def versions(law: str, **kw) -> list[dict]:
    """현행 시행본과 공포된 시행예정본. 시행일 순. 이름이 다른 법령이 오면 쓰지 않는다."""
    x = tool("get_law_info", {"law_name": law}, **kw)
    if "".join(str(x.get("법령명", "")).split()) != "".join(law.split()):
        raise LawApiError(f"{law}: 같은 이름의 법령을 찾지 못했다")
    if not x.get("현행_시행본"):
        raise LawApiError(f"{law}: 시행 중인 버전을 찾지 못했다")
    return [{"from": v["시행일자"], "number": v["공포번호"], "promulgated": v["공포일자"]} for v in [x["현행_시행본"], *(x.get("시행예정") or [])]]


def _text(a: dict) -> str:
    """항·호·목을 순서대로 이어 붙인다. 표는 줄바꿈을 남긴다."""
    out: list[str] = []

    def walk(v):
        if isinstance(v, dict):
            for k, w in v.items():
                if k in {"내용", "본문"} and isinstance(w, str):
                    out.append(re.sub(r"[ \t]+", " ", re.sub(r"\n{2,}", "\n", w)).strip())
                elif isinstance(w, (dict, list)):
                    walk(w)
        elif isinstance(v, list):
            for w in v:
                walk(w)
    walk(a)
    return "\n".join(filter(None, out))


def article(law: str, no: str, on: str, **kw) -> dict | None:
    """on에 시행되는 조문. 그날 그 조가 없으면 None."""
    x = tool("get_law_as_of_date", {"law_name": law, "date": on, "no": no}, **kw)
    if x.get("결과") in {"없음", "시행 전"}:
        return None
    a, v = x.get("조문_원문"), x.get("적용버전") or {}
    if not isinstance(a, dict) or not v.get("시행일자"):
        raise LawApiError(f"{law} 제{no}조: 응답에서 조문을 찾지 못했다")
    text = _text(a)
    if not text:
        raise LawApiError(f"{law} 제{no}조: 조문이 비어 있다")
    return {"law": law, "no": no, "title": a.get("제목") or "", "from": v["시행일자"], "number": v.get("공포번호"), "text": text, "hash": digest(text)}


def digest(text: str) -> str:
    return hashlib.sha256("".join(text.split()).encode()).hexdigest()[:16]


def label(no: str) -> str:
    a, _, b = no.partition("의")
    return f"제{a}조" + (f"의{b}" if b else "")


def refs(rule) -> set[tuple[str, str]]:
    """규칙이 가리키는 (법령, 조). '시행령 제29조', '상증세법 제67조', '제18조~제24조', '부칙'을 읽는다."""
    laws = [x.strip() for x in re.sub(r"\(법률[^)]*\)", "", rule.law_name).split(",")]
    law, out = laws[0], set()
    names = sorted({*laws, *SHORT}, key=len, reverse=True)
    for part in re.split(r",", rule.article_number):
        part = part.strip()
        named = next((n for n in names if part.startswith(n)), None)
        if named:
            law, part = SHORT.get(named, named), part[len(named):].strip()
        if part.startswith("부칙"):
            continue
        here = law
        if part.startswith("시행령"):
            here = law.replace(" 시행령", "") + " 시행령"
        span = re.match(r"제(\d+)조~제(\d+)조(?:의(\d+))?$", part)
        if span:
            a, b, sub = int(span[1]), int(span[2]), int(span[3] or 0)
            out |= {(here, str(n)) for n in range(a, b + 1)} | {(here, f"{b}의{k}") for k in range(2, sub + 1)}
        else:
            out |= {(here, m[1] + (f"의{m[2]}" if m[2] else "")) for m in ARTICLE.finditer(part)}
    for part in getattr(rule, "also", ()):  # "법인세법 시행규칙 제43조"처럼 법령 이름을 모두 적는다
        out |= {(part[:part.index(" 제")], m[1] + (f"의{m[2]}" if m[2] else "")) for m in ARTICLE.finditer(part)}
    return out


def wanted(rules: list) -> dict[str, list[str]]:
    out: dict[str, set[str]] = {k: set(v) for k, v in EXTRA.items()}
    for r in rules:
        for law, no in refs(r):
            out.setdefault(law, set()).add(no)
    key = lambda n: tuple(int(x) for x in n.split("의"))
    return {k: sorted(v, key=key) for k, v in sorted(out.items())}


def _rules() -> list:
    from .rulebook import RuleBook
    return RuleBook(date.today()).rules


def collect(rules: list | None = None, on: date | None = None, say: Callable[[str], None] = lambda s: None, pause: float = .05, old: dict | None = None, **kw) -> dict:
    """규칙의 근거 조문을 현행일과 앞으로의 시행일마다 받는다. 법령의 버전 목록이 지난번과 같으면 그 법령은 다시 받지 않는다."""
    on = on or date.today()
    today, last = on.strftime("%Y%m%d"), (on + timedelta(days=365 * UNTIL)).strftime("%Y%m%d")
    want, rows, laws = wanted(_rules() if rules is None else rules), [], []
    kept = {x["law"]: x for x in (old or {}).get("laws", [])}
    for law, nos in want.items():
        vs = versions(law, **kw)
        same = kept.get(law)
        if same and same["versions"] == vs and same["articles"] == nos:
            rows += [a for a in old["articles"] if a["law"] == law]
            laws.append(same)
            continue
        say(law)
        days = [today, *sorted({v["from"] for v in vs if today < v["from"] <= last})]
        for no in nos:
            seen = None
            for d in days:
                a = article(law, no, d, **kw)
                time.sleep(pause)
                h = a["hash"] if a else "없음"
                if h == seen:
                    continue  # 그날 바뀐 조가 아니다
                if a:
                    rows.append({**a, "from": a["from"] if d == today else d})
                elif seen:
                    rows.append({"law": law, "no": no, "title": "", "from": d, "number": None, "text": "", "hash": "없음"})
                seen = h
        laws.append({"law": law, "versions": vs, "articles": nos})
    return {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "source": URL, "laws": laws, "articles": rows}


def drift(base: dict | None, now: dict, rules: list | None = None) -> list[dict]:
    """규칙을 맞춰 본 뒤에 달라진 조문과 그 조문을 쓰는 규칙. 시행일이 지나 순서만 바뀐 것은 변화로 보지 않는다."""
    known = {(a["law"], a["no"], a["hash"]) for a in (base or {}).get("articles", [])}
    out = []
    use: dict[tuple[str, str], list[str]] = {}
    for r in _rules() if rules is None else rules:
        for k in refs(r):
            use.setdefault(k, [])
            if r.rule_id not in use[k]:
                use[k].append(r.rule_id)
    for a in now["articles"]:
        k = (a["law"], a["no"])
        if k in use and (*k, a["hash"]) not in known:
            out.append({"law": a["law"], "article": label(a["no"]), "effective": a["from"], "number": a["number"], "rules": use[k]})
    return sorted(out, key=lambda x: (x["effective"], x["law"]))


def _read(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def stored() -> dict | None:
    """가장 최근에 받은 원문. 이 컴퓨터에서 받은 것이 없으면 함께 배포한 기준 원문."""
    a, b = _read(FRESH), _read(BASE)
    return max(filter(None, (a, b)), key=lambda x: x["checked_at"], default=None)


def stamp() -> float:
    return max((p.stat().st_mtime for p in (FRESH, BASE) if p.exists()), default=0.0)


_lock, _state = threading.Lock(), {"running": False, "error": None}


def update(**kw) -> dict:
    if not _lock.acquire(blocking=False):
        return status()
    _state.update(running=True, error=None)
    try:
        x = collect(old=stored(), **kw)
        FRESH.parent.mkdir(parents=True, exist_ok=True)
        tmp = FRESH.with_suffix(".tmp")
        tmp.write_text(json.dumps(x, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(FRESH)
    except LawApiError as e:
        _state["error"] = str(e)  # 지난번에 받은 원문은 그대로 둔다
    finally:
        _state["running"] = False
        _lock.release()
    return status()


def status() -> dict:
    x = stored()
    return {"running": _state["running"], "error": _state["error"], "checked_at": x and x["checked_at"], "laws": len(x["laws"]) if x else 0,
            "articles": len({(a["law"], a["no"]) for a in x["articles"]}) if x else 0, "changes": drift(_read(BASE), x) if x else []}


def main(argv: list[str], **kw) -> int:
    cmd = argv[0] if argv else "check"
    if cmd == "check":
        try:
            v = versions("상속세 및 증여세법", **kw)
        except LawApiError as e:
            print(f"실패: {e}")
            return 1
        print(f"연결됨. 상속세 및 증여세법 현행 시행일 {v[0]['from']}, 시행 예정 {len(v) - 1}건")
        return 0
    if cmd not in {"update", "auto"}:
        print("사용법: check, update, auto")
        return 2
    x = _read(FRESH)
    asked = x and {a["law"]: a["articles"] for a in x["laws"]} == wanted(_rules())
    if cmd == "auto" and asked and datetime.now(timezone.utc) - datetime.fromisoformat(x["checked_at"]) < timedelta(days=1):
        return 0
    s = update(say=lambda law: print(f"{law} 조문을 받고 있어요", flush=True), **kw)
    if s["error"]:
        print(f"법령을 확인하지 못했어요: {s['error']}")
        return 1
    print(f"법령 {s['laws']}개, 조문 {s['articles']}개를 확인했어요. " + ("규칙을 다시 봐야 하는 조문:" if s["changes"] else "규칙을 맞춰 본 원문과 같아요."))
    for c in s["changes"]:
        print(f"  {c['law']} {c['article']} (시행 {c['effective']}): {', '.join(c['rules'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
