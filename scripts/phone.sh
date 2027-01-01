#!/bin/bash
# KYN을 켠다. 화면과 계산 서버를 함께 켜고, 같은 와이파이의 휴대폰에서도 열 수 있다.
#   npm run phone  완성본으로 켠다 (빠름)
#   npm run dev    코드를 고치면 바로 반영되는 개발용
# 계산 서버는 이 컴퓨터 안에서만 열고, 화면만 와이파이에 연다. 끝낼 때는 Ctrl+C.
set -e
cd "$(dirname "$0")/.."
MODE="${1:-start}"

# 이 폴더에서 켜 둔 예전 KYN만 끈다. 같은 컴퓨터의 다른 앱은 건드리지 않는다.
# 끄지 않으면 새 버전이 다른 포트로 밀려나 예전 화면을 계속 보게 된다.
HERE="$(pwd -P)"
# 두 창에서 거의 동시에 켜면 서로 만든 화면을 지워 모양이 깨진다. 나중에 켠 쪽만 남긴다
tree() { local c; for c in $(pgrep -P "$1" 2>/dev/null || true); do tree "$c"; done; echo "$1"; }
MARK="${TMPDIR:-/tmp}/kyn-$(printf '%s' "$HERE" | cksum | cut -d' ' -f1).pid"
PREV="$(cat "$MARK" 2>/dev/null || true)"
echo $$ > "$MARK"
if [ -n "$PREV" ] && [ "$PREV" != "$$" ] && ps -p "$PREV" -o command= 2>/dev/null | grep -q "phone.sh"; then
  echo "다른 창에서 켜 둔 KYN을 끄고 새로 켜요."
  kill $(tree "$PREV") 2>/dev/null || true
  sleep 2
fi
OLD="$(pgrep -f "$HERE/node_modules/.*next" 2>/dev/null || true)"
if command -v lsof >/dev/null 2>&1; then
  for p in 3000 3001 3002 8000 8010 8011; do
    for pid in $(lsof -nP -ti "tcp:$p" -sTCP:LISTEN 2>/dev/null || true); do
      dir="$(lsof -a -p "$pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -1)"
      if [ "$dir" = "$HERE" ] || [ "$dir" = "$HERE/backend" ]; then OLD="$OLD $pid"; fi
    done
  done
fi
if [ -n "${OLD// /}" ]; then
  echo "전에 켜 둔 KYN을 끄고 새로 켜요."
  kill $OLD 2>/dev/null || true
  sleep 2
fi
if curl -s --noproxy '*' -m 4 "http://localhost:${PORT:-3000}/" 2>/dev/null | grep -q "<title>KYN"; then
  echo "예전 KYN이 아직 켜져 있어요. 그 터미널 창에서 Ctrl+C를 누르거나 창을 닫고 다시 켜 주세요."; exit 1
fi

# 다른 프로그램이 쓰는 포트는 피한다
busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null || (exec 3<>"/dev/tcp/::1/$1") 2>/dev/null; }
free() { local p="$1"; while busy "$p"; do p=$((p + 1)); done; echo "$p"; }
PORT="$(free "${PORT:-3000}")"
API_PORT="$(free 8010)"

if [ ! -f .env.local ]; then
  echo ".env.local 파일이 없어요. .env.local.example을 복사해 Supabase 주소와 anon 키를 넣어 주세요."; exit 1
fi

if ! node -e 'const [a, b] = process.versions.node.split("."); process.exit(a > 20 || (a == 20 && b >= 9) ? 0 : 1)' 2>/dev/null; then
  echo "Node.js 20.9 이상이 필요해요. 'brew install node'를 실행한 뒤 다시 해 주세요."; exit 1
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
[ -d node_modules ] && [ node_modules -nt package-lock.json ] || { npm ci --no-audit --no-fund; touch node_modules; }

# 지난번에 만든 화면이 섞이지 않게 비운다. 내려받은 글꼴 등은 남긴다
[ -d .next ] && find .next -mindepth 1 -maxdepth 1 ! -name cache -exec rm -rf {} +
if [ "$MODE" = start ]; then
  echo "화면을 만들고 있어요. 1분쯤 걸려요."
  npx next build >/tmp/kyn-build.log 2>&1 || { tail -30 /tmp/kyn-build.log; exit 1; }
fi

# 두 서버만 아는 열쇠. 정해 두지 않았으면 켤 때마다 새로 만든다. 같은 컴퓨터의 다른 프로그램이 계산 서버를 부르지 못한다
TOKEN="$(sed -n 's/^KYN_API_TOKEN=//p' .env.local | tail -1 | tr -d "\"'\r")"
[ -n "$TOKEN" ] || TOKEN="$(openssl rand -hex 32)"
trap 'kill $API 2>/dev/null || true' EXIT
(cd backend && KYN_API_TOKEN="$TOKEN" exec "$VENV/bin/python" -m uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" --log-level warning) &
API=$!
for _ in $(seq 40); do
  busy "$API_PORT" && break
  kill -0 $API 2>/dev/null || { echo "계산 서버를 켜지 못했어요. 위 오류를 확인해 주세요."; exit 1; }
  sleep 0.5
done

# 하루에 한 번 법제처에서 근거 조문을 다시 받는다. 법령 이름과 조 번호만 보낸다. 안 되면 지난번 것을 쓴다
(cd backend && "$VENV/bin/python" -m app.succession.law_connector auto) &

IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || hostname -I 2>/dev/null | cut -d' ' -f1 || true)"
if [ -z "$IP" ]; then echo "와이파이 주소를 찾지 못했어요. 와이파이를 켜고 다시 실행해 주세요."; exit 1; fi
"$VENV/bin/python" scripts/qr.py "http://$IP:$PORT"
echo "휴대폰 카메라로 찍거나 주소를 입력하세요:  http://$IP:$PORT"
TS="$(tailscale ip -4 2>/dev/null | head -1 || true)"
[ -n "$TS" ] && echo "집 밖에서는 Tailscale 주소로:  http://$TS:$PORT"
echo "이 컴퓨터에서는:  http://localhost:$PORT"
echo "휴대폰과 이 컴퓨터가 같은 와이파이에 있어야 해요. 끝낼 때는 Ctrl+C."

command -v caffeinate >/dev/null 2>&1 && caffeinate -i -w $$ &
# 준비되면 이 컴퓨터의 브라우저를 연다
if command -v open >/dev/null 2>&1 && [ -z "$KYN_NO_OPEN" ]; then
  (for _ in $(seq 60); do busy "$PORT" && break; sleep 0.5; done; open "http://localhost:$PORT/dashboard") &
fi
KYN_API_TOKEN="$TOKEN" KYN_PUBLIC_DEMO=1 KYN_BACKEND_URL="http://127.0.0.1:$API_PORT" npx next "$MODE" -H 0.0.0.0 -p "$PORT"
