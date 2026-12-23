"""IM 渠道 webhook 入站消息适配 —— FR-07-02/03/04。

统一解析企业微信 / 钉钉 / Slack 的文本消息 payload 为 ChannelMessage，
再复用 ChatService 的问答链路。
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

SUPPORTED_CHANNELS = frozenset({"wecom", "dingtalk", "slack"})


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


__all__ = ["SUPPORTED_CHANNELS", "ChannelMessage", "parse_channel_payload"]
