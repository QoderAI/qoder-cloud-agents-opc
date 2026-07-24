"""异步通知（调研 #11）：任务需要你时推送到外部渠道（Slack/钉钉/通用 webhook）。"""
from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from typing import Optional

log = logging.getLogger("operra.notify")


def notify_action_required(
    *,
    task_id: str,
    title: str,
    question: str,
    app_url: str = "",
) -> bool:
    """NEEDS_INPUT 时尽力 POST 到 OPERRA_NOTIFY_WEBHOOK；失败不阻断主流程。"""
    url = (os.environ.get("OPERRA_NOTIFY_WEBHOOK") or "").strip()
    if not url:
        return False
    link = ""
    if app_url:
        link = app_url.rstrip("/") + f"/#/t/{task_id}"
    payload = {
        "event": "task.action_required",
        "task_id": task_id,
        "title": title,
        "question": question,
        "app_url": link,
        "hint": "在 Operra 任务页回复「可以」批准，或说明你的决定",
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except urllib.error.URLError as e:
        log.warning("notify webhook failed task=%s: %s", task_id, e)
        return False
    except Exception as e:  # noqa: BLE001
        log.warning("notify webhook error task=%s: %s", task_id, e)
        return False
