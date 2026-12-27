# 자산승계 엔진 V3

코드: `backend/app/succession/`, 화면: `components/succession/`, 테스트: `backend/tests/succession/`

## 실행

```bash
npm run dev      # 화면과 계산 서버를 함께 켠다. http://localhost:3000/demo (로그인 없이 합성 데이터)
```

로그인한 뒤에는 `/dashboard`가 저장된 가족·자산을 불러온다.

## 휴대폰에서 보기
`npm run phone`을 실행하고 터미널의 QR 코드를 찍는다. 휴대폰과 컴퓨터가 같은 와이파이에 있고 컴퓨터가 켜져 있어야 한다. 화면(3000)만 와이파이에 열리고 계산 서버(8010)는 컴퓨터 안에서만 열린다. 이미 쓰는 포트는 다음 번호로 피한다. 암호화되지 않은 http이므로 집처럼 믿을 수 있는 와이파이에서만 쓴다. Python 3.12 이상이 필요하다.

## 화면 흐름
| 화면 | 답하는 질문 | 다음으로 넘기는 것 |
|---|---|---|
| 현황 `/dashboard` | 지금 상속되면 세금이 얼마인가 | 다음에 할 일 하나 |
| 가족·자산 `/dashboard/family` | 누가 무엇을 가졌나 | 계산 입력 |
| 전략 `/dashboard/plan` | 어떤 방법이 그대로 두는 것보다 나은가 | 고른 전략의 거래 목록 |
| 실행 `/dashboard/execute` | 언제 무엇을 신고하고 준비하나 | 완료 표시와 실행일 |

`/demo`는 같은 화면을 합성 데이터로 보여 준다. 상태는 `components/planner/Provider.tsx` 하나가 갖는다.

계획을 여러 기기에서 보려면 Supabase SQL Editor에서 `supabase/migrations/003_planner_state.sql`을 한 번 실행한다. 실행 전에는 이 기기의 브라우저에만 저장한다.

## 배포

1. 백엔드를 Python 3.13 서버에 올리고 `KYN_API_TOKEN`에 긴 임의 문자열을 넣는다. 토큰이 없으면 외부 요청을 모두 거절한다.
2. Next.js 서버에 `KYN_BACKEND_URL`과 같은 `KYN_API_TOKEN`을 넣는다. `NEXT_PUBLIC_`을 붙이면 브라우저에 노출된다.
3. 혼자 쓸 때는 백엔드 프로세스 하나면 된다(작업과 결과가 메모리에 있다). 서버로 띄울 때는 `docker compose up --build`: Redis 대기열과 작업자가 따로 돈다. 값은 `infrastructure/env.example` 참고.
4. 기존 `/calc/*`, `/scenario/*` 경로는 인증이 없다. 리버스 프록시에서 `/v3/`만 연다.

## 구성

| 모듈 | 역할 |
|---|---|
| `rules/kr.yaml`, `rulebook.py` | 시행일별 규칙. 현행법 유지 / 공포된 개정 / 가상 개정 세 모드 |
| `tax.py` | 결정론적 세액 함수. 누적세액은 구간과 세율에서 계산 |
| `simulate.py` | 경로별 소유권·부채·현금·세금. 거래마다 연결 순자산 항등식 검사 |
| `capital.py` | 증자, 현물출자, 감자, 합병 |
| `stochastic.py`, `mortality.py` | 가격·금리·사망 시점 |
| `substance.py` | 보호 자산, 순환 거래, 재원 부족, 상환 불능, 지급불능을 후보에서 제외 |
| `optimize.py` | 템플릿 + beam search, 재원 조달 자동 결합, 2단계 선택, 파레토, 민감도, 거래 순서 |
| `stopping.py` | 단일 자산 최적 이전 시점 |
| `corporate.py` | 법인 자금구조 비교 |
| `service.py`, `report.py`, `app/api/v3.py` | 결과 조립, PDF, HTTP |
| `law_connector.py` | 법령 API 수집, 조문 비교, 영향받는 규칙 표시. 규칙 파일은 바꾸지 않는다 |

## 수식

연결 순자산은 가족 대여금과 법인 지분을 처음부터 넣지 않는다. 거래 하나마다 다음이 성립해야 한다.

    W_t = Σ q_{a,e} P_{a,t} + Σ C_{e,t} - Σ D_{e,t},     ΔW = -(세금 + 외부 거래비용)

선택은 두 단계다. `Π`는 제약을 통과하고 보유보다 순자산이 줄지 않는 전략의 집합이다.

    1단계  T* = min_{π∈Π} E_P[ Σ_t τ_t(π) / (1+r)^t ]
    2단계  max E_P[W_T^π] - λ ES_95(W_0 - W_T^π) - η E_P[최대 자금부족],   E[T(π)] ≤ (1+δ) T*

순자산 조건이 없으면 돈을 잃어 세금을 줄이는 전략이 1단계에서 이긴다.

최적 시점은 F_t까지의 가격만 쓴다. `h_t`는 증여자의 조건부 사망확률, `g_t`는 증여비용(합산기간 내 사망 시 추가 상속세 포함), `d_t`는 보유 중 사망비용(배우자 사망 시 2차 상속 포함)이다.

    J_t(S) = min{ g_t(S), E_P[ h_t d_{t+1}(S') + (1-h_t) J_{t+1}(S') | S_t = S ] }

기대성과는 실제확률측도 P에서 평가한다. 토지와 비상장 법인에 유일한 위험중립측도가 있다고 보지 않으므로 Q는 거래 가능 자산의 검증에만 쓴다.

## 법인 자본거래

법인의 전체 주식을 1단위로 둔다. 증자 전 평가액 V, 발행가 p, 주주 e의 지분 u_e, 새 주식 n_e, M = Σ n_e일 때

    A = (V + pM) / (1 + M)                     증자 후 1주 가액 (상증세법 시행령 제29조)
    g_e = (A - p)(n_e - u_e M)                 균등배정분을 넘긴 주식의 이익

`g_e = (u_e + n_e)A - u_e V - n_e p`이고 `Σ g_e = 0`이다. 즉 법정 산식이 실제로 옮겨간 가치와 같고, 지분대로 받으면(`n_e = u_e M`) 발행가와 관계없이 0이다. p > V이면 부호가 뒤집혀 고가발행이 된다.

    합병 후 1주 가액  P = (V_A + V_B) / (1 + x),   공정비율 x* = V_B / V_A  →  P = V_A
    감자 이익          (V - c) × 총감자수 × 감자 후 지분율 × 상대방 감자 비중

`Plan.actions`에서 법인 거래를 쓰는 법은 `model.Action`의 설명을 본다.

## 법령 원문 연결

법제처가 공개한 공식 서버(`https://www.law.go.kr/lawmcp`)에서 조문을 받는다. 인증키, 로그인, IP 등록이 필요 없다. 보내는 값은 법령 이름, 조문 번호, 날짜뿐이다.

- `rules/law_text.json`: 규칙의 숫자를 맞춰 본 기준 원문. git에 올린다. `tests/succession/test_law_text.py`가 규칙의 숫자가 이 원문에 적혀 있는지 검사한다.
- `snapshots/law_text.json`: 이 컴퓨터가 마지막으로 받은 원문. git에 올리지 않는다. `scripts/phone.sh`로 켜면 하루 한 번 새로 받는다.
- 둘이 다르면 화면의 '근거와 한계'에 다시 봐야 하는 조문과 규칙이 나온다. 규칙 값은 사람이 바꾼다.

직접 확인: `cd backend && python -m app.succession.law_connector check`, 새로 받기: `update`. 규칙을 고친 뒤에는 새 원문을 읽고 `snapshots/law_text.json`을 `rules/law_text.json`으로 복사한다.

## 세법 규칙을 바꿀 때

1. 기존 항목의 `effective_to`를 닫고 `rule_version`을 올린 새 항목을 추가한다. 덮어쓰지 않는다.
2. 원문과 숫자만 맞춰 봤으면 `text_checked`로 둔다. 전문가가 검토했으면 `source_url`에 law.go.kr 주소, `reviewer`에 검토자를 적고 `official_verified`로 바꾼다. 둘 중 하나라도 없으면 테스트가 실패한다.
3. 경계일 앞뒤 테스트를 추가한다.
