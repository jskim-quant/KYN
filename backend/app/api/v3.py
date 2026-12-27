"""V3 승계 엔진 API.

접근 제어: KYN_API_TOKEN이 있으면 Bearer 토큰을 요구한다. 없으면 같은 컴퓨터에서 온 요청만 받는다.
가족 재무정보와 결과는 디스크에 쓰지 않고 메모리에 최대 1시간만 둔다.
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from functools import lru_cache
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.succession import ENGINE_VERSION
from app.succession.corporate import CorpInput, compare
from app.succession import calibrate, law_connector, regions
from app.succession.demo import GROWTH, demo_corporate_family, demo_family
from app.succession.model import Family
from app.succession.multistop import solve_split
from app.succession.precision import PrecisionRequest, refine
from app.succession.report import build_pdf
from app.succession.rulebook import RuleBook
from app.succession.service import LIMITATIONS, AnalyzeRequest, analyze, balance_sheet, input_warnings, snapshot
from app.succession.stopping import StoppingInput, solve

log = logging.getLogger("kyn.v3")
LOCAL = {"127.0.0.1", "::1", "testclient"}
TTL, MAX_ACTIVE, PER_HOUR = 3600, 6, 30


def caller(request: Request) -> str:
    token = os.getenv("KYN_API_TOKEN")
    if token:
        got = request.headers.get("authorization", "")
        if not secrets.compare_digest(got.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "인증이 필요합니다")
        return request.headers.get("x-kyn-user", "service")
    if not request.client or request.client.host not in LOCAL:
        raise HTTPException(403, "KYN_API_TOKEN을 설정하지 않은 서버는 로컬 요청만 받습니다")
    return "local"


router = APIRouter(prefix="/v3", dependencies=[Depends(caller)])
_pool = ThreadPoolExecutor(max_workers=int(os.getenv("KYN_WORKERS", "1")))
_jobs: dict[str, dict] = {}
_hits: dict[str, deque] = defaultdict(deque)
_lock = threading.Lock()


def _sweep(now: float):
    for k in [k for k, j in _jobs.items() if now - j["created"] > TTL and j["status"] in {"done", "error"}]:
        del _jobs[k]


def _work(jid: str, task: Callable[[Callable[[str], None]], dict]):
    job = _jobs[jid]
    job["status"] = "running"
    try:
        job["result"] = task(lambda s: job.update(stage=s))
        job["status"] = "done"
    except ValueError as e:
        job.update(status="error", error=str(e))
    except Exception:
        log.exception("분석 실패 (입력값은 기록하지 않음)")
        job.update(status="error", error="계산 중 오류가 발생했습니다")


@router.get("/info")
def info():
    rb = RuleBook(date.today())
    return {"engine_version": ENGINE_VERSION, "rule_version": rb.fingerprint(), "limitations": LIMITATIONS}


@router.get("/rules")
def rules():
    return RuleBook(date.today()).citations()


@router.get("/law-status")
def law_status():
    """법령 API 설정 여부와 마지막 수집 결과. 인증값은 내보내지 않는다."""
    return law_connector.status()


@router.get("/demo")
def demo(growth: str = "base", building_loan: int = 500_000_000, kind: str = "family"):
    if kind == "corporate":
        return demo_corporate_family()
    if growth not in GROWTH:
        raise HTTPException(422, f"growth는 {sorted(GROWTH)} 중 하나여야 합니다")
    return demo_family(growth, building_loan)


@router.post("/balance-sheet")
def sheet(fam: Family):
    return {**balance_sheet(fam), "warnings": input_warnings(fam)}


@router.post("/snapshot")
def now(fam: Family):
    """전략 없이, 오늘 상속되거나 팔았을 때의 세금."""
    return snapshot(fam)


def _queue(kind: str, who: str, task: Callable) -> dict:
    now = time.time()
    with _lock:
        _sweep(now)
        h = _hits[who]
        while h and now - h[0] > 3600:
            h.popleft()
        if len(h) >= PER_HOUR:
            raise HTTPException(429, "시간당 분석 횟수를 넘었습니다")
        if sum(j["status"] in {"queued", "running"} for j in _jobs.values()) >= MAX_ACTIVE:
            raise HTTPException(503, "계산 대기열이 가득 찼습니다. 잠시 후 다시 시도하세요")
        h.append(now)
        jid = secrets.token_urlsafe(24)
        _jobs[jid] = {"status": "queued", "created": now, "owner": who, "stage": "대기", "kind": kind}
    _pool.submit(_work, jid, task)
    return {"job_id": jid}


@router.post("/analyze", status_code=202)
def start(req: AnalyzeRequest, who: str = Depends(caller)):
    return _queue("analysis", who, lambda say: analyze(req, say))


@router.post("/precision", status_code=202)
def precision(req: PrecisionRequest, who: str = Depends(caller)):
    """고른 방법 하나를 최대 50만 경로로 다시 계산한다."""
    return _queue("precision", who, lambda say: refine(req, say))


class SeriesText(BaseModel):
    text: str = Field(min_length=10, max_length=2_000_000)


@lru_cache
def _public() -> dict:
    return {"series": {k: calibrate.fit_series(k) for k in ("land", "kospi")}, "rate": calibrate.rate_fit(), "macro": calibrate.macro_fit()}


@router.get("/market-data")
def market_data():
    """공표 통계로 추정한 상승률·변동성·금리·요인 상관과 과거 검증."""
    return _public()


class RegionAsk(BaseModel):
    region: str = Field(max_length=10)
    kind: str = Field(max_length=20)


@router.get("/regions")
def region_names():
    return regions.names()


@router.post("/region")
def region(x: RegionAsk):
    """시도와 자산 종류로 상승률·변동성·공실률을 보수적으로 추정한다."""
    try:
        return regions.estimate(x.region, x.kind)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.post("/calibrate")
def calibrate_text(x: SeriesText):
    """붙여 넣은 지수나 실거래 표로 추정한다. 원자료는 저장하지 않는다."""
    try:
        return calibrate.fit_text(x.text)
    except ValueError as e:
        raise HTTPException(422, str(e))


def _job(jid: str, who: str) -> dict:
    j = _jobs.get(jid)
    if not j or j["owner"] != who:
        raise HTTPException(404, "분석 결과가 없거나 만료됐습니다")
    return j


@router.get("/jobs/{jid}")
def job(jid: str, who: str = Depends(caller)):
    j = _job(jid, who)
    return {"status": j["status"], "stage": j.get("stage"), "error": j.get("error"), "result": j.get("result")}


@router.get("/jobs/{jid}/report.pdf")
def report(jid: str, who: str = Depends(caller)):
    j = _job(jid, who)
    if j["kind"] != "analysis":
        raise HTTPException(404, "보고서가 없는 계산입니다")
    if j["status"] != "done":
        raise HTTPException(409, "아직 계산이 끝나지 않았습니다")
    return Response(build_pdf(j["result"]), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="KYN_succession_report.pdf"', "Cache-Control": "no-store"})


@router.delete("/jobs/{jid}", status_code=204)
def forget(jid: str, who: str = Depends(caller)):
    if _job(jid, who)["status"] in {"queued", "running"}:
        raise HTTPException(409, "계산 중인 분석은 지울 수 없습니다")
    del _jobs[jid]


@router.post("/stopping")
def stopping(x: StoppingInput):
    rb = RuleBook(date.today())
    return {**solve(x, rb), "split": solve_split(x, rb)}


@router.post("/corporate")
def corporate(x: CorpInput):
    return compare(x, RuleBook(date.today()))
