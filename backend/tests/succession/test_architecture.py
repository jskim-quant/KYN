"""PHASE 7: 계산기는 화면과 API를 모른다. 외부로 나가는 통신은 법령 연결기와 로컬 언어모델뿐이다."""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2] / "app"
FILES = sorted((ROOT / "succession").rglob("*.py"))


def imports(p):
    for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            yield n.module or ""


@pytest.mark.parametrize("p", FILES, ids=lambda p: p.name)
def test_engine_does_not_know_the_api(p):
    names = list(imports(p))
    assert not [x for x in names if x.startswith(("app.api", "app.db", "fastapi", "app.main", "app.engines"))]
    if p.name not in {"advisor.py", "law_connector.py"}:
        assert not [x for x in names if x.split(".")[0] in {"requests", "httpx", "socket"} or x.startswith("urllib.request")]
