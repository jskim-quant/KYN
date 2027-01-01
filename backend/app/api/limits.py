"""요청 제한. 한 사람이 계산 서버를 독차지하거나 값을 바꿔 가며 끝없이 시험하지 못하게 한다.

무거운 분석(analyze, precision)의 시간당 횟수와 대기열 크기는 jobs가 따로 막는다.
서버를 여러 대로 늘리면 대마다 따로 센다.
"""
from __future__ import annotations

import threading
import time
from collections import deque

HEAVY = {"stopping", "corporate", "calibrate", "report.pdf", "law-check"}
PER_MINUTE = {"heavy": 20, "light": 600}  # light에는 1초에 한 번 묻는 진행 상황이 들어 있다
MAX_KEYS = 10_000


class Window:
    def __init__(self, clock=time.monotonic):
        self.clock, self.rows, self.lock = clock, {}, threading.Lock()

    def wait(self, key: str, group: str) -> int:
        """지금 받아도 되면 0, 아니면 기다릴 초"""
        now, cap = self.clock(), PER_MINUTE[group]
        with self.lock:
            if len(self.rows) > MAX_KEYS:
                self.rows = {k: q for k, q in self.rows.items() if q and now - q[-1] < 60}
            q = self.rows.setdefault((key, group), deque())
            while q and now - q[0] >= 60:
                q.popleft()
            if len(q) >= cap:
                return max(1, int(60 - (now - q[0])) + 1)
            q.append(now)
            return 0


def group_of(path: str) -> str:
    return "heavy" if path.rstrip("/").rsplit("/", 1)[-1] in HEAVY else "light"
