"""IM 渠道 webhook 入站消息适配 —— FR-07-02/03/04。

统一解析企业微信 / 钉钉 / Slack 的文本消息 payload 为 ChannelMessage，
再复用 ChatService 的问答链路。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass

SUPPORTED_CHANNELS = frozenset({"wecom", "dingtalk", "slack"})


class ChannelSignatureError(ValueError):
    """渠道 webhook 签名校验失败。"""


def verify_channel_signature(
    channel: str,
    *,
    headers: Mapping[str, str],
    query: Mapping[str, list[str]],
    raw_body: bytes,
    environ: Mapping[str, str] | None = None,
) -> None:
    """配置了密钥时校验平台签名；未配置密钥时不做校验（保持开发可用）。"""
    env = os.environ if environ is None else environ
    if channel == "wecom":
        token = env.get("KB_WECOM_TOKEN", "").strip()
        if not token:
            return
        sig = _first(query, "msg_signature") or headers.get("msg_signature") or ""
        timestamp = _first(query, "timestamp") or headers.get("timestamp") or ""
        nonce = _first(query, "nonce") or headers.get("nonce") or ""
        expected = hashlib.sha1(  # noqa: S324 - 企业微信协议固定使用 SHA1 签名
            "".join(sorted([token, timestamp, nonce])).encode("utf-8")
        ).hexdigest()
        if not hmac.compare_digest(sig, expected):
            raise ChannelSignatureError("企业微信签名校验失败")
        return
    if channel == "dingtalk":
        secret = env.get("KB_DINGTALK_SECRET", "").strip()
        if not secret:
            return
        timestamp = headers.get("timestamp") or _first(query, "timestamp") or ""
        sign = headers.get("sign") or _first(query, "sign") or ""
        expected = base64.b64encode(
            hmac.new(
                secret.encode(), f"{timestamp}\n{secret}".encode(), hashlib.sha256
            ).digest()
        ).decode()
        if not hmac.compare_digest(sign, expected):
            raise ChannelSignatureError("钉钉签名校验失败")
        return
    if channel == "slack":
        secret = env.get("KB_SLACK_SIGNING_SECRET", "").strip()
        if not secret:
            return
        timestamp = headers.get("x-slack-request-timestamp", "")
        signature = headers.get("x-slack-signature", "")
        try:
            ts_int = int(timestamp)
        except ValueError as exc:
            raise ChannelSignatureError("Slack 时间戳非法") from exc
        if abs(time.time() - ts_int) > 300:
            raise ChannelSignatureError("Slack 时间戳过期")
        base = f"v0:{timestamp}:{raw_body.decode('utf-8')}"
        expected = "v0=" + hmac.new(
            secret.encode(), base.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise ChannelSignatureError("Slack 签名校验失败")
        return
    raise ValueError(f"未知渠道：{channel}")


def _first(query: Mapping[str, list[str]], key: str) -> str | None:
    values = query.get(key)
    return values[0] if values else None


@dataclass(frozen=True)
class ChannelMessage:
    channel: str
    principal_id: str
    question: str


def parse_channel_payload(channel: str, payload: Mapping[str, object]) -> ChannelMessage:
    if channel not in SUPPORTED_CHANNELS:
        raise ValueError(f"未知渠道：{channel}")
    if channel == "wecom":
        principal = payload.get("FromUserName")
        question = payload.get("Content")
    elif channel == "dingtalk":
        principal = payload.get("senderStaffId") or payload.get("senderId")
        text = payload.get("text")
        question = text.get("content") if isinstance(text, Mapping) else None
    else:
        event = payload.get("event")
        source = event if isinstance(event, Mapping) else payload
        principal = source.get("user")
        question = source.get("text")
    if not isinstance(principal, str) or not principal.strip():
        raise ValueError("缺少渠道用户标识")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("缺少消息文本")
    return ChannelMessage(
        channel=channel,
        principal_id=principal.strip(),
        question=question.strip(),
    )


__all__ = [
    "SUPPORTED_CHANNELS",
    "ChannelMessage",
    "ChannelSignatureError",
    "parse_channel_payload",
    "verify_channel_signature",
]
