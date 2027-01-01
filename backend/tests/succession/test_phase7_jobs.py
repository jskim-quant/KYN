"""PHASE 7: 메모리 대기열과 실제 Redis 대기열이 같은 약속을 지키는지."""
import shutil
import socket
import subprocess
import threading
import time

import pytest

from app.api import jobs

SECRET = "홍길동-비밀재산-123456789"


@pytest.fixture(scope="module")
def redis_url(tmp_path_factory):
    if not shutil.which("redis-server"):
        pytest.skip("redis-server가 없다")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no", "--bind", "127.0.0.1", "--dir", str(tmp_path_factory.mktemp("r"))], stdout=subprocess.DEVNULL)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), .2).close()
            break
        except OSError:
            time.sleep(.1)
    yield f"redis://127.0.0.1:{port}/0"
    p.terminate()


@pytest.fixture(params=["memory", "redis"])
def store(request, monkeypatch):
    gate = threading.Event()

    def fake(kind, payload, say):
        say("1단계")
        gate.wait(10)
        say("2단계")
        if payload.get("bad"):
            raise ValueError("입력이 잘못됐다")
        if payload.get("crash"):
            raise RuntimeError(SECRET)
        return {"echo": payload["x"]}
    monkeypatch.setattr(jobs, "compute", fake)
    live = threading.Event()
    if request.param == "memory":
        s = jobs.MemoryJobs()
    else:
        from cryptography.fernet import Fernet
        s = jobs.RedisJobs(request.getfixturevalue("redis_url"), Fernet.generate_key().decode())
        s.r.flushall()

        def loop():
            while not live.is_set():
                s.work_one(1)
        hand = threading.Thread(target=loop, daemon=True)
        hand.start()
    s.gate, s.kind = gate, request.param
    yield s
    gate.set()
    live.set()
    if request.param == "redis":
        hand.join()


def until(s, jid, *states, who="a"):
    for _ in range(200):
        j = s.get(jid, who)
        if j and j["status"] in states:
            return j
        time.sleep(.05)
    raise AssertionError(j)


def test_runs_in_order_and_only_the_owner_sees_it(store):
    a, b = store.add("t", "a", {"x": 1}), store.add("t", "a", {"x": 2})
    assert until(store, a, "running")["status"] == "running" and store.ahead(b) == 1
    store.gate.set()
    assert until(store, a, "done")["result"] == {"echo": 1} and until(store, b, "done")["result"] == {"echo": 2}
    assert store.get(a, "b") is None and not store.drop(a, "b")
    assert store.drop(a, "a") and store.get(a, "a") is None


def test_cancel_stops_running_and_waiting_jobs(store):
    a, b = store.add("t", "a", {"x": 1}), store.add("t", "a", {"x": 2})
    until(store, a, "running")
    assert store.drop(a, "a") and store.drop(b, "a")
    store.gate.set()
    assert "result" not in until(store, a, "stopped") and "result" not in until(store, b, "stopped")


def test_errors_do_not_leak(store, caplog):
    store.gate.set()
    assert until(store, store.add("t", "a", {"bad": 1}), "error")["error"] == "입력이 잘못됐다"
    assert SECRET not in until(store, store.add("t", "a", {"crash": 1}), "error")["error"]


def test_limits(store):
    for i in range(jobs.MAX_ACTIVE):
        store.add("t", "a", {"x": i})
    with pytest.raises(jobs.Busy):
        store.add("t", "a", {"x": 9})
    store.gate.set()
    for i in range(jobs.PER_HOUR - jobs.MAX_ACTIVE):
        for _ in range(100):
            try:
                last = store.add("t", "a", {"x": i})
                break
            except jobs.Busy:
                time.sleep(.02)
    until(store, last, "done")
    with pytest.raises(jobs.TooMany):
        store.add("t", "a", {"x": 1})
    store.add("t", "other", {"x": 1})


def test_redis_holds_only_encrypted_values_that_expire(redis_url, monkeypatch):
    from cryptography.fernet import Fernet
    s = jobs.RedisJobs(redis_url, Fernet.generate_key().decode())
    s.r.flushall()
    monkeypatch.setattr(jobs, "compute", lambda k, p, say: {"name": p["name"]})
    jid = s.add("t", "a", {"name": SECRET})

    def dump():
        return b"".join(b"".join(s.r.hgetall(k).values()) if s.r.type(k) == b"hash" else b"" for k in s.r.keys("*"))
    assert SECRET.encode() not in dump() and "비밀".encode() not in dump()
    s.work_one(0)
    assert s.get(jid, "a")["result"]["name"] == SECRET and SECRET.encode() not in dump()
    assert 0 < s.r.ttl(s.P + jid) <= jobs.TTL and s.r.hget(s.P + jid, "payload") is None and s.r.llen("kyn:busy") == 0


def test_worker_that_died_gives_the_job_back(redis_url, monkeypatch):
    from cryptography.fernet import Fernet
    s = jobs.RedisJobs(redis_url, Fernet.generate_key().decode())
    s.r.flushall()
    monkeypatch.setattr(jobs, "compute", lambda k, p, say: p)
    jid = s.add("t", "a", {"x": 1})
    s.r.lmove("kyn:queue", "kyn:busy", "RIGHT", "LEFT")  # 꺼내기만 하고 꺼진 작업자
    s.recover()
    s.work_one(0)
    assert s.get(jid, "a")["status"] == "done"


def test_redis_without_a_key_refuses_to_start(monkeypatch):
    monkeypatch.setenv("KYN_REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("KYN_JOB_KEY", raising=False)
    with pytest.raises(RuntimeError):
        jobs.make()
