"""Manual delivery to Neolitica; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post, units, deliver_outbox

CHANNEL = "@neolitica"
INPUT = Path("neolitica-outbox.json")
BRANCH = re.compile(r"neolitica-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def plan(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a Neolitica post object.")
    # A fully composed rich post may interleave its own media blocks with text.
    # The existing shared rich path also accepts a separate leading photo_url.
    if data.get("format") == "rich" and "photo_url" not in data:
        if set(data) != {"format", "text"}:
            raise ValueError("Expected format and text for a composed rich post.")
        text = data["text"]
        if not isinstance(text, str) or not text.strip() or units(text) > 4096:
            raise ValueError("Text must contain 1–4096 UTF-16 units.")
        return [("sendRichMessage", {"rich_message": {"markdown": text.strip()}})]
    return plan_post(data, allow_split=True, allow_rich=True)




def publish():
    deliver_outbox(
        channel=CHANNEL, label="Neolitica", receipts="neolitica-receipts",
        branch_pattern=BRANCH.pattern, input_path=INPUT, plan=plan,
        verify=lambda: check_permissions(CHANNEL),
    )


def selftest():
    photo = "https://example.org/photo.jpg"
    assert plan({"text": "test"})[0][0] == "sendMessage"
    assert plan({"text": "test", "photo_url": photo, "photo_caption": "credit"})[0][1]["caption"] == "test\n\ncredit"
    assert [m for m, _ in plan({"text": "x"*1025, "photo_url": photo})] == ["sendPhoto", "sendMessage"]
    assert plan({"text": "x"*1024, "photo_url": photo})[0][0] == "sendPhoto"
    assert len(plan({"text": "𐀀"*513, "photo_url": photo})) == 2
    rich = {"format": "rich", "text": "**Title**\n\n" + '<img src="' + photo + '"/>\n\nFirst\n\n<img src="' + photo + '"/>\n\nSecond'}
    assert plan(rich) == [("sendRichMessage", {"rich_message": {"markdown": rich["text"]}})]
    leading_photo = {"format": "rich", "text": "**Title**", "photo_url": photo}
    assert plan(leading_photo) == [("sendRichMessage", {"rich_message": {"markdown": '<img src="' + photo + '"/>\n\n**Title**'}})]
    for bad in [{"format": "rich", "text": ""}, {"format": "rich", "text": "x"*4097}, {"format": "rich", "text": "x", "photo_caption": "credit"}, {"text": ""}, {"text": "a"*4097}, {"text": "a", "photo_url": "http://example.org/a"}, {"text": "a", "photo_caption": "credit"}]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid input accepted.")
    print("Neolitica format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
