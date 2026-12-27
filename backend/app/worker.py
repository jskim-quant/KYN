"""Redis 대기열의 작업자. python -m app.worker"""
import logging
import signal

from app.api.jobs import RedisJobs, make


def main():
    logging.basicConfig(level=logging.INFO)
    jobs = make()
    if not isinstance(jobs, RedisJobs):
        raise SystemExit("KYN_REDIS_URL이 없으면 작업자가 필요 없다")
    live = [True]
    signal.signal(signal.SIGTERM, lambda *_: live.clear())
    jobs.recover()
    logging.getLogger("kyn.worker").info("계산을 기다린다")
    while live:
        jobs.work_one()


if __name__ == "__main__":
    main()
