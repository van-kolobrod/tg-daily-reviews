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
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo


PLANET_CHANNEL = "@zvezdolet_zemlya"
EDITORIAL_CHANNEL = "@commonwealth_rus"
EDITORIAL_INPUT = Path("editorial-outbox.json")
PLANET_INPUT = Path("planet-outbox.json")
PLANET_RECEIPTS = Path(".github/planet-receipts")
PLANET_MIN_GAP_SECONDS = 30 * 60
PLANET_PUBLICATION_TIMES = {"ainews": "08:00", "neurointerface": "12:00", "physics": "17:00", "housing": "19:00"}
PLANET_QUEUE_INTERVALS = dict.fromkeys(PLANET_PUBLICATION_TIMES, PLANET_MIN_GAP_SECONDS)
PLANET_QUEUE_INTERVALS["ainews"] = 60 * 60
PLANET_CUTOVER = "2026-12-03"
PLANET_WORKER_SECONDS = 340 * 60
TELEGRAM_TIMEOUT_SECONDS = 60
TELEGRAM_RATE_LIMIT_RETRIES = 3
PLANET_ISSUE = re.compile(r"(?P<rubric>[a-z]+)-(?P<date>\d{4}-\d{2}-\d{2})")


PHOTO_UPLOAD_MAX_BYTES = 10 * 1024 * 1024
PHOTO_DOWNLOAD_TIMEOUT_SECONDS = 30
PHOTO_UPLOAD_TIMEOUT_SECONDS = 120
PHOTO_TYPES = ((b"\xff\xd8\xff", "photo.jpg", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "photo.png", "image/png"))


def photo_type(data):
    """Return (filename, content type) for raster formats Telegram accepts as photos."""
    for signature, filename, content_type in PHOTO_TYPES:
        if data.startswith(signature):
            return filename, content_type
    return None


def download_photo(url):
    """Fetch an approved image on the runner; None means Telegram should fetch the URL itself.

    Many publishers refuse Telegram's servers ("failed to get HTTP URL content"),
    so uploading the file is more reliable. Any problem here falls back to the old URL mode.
    """
    parsed = urlsplit(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return None
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; RoboReviewPublisher/1.0)",
        "Accept": "image/jpeg,image/png,image/*;q=0.8,*/*;q=0.5",
        "Referer": f"{parsed.scheme}://{parsed.netloc}/",
    })
    try:
        with urlopen(request, timeout=PHOTO_DOWNLOAD_TIMEOUT_SECONDS) as response:
            if urlsplit(response.geturl()).scheme != "https":
                raise ValueError("non-HTTPS redirect")
            data = response.read(PHOTO_UPLOAD_MAX_BYTES + 1)
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as error:
        print(f"Photo download failed ({type(error).__name__}); Telegram will fetch the URL.", flush=True)
        return None
    if not data or len(data) > PHOTO_UPLOAD_MAX_BYTES or photo_type(data) is None:
        print("Photo is not a JPEG/PNG up to 10 MB; Telegram will fetch the URL.", flush=True)
        return None
    print(f"Photo downloaded ({len(data)} bytes); uploading it to Telegram.", flush=True)
    return data


def multipart_body(params, field, data, boundary):
    filename, content_type = photo_type(data)
    chunks = []
    for key, value in params.items():
        if key == field:
            continue
        text = value if isinstance(value, str) else json.dumps(value)
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode("ascii")
            + text.encode("utf-8") + b"\r\n"
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n".encode("ascii") + data + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks)


class TelegramUnconfirmed(SystemExit):
    """Telegram gave no usable answer: the message may or may not be in the channel."""


class TelegramRejected(SystemExit):
    """Telegram answered with an error: the message was not posted."""


def telegram_request(method, data, content_type, timeout, token):
    """One Bot API call. Raises TelegramUnconfirmed or TelegramRejected; retries only 429."""
    for attempt in range(TELEGRAM_RATE_LIMIT_RETRIES + 1):
        request = Request(
            f"https://api.telegram.org/bot{token}/{method}",
            data=data,
            headers={"Content-Type": content_type},
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                result = json.load(response)
        except HTTPError as error:
            try:
                result = json.load(error)
            except ValueError:
                raise TelegramUnconfirmed(f"Telegram {method} returned HTTP {error.code} without details.") from None
        except (OSError, ValueError):
            # Timeouts, resets and broken answers: the request may still have been executed.
            raise TelegramUnconfirmed(f"Telegram {method} did not return a response.") from None
        if result.get("ok"):
            return result["result"]
        retry_after = (result.get("parameters") or {}).get("retry_after")
        if result.get("error_code") == 429 and retry_after is not None and attempt < TELEGRAM_RATE_LIMIT_RETRIES:
            # A 429 means the message was not accepted, so waiting and retrying cannot duplicate it.
            wait = min(int(retry_after) + 1, 120)
            print(f"Telegram rate limit on {method}; retrying in {wait} s.", flush=True)
            time.sleep(wait)
            continue
        description = str(result.get("description", "Telegram returned an error."))
        raise TelegramRejected(f"{method}: {description.replace(token, '[redacted]')}")


def telegram(method, **params):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not token:
        raise SystemExit("Add the TELEGRAM_BOT_TOKEN repository secret.")
    photo = params.get("photo") if method == "sendPhoto" else None
    image = download_photo(photo) if isinstance(photo, str) else None
    if image is None:
        return telegram_request(method, json.dumps(params).encode("utf-8"), "application/json",
                                TELEGRAM_TIMEOUT_SECONDS, token)
    boundary = "robo-" + uuid.uuid4().hex
    return telegram_request(method, multipart_body(params, "photo", image, boundary),
                            f"multipart/form-data; boundary={boundary}", PHOTO_UPLOAD_TIMEOUT_SECONDS, token)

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


def fetch_outbox(name, optional=False):
    """Copy one outbox file from the temporary branch commit into the main checkout.

    Publication code always runs from main; the branch only supplies data.
    """
    if name not in {"editorial-outbox.json", "planet-outbox.json"} and not re.fullmatch(r"[a-z]+-outbox\.json", name):
        raise SystemExit("Unexpected outbox file name.")
    sha = os.environ["OUTBOX_SHA"]
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise SystemExit("Unexpected outbox commit.")
    entry = github("GET", f"contents/{name}?ref={sha}", allow_missing=True)
    if entry is None:
        if optional:
            print(f"The temporary branch has no {name}.")
            return
        raise SystemExit(f"The temporary branch has no {name}.")
    if not isinstance(entry, dict) or entry.get("type") != "file" or entry.get("encoding") != "base64":
        raise SystemExit(f"{name} must be a regular file.")
    Path(name).write_bytes(base64.b64decode(entry["content"]))
    print(f"Loaded {name} from {sha[:12]}.")


FINAL_STATUSES = {"published", "partial", "unconfirmed", "failed"}


def create_receipt(path, state, message="Claim delivery before send"):
    """Atomic first write: never overwrite a receipt created by another worker."""
    return github("PUT", path, {
        "branch": "main", "message": message,
        "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii"),
    })["content"]["sha"]


def save_receipt(path, state, sha=None, message="Record editorial delivery status"):
    """Write a receipt to main, retrying transient GitHub errors with a fresh file SHA."""
    for attempt in range(4):
        payload = {"branch": "main", "message": message,
                   "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii")}
        if sha is not None:
            payload["sha"] = sha
        try:
            return github("PUT", path, payload)["content"]["sha"]
        except SystemExit as error:
            if attempt == 3:
                raise
            print(f"Receipt write failed ({error}); retrying.", flush=True)
            time.sleep(3 * (attempt + 1))
            current = github("GET", f"{path}?ref=main", allow_missing=True)
            sha = current["sha"] if current is not None else None


def final_status(items):
    statuses = {item["status"] for item in items}
    if statuses == {"published"}:
        return "published"
    if len(statuses) == 1:
        return statuses.pop()
    return "partial"


def send_operations(operations, state, write, send):
    """Send every message once; an unanswered or rejected message never stops the rest.

    unconfirmed = no answer from Telegram, the post may be in the channel: never resend automatically.
    failed = Telegram refused it, nothing was posted.
    """
    for index, (method, params) in enumerate(operations, 1):
        try:
            result = send(index, method, params)
        except TelegramUnconfirmed as error:
            item = {"index": index, "status": "unconfirmed", "error": str(error)}
        except TelegramRejected as error:
            item = {"index": index, "status": "failed", "error": str(error)}
        else:
            state["message_ids"].append(result["message_id"])
            item = {"index": index, "status": "published", "message_id": result["message_id"]}
        print(f"Message {index}/{len(operations)}: {item['status']}"
              + (f" ({item['message_id']})" if "message_id" in item else f" - {item['error']}"), flush=True)
        state["items"].append(item)
        write(state)
    state["status"] = final_status(state["items"])
    write(state)


def deliver_outbox(*, channel, label, receipts, branch_pattern, input_path, plan, verify,
                   send=None, prepare=None):
    """Shared one-shot delivery of an approved outbox branch with a receipt in main."""
    branch = os.environ["OUTBOX_BRANCH"]
    match = re.fullmatch(branch_pattern, branch)
    if not match:
        raise SystemExit(f"Unexpected {label} outbox branch.")
    if not input_path.exists():
        print(f"The temporary branch has no {input_path}.")
        return
    if not input_path.is_file() or input_path.is_symlink():
        raise SystemExit(f"Expected a regular {input_path} file.")
    operations = plan(json.loads(input_path.read_text(encoding="utf-8")))
    commit = os.environ["OUTBOX_SHA"]
    if not operations:
        verify()
        delete_outbox(branch, commit)
        return
    path = f"contents/.github/{receipts}/{match.group(1)}.json"
    existing = github("GET", f"{path}?ref=main", allow_missing=True)
    if existing is not None:
        status = json.loads(base64.b64decode(existing["content"])).get("status")
        if status in FINAL_STATUSES:
            print(f"Already handled with status {status}; not sending again.")
            delete_outbox(branch, commit)
            return
        raise SystemExit("A previous run stopped while sending; check its receipt and log before retrying.")
    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None or head["object"]["sha"] != commit:
        raise SystemExit("Temporary branch changed before delivery.")
    verify()
    extra = prepare(operations) if prepare else None
    if send is None:
        send = lambda index, method, params: telegram(method, chat_id=channel, **params)
    elif prepare:
        send = (lambda inner: lambda index, method, params: inner(index, method, params, extra))(send)
    message = f"Record {label} delivery status"
    state = {"status": "sending", "count": len(operations), "message_ids": [], "items": [],
             "run_id": os.environ["GITHUB_RUN_ID"]}
    receipt = {"sha": create_receipt(path, state, message=message)}

    def write(current):
        receipt["sha"] = save_receipt(path, current, receipt["sha"], message)

    send_operations(operations, state, write, send)
    delete_outbox(branch, commit)
    if state["status"] != "published":
        raise SystemExit(f"Delivery finished as {state['status']}; see the receipt for each message.")


def publish_editorial():
    def plan(posts):
        if not isinstance(posts, list) or any(
            not isinstance(post, str) or not post.strip() or units(post) > 4096 for post in posts
        ):
            raise SystemExit("Expected a JSON array of non-empty posts up to 4096 UTF-16 units.")
        posts = [post.strip() for post in posts]
        if len(posts) != len(set(posts)):
            raise SystemExit("The editorial input contains duplicate posts.")
        return [("sendMessage", {"text": post}) for post in posts]

    deliver_outbox(channel=EDITORIAL_CHANNEL, label="editorial", receipts="editorial-receipts",
                   branch_pattern=r"editorial-outbox-(\d{4}-\d{2}-\d{2})", input_path=EDITORIAL_INPUT,
                   plan=plan, verify=lambda: check_permissions(EDITORIAL_CHANNEL))


def planet_post_html(post):
    """Escape body text and convert standalone source links to Telegram HTML."""
    lines = []
    for line in post.split("\n"):
        if not lines and re.fullmatch(r"\*\*.+\*\*", line):
            lines.append("<b>" + escape(line[2:-2]) + "</b>")
            continue
        match = re.fullmatch(r"🔗 \[([^\]\n]+)\]\((https?://[^\s<>]+)\)", line)
        if match:
            title, url = match.groups()
            lines.append(f'🔗 <a href="{escape(url, quote=True)}">{escape(title)}</a>')
        elif line.startswith("🔗 ["):
            raise SystemExit("Invalid source link; expected 🔗 [Title](https://...)")
        else:
            lines.append(escape(line))
    return "\n".join(lines)


def units(value):
    return len(value.encode("utf-16-le")) // 2


def visible_units(text):
    """Count the text Telegram displays, not the source URLs in HTML links."""
    plain = re.sub(r"(?m)^🔗 \[([^\]\n]+)\]\((https?://[^\s<>]+)\)$", r"🔗 \1", text)
    return units(re.sub(r"\A\*\*(.+)\*\*(?=\n|\Z)", r"\1", plain))


def plan_post(data, *, allow_split=False, allow_rich=False):
    """Shared Telegram message planner; no network calls."""
    if isinstance(data, str):
        data = {"text": data}
    rich = allow_rich and isinstance(data, dict) and data.get("format") == "rich"
    if rich:
        data = {key: value for key, value in data.items() if key != "format"}
    if not isinstance(data, dict) or set(data) - {"text", "photo_url", "photo_caption"}:
        raise ValueError("Expected text and optional photo_url and photo_caption.")
    text = data.get("text")
    photo = data.get("photo_url")
    credit = data.get("photo_caption", "")
    if not isinstance(text, str) or not text.strip() or units(text) > 4096:
        raise ValueError("Text must contain 1–4096 UTF-16 units.")
    if not isinstance(credit, str) or units(credit) > 1024:
        raise ValueError("Photo caption must be at most 1024 UTF-16 units.")
    text, credit = text.strip(), credit.strip()
    if photo is None:
        if rich:
            raise ValueError("Illustrated rich posts require a photo.")
        if credit:
            raise ValueError("Photo caption requires photo_url.")
        return [("sendMessage", {"text": planet_post_html(text), "parse_mode": "HTML"})]
    if not isinstance(photo, str) or any(c.isspace() for c in photo):
        raise ValueError("Photo must be a direct HTTPS image URL.")
    parsed = urlsplit(photo)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Photo must be a direct HTTPS image URL without credentials.")
    if rich:
        image = '<img src="' + escape(photo, quote=True) + '"/>'
        if credit:
            image = '<figure>' + image + '<figcaption>' + escape(credit) + '</figcaption></figure>'
        return [("sendRichMessage", {"rich_message": {"markdown": image + "\n\n" + text}})]
    combined = text + ("\n\n" + credit if credit else "")
    caption = planet_post_html(combined)
    if visible_units(combined) <= 1024:
        return [("sendPhoto", {"photo": photo, "caption": caption, "parse_mode": "HTML"})]
    if not allow_split:
        raise ValueError("An illustrated post must fit in one Telegram photo caption (1024 UTF-16 units).")
    params = {"photo": photo}
    if credit:
        params.update(caption=planet_post_html(credit), parse_mode="HTML")
    message = ("sendMessage", {"text": planet_post_html(text), "parse_mode": "HTML"})
    return [("sendPhoto", params), message]


def read_planet_posts(raw_posts):
    posts = json.loads(raw_posts)
    if not isinstance(posts, list):
        raise ValueError("Expected a JSON array of text or photo posts.")
    operations = []
    texts = set()
    for post in posts:
        operation, = plan_post(post, allow_rich=True)
        text = (post if isinstance(post, str) else post["text"]).strip()
        if text in texts:
            raise ValueError("The planet input contains duplicate posts.")
        texts.add(text)
        operations.append(operation)
    return operations


def publish_planet_outbox():
    deliver_outbox(channel=PLANET_CHANNEL, label="planet", receipts="planet-receipts",
                   branch_pattern=r"planet-outbox-([a-z][a-z0-9-]*-\d{4}-\d{2}-\d{2})", input_path=PLANET_INPUT,
                   plan=lambda posts: read_planet_posts(json.dumps(posts)),
                   verify=lambda: check_permissions(PLANET_CHANNEL))


def planet_queue_receipts():
    paths = subprocess.check_output([
        "git", "ls-tree", "-r", "--name-only", "origin/main", "--", str(PLANET_RECEIPTS),
    ], text=True).splitlines()
    receipts = {}
    for path in paths:
        issue = Path(path).stem
        match = PLANET_ISSUE.fullmatch(issue)
        if match and match["rubric"] in PLANET_PUBLICATION_TIMES:
            receipts[issue] = json.loads(subprocess.check_output(
                ["git", "show", f"origin/main:{path}"], encoding="utf-8"
            ))
    return receipts


def planet_post_time(receipt, rubric):
    confirmed = receipt.get("last_post_at", 0)
    if receipt["status"] == "sending" and "attempted_at" in receipt:
        return max(confirmed, receipt["attempted_at"] + TELEGRAM_TIMEOUT_SECONDS)
    if confirmed:
        return confirmed
    if receipt.get("message_ids") or receipt["status"] == "sending":
        next_post_at = receipt.get("next_post_at", 0)
        if next_post_at:
            return next_post_at - PLANET_QUEUE_INTERVALS[rubric]
    return 0


def planet_issue_posts(commit, branch, rubric):
    entry = subprocess.check_output(["git", "ls-tree", commit, "--", str(PLANET_INPUT)], text=True)
    if not entry:
        return None
    if not entry.startswith(("100644 blob ", "100755 blob ")):
        print(f"The planet input on {branch} must be a regular file.", flush=True)
        return None
    try:
        raw = subprocess.check_output(["git", "show", f"{commit}:{PLANET_INPUT}"], encoding="utf-8")
        posts = read_planet_posts(raw)
        if rubric == "housing" and len(posts) > 1:
            raise ValueError("This rubric expects a single digest post.")
        return posts
    except (ValueError, SystemExit) as error:
        print(f"Invalid planet input on {branch}: {error}", flush=True)
        return None


def next_planet_post():
    refs = subprocess.check_output([
        "git", "for-each-ref", "--sort=refname", "--format=%(objectname) %(refname:strip=3)",
        "refs/remotes/origin/planet-outbox-*",
    ], text=True).splitlines()
    receipts = planet_queue_receipts()
    latest_by_rubric = {rubric: 0 for rubric in PLANET_PUBLICATION_TIMES}
    for issue, receipt in receipts.items():
        rubric = PLANET_ISSUE.fullmatch(issue)["rubric"]
        latest_by_rubric[rubric] = max(latest_by_rubric[rubric], planet_post_time(receipt, rubric))

    # Explicit delayed posts share this worker and its channel gap, rather than
    # competing with the automatic rubric queue for the same Telegram channel.
    from publish_scheduled import selection as scheduled_selection, publish_once as scheduled_publish
    last_automatic = max(latest_by_rubric.values())
    try:
        delayed = scheduled_selection("planet", external_last=last_automatic)
    except (SystemExit, ValueError, OSError) as exc:
        print(f"Delayed planet queue check failed: {exc}; existing rubric queue retained.", flush=True)
        delayed = None

    candidates = []
    moscow = ZoneInfo("Europe/Moscow")
    today = datetime.fromtimestamp(time.time(), moscow).date().isoformat()
    for ref in refs:
        commit, branch = ref.split(" ", 1)
        issue = branch.removeprefix("planet-outbox-")
        match = PLANET_ISSUE.fullmatch(issue)
        if match is None:
            continue
        rubric, issue_date = match["rubric"], match["date"]
        if rubric not in PLANET_PUBLICATION_TIMES:
            continue
        # The original workers finish the launch issues before the shared queue takes over.
        if rubric in {"ainews", "neurointerface"} and issue_date < PLANET_CUTOVER and today < PLANET_CUTOVER:
            continue

        state = receipts.get(issue, {})
        if state.get("status") in FINAL_STATUSES:
            delete_outbox(branch, state.get("outbox_commit", commit))
            continue
        if state and state.get("status") != "queued":
            continue
        if state and state.get("outbox_commit") != commit:
            print(f"Temporary branch {branch} changed during delivery.", flush=True)
            continue

        posts = planet_issue_posts(commit, branch, rubric)
        if posts is None:
            continue
        if not posts:
            delete_outbox(branch, commit)
            continue
        if len(planet_items(state)) >= len(posts):
            print(f"Unexpected delivery receipt for {branch}.", flush=True)
            continue

        first_time = PLANET_PUBLICATION_TIMES[rubric]
        if rubric == "neurointerface" and issue_date == "2026-12-02":
            first_time = "09:05"
        try:
            first_at = datetime.fromisoformat(f"{issue_date}T{first_time}").replace(tzinfo=moscow)
        except ValueError:
            print(f"Invalid date on temporary branch {branch}.", flush=True)
            continue
        due = max(
            first_at.timestamp(),
            state.get("next_post_at", 0),
            latest_by_rubric[rubric] + PLANET_QUEUE_INTERVALS[rubric],
        )
        candidates.append((due, issue_date, branch, rubric, commit, issue, state, posts))

    automatic = min(
        candidates, key=lambda item: (item[0], bool(item[6].get("message_ids")), item[1], item[2])
    ) if candidates else None
    due = max(automatic[0], last_automatic + PLANET_MIN_GAP_SECONDS) if automatic else float("inf")
    if delayed is not None:
        due = max(due, delayed.gate, delayed.state.get("last_finished_at", 0) + PLANET_MIN_GAP_SECONDS)
        if delayed.item is not None and delayed.due <= due:
            if time.time() < delayed.due:
                return delayed.due
            return scheduled_publish("planet", external_last=last_automatic)
    if automatic is None:
        return None
    if time.time() < due:
        return due

    _, _, branch, rubric, commit, issue, state, posts = automatic
    send_queued_planet_post(branch, rubric, commit, issue, state, posts)
    return time.time()


def planet_items(state):
    """Per-message results; older receipts only list the IDs of published messages."""
    if "items" in state:
        return list(state["items"])
    return [{"index": i, "status": "published", "message_id": m}
            for i, m in enumerate(state.get("message_ids", []), 1)]


def send_queued_planet_post(branch, rubric, commit, issue, state, posts):
    head = github("GET", f"git/ref/heads/{branch}", allow_missing=True)
    if head is None or head["object"]["sha"] != commit:
        return

    path = f"contents/{PLANET_RECEIPTS}/{issue}.json"
    existing = github("GET", f"{path}?ref=main", allow_missing=True)
    receipt_sha = existing["sha"] if existing is not None else None
    live_state = json.loads(base64.b64decode(existing["content"])) if existing is not None else {}
    if live_state != state:
        return

    message_ids = state.get("message_ids", [])
    items = planet_items(state)
    attempted_at = time.time()
    interval = PLANET_QUEUE_INTERVALS[rubric]
    state = {
        "status": "sending",
        "count": len(posts),
        "message_ids": message_ids,
        "items": items,
        "outbox_commit": commit,
        "run_id": os.environ["GITHUB_RUN_ID"],
        "attempted_at": attempted_at,
        "last_post_at": state.get("last_post_at", 0),
        "next_post_at": attempted_at + interval,
    }
    receipt_sha = (create_receipt(path, state, "Claim planet delivery")
                   if receipt_sha is None else save_receipt(path, state, receipt_sha, "Record planet delivery status"))
    index = len(items) + 1
    method, params = posts[index - 1]
    try:
        result = telegram(method, chat_id=PLANET_CHANNEL, **params)
    except TelegramUnconfirmed as error:
        item = {"index": index, "status": "unconfirmed", "error": str(error)}
    except TelegramRejected as error:
        item = {"index": index, "status": "failed", "error": str(error)}
    else:
        message_ids.append(result["message_id"])
        item = {"index": index, "status": "published", "message_id": result["message_id"]}
    items.append(item)
    print(f"Planet {issue} message {index}/{len(posts)}: {item['status']}"
          + (f" ({item['message_id']})" if "message_id" in item else f" - {item['error']}"), flush=True)

    finished = len(items) == len(posts)
    sent_at = time.time()
    state["status"] = final_status(items) if finished else "queued"
    if item["status"] == "failed":
        # Nothing reached the channel, so the shared interval does not restart.
        state["next_post_at"] = sent_at
    else:
        # A post without an answer may still be in the channel: keep the interval after it.
        state["last_post_at"] = sent_at
        state["next_post_at"] = sent_at + interval
    save_receipt(path, state, receipt_sha, "Record planet delivery status")
    if finished:
        delete_outbox(branch, commit)


def run_planet_queue():
    deadline = time.time() + PLANET_WORKER_SECONDS
    last_due = None
    while True:
        subprocess.run(
            ["git", "fetch", "--quiet", "--prune", "origin",
             "+refs/heads/main:refs/remotes/origin/main",
             "+refs/heads/planet-outbox-*:refs/remotes/origin/planet-outbox-*"],
            check=True,
        )
        next_post_at = next_planet_post()
        if next_post_at is None:
            return

        now = time.time()
        if now >= deadline:
            github("POST", "actions/workflows/publish-review.yml/dispatches", {
                "ref": "main", "inputs": {"queue": "planet"},
            })
            return

        wait_seconds = min(next_post_at - now, deadline - now, 60)
        if wait_seconds > 0:
            if next_post_at != last_due:
                print(f"Next post is due at {datetime.fromtimestamp(next_post_at, ZoneInfo('Europe/Moscow'))}.", flush=True)
                last_due = next_post_at
            time.sleep(wait_seconds)


def selftest():
    assert planet_post_html("**A & B**\n\n<x>") == "<b>A &amp; B</b>\n\n&lt;x&gt;"
    assert visible_units("**A**\nB") == 3
    photo = "https://example.org/photo.jpg"
    posts = read_planet_posts(json.dumps(["old & text", {"text": "new", "photo_url": photo}]))
    assert posts[0] == ("sendMessage", {"text": "old &amp; text", "parse_mode": "HTML"})
    assert posts[1] == ("sendPhoto", {"photo": photo, "caption": "new", "parse_mode": "HTML"})
    assert plan_post({"text": "x"*1024, "photo_url": photo})[0][0] == "sendPhoto"
    assert plan_post({"text": "x"*1025, "photo_url": photo}, allow_split=True)[1][0] == "sendMessage"
    linked = "x"*1000 + "\n🔗 [Source](https://example.org/" + "a"*100 + ")"
    assert plan_post({"text": linked, "photo_url": photo})[0][0] == "sendPhoto"
    assert '<a href=' in plan_post({"text": linked, "photo_url": photo})[0][1]["caption"]
    for bad in [
        {"text": "x"*1025, "photo_url": photo},
        {"text": "𐀀"*513, "photo_url": photo},
        {"text": "x", "photo_url": "http://example.org/a"},
        {"text": "x", "photo_caption": "credit"},
        {"text": "x", "photo_url": "https://user:pass@example.org/a"},
        {"text": "x", "unknown": "y"},
    ]:
        try:
            plan_post(bad)
        except ValueError:
            continue
        raise AssertionError("Invalid input accepted.")
    try:
        read_planet_posts(json.dumps(["same", {"text": "same", "photo_url": photo}]))
    except ValueError:
        pass
    else:
        raise AssertionError("Duplicate accepted.")
    rich = {"format": "rich", "text": "**Title**\n\n" + "x"*1500, "photo_url": photo}
    result, = read_planet_posts(json.dumps([rich]))
    assert result == ("sendRichMessage", {"rich_message": {"markdown": '<img src="' + photo + '"/>\n\n' + rich["text"]}})
    for bad in [dict(rich, photo_url=None), dict(rich, photo_url="http://example.org/a"),
                dict(rich, text="x"*4097), dict(rich, format="unknown")]:
        try:
            read_planet_posts(json.dumps([bad]))
        except ValueError:
            continue
        raise AssertionError("Invalid rich post accepted.")
    assert photo_type(b"\xff\xd8\xff\xe0rest") == ("photo.jpg", "image/jpeg")
    assert photo_type(b"\x89PNG\r\n\x1a\nrest") == ("photo.png", "image/png")
    assert photo_type(b"<html>") is None and photo_type(b"RIFF0000WEBP") is None
    assert download_photo("http://example.org/a.jpg") is None
    body = multipart_body({"chat_id": "@x", "photo": photo, "caption": "Тест"}, "photo", b"\xff\xd8\xffdata", "b")
    assert b'name="chat_id"\r\n\r\n@x\r\n' in body and "Тест".encode() in body
    assert b'filename="photo.jpg"' in body and photo.encode() not in body and body.endswith(b"--b--\r\n")
    print("Shared Telegram format tests passed.")


if __name__ == "__main__":
    {
        "selftest": selftest,
        "planet": publish_planet,
        "editorial": publish_editorial,
        "planet-outbox": publish_planet_outbox,
        "planet-queue": run_planet_queue,
        "fetch-outbox": lambda: fetch_outbox(sys.argv[2], optional="--optional" in sys.argv[3:]),
    }[sys.argv[1]]()

