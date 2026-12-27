"""국가법령정보 공동활용 OPEN API 스냅숏 수집.

규칙 파일(kr.yaml)은 절대 자동으로 고치지 않는다. 조문이 바뀌면 사람이 검토할 차이 목록만 만든다.
실제 호출에는 open.law.go.kr에서 발급한 인증값(환경변수 LAW_GO_KR_OC)이 필요하다.
상태: 응답 형식은 합성 XML로만 시험했고 실제 API 호출은 검증하지 못했다.

사용: LAW_GO_KR_OC=... python -m app.succession.law_connector
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ENDPOINT = "https://www.law.go.kr/DRF/lawService.do"
LAWS = ["상속세 및 증여세법", "상속세 및 증여세법 시행령", "소득세법", "소득세법 시행령", "법인세법", "지방세법"]
SNAPSHOTS = Path(__file__).parent / "snapshots"


class MissingKey(RuntimeError):
    pass


def _http(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=30) as r:
        return r.read()


def fetch(law: str, get: Callable[[str], bytes] = _http, key: str | None = None) -> dict:
    key = key or os.getenv("LAW_GO_KR_OC")
    if not key:
        raise MissingKey("LAW_GO_KR_OC가 없어 공식 법령을 가져올 수 없다")
    query = {"OC": key, "target": "law", "type": "XML", "LM": law}
    raw = get(f"{ENDPOINT}?{urllib.parse.urlencode(query)}")
    root = ET.fromstring(raw)
    articles = {}
    for node in root.iter("조문단위"):
        if (node.findtext("조문여부") or "조문") != "조문":
            continue
        no, sub = node.findtext("조문번호") or "", node.findtext("조문가지번호") or ""
        text = " ".join(" ".join(t.split()) for t in node.itertext() if t.strip())
        articles[f"제{no}조" + (f"의{sub}" if sub and sub != "0" else "")] = {
            "title": node.findtext("조문제목"), "hash": hashlib.sha256(text.encode()).hexdigest()[:16], "text": text}
    if not articles:
        raise ValueError(f"{law}: 응답에서 조문을 찾지 못했다")
    return {"law": law, "effective": root.findtext(".//시행일자"), "promulgated": root.findtext(".//공포일자"),
            "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": f"{ENDPOINT}?{urllib.parse.urlencode({**query, 'OC': 'REDACTED'})}", "articles": articles}


def diff(old: dict | None, new: dict) -> dict:
    a, b = (old or {}).get("articles", {}), new["articles"]
    return {"law": new["law"], "added": sorted(set(b) - set(a)), "removed": sorted(set(a) - set(b)),
            "changed": sorted(k for k in set(a) & set(b) if a[k]["hash"] != b[k]["hash"])}


def update(law: str, folder: Path = SNAPSHOTS, **kw) -> dict:
    new = fetch(law, **kw)
    folder.mkdir(parents=True, exist_ok=True)
    stem = law.replace(" ", "")
    prev = sorted(folder.glob(f"{stem}_*.json"))
    d = diff(json.loads(prev[-1].read_text(encoding="utf-8")) if prev else None, new)
    if not prev or d["added"] or d["removed"] or d["changed"]:
        stamp = new["retrieved_at"].replace(":", "").replace("+0000", "Z")
        (folder / f"{stem}_{stamp}.json").write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


if __name__ == "__main__":
    for name in LAWS:
        print(json.dumps(update(name), ensure_ascii=False))
