#!/bin/bash

ROOT="$(cd "$(dirname "$0")" && pwd)"

BACKEND_PID=""
FRONTEND_PID=""

cleanup() {
    echo ""
    echo "Останавливаю RandomWinner..."

    [ -n "$FRONTEND_PID" ] && kill "$FRONTEND_PID" 2>/dev/null
    [ -n "$BACKEND_PID" ] && kill "$BACKEND_PID" 2>/dev/null

    echo "Серверы остановлены."
}

trap cleanup EXIT INT TERM

echo "=================================="
echo "       RANDOM WINNER"
echo "=================================="

if [ ! -f "$ROOT/backend/.venv/bin/activate" ]; then
    echo "Ошибка: не найдено виртуальное окружение Backend."
    exit 1
fi

if [ ! -x "$ROOT/frontend/node_modules/.bin/vite" ]; then
    echo "Ошибка: не найдены зависимости Frontend."
    echo "Выполните npm ci в папке frontend."
    exit 1
fi

echo "Запускаю Backend..."

(
    cd "$ROOT/backend"
    source .venv/bin/activate
    exec uvicorn app.main:app --host 127.0.0.1 --port 8020
) > "$ROOT/backend.log" 2>&1 &

BACKEND_PID=$!

echo "Запускаю Frontend..."

(
    cd "$ROOT/frontend"
    exec ./node_modules/.bin/vite --host 0.0.0.0
) > "$ROOT/frontend.log" 2>&1 &

FRONTEND_PID=$!

echo "Ожидаю запуска серверов..."

for i in {1..30}; do
    if curl -fsS http://127.0.0.1:8020/docs >/dev/null 2>&1 &&
       curl -fsS http://127.0.0.1:5173/ >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

if ! curl -fsS http://127.0.0.1:8020/docs >/dev/null 2>&1; then
    echo "Ошибка запуска Backend. Смотри backend.log"
    exit 1
fi

if ! curl -fsS http://127.0.0.1:5173/ >/dev/null 2>&1; then
    echo "Ошибка запуска Frontend. Смотри frontend.log"
    exit 1
fi

IP=$(ipconfig getifaddr en0 2>/dev/null)

if [ -z "$IP" ]; then
    IP=$(ipconfig getifaddr en1 2>/dev/null)
fi

echo ""
echo "=================================="
echo " RANDOM WINNER ГОТОВ К РАБОТЕ!"
echo "=================================="
echo "На MacBook: http://localhost:5173"

if [ -n "$IP" ]; then
    echo "На других устройствах: http://$IP:5173"
else
    echo "Не удалось определить IP-адрес Wi-Fi."
fi

echo ""
echo "Не закрывай это окно, пока пользуешься приложением."
echo "Для остановки нажми Control + C."

open http://localhost:5173

wait
