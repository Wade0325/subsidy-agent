#!/usr/bin/env bash
# 熱啟動開發環境：
#   ./start.sh        前後端一起（後端背景＋前端前景，log 交錯）
#   ./start.sh back   只開後端 uvicorn --reload（8000），log 獨立
#   ./start.sh front  只開前端 vite HMR（5174），log 獨立
set -e
cd "$(dirname "$0")"

MODE="${1:-all}"
case "$MODE" in
  all|back|front) ;;
  *) echo "用法：$0 [back|front]（不帶參數＝前後端一起）" >&2; exit 1 ;;
esac

# 清掉上次殘留的行程，避免埠被占用（只清這次要啟動的那邊）
if [ "$MODE" != "front" ]; then
  pkill -f 'uvicorn app[.]main:app' 2>/dev/null || true
fi
if [ "$MODE" != "back" ]; then
  pkill -f 'node_modules/[.]bin/vite' 2>/dev/null || true
fi
sleep 0.5

case "$MODE" in
  back)
    source .venv/bin/activate
    exec uvicorn app.main:app --reload --port 8000 --app-dir backend
    ;;
  front)
    exec npm --prefix frontend run dev
    ;;
  all)
    # 不論正常結束、Ctrl+C 或被終止，都把整組行程收乾淨
    trap 'trap - SIGINT SIGTERM EXIT; kill 0' SIGINT SIGTERM EXIT
    source .venv/bin/activate
    uvicorn app.main:app --reload --port 8000 --app-dir backend &
    npm --prefix frontend run dev
    ;;
esac
