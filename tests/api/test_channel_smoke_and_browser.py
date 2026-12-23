"""FR-07 渠道真实传输/冒烟工具与门户浏览器 E2E。"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from kb.api.channel_outbound import (
    ChannelOutboundError,
    UrllibOutboundTransport,
)
from kb.api.portal_ui import PORTAL_HTML
from kb.api.sidebar_ui import SIDEBAR_HTML
from kb.channel_smoke import main, readiness


class _Handler(BaseHTTPRequestHandler):
    received: list[dict] = []
    respond: dict = {"errcode": 0}

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.__class__.received.append({"path": self.path, "body": body})
        raw = json.dumps(self.__class__.respond).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # noqa: ANN002
        del args


def test_urllib_outbound_transport_posts_json_and_handles_platform_error():
    _Handler.received = []
    _Handler.respond = {"errcode": 0}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        transport = UrllibOutboundTransport(timeout=2.0)
        transport.post_json(
            f"http://127.0.0.1:{port}/hook",
            {"msgtype": "text", "text": {"content": "hi"}},
            {"content-type": "application/json"},
        )
        assert _Handler.received[-1]["path"] == "/hook"
        assert _Handler.received[-1]["body"]["text"]["content"] == "hi"

        _Handler.respond = {"errcode": 93000, "errmsg": "bad"}
        with pytest.raises(ChannelOutboundError):
            transport.post_json(
                f"http://127.0.0.1:{port}/hook", {"x": 1}, {}
            )
    finally:
        server.shutdown()
        server.server_close()


def test_channel_smoke_readiness_and_send(capsys):
    assert readiness("wecom", {})["ready_for_send"] is False
    assert readiness("slack", {"KB_SLACK_BOT_TOKEN": "t"})["ready_for_send"] is True

    assert main(["--channel", "wecom"], environ={}) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ready_for_send"] is False
    assert main(["--channel", "wecom", "--send"], environ={}) == 2

    class _Sender:
        def __init__(self) -> None:
            self.sent: list[tuple[str, str]] = []

        def send(self, principal_id: str, text: str) -> None:
            self.sent.append((principal_id, text))

    sender = _Sender()
    code = main(
        ["--channel", "wecom", "--send", "--principal", "u1", "--text", "hi"],
        environ={"KB_WECOM_WEBHOOK_URL": "http://unused"},
        senders={"wecom": sender},
    )
    assert code == 0
    assert sender.sent == [("u1", "hi")]


class _PortalHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", "0"))
        self.rfile.read(length)
        payload = {
            "session_id": "s_e2e",
            "query_id": "q_e2e",
            "answer_id": "ans_click",
            "text": "E2E回答正文",
            "refused": False,
            "citations": [
                {"doc_id": "doc_e2e", "chunk_id": "c_e2e", "section_path": "第一节"}
            ],
        }
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path in {"/", "/sidebar"}:
            body = (PORTAL_HTML if self.path == "/" else SIDEBAR_HTML).encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/v1/history"):
            payload = {
                "history": [
                    {
                        "query_id": "qry_e2e",
                        "raw_text": "E2E历史问题",
                        "answer_id": "ans_e2e",
                        "answer_text": "E2E历史答案",
                        "refused": False,
                    }
                ]
            }
        elif self.path.startswith("/v1/favorites"):
            payload = {
                "favorites": [
                    {
                        "answer_id": "ans_fav",
                        "answer_text": "E2E收藏答案",
                        "query_id": "qry_e2e",
                    }
                ]
            }
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # noqa: ANN002
        del args


def _chromium_binary() -> str | None:
    env = os.environ.get("KB_CHROMIUM")
    if env and Path(env).exists():
        return env
    root = Path.home() / ".cache" / "ms-playwright"
    matches = sorted(root.glob("chromium-*/chrome-linux*/chrome"))
    return str(matches[-1]) if matches else None


@pytest.mark.integration
def test_portal_browser_e2e_loads_server_history_and_favorites():
    binary = _chromium_binary()
    if binary is None:
        pytest.skip("未找到本地 Chromium，跳过浏览器 E2E")
    server = ThreadingHTTPServer(("127.0.0.1", 0), _PortalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        result = subprocess.run(
            [
                binary,
                "--headless=new",
                "--no-sandbox",
                "--disable-gpu",
                "--disable-dev-shm-usage",
                "--virtual-time-budget=3000",
                "--dump-dom",
                f"http://127.0.0.1:{port}/",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
    assert result.returncode == 0, result.stderr
    assert "E2E历史问题" in result.stdout
    assert "E2E收藏答案" in result.stdout


_NODE_CDP = r"""
const ws = new WebSocket(process.argv[1]);
let nextId = 0;
const pending = new Map();
function send(method, params) {
  return new Promise((resolve) => {
    const id = ++nextId;
    pending.set(id, resolve);
    ws.send(JSON.stringify({id, method, params: params || {}}));
  });
}
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.id && pending.has(msg.id)) {
    pending.get(msg.id)(msg);
    pending.delete(msg.id);
  }
};
async function waitFor(expression, attempts) {
  for (let i = 0; i < attempts; i++) {
    const res = await send("Runtime.evaluate", {
      expression, returnByValue: true,
    });
    if (res.result && res.result.result && res.result.result.value) {
      return res.result.result.value;
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  return "";
}
ws.onopen = async () => {
  try {
    await send("Runtime.enable");
    await waitFor("!!document.getElementById('question')", 100);
    await send("Runtime.evaluate", {
      expression:
        "document.getElementById('question').value='E2E点击问题';" +
        "document.getElementById('ask').click();",
    });
    const text = await waitFor(
      "document.getElementById('answers').textContent", 100
    );
    console.log(text || "");
  } catch (err) {
    console.error(String(err));
    process.exitCode = 1;
  }
  process.exit(process.exitCode || 0);
};
"""


def _free_port() -> int:
    import socket

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def _browser_click_check(url: str) -> str:
    binary = _chromium_binary()
    if binary is None:
        pytest.skip("未找到本地 Chromium")
    import shutil
    import tempfile
    import time
    import urllib.request

    debug_port = _free_port()
    profile = tempfile.mkdtemp(prefix="kb-e2e-")
    proc = subprocess.Popen(
        [
            binary,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            f"--remote-debugging-port={debug_port}",
            f"--user-data-dir={profile}",
            url,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{debug_port}/json", timeout=1
                ) as response:
                    targets = json.loads(response.read())
                pages = [t for t in targets if t.get("type") == "page"]
                if pages:
                    ws_url = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.1)
        if ws_url is None:
            pytest.skip("Chromium remote debugging 未就绪")
        result = subprocess.run(
            ["node", "-e", _NODE_CDP, ws_url],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(profile, ignore_errors=True)


@pytest.mark.integration
def test_portal_and_sidebar_browser_ask_click_interaction():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _PortalHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        for path in ("/", "/sidebar"):
            output = _browser_click_check(f"http://127.0.0.1:{port}{path}")
            assert "E2E回答正文" in output
            assert "doc_e2e" in output
    finally:
        server.shutdown()
        server.server_close()
