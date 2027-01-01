# 0004. 로그인과 권한은 Supabase에 맡긴다

상태: 채택

## 상황
스펙은 OIDC와 역할별 권한을 요구한다. 이미 Supabase 인증과 행 단위 권한(RLS)을 쓰고 있다.

## 결정
Supabase Auth의 토큰을 웹은 쿠키로, 앱은 Bearer로 보낸다. 역할과 승인 규칙은 supabase/migrations/004_workspace.sql의 함수와 정책이 판단한다. 화면의 규칙(lib/planner/workspace.ts)은 안내일 뿐이다. 두 규칙이 같은지는 실제 Postgres(PGlite)에서 무작위로 눌러 확인한다.

## 결과
승인자의 세무사 자격은 확인하지 못한다. 화면에 그렇게 적는다.
