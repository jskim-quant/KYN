# 0001. 폴더를 옮기지 않는다

상태: 채택

## 상황
마스터 스펙은 apps, engines, legal, data, packages, infrastructure로 나눈 저장소를 권한다. 지금 저장소는 Next.js가 맨 위에 있고 계산기는 backend에 있다. 옮기면 배포 설정, 실행 스크립트, 열려 있는 변경이 한꺼번에 깨진다.

## 결정
폴더 이름을 바꾸지 않고 경계만 지킨다. 대응은 아래와 같다.

| 스펙 | 이 저장소 |
|---|---|
| apps/web | app, components |
| apps/mobile | mobile |
| apps/api | backend/app/api, backend/app/worker.py |
| engines | backend/app/succession |
| legal | backend/app/succession/rules, law_connector.py |
| data | backend/app/succession/data |
| packages (공용 코드) | lib/succession, lib/planner |
| infrastructure | infrastructure, docker-compose.yml, supabase |
| tests | backend/tests, __tests__ |

## 결과
계산기는 화면을 모른다. backend/app/succession은 api를 import하지 않으며 test_architecture.py가 이를 검사한다. 웹과 앱은 lib을 함께 쓴다.
