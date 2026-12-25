"""仅限本地演示的身份头注入反向代理（stdlib only）。

用法：
    python scripts/demo_identity_proxy.py --backend http://127.0.0.1:18090 --port 18091

默认仅绑定 127.0.0.1；局域网演示可显式加 `--allow-lan`（绑定 0.0.0.0），
此时局域网内任何人都以固定演示身份访问，**绝不能用于生产或不可信网络**。

从环境变量读取演示身份（KB_DEMO_PRINCIPAL / KB_DEMO_ROLES /
KB_DEMO_TENANT / KB_DEMO_CHANNEL），并先剥离客户端自带的身份头再注入。
生产必须由真实网关/IdP 校验身份后注入可信头。
"""

from __future__ import annotations

import argparse
import http.client
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

_IDENTITY_HEADERS = {
    "x-principal-id",
    "x-roles",
    "x-tenant-id",
    "x-channel",
    "x-actor-type",
}
_HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


class DemoIdentityProxyHandler(BaseHTTPRequestHandler):
    backend = "http://127.0.0.1:18090"
    env: dict[str, str] = {}

    def _proxy(self) -> None:
        parsed = urlsplit(self.backend)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        length = int(self.headers.get("content-length", "0") or "0")
        body = self.rfile.read(length) if length else None

        headers: dict[str, str] = {}
        for key, value in self.headers.items():
            lower = key.lower()
            if lower in _HOP_BY_HOP or lower in _IDENTITY_HEADERS:
                continue
            headers[key] = value
        headers.update(
            {
                "x-principal-id": self.env.get("KB_DEMO_PRINCIPAL", "alice"),
                "x-roles": self.env.get("KB_DEMO_ROLES", "system_admin"),
                "x-tenant-id": self.env.get("KB_DEMO_TENANT", "default"),
                "x-channel": self.env.get("KB_DEMO_CHANNEL", "web"),
            }
        )
        if body is not None:
            headers["Content-Length"] = str(len(body))

        conn_cls = (
            http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        )
        conn = conn_cls(host, port, timeout=120)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            response = conn.getresponse()
            self.send_response(response.status, response.reason)
            content_type = response.getheader("content-type", "")
            for key, value in response.getheaders():
                if key.lower() in _HOP_BY_HOP or key.lower() == "content-length":
                    continue
                self.send_header(key, value)
            if content_type.startswith("text/event-stream"):
                self.end_headers()
                while True:
                    chunk = response.readline()
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
                return
            data = response.read()
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        finally:
            conn.close()

    do_GET = _proxy
    do_POST = _proxy
    do_PUT = _proxy
    do_DELETE = _proxy
    do_PATCH = _proxy
    do_HEAD = _proxy
    do_OPTIONS = _proxy

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        sys.stderr.write("[demo-proxy] " + (format % args) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="本地演示身份代理")
    parser.add_argument("--backend", default="http://127.0.0.1:18090")
    parser.add_argument("--host", default=None, help="默认 127.0.0.1；--allow-lan 时默认 0.0.0.0")
    parser.add_argument("--port", type=int, default=18091)
    parser.add_argument(
        "--allow-lan",
        action="store_true",
        help="显式允许绑定非回环地址（局域网演示；任何局域网用户共享演示身份，禁止生产）",
    )
    args = parser.parse_args(argv)
    host = args.host or ("0.0.0.0" if args.allow_lan else "127.0.0.1")  # noqa: S104
    if host not in {"127.0.0.1", "localhost", "::1"} and not args.allow_lan:
        parser.error("demo 代理默认只允许绑定回环地址；局域网演示请显式加 --allow-lan")
    DemoIdentityProxyHandler.backend = args.backend.rstrip("/")
    DemoIdentityProxyHandler.env = dict(os.environ)
    scope_note = (
        "局域网暴露模式（--allow-lan）：任何能访问该端口的人都共享演示身份，禁止用于生产/不可信网络。"
        if host not in {"127.0.0.1", "localhost", "::1"}
        else "仅限 127.0.0.1 本地演示，禁止用于生产。"
    )
    print(
        f"WARNING: {scope_note}\n"
        f"http://{host}:{args.port} -> {args.backend} "
        f"(principal={os.environ.get('KB_DEMO_PRINCIPAL', 'alice')}, "
        f"roles={os.environ.get('KB_DEMO_ROLES', 'system_admin')}, "
        f"tenant={os.environ.get('KB_DEMO_TENANT', 'default')})"
    )
    server = ThreadingHTTPServer((host, args.port), DemoIdentityProxyHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
