"""IM 渠道凭据联调冒烟工具 —— FR-07-02/03/04。

用法（配置真实环境变量后）：
    python -m kb.channel_smoke --channel wecom --principal u1 --text "联调测试"
    # 加 --send 才会实际调用平台回推接口；不加仅展示凭据就绪状态。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence

from kb.api.channel_outbound import ChannelSender, build_channel_senders_from_env

_ENV_KEYS = {
    "wecom": ("KB_WECOM_WEBHOOK_URL", "KB_WECOM_TOKEN"),
    "dingtalk": ("KB_DINGTALK_WEBHOOK_URL", "KB_DINGTALK_SECRET"),
    "slack": ("KB_SLACK_BOT_TOKEN", "KB_SLACK_SIGNING_SECRET"),
}


def readiness(channel: str, environ: Mapping[str, str] | None = None) -> dict[str, object]:
    env = os.environ if environ is None else environ
    keys = _ENV_KEYS[channel]
    result: dict[str, object] = {"channel": channel}
    for key in keys:
        result[key] = bool(env.get(key, "").strip())
    result["ready_for_send"] = (
        bool(env.get(keys[0], "").strip())
    )
    return result


def main(
    argv: Sequence[str] | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    senders: Mapping[str, ChannelSender] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="IM 渠道凭据联调冒烟")
    parser.add_argument("--channel", choices=sorted(_ENV_KEYS), required=True)
    parser.add_argument("--principal", default="smoke_user")
    parser.add_argument("--text", default="渠道回推联调测试")
    parser.add_argument("--send", action="store_true", help="实际发送回推消息")
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    status = readiness(args.channel, env)
    if not args.send:
        print(json.dumps(status, ensure_ascii=False, sort_keys=True))
        return 0
    if not status["ready_for_send"]:
        print(json.dumps({**status, "error": "missing_credentials"}, ensure_ascii=False))
        return 2
    resolved = dict(senders) if senders is not None else build_channel_senders_from_env(env)
    sender = resolved.get(args.channel)
    if sender is None:
        print(json.dumps({**status, "error": "sender_unavailable"}, ensure_ascii=False))
        return 2
    try:
        sender.send(args.principal, args.text)
    except Exception as exc:  # noqa: BLE001 - CLI 返回非零并展示错误
        print(
            json.dumps(
                {**status, "sent": False, "error": f"{type(exc).__name__}: {exc}"},
                ensure_ascii=False,
            )
        )
        return 1
    print(json.dumps({**status, "sent": True}, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
