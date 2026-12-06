"""Manual delivery to Neolitica; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post

CHANNEL = "@neolitica"
INPUT = Path("neolitica-outbox.json")
BRANCH = re.compile(r"neolitica-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")


def plan(data):
    if not isinstance(data, dict):
        raise ValueError("Expected a Neolitica post object.")
    return plan_post(data, allow_split=True)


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
    data = json.loads(INPUT.read_text(encoding="utf-8"))
    if not isinstance(data, list) or len(data) != 13:
        raise SystemExit("Expected thirteen approved posts.")
    operations = []
    for item in data:
        ops = plan(item)
        if len(ops) != 1 or ops[0][0] != "sendPhoto":
            raise SystemExit("Every post must fit into one photo caption.")
        operations.extend(ops)
    if len({params["caption"] for _, params in operations}) != len(operations):
        raise SystemExit("Duplicate posts.")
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
    state["items"] = []
    for index, (method, params) in enumerate(operations, 1):
        try:
            result = telegram(method, chat_id=CHANNEL, **params)
        except SystemExit as exc:
            state["items"].append({"index": index, "status": "failed_or_unconfirmed", "error": str(exc)[:250]})
            sha = save_receipt(path, state, sha)
            continue
        state["message_ids"].append(result["message_id"])
        state["items"].append({"index": index, "status": "published", "message_id": result["message_id"]})
        print(f"Published Telegram message {result['message_id']} to {CHANNEL}.", flush=True)
        sha = save_receipt(path, state, sha)
    state["status"] = "published" if len(state["message_ids"]) == len(operations) else "partial"
    save_receipt(path, state, sha)
    if state["status"] == "published":
        delete_outbox(branch, commit)
    else:
        raise SystemExit("Partial delivery. Check receipt before any retry.")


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
