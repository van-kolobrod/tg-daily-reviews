"""Manual delivery to Direct democracy; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post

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


def save_receipt(path, state, sha=None):
    payload = {
        "branch": "main",
        "message": "Record Direct democracy delivery status",
        "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii"),
    }
    if sha is not None:
        payload["sha"] = sha
    return github("PUT", path, payload)["content"]["sha"]


def publish():
    branch = os.environ["GITHUB_REF_NAME"]
    match = BRANCH.fullmatch(branch)
    if not match:
        raise SystemExit("Unexpected Direct democracy outbox branch.")
    if not INPUT.is_file() or INPUT.is_symlink():
        raise SystemExit("Expected a regular democracy-outbox.json file.")
    operations = plan(json.loads(INPUT.read_text(encoding="utf-8")))
    commit = os.environ["GITHUB_SHA"]
    path = f"contents/.github/democracy-receipts/{match.group(1)}.json"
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
    print("Direct democracy format tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
