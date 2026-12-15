"""Manual delivery to Science News; no posts on the permissions path."""
import base64
import html
from urllib.parse import urlsplit
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post

CHANNEL = "@science_frontir_news"
INPUT = Path("science-outbox.json")
BRANCH = re.compile(r"science-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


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
        raise ValueError("Expected 1–30 Science News post objects.")
    if len({p.get("text", "") for p in posts if isinstance(p.get("text"), str)}) != len(posts):
        raise ValueError("Invalid or duplicate post text.")
    return [op for p in posts for op in plan_one(p)]


def save_receipt(path, state, sha=None):
    payload = {
        "branch": "main",
        "message": "Record Science News delivery status",
        "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii"),
    }
    if sha is not None:
        payload["sha"] = sha
    return github("PUT", path, payload)["content"]["sha"]


def publish():
    branch = os.environ["GITHUB_REF_NAME"]
    match = BRANCH.fullmatch(branch)
    if not match:
        raise SystemExit("Unexpected Science News outbox branch.")
    if not INPUT.is_file() or INPUT.is_symlink():
        raise SystemExit("Expected a regular science-outbox.json file.")
    operations = plan(json.loads(INPUT.read_text(encoding="utf-8")))
    commit = os.environ["GITHUB_SHA"]
    path = f"contents/.github/science-receipts/{match.group(1)}.json"
    existing = github("GET", f"{path}?ref=main", allow_missing=True)
    if existing is not None:
        state = json.loads(base64.b64decode(existing["content"]))
        if state.get("status") == "published":
            delete_outbox(branch, commit)
            return
        raise SystemExit("Previous delivery started; inspect receipt and logs before retrying.")
    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None or head["object"]["sha"] != commit:
        raise SystemExit("Temporary branch changed before delivery.")
    check_permissions(CHANNEL)
    state = {"status": "sending", "count": len(operations), "message_ids": [], "run_id": os.environ["GITHUB_RUN_ID"]}
    sha = save_receipt(path, state)
    for method, params in operations:
        result = telegram(method, chat_id=CHANNEL, **params)
        state["message_ids"].append(result["message_id"])
        print(f"Published Telegram message {result['message_id']} to {CHANNEL}.", flush=True)
        sha = save_receipt(path, state, sha)
    state["status"] = "published"
    save_receipt(path, state, sha)
    delete_outbox(branch, commit)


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
    print("Science News format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
