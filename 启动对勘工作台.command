#!/bin/bash
# macOS 双击启动「古籍对勘工作台」：进入脚本所在目录，用 Python 3 启动并打开浏览器。
cd "$(dirname "$0")" || exit 1

PY="python3"
if [ -x /opt/homebrew/bin/python3 ]; then
  PY="/opt/homebrew/bin/python3"
elif [ -x /usr/local/bin/python3 ]; then
  PY="/usr/local/bin/python3"
fi

echo "使用 $PY 启动古籍对勘工作台……"
exec "$PY" app.py --open
