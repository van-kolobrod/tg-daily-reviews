"""Manual delivery to Science News; no posts on the permissions path."""
import base64
import html
from urllib.parse import urlsplit
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, github, delete_outbox, plan_post, deliver_outbox

CHANNEL = "@science_frontir_news"
INPUT = Path("science-outbox.json")
BRANCH = re.compile(r"science-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def verify_access():
    bot = telegram("getMe")
    if bot.get("username", "").lower() != "neopost_bot":
        raise SystemExit("Expected @Neopost_bot.")
    chat = telegram("getChat", chat_id=CHANNEL)
    if chat["type"] != "channel" or chat.get("username", "").lower() != CHANNEL[1:]:
        raise SystemExit("Unexpected Telegram destination.")
    member = telegram("getChatMember", chat_id=CHANNEL, user_id=bot["id"])
    if not member.get("can_post_messages"):
        raise SystemExit(f"Allow @Neopost_bot to publish in {CHANNEL}.")
    print(f"@Neopost_bot can publish in {CHANNEL} ({chat['title']}).")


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


def plan_edit(post):
    """Replace the text of an existing text post in the channel; nothing new is posted."""
    if set(post) != {"text", "edit_message_id"}:
        raise ValueError("An edit takes only text and edit_message_id.")
    message_id = post["edit_message_id"]
    if type(message_id) is not int or message_id < 1:
        raise ValueError("edit_message_id must be a positive integer.")
    (_, params), = plan_post({"text": post["text"]})
    return [("editMessageText", {"message_id": message_id, **params})]


def plan_one(post):
    if "edit_message_id" in post:
        return plan_edit(post)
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




def publish():
    deliver_outbox(
        channel=CHANNEL, label="Science News", receipts="science-receipts",
        branch_pattern=BRANCH.pattern, input_path=INPUT, plan=plan,
        verify=verify_access,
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
    edit = plan({"text": "**Title**\n\ntext", "edit_message_id": 177})
    assert edit == [("editMessageText", {"message_id": 177, "text": "<b>Title</b>\n\ntext", "parse_mode": "HTML"})]
    for bad in [{"text": "a", "edit_message_id": "177"}, {"text": "a", "edit_message_id": True}, {"text": "a", "edit_message_id": 0},
                {"text": "", "edit_message_id": 177}, {"text": "a", "edit_message_id": 177, "photo_url": photo}]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid edit accepted.")
    print("Science News format tests passed.")


if __name__ == "__main__":
    {"permissions": verify_access, "selftest": selftest, "publish": publish}[sys.argv[1]]()
