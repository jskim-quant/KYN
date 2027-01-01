"""V3 승계 엔진 API.

접근 제어: KYN_API_TOKEN이 있으면 Bearer 토큰을 요구한다. 없으면 같은 컴퓨터에서 온 요청만 받는다.
사람은 화면 서버가 확인해 x-kyn-user로 알려 준다. 요청 횟수는 사람과 접속한 기기별로 센다(limits).
가족 재무정보와 결과는 디스크에 쓰지 않고 메모리에 최대 1시간만 둔다.
"""
from __future__ import annotations

import os
import secrets
import threading
from datetime import date
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api import jobs, limits
from app.succession import ENGINE_VERSION
from app.succession.corporate import CorpInput, compare
from app.succession import advisor, calibrate, law_connector, regions
from app.succession.demo import GROWTH, demo_corporate_family, demo_family
from app.succession.model import Family
from app.succession.multistop import solve_split
from app.succession.precision import PrecisionRequest
from app.succession.report import build_pdf
from app.succession.rulebook import RuleBook
from app.succession.service import LIMITATIONS, AnalyzeRequest, balance_sheet, input_warnings, snapshot
from app.succession.stopping import StoppingInput, solve

LOCAL = {"127.0.0.1", "::1", "testclient"}


def caller(request: Request) -> str:
    token = os.getenv("KYN_API_TOKEN")
    if token:
        got = request.headers.get("authorization", "")
        if not secrets.compare_digest(got.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "인증이 필요합니다")
        return request.headers.get("x-kyn-user", "service")
    if not request.client or request.client.host not in LOCAL:
        raise HTTPException(403, "KYN_API_TOKEN을 설정하지 않은 서버는 로컬 요청만 받습니다")
    return request.headers.get("x-kyn-user", "local")


_window = limits.Window()


def limit(request: Request, who: str = Depends(caller)):
    left = _window.wait(f"{who}|{request.headers.get('x-kyn-client', '')[:64]}", limits.group_of(request.url.path))
    if left:
        raise HTTPException(429, "요청이 너무 잦습니다. 잠시 후 다시 시도하세요", headers={"Retry-After": str(left)})


router = APIRouter(prefix="/v3", dependencies=[Depends(limit)])
_store = jobs.make()


@router.get("/info")
def info():
    rb = RuleBook(date.today())
    return {"engine_version": ENGINE_VERSION, "rule_version": rb.fingerprint(), "limitations": LIMITATIONS}


@router.get("/rules")
def rules():
    return RuleBook(date.today()).citations()


@router.get("/law-status")
def law_status():
    """법제처 원문을 마지막으로 받은 때와, 규칙을 맞춰 본 뒤 달라진 조문."""
    return law_connector.status()


@router.post("/law-check", status_code=202)
def law_check():
    """법제처에서 근거 조문을 다시 받는다. 이미 받고 있으면 그대로 둔다."""
    if not law_connector.status()["running"]:
        threading.Thread(target=law_connector.update, daemon=True).start()
    return {"started": True}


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


def _queue(kind: str, who: str, req: BaseModel) -> dict:
    try:
        return {"job_id": _store.add(kind, who, req.model_dump(mode="json"))}
    except jobs.TooMany:
        raise HTTPException(429, "시간당 분석 횟수를 넘었습니다")
    except jobs.Busy:
        raise HTTPException(503, "계산 대기열이 가득 찼습니다. 잠시 후 다시 시도하세요")


@router.post("/analyze", status_code=202)
def start(req: AnalyzeRequest, who: str = Depends(caller)):
    return _queue("analysis", who, req)


@router.post("/precision", status_code=202)
def precision(req: PrecisionRequest, who: str = Depends(caller)):
    """고른 방법 하나를 최대 50만 경로로 다시 계산한다."""
    return _queue("precision", who, req)


class SeriesText(BaseModel):
    text: str = Field(min_length=10, max_length=2_000_000)


@lru_cache
def _public() -> dict:
    return {"series": {k: calibrate.fit_series(k) for k in ("land", "kospi")}, "rate": calibrate.rate_fit(), "macro": calibrate.macro_fit()}


@router.get("/market-data")
def market_data():
    """공표 통계로 추정한 상승률·변동성·금리·요인 상관과 과거 검증."""
    return _public()


@router.post("/ask")
def ask(x: advisor.Ask, who: str = Depends(caller)):
    """규칙과 계산 결과만 근거로 답한다. 질문은 저장하지 않는다."""
    job = _job(x.job_id, who) if x.job_id else None
    return advisor.answer(x, job.get("result") if job and job["kind"] == "analysis" and job["status"] == "done" else None)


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
    j = _store.get(jid, who)
    if not j:
        raise HTTPException(404, "분석 결과가 없거나 만료됐습니다")
    return j


@router.get("/jobs/{jid}")
def job(jid: str, who: str = Depends(caller)):
    j = _job(jid, who)
    n = _store.ahead(jid) if j["status"] == "queued" else 0
    return {"status": j["status"], "stage": f"앞에 {n}건" if n else j.get("stage"), "error": j.get("error"), "result": j.get("result")}


@router.get("/jobs/{jid}/report.pdf")
def report(jid: str, plan: str | None = None, who: str = Depends(caller)):
    j = _job(jid, who)
    if j["kind"] != "analysis":
        raise HTTPException(404, "보고서가 없는 계산입니다")
    if j["status"] != "done":
        raise HTTPException(409, "아직 계산이 끝나지 않았습니다")
    return Response(build_pdf(j["result"], plan), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="KYN_succession_report.pdf"', "Cache-Control": "no-store"})


@router.delete("/jobs/{jid}", status_code=204)
def forget(jid: str, who: str = Depends(caller)):
    """끝난 계산은 지우고, 돌고 있는 계산은 멈춘다."""
    if not _store.drop(jid, who):
        raise HTTPException(404, "분석 결과가 없거나 만료됐습니다")


@router.post("/stopping")
def stopping(x: StoppingInput):
    rb = RuleBook(date.today())
    return {**solve(x, rb), "split": solve_split(x, rb)}


@router.post("/corporate")
def corporate(x: CorpInput):
    return compare(x, RuleBook(date.today()))
