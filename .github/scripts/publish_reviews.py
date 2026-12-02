import base64
from datetime import datetime
import json
from html import escape
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


PLANET_CHANNEL = "@zvezdolet_zemlya"
EDITORIAL_CHANNEL = "@commonwealth_rus"
EDITORIAL_INPUT = Path("editorial-outbox.json")
PLANET_INPUT = Path("planet-outbox.json")
PLANET_RECEIPTS = Path(".github/planet-receipts")
PLANET_QUEUE_INTERVALS = {"ainews": 3600, "neurointerface": 1800}
NEUROINTERFACE_LAUNCH_DATE = "2026-12-02"
PLANET_WORKER_SECONDS = 340 * 60


def telegram(method, **params):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not token:
        raise SystemExit("Add the TELEGRAM_BOT_TOKEN repository secret.")
    request = Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(params).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            result = json.load(response)
    except HTTPError as error:
        result = json.load(error)
    except (URLError, TimeoutError):
        raise SystemExit(f"Telegram {method} did not return a response.") from None
    if not result.get("ok"):
        description = str(result.get("description", "Telegram returned an error."))
        raise SystemExit(f"{method}: {description.replace(token, '[redacted]')}")
    return result["result"]

def messages(text):
    while len(text.encode("utf-16-le")) // 2 > 4096:
        end = 2000
        for separator in ("\n", " "):
            boundary = text.rfind(separator, 1000, 2000)
            if boundary >= 0:
                end = boundary + 1
                break
        yield text[:end].rstrip()
        text = text[end:].lstrip()
    if text:
        yield text


def check_permissions(*channels):
    bot = telegram("getMe")
    for channel in channels:
        member = telegram("getChatMember", chat_id=channel, user_id=bot["id"])
        if not member.get("can_post_messages"):
            raise SystemExit(f"Allow @{bot['username']} to publish messages in {channel}.")
        print(f"@{bot['username']} can publish messages in {channel}.")


def publish_planet():
    added_paths = []
    if os.environ["GITHUB_EVENT_NAME"] == "push":
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
        if event["before"] == "0" * 40:
            raise SystemExit("The main branch has no previous commit to compare.")
        added_paths = subprocess.check_output([
            "git", "diff", "--name-only", "--diff-filter=A", "--find-renames", "-z",
            event["before"], event["after"], "--", ":(glob)reviews/*.txt",
        ]).split(b"\0")

    reviews = []
    for name in filter(None, added_paths):
        path = Path(os.fsdecode(name))
        if path.is_symlink():
            raise SystemExit(f"Review must be a regular text file: {path}")
        text = path.read_text(encoding="utf-8-sig").strip()
        if not text:
            raise SystemExit(f"Review file is empty: {path}")
        reviews.append((path, text))

    if not reviews:
        check_permissions(PLANET_CHANNEL, EDITORIAL_CHANNEL)

    for path, text in reviews:
        for part in messages(text):
            telegram("sendMessage", chat_id=PLANET_CHANNEL, text=part)
        print(f"Published {path} to {PLANET_CHANNEL}.")


def github(method, path, payload=None, *, allow_missing=False):
    api_url = os.environ["GITHUB_API_URL"]
    repo = os.environ["GITHUB_REPOSITORY"]
    token = os.environ["GITHUB_TOKEN"]
    request = Request(
        f"{api_url}/repos/{repo}/{path}",
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            if response.status == 204:
                return None
            return json.load(response)
    except HTTPError as error:
        if allow_missing and error.code == 404:
            return None
        raise SystemExit(f"GitHub {method} {path}: HTTP {error.code}.") from None
    except (URLError, TimeoutError):
        raise SystemExit(f"GitHub {method} {path} did not return a response.") from None


def delete_outbox(branch, expected_commit):
    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None:
        print(f"Temporary branch {branch} is already gone.")
        return
    if head["object"]["sha"] != expected_commit:
        raise SystemExit(f"Temporary branch {branch} changed during delivery.")
    github("DELETE", f"git/refs/heads/{branch}", allow_missing=True)
    print(f"Deleted temporary branch {branch}.")


def save_receipt(path, state, sha=None):
    encoded = base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii")
    payload = {"branch": "main", "message": "Record editorial delivery status", "content": encoded}
    if sha is not None:
        payload["sha"] = sha
    return github("PUT", path, payload)["content"]["sha"]


def publish_editorial():
    branch = os.environ["GITHUB_REF_NAME"]
    match = re.fullmatch(r"editorial-outbox-(\d{4}-\d{2}-\d{2})", branch)
    if match is None:
        raise SystemExit("Unexpected editorial branch name.")
    if not EDITORIAL_INPUT.exists():
        print("The temporary branch has no editorial input.")
        return
    if EDITORIAL_INPUT.is_symlink():
        raise SystemExit("The editorial input must be a regular file.")

    posts = json.loads(EDITORIAL_INPUT.read_text(encoding="utf-8"))
    if not isinstance(posts, list) or any(
        not isinstance(post, str) or not post.strip() or len(post.encode("utf-16-le")) // 2 > 4096
        for post in posts
    ):
        raise SystemExit("Expected a JSON array of non-empty posts up to 4096 UTF-16 units.")
    posts = [post.strip() for post in posts]
    if len(posts) != len(set(posts)):
        raise SystemExit("The editorial input contains duplicate posts.")

    commit = os.environ["GITHUB_SHA"]
    if not posts:
        check_permissions(EDITORIAL_CHANNEL)
        delete_outbox(branch, commit)
        return

    path = f"contents/.github/editorial-receipts/{match.group(1)}.json"
    existing = github("GET", f"{path}?ref=main", allow_missing=True)
    if existing is not None:
        state = json.loads(base64.b64decode(existing["content"]))
        if state.get("status") == "published":
            delete_outbox(branch, commit)
            return
        raise SystemExit("A previous delivery was started. Check its log before sending again.")

    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None or head["object"]["sha"] != commit:
        raise SystemExit("The temporary branch no longer points at this input.")

    state = {
        "status": "sending",
        "count": len(posts),
        "message_ids": [],
        "run_id": os.environ["GITHUB_RUN_ID"],
    }
    receipt_sha = save_receipt(path, state)
    for post in posts:
        result = telegram("sendMessage", chat_id=EDITORIAL_CHANNEL, text=post)
        state["message_ids"].append(result["message_id"])
        print(f"Published Telegram message {result['message_id']} to {EDITORIAL_CHANNEL}.", flush=True)

    state["status"] = "published"
    save_receipt(path, state, receipt_sha)
    delete_outbox(branch, commit)


def planet_post_html(post):
    """Escape body text and convert standalone source links to Telegram HTML."""
    lines = []
    for line in post.split("\n"):
        match = re.fullmatch(r"🔗 \[([^\]\n]+)\]\((https?://[^\s<>]+)\)", line)
        if match:
            title, url = match.groups()
            lines.append(f'🔗 <a href="{escape(url, quote=True)}">{escape(title)}</a>')
        elif line.startswith("🔗 ["):
            raise SystemExit("Invalid source link; expected 🔗 [Title](https://...)")
        else:
            lines.append(escape(line))
    return "\n".join(lines)


def read_planet_posts(raw_posts):
    posts = json.loads(raw_posts)
    if not isinstance(posts, list) or any(
        not isinstance(post, str) or not post.strip() or len(post.encode("utf-16-le")) // 2 > 4096
        for post in posts
    ):
        raise SystemExit("Expected a JSON array of non-empty posts up to 4096 UTF-16 units.")
    posts = [post.strip() for post in posts]
    if len(posts) != len(set(posts)):
        raise SystemExit("The planet input contains duplicate posts.")
    return [planet_post_html(post) for post in posts]


def publish_planet_outbox():
    branch = os.environ["GITHUB_REF_NAME"]
    match = re.fullmatch(r"planet-outbox-([a-z][a-z0-9-]*)-(\d{4}-\d{2}-\d{2})", branch)
    if match is None:
        raise SystemExit("Unexpected planet branch name.")
    if not PLANET_INPUT.exists():
        print("The temporary branch has no planet input.")
        return
    if PLANET_INPUT.is_symlink():
        raise SystemExit("The planet input must be a regular file.")

    posts = read_planet_posts(PLANET_INPUT.read_text(encoding="utf-8"))
    commit = os.environ["GITHUB_SHA"]
    if not posts:
        check_permissions(PLANET_CHANNEL)
        delete_outbox(branch, commit)
        return

    path = f"contents/.github/planet-receipts/{match.group(1)}-{match.group(2)}.json"
    existing = github("GET", f"{path}?ref=main", allow_missing=True)
    if existing is not None:
        state = json.loads(base64.b64decode(existing["content"]))
        if state.get("status") == "published":
            delete_outbox(branch, commit)
            return
        raise SystemExit("A previous delivery was started. Check its log before sending again.")

    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None or head["object"]["sha"] != commit:
        raise SystemExit("The temporary branch no longer points at this input.")

    state = {
        "status": "sending",
        "count": len(posts),
        "message_ids": [],
        "run_id": os.environ["GITHUB_RUN_ID"],
    }
    receipt_sha = save_receipt(path, state)
    for post in posts:
        result = telegram("sendMessage", chat_id=PLANET_CHANNEL, text=post, parse_mode="HTML")
        state["message_ids"].append(result["message_id"])
        print(f"Published Telegram message {result['message_id']} to {PLANET_CHANNEL}.", flush=True)
        receipt_sha = save_receipt(path, state, receipt_sha)

    state["status"] = "published"
    save_receipt(path, state, receipt_sha)
    delete_outbox(branch, commit)


def publish_planet_queue(rubric):
    interval = PLANET_QUEUE_INTERVALS[rubric]
    refs = subprocess.check_output([
        "git", "for-each-ref", "--sort=refname", "--format=%(objectname) %(refname:strip=3)",
        f"refs/remotes/origin/planet-outbox-{rubric}-*",
    ], text=True).splitlines()
    if not refs:
        return

    receipt_paths = subprocess.check_output([
        "git", "ls-tree", "-r", "--name-only", "origin/main", "--", str(PLANET_RECEIPTS),
    ], text=True).splitlines()
    next_post_at = max((
        json.loads(subprocess.check_output(
            ["git", "show", f"origin/main:{path}"], encoding="utf-8"
        )).get("next_post_at", 0)
        for path in receipt_paths
        if Path(path).match(f"{rubric}-*.json")
    ), default=0)
    if time.time() < next_post_at:
        return next_post_at

    for ref in refs:
        commit, branch = ref.split(" ", 1)
        match = re.fullmatch(rf"planet-outbox-{rubric}-(\d{{4}}-\d{{2}}-\d{{2}})", branch)
        if match is None:
            continue
        issue_date = match.group(1)
        path = f"contents/{PLANET_RECEIPTS}/{rubric}-{issue_date}.json"
        existing = github("GET", f"{path}?ref=main", allow_missing=True)
        state = {}
        receipt_sha = None
        if existing is not None:
            state = json.loads(base64.b64decode(existing["content"]))
            receipt_sha = existing["sha"]
            if state["status"] == "published":
                delete_outbox(branch, state.get("outbox_commit", commit))
                continue
            if state["status"] != "queued":
                print(f"Previous delivery of {branch} needs review. Skipping it.", flush=True)
                continue
            if state["outbox_commit"] != commit:
                raise SystemExit(f"Temporary branch {branch} changed during delivery.")
            if time.time() < state["next_post_at"]:
                return state["next_post_at"]
        else:
            first_post_time = "08:00"
            if rubric == "neurointerface" and issue_date == NEUROINTERFACE_LAUNCH_DATE:
                first_post_time = "09:05"
            first_post_at = datetime.fromisoformat(f"{issue_date}T{first_post_time}").replace(
                tzinfo=ZoneInfo("Europe/Moscow")
            )
            if time.time() < first_post_at.timestamp():
                return first_post_at.timestamp()

        entry = subprocess.check_output(["git", "ls-tree", commit, "--", str(PLANET_INPUT)], text=True)
        if not entry:
            continue
        if not entry.startswith(("100644 blob ", "100755 blob ")):
            raise SystemExit("The planet input must be a regular file.")
        raw_posts = subprocess.check_output(["git", "show", f"{commit}:{PLANET_INPUT}"], encoding="utf-8")
        posts = read_planet_posts(raw_posts)

        head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
        if head is None or head["object"]["sha"] != commit:
            continue
        if not posts:
            delete_outbox(branch, commit)
            continue

        message_ids = state.get("message_ids", [])
        state = {
            "status": "sending",
            "count": len(posts),
            "message_ids": message_ids,
            "outbox_commit": commit,
            "run_id": os.environ["GITHUB_RUN_ID"],
            "next_post_at": time.time() + interval,
        }
        receipt_sha = save_receipt(path, state, receipt_sha)
        post = posts[len(message_ids)]
        result = telegram("sendMessage", chat_id=PLANET_CHANNEL, text=post, parse_mode="HTML")
        message_ids.append(result["message_id"])
        print(f"Published Telegram message {result['message_id']} to {PLANET_CHANNEL}.", flush=True)

        finished = len(message_ids) == len(posts)
        state["status"] = "published" if finished else "queued"
        state["next_post_at"] = time.time() + interval
        save_receipt(path, state, receipt_sha)
        if finished:
            delete_outbox(branch, commit)
            if len(refs) == 1:
                return
        return state["next_post_at"]


def run_planet_queue(rubric):
    deadline = time.time() + PLANET_WORKER_SECONDS
    branch_refspec = (
        f"+refs/heads/planet-outbox-{rubric}-*:refs/remotes/origin/planet-outbox-{rubric}-*"
    )
    while True:
        subprocess.run(
            ["git", "fetch", "--quiet", "--prune", "origin",
             "+refs/heads/main:refs/remotes/origin/main", branch_refspec],
            check=True,
        )
        next_post_at = publish_planet_queue(rubric)
        if next_post_at is None:
            return

        if next_post_at > deadline:
            if next_post_at - time.time() <= PLANET_QUEUE_INTERVALS[rubric]:
                github("POST", "actions/workflows/publish-review.yml/dispatches", {
                    "ref": "main", "inputs": {"queue": rubric},
                })
            return

        wait_seconds = max(0, next_post_at - time.time())
        if wait_seconds > 0:
            print(f"Waiting {int(wait_seconds)} seconds for the next {rubric} post.", flush=True)
            time.sleep(wait_seconds)


if __name__ == "__main__":
    {
        "planet": publish_planet,
        "editorial": publish_editorial,
        "planet-outbox": publish_planet_outbox,
        "planet-ainews": lambda: run_planet_queue("ainews"),
        "planet-neurointerface": lambda: run_planet_queue("neurointerface"),
    }[sys.argv[1]]()
