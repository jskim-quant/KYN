#!/bin/bash
# 같은 와이파이의 휴대폰에서 KYN을 연다: npm run phone
# 계산 서버는 이 컴퓨터 안에서만 열고, 화면만 와이파이에 연다. 끝낼 때는 Ctrl+C.
set -e
cd "$(dirname "$0")/.."
# 다른 프로그램이 쓰는 포트는 피한다
busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null || (exec 3<>"/dev/tcp/::1/$1") 2>/dev/null; }
free() { local p="$1"; while busy "$p"; do p=$((p + 1)); done; echo "$p"; }
PORT="$(free "${PORT:-3000}")"
API_PORT="$(free 8010)"

if [ ! -f .env.local ]; then
  echo ".env.local 파일이 없어요. .env.local.example을 복사해 Supabase 주소와 anon 키를 넣어 주세요."; exit 1
fi

VENV="${KYN_VENV:-$HOME/.kyn-venv}"
NEW_ENOUGH='import sys; sys.exit(sys.version_info < (3, 12))'
if ! "$VENV/bin/python" -c "$NEW_ENOUGH" 2>/dev/null; then
  PY=""
  for c in python3.13 python3.14 python3.12 python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c "$NEW_ENOUGH" 2>/dev/null; then PY="$c"; break; fi
  done
  if [ -z "$PY" ]; then echo "Python 3.12 이상이 필요해요. 'brew install python@3.13'을 실행한 뒤 다시 해 주세요."; exit 1; fi
  echo "계산 서버를 준비해요. 처음 한 번만 몇 분 걸려요."
  "$PY" -m venv --clear "$VENV"
fi
"$VENV/bin/python" -m pip install -q --disable-pip-version-check -r backend/requirements.txt
[ -d node_modules ] && [ node_modules -nt package-lock.json ] || { npm install --no-audit --no-fund; touch node_modules; }

echo "화면을 만들고 있어요. 1분쯤 걸려요."
npx next build >/tmp/kyn-build.log 2>&1 || { tail -30 /tmp/kyn-build.log; exit 1; }

# 토큰을 정해 두었다면 두 서버가 같은 값을 쓰게 한다
TOKEN="$(sed -n 's/^KYN_API_TOKEN=//p' .env.local | tail -1 | tr -d "\"'\r")"
trap 'kill $API 2>/dev/null || true' EXIT
(cd backend && KYN_API_TOKEN="$TOKEN" exec "$VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" --log-level warning) &
API=$!
for _ in $(seq 40); do
  busy "$API_PORT" && break
  kill -0 $API 2>/dev/null || { echo "계산 서버를 켜지 못했어요. 위 오류를 확인해 주세요."; exit 1; }
  sleep 0.5
done

IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | cut -d' ' -f1 || true)"
if [ -z "$IP" ]; then echo "와이파이 주소를 찾지 못했어요. 와이파이를 켜고 다시 실행해 주세요."; exit 1; fi
"$VENV/bin/python" scripts/qr.py "http://$IP:$PORT"
echo "휴대폰 카메라로 찍거나 주소를 입력하세요:  http://$IP:$PORT"
TS="$(tailscale ip -4 2>/dev/null | head -1 || true)"
[ -n "$TS" ] && echo "집 밖에서는 Tailscale 주소로:  http://$TS:$PORT"
echo "이 컴퓨터에서는:  http://localhost:$PORT"
echo "휴대폰과 이 컴퓨터가 같은 와이파이에 있어야 해요. 끝낼 때는 Ctrl+C."

command -v caffeinate >/dev/null 2>&1 && caffeinate -i -w $$ &
KYN_PUBLIC_DEMO=1 KYN_BACKEND_URL="http://127.0.0.1:$API_PORT" npx next start -H 0.0.0.0 -p "$PORT"
