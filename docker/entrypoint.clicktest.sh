#!/bin/bash
set -e

# Web UI: serve only the frontend directory, never $HOME
# (started before the backend scrubs its environment, so the keys are dropped here)
env -u ANTHROPIC_API_KEY -u API_ACCESS_KEY python -m http.server 8080 --directory "$HOME/frontend" > /tmp/frontend.log 2>&1 &

echo "ClickTest: UI http://localhost:8080 | API docs http://localhost:8000/docs | desktops appear per session (http://localhost:6080)"

# PYTHONPATH lets the backend import the vendored computer_use_demo package
cd "$HOME/backend"
export PYTHONPATH="$HOME:$PYTHONPATH"
exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --log-level info
