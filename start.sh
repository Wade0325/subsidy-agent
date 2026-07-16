#!/usr/bin/env bash
# 一鍵熱啟動前後端：./start.sh
# 後端 uvicorn --reload（8000）+ 前端 vite HMR（5173），Ctrl+C 一次全部關閉。
set -e
cd "$(dirname "$0")"

# 清掉上次殘留的行程，避免埠被占用
pkill -f 'uvicorn app[.]main:app' 2>/dev/null || true
pkill -f 'node_modules/[.]bin/vite' 2>/dev/null || true
sleep 0.5

# 不論正常結束、Ctrl+C 或被終止，都把整組行程收乾淨
trap 'trap - SIGINT SIGTERM EXIT; kill 0' SIGINT SIGTERM EXIT

source .venv/bin/activate
uvicorn app.main:app --reload --port 8000 --app-dir backend &
npm --prefix frontend run dev
