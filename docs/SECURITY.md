# Security Policy

## 1. Prohibited Secrets

The following must **never** appear in any committed file, PR description,
commit message, comment, or log output:

| Category | Examples |
|----------|----------|
| Supabase project URL | `https://<ref>.supabase.co` |
| Supabase anon key | JWT with `"role":"anon"` |
| Supabase service-role key | JWT with `"role":"service_role"` — **bypasses all RLS** |
| Any API key or token | `sk-...`, `pk-...`, bearer tokens |
| Passwords | Database passwords, admin credentials, OAuth secrets |
| Private keys / certificates | `*.pem`, `*.key`, `-----BEGIN ...-----` blocks |
| Personal identifiers | 주민등록번호, 사업자번호, account numbers |
| Real financial data | Real asset values, balances, tax amounts |

---

## 2. Environment Variables

### What is committed

Only `.env.local.example` is committed. It contains placeholder values:

```
NEXT_PUBLIC_SUPABASE_URL=https://YOUR_PROJECT.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=YOUR_ANON_KEY
```

### What is never committed

`.env`, `.env.local`, `.env.*` (except `.env.example` and `.env.local.example`)

These are covered by `.gitignore`. Never remove these rules from `.gitignore`.

### Adding a new variable

1. Add the key with a placeholder and a purpose comment to `.env.local.example`.
2. Add the real value to your local `.env.local` only.
3. Never paste a real value into any committed file.

---

## 3. Supabase Key Handling

| Key | Risk Level | Rule |
|-----|-----------|------|
| Project URL | Medium — reveals project ID | Never commit |
| Anon key | Medium — public-facing but scoped by RLS | Never hardcode; use env var only |
| Service-role key | **Critical** — bypasses all Row Level Security | Must never appear anywhere in the repo |

The service-role key is equivalent to a database root password.
It must exist only in Supabase dashboard and in `.env.local` on the developer's local machine.

---

## 4. Key Rotation Procedure

If a secret is accidentally committed or exposed:

```
Step 1 — Rotate immediately
  Go to the relevant service and invalidate the exposed credential.
  Do not wait. Rotation must happen before anything else.

Step 2 — Notify
  Inform the project owner (jskim-quant) immediately.

Step 3 — Remove from working tree
  Delete or replace the secret in source files.
  Commit the removal with message: "security: remove exposed credential"

Step 4 — Assess history
  Determine whether the secret was ever pushed to a shared remote.
  If yes, assume it is compromised — rotation in Step 1 already covers this.

Step 5 — History cleanup (requires human approval)
  Do NOT rewrite history without explicit human approval.
  If approved, use `git filter-repo` (preferred) or BFG Repo Cleaner.
  Coordinate with all collaborators before force-pushing.

Step 6 — Verify
  After cleanup, confirm the secret no longer appears:
  git log --all -p | grep -E "<pattern>"
```

---

## 5. Git History Audit

Run periodically, especially before onboarding new contributors:

```bash
# Check for .env files ever committed
git log --all --full-history -- "**/.env*" "*.env"

# Scan all commit diffs for key patterns
git log --all -p | grep -E "eyJhbGci|service_role|sk-[A-Za-z0-9]{20,}" | head -40

# Check for certificate blocks
git log --all -p | grep "BEGIN " | head -20
```

---

## 6. Pre-Commit Review

Before every `git commit`, run:

```bash
git diff --cached | grep -E "eyJhbGci|service_role|sk-[A-Za-z0-9]|password\s*[=:]\s*\S|\.env"
```

If any match: abort the commit, remove the secret, then re-stage.

Recommended local tool: [gitleaks](https://github.com/gitleaks/gitleaks)

```bash
# Install once
brew install gitleaks

# Run before commit
gitleaks detect --source=. --no-git
```

---

## 7. Pre-Push Review

Before every `git push`:

```bash
# Scan all commits that will be pushed
git diff origin/main...HEAD | grep -E "eyJhbGci|service_role|sk-|\.env|password\s*="

# Confirm no .env files are tracked
git ls-files | grep -E "\.env"

# Confirm TypeScript is clean
npx tsc --noEmit

# Confirm tests pass
npx vitest run
```

---

## 8. Incident Response

| Event | Action |
|-------|--------|
| Secret committed, not yet pushed | Remove from staged files, rotate credential |
| Secret pushed to origin | Rotate immediately, assess if repo is public, consider history cleanup |
| Secret pushed to public repo | Rotate immediately, open security incident, notify Supabase if Supabase key |
| Suspicious commit by AI agent | Stop agent, audit diff, do not push |
| Unknown file in repo | Investigate before deleting |

Public repo + exposed Supabase anon key = low risk (anon key is scoped by RLS).
Public repo + exposed service-role key = **critical** — rotate within minutes.

---

## 9. Repository Visibility

The GitHub remote is `https://github.com/jskim-quant/KYN`.
Visibility was not determinable via CLI during this audit.

**Action required:** Confirm visibility at `https://github.com/jskim-quant/KYN`.
If the repository is public, treat all committed content as permanently public.

---

## 10. 지금 있는 보호 장치 (PHASE 8)

| 항목 | 어디에 |
|---|---|
| 역할과 가족별 분리 | `supabase/migrations/004`, `005`. 시험: `workspace-db.test.ts`, `governance-db.test.ts` |
| 초대 | 32자리, 7일. 가입 코드는 한 시간에 열 번 틀리면 막힌다 |
| 서버 권한 확인 | `app/api/succession`이 로그인한 사람을 확인하고, 계산 서버는 `KYN_API_TOKEN`이 없는 요청을 거절한다 |
| 요청 제한 | 분석은 시간당 30회, 무거운 계산은 분당 20회, 나머지는 분당 600회(`backend/app/api/limits.py`, `jobs.py`) |
| 세션 | 30분(또는 하루, 일주일) 쓰지 않으면 로그아웃, 모든 기기에서 로그아웃 |
| 브라우저 | CSP, 다른 사이트 안에 넣기 금지, Referrer 끄기, HSTS(`next.config.js`) |
| 저장 암호화 | 데이터베이스는 Supabase(AES-256), 대기열은 Fernet, 백업 파일은 AES-256-GCM(암호를 걸었을 때) |
| 패키지 | CI가 `npm audit`(high 이상)와 `pip-audit`를 돌린다 |
| 로그 | 계산이 실패하면 오류 종류와 위치만 남긴다 |

Supabase에서 직접 켜야 하는 것: Authentication의 비밀번호 최소 길이 10자와 유출된 비밀번호 차단(유료 요금제), 이메일 확인.

## 11. 유출이 의심될 때

1. 설정에서 모든 기기 로그아웃, 공유 주소 취소, 가입 코드 새로 만들기.
2. Supabase와 `KYN_API_TOKEN`, `KYN_JOB_KEY`를 새로 만든다.
3. 변경 이력과 Supabase 로그에서 언제, 누구의 무엇이 나갔는지 확인하고 적어 둔다.
4. 영향을 받은 사람에게 알린다. 개인정보처리자라면 72시간 안에 알려야 한다(개인정보 보호법 제34조, 시행령 제39조).
