"""Manual delivery to Direct democracy; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post, deliver_outbox

CHANNEL = "@pramayademokratia"
INPUT = Path("democracy-outbox.json")
BRANCH = re.compile(r"democracy-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def plan(data):
    posts = data if isinstance(data, list) else [data]
    if not posts or len(posts) > 30 or any(not isinstance(p, dict) for p in posts):
        raise ValueError("Expected 1–30 Direct democracy post objects.")
    if len({p.get("text", "") for p in posts if isinstance(p.get("text"), str)}) != len(posts):
        raise ValueError("Invalid or duplicate post text.")
    return [op for p in posts for op in plan_post(p, allow_split=False)]




def publish():
    deliver_outbox(
        channel=CHANNEL, label="Direct democracy", receipts="democracy-receipts",
        branch_pattern=BRANCH.pattern, input_path=INPUT, plan=plan,
        verify=lambda: check_permissions(CHANNEL),
    )


def selftest():
    photo = "https://example.org/photo.jpg"
    assert plan({"text": "test"})[0][0] == "sendMessage"
    assert plan({"text": "test", "photo_url": photo, "photo_caption": "credit"})[0][1]["caption"] == "test\n\ncredit"
    assert plan({"text": "x"*1024, "photo_url": photo})[0][0] == "sendPhoto"
    for bad in [{"text": "x"*1025, "photo_url": photo}, {"text": "𐀀"*513, "photo_url": photo}, {"text": ""}, {"text": "a"*4097}, {"text": "a", "photo_url": "http://example.org/a"}, {"text": "a", "photo_caption": "credit"}]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid input accepted.")
    assert [m for m, _ in plan([{"text": "first"}, {"text": "second", "photo_url": photo}])] == ["sendMessage", "sendPhoto"]
    for bad in [[], [{"text": "same"}, {"text": "same"}]]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid batch accepted.")
    print("Direct democracy format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
