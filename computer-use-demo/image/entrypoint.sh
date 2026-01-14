#!/bin/bash
set -e

./start_all.sh
./novnc_startup.sh

python http_server.py > /tmp/server_logs.txt 2>&1 &

# Start FastAPI backend server
cd $HOME/backend
export PYTHONPATH="$HOME:$PYTHONPATH"
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 > /tmp/backend.log 2>&1 &
BACKEND_PID=$!

echo "Waiting for backend to be ready..."
for i in {1..60}; do
    if curl -s http://localhost:8000/health > /dev/null 2>&1; then
        echo "[OK] Backend is ready!"
        break
    fi
    echo "Attempt $i/60 - waiting for backend..."
    sleep 1
done

echo "[OK] Computer Use Backend is ready!"
echo "[OK] API: http://localhost:8000"
echo "[OK] Docs: http://localhost:8000/docs"
echo "[OK] VNC: http://localhost:6080/vnc.html"

# Keep the container running
tail -f /dev/null
