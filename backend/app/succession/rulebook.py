"""시행일별 세법 규칙 선택.

모드
  current      : 기준일 현재 시행 중인 규칙이 계속된다고 가정한다.
  promulgated  : 공포되어 시행이 예정된 규칙을 그 시행일부터 적용한다. (기본값)
  hypothetical : promulgated 위에 사용자가 정한 가상 개정값을 덮는다.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import yaml

RULE_FILE = Path(__file__).parent / "rules" / "kr.yaml"
REQUIRED = ("rule_id", "tax_type", "law_name", "article_number", "effective_from",
            "validation_status", "parameters")
STATUSES = {"official_verified", "text_checked", "secondary_checked", "pending_review"}


@dataclass(frozen=True)
class Rule:
    rule_id: str
    rule_version: int
    tax_type: str
    law_name: str
    article_number: str
    effective_from: date
    effective_to: date | None
    promulgation_date: date | None
    source_url: str | None
    source_hash: str
    validation_status: str
    reviewer: str | None
    note: str
    parameters: dict[str, Any]
    also: tuple[str, ...] = ()
    jurisdiction: str = "KR"
    retrieved_at: str = "2026-12-27"

    def active(self, on: date) -> bool:
        return self.effective_from <= on and (self.effective_to is None or on <= self.effective_to)

    def citation(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id, "version": self.rule_version,
            "law": self.law_name, "article": self.article_number,
            "effective_from": self.effective_from.isoformat(),
            "effective_to": self.effective_to.isoformat() if self.effective_to else None,
            "status": self.validation_status, "source_url": self.source_url, "note": self.note,
        }


def _load(path: Path) -> list[Rule]:
    rules = []
    for raw in yaml.safe_load(path.read_text(encoding="utf-8")):
        missing = [k for k in REQUIRED if raw.get(k) is None]
        if missing:
            raise ValueError(f"{raw.get('rule_id')}: 필수 항목 누락 {missing}")
        if raw["validation_status"] not in STATUSES:
            raise ValueError(f"{raw['rule_id']}: 알 수 없는 상태 {raw['validation_status']}")
        body = json.dumps(raw["parameters"], sort_keys=True, ensure_ascii=False)
        rules.append(Rule(
            rule_id=raw["rule_id"], rule_version=raw.get("rule_version", 1),
            tax_type=raw["tax_type"], law_name=raw["law_name"], article_number=raw["article_number"],
            effective_from=raw["effective_from"], effective_to=raw.get("effective_to"),
            promulgation_date=raw.get("promulgation_date"), source_url=raw.get("source_url"),
            source_hash=hashlib.sha256(body.encode()).hexdigest()[:16],
            validation_status=raw["validation_status"], reviewer=raw.get("reviewer"),
            note=raw.get("note", ""), parameters=raw["parameters"], also=tuple(raw.get("also", ())),
        ))
    by_id: dict[str, list[Rule]] = {}
    for r in rules:
        by_id.setdefault(r.rule_id, []).append(r)
    for rid, versions in by_id.items():
        versions.sort(key=lambda r: r.effective_from)
        for a, b in zip(versions, versions[1:]):
            if a.effective_to is None or a.effective_to >= b.effective_from:
                raise ValueError(f"{rid}: 버전 시행기간이 겹친다")
    return rules


class RuleBook:
    def __init__(self, as_of: date, mode: str = "promulgated",
                 overrides: dict[str, dict[str, Any]] | None = None, path: Path = RULE_FILE):
        if mode not in {"current", "promulgated", "hypothetical"}:
            raise ValueError(f"알 수 없는 법령 모드: {mode}")
        self.as_of, self.mode = as_of, mode
        self.overrides = overrides or {} if mode == "hypothetical" else {}
        self.rules = _load(path)
        self._cache: dict[date, dict[str, dict[str, Any]]] = {}
        unknown = set(self.overrides) - {r.rule_id for r in self.rules}
        if unknown:
            raise ValueError(f"존재하지 않는 규칙: {sorted(unknown)}")

    def rule(self, rule_id: str, on: date) -> Rule:
        when = self.as_of if self.mode == "current" else on
        for r in self.rules:
            if r.rule_id == rule_id and r.active(when):
                return r
        raise LookupError(f"{when} 기준 시행 중인 규칙 없음: {rule_id}")

    def params(self, on: date) -> dict[str, dict[str, Any]]:
        when = self.as_of if self.mode == "current" else on
        if when not in self._cache:
            out = {r.rule_id: dict(r.parameters) for r in self.rules if r.active(when)}
            for rid, patch in self.overrides.items():
                out[rid] = {**out.get(rid, {}), **patch}
            self._cache[when] = out
        return self._cache[when]

    def citations(self) -> list[dict[str, Any]]:
        return [r.citation() for r in self.rules]

    def fingerprint(self) -> str:
        body = "".join(f"{r.rule_id}{r.rule_version}{r.source_hash}" for r in self.rules)
        body += self.mode + json.dumps(self.overrides, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()[:12]
