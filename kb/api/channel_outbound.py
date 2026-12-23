"""IM 渠道主动回推 —— FR-07-02/03/04（企业微信/钉钉/Slack）。"""

from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Mapping
from typing import Protocol


class ChannelOutboundError(RuntimeError):
    """渠道主动回推失败。"""


class OutboundTransport(Protocol):
    def post_json(self, url: str, payload: dict[str, object], headers: dict[str, str]) -> None: ...


class ChannelSender(Protocol):
    def send(self, principal_id: str, text: str) -> None: ...


class UrllibOutboundTransport:
    def __init__(self, *, timeout: float = 3.0) -> None:
        self._timeout = timeout

    def post_json(
        self, url: str, payload: dict[str, object], headers: dict[str, str]
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(  # noqa: S310 - URL 来自部署环境配置
            url, data=body, method="POST",
            headers={"content-type": "application/json", **headers},
        )
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:  # noqa: S310
                raw = response.read().decode("utf-8")
        except OSError as exc:
            raise ChannelOutboundError(f"渠道回推失败：{exc}") from exc
        if raw:
            try:
                data = json.loads(raw)
            except ValueError:
                data = None
            if isinstance(data, dict):
                errcode = data.get("errcode", data.get("ok"))
                if errcode not in (None, 0, True):
                    raise ChannelOutboundError(f"渠道返回错误：{data}")


class WeComSender:
    def __init__(self, transport: OutboundTransport, *, webhook_url: str) -> None:
        self._transport = transport
        self._url = webhook_url

    def send(self, principal_id: str, text: str) -> None:
        del principal_id
        self._transport.post_json(
            self._url,
            {"msgtype": "text", "text": {"content": text}},
            {"content-type": "application/json"},
        )


class DingTalkSender:
    def __init__(self, transport: OutboundTransport, *, webhook_url: str) -> None:
        self._transport = transport
        self._url = webhook_url

    def send(self, principal_id: str, text: str) -> None:
        del principal_id
        self._transport.post_json(
            self._url,
            {"msgtype": "text", "text": {"content": text}},
            {"content-type": "application/json"},
        )


class SlackSender:
    def __init__(
        self,
        transport: OutboundTransport,
        *,
        token: str,
        base_url: str = "https://slack.com/api",
    ) -> None:
        self._transport = transport
        self._token = token
        self._base = base_url.rstrip("/")

    def send(self, principal_id: str, text: str) -> None:
        self._transport.post_json(
            f"{self._base}/chat.postMessage",
            {"channel": principal_id, "text": text},
            {
                "content-type": "application/json",
                "Authorization": f"Bearer {self._token}",
            },
        )


def build_channel_senders_from_env(
    environ: Mapping[str, str] | None = None,
    *,
    transport: OutboundTransport | None = None,
) -> dict[str, ChannelSender]:
    env = os.environ if environ is None else environ
    sender_transport: OutboundTransport = transport or UrllibOutboundTransport()
    senders: dict[str, ChannelSender] = {}
    wecom_url = env.get("KB_WECOM_WEBHOOK_URL", "").strip()
    if wecom_url:
        senders["wecom"] = WeComSender(sender_transport, webhook_url=wecom_url)
    ding_url = env.get("KB_DINGTALK_WEBHOOK_URL", "").strip()
    if ding_url:
        senders["dingtalk"] = DingTalkSender(sender_transport, webhook_url=ding_url)
    slack_token = env.get("KB_SLACK_BOT_TOKEN", "").strip()
    if slack_token:
        senders["slack"] = SlackSender(
            sender_transport,
            token=slack_token,
            base_url=env.get("KB_SLACK_API_BASE", "https://slack.com/api"),
        )
    return senders


__all__ = [
    "ChannelOutboundError",
    "ChannelSender",
    "DingTalkSender",
    "OutboundTransport",
    "SlackSender",
    "UrllibOutboundTransport",
    "WeComSender",
    "build_channel_senders_from_env",
]
