#!/bin/bash
# 通用启动脚本（Linux / macOS）：./run.sh [--port 8800] [--open]
cd "$(dirname "$0")" || exit 1
PY="${PYTHON:-python3}"
exec "$PY" app.py "$@"
