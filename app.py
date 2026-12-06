#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""古籍对勘工作台 —— Python 标准库后端（零第三方依赖）。

运行：
    python3 app.py [--host 127.0.0.1] [--port 8765] [--open]
然后浏览器打开 http://127.0.0.1:8765

API：
    GET  /api/sample     虚构样例五本录文
    POST /api/collate    {versions:[{id,name,text}], base_id} -> 对齐结果
    POST /api/generate   {versions, base_id, decisions, options} -> 校勘记/校定正文
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from collation import engine, notes, sample  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(ROOT, "web")

STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}


class CollationHandler(BaseHTTPRequestHandler):
    server_version = "DuiKan/1.0"

    def log_message(self, fmt: str, *args) -> None:  # 精简日志
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    # -- helpers ---------------------------------------------------------
    def _send_json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_static(self, filename: str, ctype: str) -> None:
        path = os.path.normpath(os.path.join(WEB_DIR, filename))
        if not path.startswith(WEB_DIR + os.sep) or not os.path.isfile(path):
            self._send_json({"error": "not found"}, 404)
            return
        with open(path, "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0) or 0)
        raw = self.rfile.read(length) if length > 0 else b""
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise ValueError(f"请求体不是合法 JSON：{e}") from e
        if not isinstance(data, dict):
            raise ValueError("请求体必须是 JSON 对象")
        return data

    @staticmethod
    def _validate_versions(data: dict) -> list[dict]:
        versions = data.get("versions")
        if not isinstance(versions, list) or len(versions) < 2:
            raise ValueError("至少需要两个版本（versions 数组）")
        cleaned = []
        seen_ids = set()
        for idx, v in enumerate(versions):
            if not isinstance(v, dict):
                raise ValueError(f"第 {idx + 1} 个版本格式错误")
            vid = str(v.get("id") or f"v{idx + 1}")
            if vid in seen_ids:
                vid = f"{vid}-{idx + 1}"
            seen_ids.add(vid)
            name = str(v.get("name") or f"版本{idx + 1}")
            text = str(v.get("text") or "")
            if not text.strip():
                raise ValueError(f"「{name}」的录文为空")
            cleaned.append({"id": vid, "label": str(v.get("label") or ""),
                             "name": name, "text": text})
        return cleaned

    # -- routing ---------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/sample":
            self._send_json({
                "title": sample.SAMPLE_TITLE,
                "author": sample.SAMPLE_AUTHOR,
                "base_id": sample.SAMPLE_BASE_ID,
                "versions": sample.SAMPLE_VERSIONS,
                "marker_help": "字后接〔缺笔〕表示该本此字避讳缺笔。",
            })
            return
        if path == "/favicon.ico":
            self._send_static("favicon.svg", "image/svg+xml")
            return
        if path in STATIC_FILES:
            filename, ctype = STATIC_FILES[path]
            self._send_static(filename, ctype)
            return
        self._send_json({"error": "not found", "path": path}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = urllib.parse.urlparse(self.path).path
        try:
            data = self._read_json()
            if path == "/api/collate":
                versions = self._validate_versions(data)
                base_id = data.get("base_id")
                result = engine.run_collation(versions, base_id)
                self._send_json(result)
                return
            if path == "/api/generate":
                versions = self._validate_versions(data)
                base_id = data.get("base_id")
                decisions = data.get("decisions") or {}
                if not isinstance(decisions, dict):
                    decisions = {}
                options = data.get("options") or {}
                if not isinstance(options, dict):
                    options = {}
                ctx = engine.prepare_context(versions, base_id)
                generated = notes.generate_record(ctx, decisions, options)
                self._send_json(generated)
                return
            self._send_json({"error": "not found", "path": path}, 404)
        except ValueError as e:
            self._send_json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 服务端兜底，把错误回给前端
            self._send_json({"error": f"服务器内部错误：{type(e).__name__}: {e}"}, 500)


def _bind_server(host: str, port: int) -> tuple[ThreadingHTTPServer, int]:
    """绑定端口；若被占用则向后寻找最多 30 个可用端口。"""
    last_err: OSError | None = None
    for candidate in range(port, port + 31):
        try:
            return ThreadingHTTPServer((host, candidate), CollationHandler), candidate
        except OSError as e:  # Address already in use
            last_err = e
            continue
    raise OSError(f"端口 {port}-{port + 30} 均不可用：{last_err}")


def main() -> None:
    ap = argparse.ArgumentParser(description="古籍对勘工作台")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    args = ap.parse_args()

    httpd, actual_port = _bind_server(args.host, args.port)
    url = f"http://{args.host}:{actual_port}/"
    print(f"古籍对勘工作台已启动：{url}")
    if actual_port != args.port:
        print(f"（默认端口 {args.port} 被占用，已自动改用 {actual_port}）")
    print("按 Ctrl+C 停止。")
    if args.open:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
