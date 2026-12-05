"""Manual delivery to Neolitica; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from publish_reviews import telegram, check_permissions, github, delete_outbox, planet_post_html

CHANNEL = "@neolitica"
INPUT = Path("neolitica-outbox.json")
BRANCH = re.compile(r"neolitica-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def units(value):
    return len(value.encode("utf-16-le")) // 2


def plan(data):
    if not isinstance(data, dict) or set(data) - {"text", "photo_url", "photo_caption"}:
        raise ValueError("Expected text and optional photo_url and photo_caption.")
    text = data.get("text")
    photo = data.get("photo_url")
    credit = data.get("photo_caption", "")
    if not isinstance(text, str) or not text.strip() or units(text) > 4096:
        raise ValueError("Text must contain 1–4096 UTF-16 units.")
    if not isinstance(credit, str) or units(credit) > 1024:
        raise ValueError("Photo caption must be at most 1024 UTF-16 units.")
    text = text.strip()
    credit = credit.strip()
    body = planet_post_html(text)
    message = ("sendMessage", {"text": body, "parse_mode": "HTML"})
    if photo is None:
        if credit:
            raise ValueError("Photo caption requires photo_url.")
        return [message]
    if not isinstance(photo, str) or any(c.isspace() for c in photo):
        raise ValueError("Photo must be a direct HTTPS image URL.")
    parsed = urlsplit(photo)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Photo must be a direct HTTPS image URL without credentials.")
    combined = text + ("\n\n" + credit if credit else "")
    if units(combined) <= 1024:
        return [("sendPhoto", {"photo": photo, "caption": planet_post_html(combined), "parse_mode": "HTML"})]
    params = {"photo": photo}
    if credit:
        params.update(caption=planet_post_html(credit), parse_mode="HTML")
    return [("sendPhoto", params), message]


def save_receipt(path, state, sha=None):
    payload = {
        "branch": "main",
        "message": "Record Neolitica delivery status",
        "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii"),
    }
    if sha is not None:
        payload["sha"] = sha
    return github("PUT", path, payload)["content"]["sha"]


def publish():
    branch = os.environ["GITHUB_REF_NAME"]
    match = BRANCH.fullmatch(branch)
    if not match:
        raise SystemExit("Unexpected Neolitica outbox branch.")
    if not INPUT.is_file() or INPUT.is_symlink():
        raise SystemExit("Expected a regular neolitica-outbox.json file.")
    operations = plan(json.loads(INPUT.read_text(encoding="utf-8")))
    commit = os.environ["GITHUB_SHA"]
    path = f"contents/.github/neolitica-receipts/{match.group(1)}.json"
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
    assert [m for m, _ in plan({"text": "x"*1025, "photo_url": photo})] == ["sendPhoto", "sendMessage"]
    assert plan({"text": "x"*1024, "photo_url": photo})[0][0] == "sendPhoto"
    assert len(plan({"text": "𐀀"*513, "photo_url": photo})) == 2
    for bad in [{"text": ""}, {"text": "a"*4097}, {"text": "a", "photo_url": "http://example.org/a"}, {"text": "a", "photo_caption": "credit"}]:
        try:
            plan(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid input accepted.")
    print("Neolitica format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
