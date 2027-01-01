# 0007. 나머지 기술 선택

상태: 채택

## 상황
스펙의 권장 목록과 지금 쓰는 것을 맞춰 봤다. 스펙은 기존 스택이 안정적이면 바꾸지 말라고 한다.

## 결정
FastAPI, NumPy, SciPy, PostgreSQL(Supabase), Next.js, pytest, Docker, GitHub Actions는 스펙과 같다. SQLAlchemy와 Alembic은 예전 v2 백엔드에만 남기고, 승계 계획은 Supabase 마이그레이션으로 관리한다. Playwright는 화면 확인에만 쓰고 저장소의 자동 시험에는 넣지 않았다.

## 결과
브라우저 자동 시험은 아직 CI에 없다.
