"""Minimal ClickUp chat client shared by the digest and the Friday puzzle.

Both post to the same channel through the ClickUp API v3 and both thread a
follow-up reply under their message, so the HTTP plumbing lives here once.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import httpx

API_BASE = "https://api.clickup.com/api/v3/workspaces"


@dataclass
class ChatTarget:
    token: str
    workspace_id: str
    channel_id: str

    @property
    def base(self) -> str:
        return f"{API_BASE}/{self.workspace_id}/chat"


def target_from_env() -> ChatTarget | None:
    """Read the channel to post to from the environment, or None if unset."""
    token = os.environ.get("CLICKUP_API_TOKEN")
    workspace_id = os.environ.get("CLICKUP_WORKSPACE_ID")
    channel_id = os.environ.get("CLICKUP_CHANNEL_ID")
    if not all([token, workspace_id, channel_id]):
        print(
            "ClickUp delivery not fully configured "
            "(need CLICKUP_API_TOKEN, CLICKUP_WORKSPACE_ID, CLICKUP_CHANNEL_ID) "
            "- skipping."
        )
        return None
    return ChatTarget(token, workspace_id, channel_id)


def _post(url: str, content: str, token: str, label: str) -> dict | None:
    """POST a markdown message with retries; the response body on success.

    ClickUp occasionally returns transient 5xx errors, so retry a few times
    before giving up. A 4xx means the payload itself is wrong: stop at once.
    """
    payload = {"type": "message", "content": content, "content_format": "text/md"}
    attempts = 3
    for attempt in range(1, attempts + 1):
        response = httpx.post(
            url,
            headers={"Authorization": token, "Content-Type": "application/json"},
            json=payload,
            timeout=30,
        )
        print(
            f"ClickUp {label} response (attempt {attempt}/{attempts}): "
            f"{response.status_code} {response.text[:300]}"
        )
        if response.is_success:
            try:
                body = response.json()
            except ValueError:
                return {}
            return body if isinstance(body, dict) else {}
        if response.status_code < 500:
            break
        if attempt < attempts:
            time.sleep(10 * attempt)
    return None


def message_id(body: dict) -> str | None:
    """Pull the created message id out of a ClickUp response body."""
    for candidate in (body, body.get("data") if isinstance(body, dict) else None):
        if isinstance(candidate, dict) and candidate.get("id"):
            return str(candidate["id"])
    return None


def send_message(target: ChatTarget, content: str, label: str = "message") -> dict | None:
    return _post(
        f"{target.base}/channels/{target.channel_id}/messages",
        content,
        target.token,
        label,
    )


def send_reply(
    target: ChatTarget, parent_id: str, content: str, label: str = "reply"
) -> dict | None:
    return _post(
        f"{target.base}/messages/{parent_id}/replies", content, target.token, label
    )
