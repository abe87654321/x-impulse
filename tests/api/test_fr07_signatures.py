"""FR-07 渠道 webhook 签名校验。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time

import pytest

from kb.api.app import create_app
from kb.api.channels import ChannelSignatureError, verify_channel_signature
from kb.api.chat_service import ChatResult
from kb.generation.citations import Answer


async def _call(app, body=b"", headers=None, query=b""):
    sent: list[dict] = []
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/v1/channels/slack/webhook",
        "query_string": query,
        "headers": [
            (k.encode("latin-1"), v.encode("latin-1"))
            for k, v in (headers or {}).items()
        ],
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    status = sent[0]["status"]
    raw = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return status, json.loads(raw)


class _Chat:
    async def ask(self, ctx, tenant_id, question, *, session_id=None, channel="api", history=()):
        del ctx, tenant_id, question, session_id, channel, history
        return ChatResult(
            session_id="s", query_id="q", answer_id="a",
            answer=Answer(text="回答", sentences=(), citations=(), refused=False,
                          refusal_reason=None),
        )

    async def ask_stream(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN201
        del args, kwargs
        if False:
            yield None


def test_verify_wecom_dingtalk_slack_signatures():
    # wecom
    token, ts, nonce = "tok", "1700000000", "abc"
    sig = hashlib.sha1("".join(sorted([token, ts, nonce])).encode()).hexdigest()
    verify_channel_signature(
        "wecom",
        headers={},
        query={"msg_signature": [sig], "timestamp": [ts], "nonce": [nonce]},
        raw_body=b"{}",
        environ={"KB_WECOM_TOKEN": token},
    )
    with pytest.raises(ChannelSignatureError):
        verify_channel_signature(
            "wecom",
            headers={},
            query={"msg_signature": ["bad"], "timestamp": [ts], "nonce": [nonce]},
            raw_body=b"{}",
            environ={"KB_WECOM_TOKEN": token},
        )

    # dingtalk
    secret = "sec"
    ts = "1700000000"
    sign = base64.b64encode(
        hmac.new(secret.encode(), f"{ts}\n{secret}".encode(), hashlib.sha256).digest()
    ).decode()
    verify_channel_signature(
        "dingtalk", headers={"timestamp": ts, "sign": sign}, query={}, raw_body=b"{}",
        environ={"KB_DINGTALK_SECRET": secret},
    )
    with pytest.raises(ChannelSignatureError):
        verify_channel_signature(
            "dingtalk", headers={"timestamp": ts, "sign": "bad"}, query={},
            raw_body=b"{}", environ={"KB_DINGTALK_SECRET": secret},
        )

    # slack
    secret = "slack-secret"
    ts = str(int(time.time()))
    body = b'{"event":{"user":"U1","text":"hi"}}'
    base = f"v0:{ts}:{body.decode()}"
    sig = "v0=" + hmac.new(secret.encode(), base.encode(), hashlib.sha256).hexdigest()
    verify_channel_signature(
        "slack",
        headers={"x-slack-request-timestamp": ts, "x-slack-signature": sig},
        query={}, raw_body=body, environ={"KB_SLACK_SIGNING_SECRET": secret},
    )
    with pytest.raises(ChannelSignatureError):
        verify_channel_signature(
            "slack",
            headers={"x-slack-request-timestamp": ts, "x-slack-signature": "v0=bad"},
            query={}, raw_body=body, environ={"KB_SLACK_SIGNING_SECRET": secret},
        )


async def test_webhook_rejects_bad_signature_when_secret_configured():
    app = create_app(  # type: ignore[arg-type]
        _Chat(),
        channel_signature_env={"KB_SLACK_SIGNING_SECRET": "slack-secret"},
    )
    body = json.dumps({"event": {"user": "U1", "text": "hi"}}).encode()
    status, payload = await _call(
        app, body=body,
        headers={"x-tenant-id": "t1", "x-slack-request-timestamp": "1",
                 "x-slack-signature": "v0=bad"},
    )
    assert status == 401
    assert payload["error"] == "invalid_signature"

    ts = str(int(time.time()))
    sig = "v0=" + hmac.new(
        b"slack-secret", f"v0:{ts}:{body.decode()}".encode(), hashlib.sha256
    ).hexdigest()
    status, payload = await _call(
        app, body=body,
        headers={"x-tenant-id": "t1", "x-slack-request-timestamp": ts,
                 "x-slack-signature": sig},
    )
    assert status == 200
    assert payload["answer_id"] == "a"
