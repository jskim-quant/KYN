"""오래 걸리는 계산의 대기열.

KYN_REDIS_URL이 없으면 이 프로세스의 메모리와 스레드로 돌린다. 있으면 Redis에 넣고 별도 작업자(python -m app.worker)가 꺼내 계산한다.
가족 재무정보는 디스크에 쓰지 않는다. Redis에는 KYN_JOB_KEY로 암호화한 값만 넣고, 끝난 뒤 최대 한 시간이 지나면 저절로 지워진다.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
import traceback
import zlib
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

log = logging.getLogger("kyn.jobs")
TTL, MAX_ACTIVE, PER_HOUR = 3600, 6, 30
LIVE = {"queued", "running"}


class Busy(Exception):
    pass


class TooMany(Exception):
    pass


class Stopped(Exception):
    """사용자가 취소한 계산"""


def compute(kind: str, payload: dict, say: Callable[[str], None]) -> dict:
    from app.succession.precision import PrecisionRequest, refine
    from app.succession.service import AnalyzeRequest, analyze
    if kind == "analysis":
        return analyze(AnalyzeRequest.model_validate(payload), say)
    if kind == "precision":
        return refine(PrecisionRequest.model_validate(payload), say)
    raise ValueError(f"모르는 계산이다: {kind}")


def attempt(kind: str, payload: dict, say: Callable[[str], None]) -> dict:
    """계산하고 저장할 상태를 돌려준다. 입력값은 어디에도 기록하지 않는다."""
    try:
        return {"status": "done", "result": compute(kind, payload, say)}
    except Stopped:
        return {"status": "stopped", "error": "계산을 멈췄습니다"}
    except ValueError as e:
        return {"status": "error", "error": str(e)}
    except Exception as e:
        # 오류 문구에는 이름이나 금액이 섞일 수 있어 종류와 위치만 남긴다
        log.error("분석 실패 %s: %s", type(e).__name__, " < ".join(f"{f.name}:{f.lineno}" for f in reversed(traceback.extract_tb(e.__traceback__)[-6:])))
        return {"status": "error", "error": "계산 중 오류가 발생했습니다"}


class MemoryJobs:
    def __init__(self, workers: int = 1):
        self.pool, self.rows, self.hits, self.lock = ThreadPoolExecutor(max_workers=workers), {}, defaultdict(deque), threading.Lock()

    def _sweep(self, now: float):
        for k in [k for k, j in self.rows.items() if now - j["ended"] > TTL and j["status"] not in LIVE]:
            del self.rows[k]

    def add(self, kind: str, who: str, payload: dict) -> str:
        now = time.time()
        with self.lock:
            self._sweep(now)
            h = self.hits[who]
            while h and now - h[0] > 3600:
                h.popleft()
            if len(h) >= PER_HOUR:
                raise TooMany
            if sum(j["status"] in LIVE for j in self.rows.values()) >= MAX_ACTIVE:
                raise Busy
            h.append(now)
            jid = secrets.token_urlsafe(24)
            self.rows[jid] = {"status": "queued", "owner": who, "kind": kind, "stage": "대기", "ended": now, "stop": False}
        self.pool.submit(self._work, jid, kind, payload)
        return jid

    def _work(self, jid: str, kind: str, payload: dict):
        job = self.rows[jid]

        def say(s: str):
            if job["stop"]:
                raise Stopped
            job["stage"] = s
        if job["stop"]:
            out = {"status": "stopped", "error": "계산을 멈췄습니다"}
        else:
            job["status"] = "running"
            out = attempt(kind, payload, say)
        job.update(out, ended=time.time())

    def get(self, jid: str, who: str) -> dict | None:
        with self.lock:
            self._sweep(time.time())
        j = self.rows.get(jid)
        return j if j and j["owner"] == who else None

    def ahead(self, jid: str) -> int:
        ids = [k for k, j in self.rows.items() if j["status"] in LIVE]
        return ids.index(jid) if jid in ids else 0

    def drop(self, jid: str, who: str) -> bool:
        """끝난 계산은 지우고, 돌고 있는 계산은 다음 단계로 넘어갈 때 멈춘다."""
        j = self.get(jid, who)
        if not j:
            return False
        if j["status"] in LIVE:
            j["stop"] = True
        else:
            self.rows.pop(jid, None)
        return True


class RedisJobs:
    P = "kyn:job:"

    def __init__(self, url: str, key: str):
        import redis
        from cryptography.fernet import Fernet
        self.r, self.box = redis.Redis.from_url(url), Fernet(key.encode())

    def seal(self, x: dict) -> bytes:
        return self.box.encrypt(zlib.compress(json.dumps(x, ensure_ascii=False, allow_nan=True).encode()))

    def open(self, b: bytes) -> dict:
        return json.loads(zlib.decompress(self.box.decrypt(b)))

    ADD = """
    local n = redis.call('INCR', KEYS[1]); if n == 1 then redis.call('EXPIRE', KEYS[1], 3600) end
    if n > tonumber(ARGV[1]) then return 1 end
    if redis.call('LLEN', KEYS[2]) + redis.call('LLEN', KEYS[3]) >= tonumber(ARGV[2]) then redis.call('DECR', KEYS[1]); return 2 end
    redis.call('HSET', KEYS[4], 'status', 'queued', 'owner', ARGV[3], 'kind', ARGV[4], 'stage', '대기', 'payload', ARGV[5]); redis.call('EXPIRE', KEYS[4], 7200)
    redis.call('LPUSH', KEYS[2], ARGV[6]); return 0"""

    def add(self, kind: str, who: str, payload: dict) -> str:
        jid = secrets.token_urlsafe(24)
        code = self.r.eval(self.ADD, 4, f"kyn:hits:{who}", "kyn:queue", "kyn:busy", self.P + jid, PER_HOUR, MAX_ACTIVE, who, kind, self.seal(payload), jid)
        if code == 1:
            raise TooMany
        if code == 2:
            raise Busy
        return jid

    def get(self, jid: str, who: str) -> dict | None:
        x = {k.decode(): v for k, v in self.r.hgetall(self.P + jid).items() if k != b"payload"}
        if not x or x["owner"].decode() != who:
            return None
        out = {k: v.decode() for k, v in x.items() if k != "result"}
        if "result" in x:
            out["result"] = self.open(x["result"])
        return out

    def ahead(self, jid: str) -> int:
        line = [b.decode() for b in reversed(self.r.lrange("kyn:queue", 0, -1))]
        return self.r.llen("kyn:busy") + line.index(jid) if jid in line else 0

    def drop(self, jid: str, who: str) -> bool:
        j = self.get(jid, who)
        if not j:
            return False
        if j["status"] in LIVE:
            self.r.hset(self.P + jid, "stop", "1")
        else:
            self.r.delete(self.P + jid)
        return True

    # 작업자 쪽
    def recover(self):
        """작업자가 도중에 꺼졌으면 하던 계산을 다시 줄에 세운다. 작업자를 하나만 둘 때 쓴다."""
        while self.r.lmove("kyn:busy", "kyn:queue", "RIGHT", "RIGHT"):
            pass

    def work_one(self, wait: int = 5) -> bool:
        from cryptography.fernet import InvalidToken
        jid = self.r.blmove("kyn:queue", "kyn:busy", wait, "RIGHT", "LEFT") if wait else self.r.lmove("kyn:queue", "kyn:busy", "RIGHT", "LEFT")
        if not jid:
            return False
        key = self.P + jid.decode()
        try:
            kind, payload, stop = self.r.hmget(key, "kind", "payload", "stop")
            if payload is None:
                return True  # 기다리다 만료된 계산

            def say(s: str):
                if self.r.hget(key, "stop"):
                    raise Stopped
                self.r.hset(key, "stage", s)
            if stop:
                out = {"status": "stopped", "error": "계산을 멈췄습니다"}
            else:
                self.r.hset(key, "status", "running")
                try:
                    out = attempt(kind.decode(), self.open(payload), say)
                except InvalidToken:  # 열쇠를 바꾼 뒤 남아 있던 계산
                    out = {"status": "error", "error": "계산 서버의 열쇠가 바뀌었습니다. 다시 계산하세요"}
            if "result" in out:
                out["result"] = self.seal(out["result"])
            p = self.r.pipeline()
            p.hset(key, mapping=out).hdel(key, "payload").expire(key, TTL).execute()
        finally:
            self.r.lrem("kyn:busy", 1, jid)
        return True


def make() -> MemoryJobs | RedisJobs:
    url = os.getenv("KYN_REDIS_URL")
    if not url:
        return MemoryJobs(int(os.getenv("KYN_WORKERS", "1")))
    key = os.getenv("KYN_JOB_KEY")
    if not key:
        raise RuntimeError("KYN_REDIS_URL을 쓰려면 KYN_JOB_KEY(Fernet 열쇠)가 필요하다. 가족 재무정보를 암호화하지 않고 넣지 않는다")
    return RedisJobs(url, key)
