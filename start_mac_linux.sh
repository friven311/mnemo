#!/usr/bin/env bash
# Мнемокод — локальный запуск (macOS / Linux)
set -e
cd "$(dirname "$0")"

echo "=== Мнемокод: локальный запуск ==="

PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "Python не найден — установите с https://www.python.org/downloads/ и запустите снова."
  exit 1
fi

if [ ! -d venv ]; then
  echo "[1/3] Первый запуск: создаю окружение Python..."
  "$PY" -m venv venv
fi

echo "[2/3] Устанавливаю библиотеки (в первый раз — пара минут)..."
venv/bin/python -m pip install -q -r requirements.txt

if [ -f token.txt ]; then
  BOT_TOKEN="$(tr -d ' \r\n' < token.txt)"
  export BOT_TOKEN
  echo "Токен бота подхвачен из token.txt."
fi

echo "[3/3] Запускаю сервер: http://localhost:8000  (остановка: Ctrl+C)"
( sleep 3; open "http://localhost:8000" 2>/dev/null || xdg-open "http://localhost:8000" 2>/dev/null ) >/dev/null 2>&1 &
exec venv/bin/python -m uvicorn app.main:app --port 8000
