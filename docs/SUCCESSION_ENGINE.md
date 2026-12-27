# 자산승계 엔진 V3

코드: `backend/app/succession/`, 화면: `components/succession/`, 테스트: `backend/tests/succession/`

## 실행

```bash
cd backend && pip install -r requirements.txt && uvicorn app.main:app --port 8000
# 다른 터미널
npm install && npm run dev      # http://localhost:3000/demo (로그인 없이 합성 데이터)
```

로그인한 뒤에는 `/dashboard/succession`이 저장된 가족·자산을 불러온다.

## 배포

1. 백엔드를 Python 3.13 서버에 올리고 `KYN_API_TOKEN`에 긴 임의 문자열을 넣는다. 토큰이 없으면 외부 요청을 모두 거절한다.
2. Next.js 서버에 `KYN_BACKEND_URL`과 같은 `KYN_API_TOKEN`을 넣는다. `NEXT_PUBLIC_`을 붙이면 브라우저에 노출된다.
3. 백엔드 프로세스는 하나만 띄운다. 작업과 결과가 프로세스 메모리에 있다.
4. 기존 `/calc/*`, `/scenario/*` 경로는 인증이 없다. 리버스 프록시에서 `/v3/`만 연다.

## 구성

| 모듈 | 역할 |
|---|---|
| `rules/kr.yaml`, `rulebook.py` | 시행일별 규칙. 현행법 유지 / 공포된 개정 / 가상 개정 세 모드 |
| `tax.py` | 결정론적 세액 함수. 누적세액은 구간과 세율에서 계산 |
| `simulate.py` | 경로별 소유권·부채·현금·세금. 거래마다 연결 순자산 항등식 검사 |
| `stochastic.py`, `mortality.py` | 가격·금리·사망 시점 |
| `substance.py` | 보호 자산, 순환 거래, 재원 부족, 상환 불능, 지급불능을 후보에서 제외 |
| `optimize.py` | 템플릿 + beam search, 재원 조달 자동 결합, 2단계 선택, 파레토, 민감도, 거래 순서 |
| `stopping.py` | 단일 자산 최적 이전 시점 |
| `corporate.py` | 법인 자금구조 비교 |
| `service.py`, `report.py`, `app/api/v3.py` | 결과 조립, PDF, HTTP |
| `law_connector.py` | 공식 법령 스냅숏과 차이 목록. 규칙 파일은 바꾸지 않는다 |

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

## 세법 규칙을 바꿀 때

1. 기존 항목의 `effective_to`를 닫고 `rule_version`을 올린 새 항목을 추가한다. 덮어쓰지 않는다.
2. 원문을 대조했으면 `source_url`에 law.go.kr 주소, `reviewer`에 검토자를 적고 `official_verified`로 바꾼다. 둘 중 하나라도 없으면 테스트가 실패한다.
3. 경계일 앞뒤 테스트를 추가한다.
