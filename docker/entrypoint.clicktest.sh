#!/bin/bash
set -e

export DISPLAY=:${DISPLAY_NUM}

# Start Xvfb (virtual display)
echo "Starting Xvfb on display :${DISPLAY_NUM}..."
Xvfb \
    :${DISPLAY_NUM} \
    -ac \
    -screen 0 ${WIDTH}x${HEIGHT}x24 \
    -retro \
    -dpi 96 \
    -nolisten tcp \
    -nolisten unix &

sleep 2

# Start window manager
echo "Starting window manager..."
DISPLAY=:${DISPLAY_NUM} fluxbox &

# Start VNC server
echo "Starting VNC server on port $((5900 + DISPLAY_NUM))..."
DISPLAY=:${DISPLAY_NUM} x11vnc \
    -display :${DISPLAY_NUM} \
    -listen 127.0.0.1 \
    -rfbport $((5900 + DISPLAY_NUM)) \
    -forever \
    -shared \
    -wait 50 \
    -nopw &

# Start websockify proxy
NOVNC_PORT=$((6080 + DISPLAY_NUM))
echo "Starting websockify on port ${NOVNC_PORT}..."
python -m websockify \
    0.0.0.0:${NOVNC_PORT} \
    127.0.0.1:$((5900 + DISPLAY_NUM)) &

sleep 2

# Start HTTP server (for noVNC frontend)
echo "Starting HTTP server for noVNC..."
cd $HOME
python -m http.server 8080 > /tmp/server_logs.txt 2>&1 &

# ===== Start ClickTest Backend =====
echo "Starting ClickTest FastAPI backend..."
cd $HOME/backend
export PYTHONPATH="$HOME:$PYTHONPATH"

python -m uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --log-level info > /tmp/backend.log 2>&1 &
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

if ! curl -s http://localhost:8000/health > /dev/null 2>&1; then
    echo "❌ Backend failed to start"
    cat /tmp/backend.log
    exit 1
fi

echo ""
echo "✨ ClickTest is ready!"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo "📊 API:          http://localhost:8000"
echo "📚 API Docs:     http://localhost:8000/docs"
echo "🖥️  Desktop View: http://localhost:8080"
echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
echo ""

# Keep container running
tail -f /dev/null
