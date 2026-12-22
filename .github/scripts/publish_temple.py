"""Manual delivery to Temple Rus; no posts on the permissions path."""
import base64
import html
from urllib.parse import urlsplit
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post, deliver_outbox

CHANNEL = "@horomrusi"
INPUT = Path("temple-outbox.json")
BRANCH = re.compile(r"temple-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def plan_rich(post):
    if set(post) - {"text", "photo_url", "photo_caption", "format"}:
        raise ValueError("Unexpected rich post fields.")
    text = post.get("text")
    photo = post.get("photo_url")
    credit = post.get("photo_caption", "")
    if not isinstance(text, str) or not text.strip() or len(text.encode("utf-16-le")) // 2 > 4096:
        raise ValueError("Rich post text must contain 1–4096 UTF-16 units (local editorial limit).")
    if not isinstance(credit, str) or len(credit.encode("utf-16-le")) // 2 > 1024:
        raise ValueError("Invalid photo credit.")
    if not isinstance(photo, str) or any(c.isspace() for c in photo):
        raise ValueError("Rich illustrated post requires a direct HTTPS image URL.")
    parsed = urlsplit(photo)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Rich post image must use HTTPS without credentials.")
    image = '<img src="' + html.escape(photo, quote=True) + '"/>'
    if credit:
        image = '<figure>' + image + '<figcaption>' + html.escape(credit) + '</figcaption></figure>'
    return [("sendRichMessage", {"rich_message": {"markdown": image + "\n\n" + text.strip()}})]


def plan_one(post):
    if post.get("format") == "rich":
        return plan_rich(post)
    return plan_post(post, allow_split=False)


def plan(data):
    posts = data if isinstance(data, list) else [data]
    if not posts or len(posts) > 30 or any(not isinstance(p, dict) for p in posts):
        raise ValueError("Expected 1–30 Temple Rus post objects.")
    if len({p.get("text", "") for p in posts if isinstance(p.get("text"), str)}) != len(posts):
        raise ValueError("Invalid or duplicate post text.")
    return [op for p in posts for op in plan_one(p)]




def publish():
    deliver_outbox(
        channel=CHANNEL, label="Temple Rus", receipts="temple-receipts",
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
    rich = plan({"text": "**Title**\n\n" + "x"*1500, "photo_url": photo, "format": "rich"})
    assert len(rich) == 1 and rich[0][0] == "sendRichMessage"
    assert '<img src="https://example.org/photo.jpg"/>' in rich[0][1]["rich_message"]["markdown"]
    assert "**Title**" in rich[0][1]["rich_message"]["markdown"]
    for bad in [{"text": "a", "format": "rich"}, {"text": "a", "format": "rich", "photo_url": "http://example.org/photo.jpg"}]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid rich input accepted.")
    print("Temple Rus format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
