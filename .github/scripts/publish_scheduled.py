"""GitHub-backed delayed Telegram delivery. Only manifests, never code, are read from queue branches."""
import base64
from dataclasses import dataclass
from urllib.parse import urlsplit
from datetime import datetime
import hashlib
import json
import os
import re
import sys
import time

import publish_reviews as shared
import publish_neolitica as neolitica
import publish_science as science
import publish_vremelet as vremelet
import publish_democracy as democracy
import publish_echo as echo
import publish_temple as temple
import publish_teni as teni

def editorial_plan(post):
    if not isinstance(post, str) or not post.strip() or shared.units(post) > 4096:
        raise ValueError("editorial text must contain 1–4096 UTF-16 units")
    return [("sendMessage", {"text": post.strip()})]


ROUTES = {
    "neolitica": (neolitica.CHANNEL, neolitica.plan),
    "science": (science.CHANNEL, science.plan),
    "vremelet": (vremelet.CHANNEL, vremelet.plan),
    "democracy": (democracy.CHANNEL, democracy.plan),
    "echo": (echo.CHANNEL, echo.plan),
    "temple": (temple.CHANNEL, temple.plan),
    "teni": (teni.CHANNEL, teni.plan),
    "editorial": (shared.EDITORIAL_CHANNEL, editorial_plan),
    "planet": (shared.PLANET_CHANNEL, lambda post: shared.read_planet_posts(json.dumps([post]))),
}
PREFIX = "scheduled-outbox-"
MANIFEST = "scheduled-outbox.json"
FINAL = shared.FINAL_STATUSES
MAX_ITEMS = 30
MAX_MANIFEST = 512 * 1024
POLL_SECONDS = 60
DISPATCH_TIMEOUT = 300
WORKER_SECONDS = 340 * 60
# A runner interrupted after the write-ahead reservation may have sent a post.
UNCERTAINTY_SECONDS = 900
ID_RE = re.compile(r"\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80}")
PLANET_ID_RE = re.compile(r"scheduled-[a-z0-9][a-z0-9-]{0,60}-\d{4}-\d{2}-\d{2}")
BRANCH_RE = re.compile(r"scheduled-outbox-([a-z]+)-([a-z0-9][a-z0-9-]{0,80})")
SHA_RE = re.compile(r"[a-f0-9]{40}")
github = shared.github


@dataclass(frozen=True)
class Item:
    route: str
    branch: str
    commit: str
    id: str
    at: float
    gap: int
    operation: tuple
    # Stable fingerprint makes conflicting reuse of the same ID detectable.
    digest: str
    history: dict | None = None


@dataclass
class Selection:
    item: Item | None
    due: float
    gate: float
    state: dict
    state_sha: str | None
    batches: dict
    receipts: dict


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("publish_at must be an ISO 8601 timestamp with timezone")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("publish_at requires explicit UTC offset or Z")
    return parsed.timestamp()


def decode(entry):
    if entry is None:
        return None
    if not isinstance(entry, dict) or entry.get("type") != "file" or entry.get("encoding") != "base64":
        raise ValueError("expected a regular JSON file")
    return json.loads(base64.b64decode(entry["content"], validate=False))


def read_json(path):
    entry = github("GET", f"contents/{path}?ref=main", allow_missing=True)
    return (decode(entry), entry["sha"]) if entry else (None, None)


def valid_id(route, ident):
    if not isinstance(ident, str):
        return False
    if route == "planet":
        valid, datepart = PLANET_ID_RE.fullmatch(ident), ident[-10:]
    else:
        valid, datepart = ID_RE.fullmatch(ident), ident[:10]
    if not valid:
        return False
    try:
        datetime.fromisoformat(datepart)
    except ValueError:
        return False
    return True


def parse_manifest(branch, commit, document):
    match = BRANCH_RE.fullmatch(branch)
    if not match or match[1] not in ROUTES or not SHA_RE.fullmatch(commit):
        raise ValueError("invalid scheduled branch or commit")
    route = match[1]
    if not isinstance(document, dict) or set(document) != {"version", "items"} or type(document["version"]) is not int or document["version"] != 1:
        raise ValueError("expected version:1 and items")
    entries = document["items"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ITEMS:
        raise ValueError("expected 1–30 scheduled items")
    ids = set()
    digests = set()
    items = []
    for row in entries:
        required = {"id", "publish_at", "min_gap_minutes", "post"}
        if not isinstance(row, dict) or not required <= set(row) or set(row) - required - {"history"}:
            raise ValueError("expected id, publish_at, min_gap_minutes and post")
        history = row.get("history")
        if history is not None:
            if not isinstance(history, dict) or set(history) != {"rubric", "date", "event", "source"}:
                raise ValueError("invalid review history metadata")
            if not all(isinstance(v, str) and v for v in history.values()):
                raise ValueError("invalid review history values")
            if not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", history["rubric"]) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", history["date"]):
                raise ValueError("invalid history rubric or date")
            datetime.fromisoformat(history["date"])
            source = urlsplit(history["source"])
            if source.scheme not in {"https", "http"} or not source.hostname or source.username or source.password:
                raise ValueError("history source must be a URL without credentials")
            if len(history["event"]) > 500 or len(history["source"]) > 2048:
                raise ValueError("history metadata too long")
        ident = row["id"]
        if not valid_id(route, ident) or ident in ids:
            raise ValueError("invalid or duplicate delivery ID")
        ids.add(ident)
        at = timestamp(row["publish_at"])
        gap = row["min_gap_minutes"]
        if type(gap) is not int or not 0 <= gap <= 1440:
            raise ValueError("min_gap_minutes must be an integer from 0 to 1440")
        # A scheduled item always means one new Telegram message, not a split,
        # edit, or multi-message batch. Existing route-specific planners are reused.
        post = row["post"]
        if route == "editorial":
            if not isinstance(post, str):
                raise ValueError("editorial post must be text")
        elif route == "planet":
            if not isinstance(post, (str, dict)):
                raise ValueError("planet post must be text or one object")
        elif not isinstance(post, dict) or "edit_message_id" in post:
            raise ValueError("post must be one new-post object")
        operations = ROUTES[route][1](post)
        if len(operations) != 1 or operations[0][0] not in {"sendMessage", "sendPhoto", "sendRichMessage"}:
            raise ValueError("scheduled item must produce exactly one new message")
        digest = hashlib.sha256(json.dumps(post, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        if digest in digests:
            raise ValueError("duplicate post in manifest")
        digests.add(digest)
        items.append(Item(route, branch, commit, ident, at,
                          max(gap, 30) * 60 if route == "planet" else gap * 60,
                          operations[0], digest, history))
    return items


def manifest_data(commit):
    # Read the exact commit, not files checked out from the outbox branch. Check
    # the Git mode before reading; the Contents API alone may dereference a symlink.
    tree = github("GET", f"git/commits/{commit}")["tree"]["sha"]
    entries = github("GET", f"git/trees/{tree}")["tree"]
    entry = next((e for e in entries if e["path"] == MANIFEST), None)
    if entry is None:
        return None  # branch created from main before adding its manifest
    if entry["type"] != "blob" or entry["mode"] not in {"100644", "100755"} or entry.get("size", 0) > MAX_MANIFEST:
        raise ValueError("manifest must be a regular, bounded JSON file")
    blob = github("GET", f"git/blobs/{entry['sha']}")
    if blob.get("encoding") != "base64":
        raise ValueError("unexpected manifest encoding")
    raw = base64.b64decode(blob["content"])
    if len(raw) > MAX_MANIFEST:
        raise ValueError("manifest exceeds size limit")
    return json.loads(raw)


def list_batches(route=None, manifest_cache=None):
    refs = github("GET", "git/matching-refs/heads/" + PREFIX)
    batches = {}
    for ref in refs:
        branch = ref["ref"].removeprefix("refs/heads/")
        match = BRANCH_RE.fullmatch(branch)
        if not match or match[1] not in ROUTES or (route and match[1] != route):
            continue
        commit = ref["object"]["sha"]
        try:
            key = (branch, commit)
            if manifest_cache is not None and key in manifest_cache:
                batches[branch] = manifest_cache[key]
                continue
            manifest = manifest_data(commit)
            if manifest is not None:
                batches[branch] = parse_manifest(branch, commit, manifest)
                if manifest_cache is not None:
                    manifest_cache[key] = batches[branch]
        except (ValueError, KeyError, TypeError, SystemExit) as exc:
            print(f"Skipped invalid/inaccessible batch {branch}: {exc}", flush=True)
    return batches


def receipt_path(item):
    return f".github/{item.route}-receipts/{item.id}.json"


def state_path(route):
    return f".github/scheduled-queue-state/{route}.json"


def route_state(route):
    state, sha = read_json(state_path(route))
    return state or {}, sha


def get_receipt(item, cache=None):
    key = (item.route, item.id)
    if cache is not None and key in cache:
        return cache[key]
    receipt, _ = read_json(receipt_path(item))
    if cache is not None and receipt and receipt.get("status") in FINAL:
        cache[key] = receipt
    return receipt


def selection(route, batches=None, cache=None, external_last=0, check_direct=True):
    """Select the earliest due unique item. A receipt means never retry that ID."""
    if route not in ROUTES:
        raise ValueError("invalid route")
    if batches is None:
        batches = list_batches(route)
    batches = {b: items for b, items in batches.items() if items[0].route == route}
    state, sha = route_state(route)
    gate = max(state.get("not_before_next", 0), external_last + (shared.PLANET_MIN_GAP_SECONDS if route == "planet" else 0))
    receipts = {}
    items = {}
    conflicted = set()
    for batch in batches.values():
        for item in batch:
            if item.id in items:
                # Duplicate ID across manifests: don't choose conflicting payload,
                # dates or publication parameters. Exact duplicate aliases remain safe.
                previous = items[item.id]
                if (previous.digest, previous.at, previous.gap) != (item.digest, item.at, item.gap):
                    conflicted.add(item.id)
            else:
                items[item.id] = item
    candidates = []
    digest_ids = {}
    for item in items.values():
        digest_ids.setdefault(item.digest, set()).add(item.id)
    for ids in digest_ids.values():
        if len(ids) > 1:
            conflicted.update(ids)
    for ident, item in items.items():
        receipt = get_receipt(item, cache)
        receipts[ident] = receipt
        if receipt is not None or ident in conflicted:
            if ident in conflicted:
                print(f"Conflicting or duplicate scheduled post {route}/{ident}; skipping", flush=True)
            continue
        due = max(item.at, gate, state.get("last_finished_at", 0) + item.gap)
        candidates.append((due, item.at, item.id, item))
    for due, _, ident, item in sorted(candidates, key=lambda x: x[:3]):
        if check_direct and github("GET", f"git/ref/heads/{route}-outbox-{ident}", allow_missing=True):
            print(f"Direct outbox exists for {route}/{ident}; skipping", flush=True)
            continue
        return Selection(item, due, gate, state, sha, batches, receipts)
    return Selection(None, float("inf"), gate, state, sha, batches, receipts)


def write_state(route, value, sha=None):
    return shared.save_receipt(f"contents/{state_path(route)}", value, sha, "Record scheduled channel spacing")


def atomic_claim(item, state):
    # Never use the normal retry/update helper to create a claim. A concurrent
    # writer's receipt must not be overwritten. No receipt SHA = create only.
    path = f"contents/{receipt_path(item)}"
    result = github("PUT", path, {
        "branch": "main",
        "message": f"Claim scheduled {item.route} delivery {item.id}",
        "content": base64.b64encode(json.dumps(state).encode()).decode(),
    })
    return result["content"]["sha"]


def verify(route):
    if route == "science":
        science.verify_access()
    else:
        shared.check_permissions(ROUTES[route][0])


def send(route, operation):
    method, params = operation
    if route == "echo" and method == "sendPhoto":
        images = echo.prepare_images([operation])
        if images.get(1):
            return echo.send_photo_file(params, images[1])
    return shared.telegram(method, chat_id=ROUTES[route][0], **params)


def record_history(item, message_id):
    """Optional metadata only: append through the Contents API with SHA checks."""
    if not item.history:
        return
    h = item.history
    path = f"contents/review-history/{h['rubric']}.jsonl"
    url = f"https://t.me/{ROUTES[item.route][0].lstrip('@')}/{message_id}"
    row = {k: h[k] for k in ("date", "event", "source")}
    row.update(status="published", approved_by_user=True, telegram=url)
    for attempt in range(3):
        current = github("GET", f"{path}?ref=main", allow_missing=True)
        old = base64.b64decode(current["content"]).decode("utf-8") if current else ""
        if any(json.loads(line).get("telegram") == url for line in old.splitlines() if line.strip()):
            return
        contents = (old.rstrip(chr(10)) + chr(10) if old else "") + json.dumps(row, ensure_ascii=False) + chr(10)
        payload = {"branch": "main", "message": f"Record scheduled publication {item.id}",
                   "content": base64.b64encode(contents.encode()).decode()}
        if current:
            payload["sha"] = current["sha"]
        try:
            github("PUT", path, payload)
            return
        except SystemExit:
            if attempt == 2:
                raise


def cleanup(plan):
    # Only remove a branch when every ID has a final receipt. An interrupted,
    # invalid or blocked batch remains available for diagnosis.
    for branch, items in plan.batches.items():
        if all((plan.receipts.get(i.id) or {}).get("status") in FINAL for i in items):
            shared.delete_outbox(branch, items[0].commit)


def publish_once(route, external_last=0, now=None):
    """Run under the route's existing publication lock. Zero or one post."""
    now = time.time() if now is None else now
    plan = selection(route, external_last=external_last)
    item = plan.item
    if item is None:
        cleanup(plan)
        return None
    if plan.due > now:
        return plan.due
    # Recheck immutable batch, receipt and direct branch at the last possible moment.
    head = github("GET", f"git/ref/heads/{item.branch}", allow_missing=True)
    if not head or head["object"]["sha"] != item.commit or get_receipt(item) is not None:
        return time.time()
    if github("GET", f"git/ref/heads/{route}-outbox-{item.id}", allow_missing=True):
        return time.time()
    verify(route)
    attempt = time.time()
    state = {"status": "sending", "count": 1, "message_ids": [], "items": [],
             "run_id": os.environ.get("GITHUB_RUN_ID", "local"),
             "scheduled_batch": item.branch, "outbox_commit": item.commit,
             "post_sha256": item.digest, "scheduled_at": item.at, "attempted_at": attempt}
    receipt_sha = atomic_claim(item, state)
    # Write-ahead spacing reservation. If a runner dies, the next worker waits
    # conservatively; the claimed ID is never sent again.
    reservation = dict(plan.state, last_finished_at=attempt + UNCERTAINTY_SECONDS,
                       not_before_next=attempt + UNCERTAINTY_SECONDS + item.gap,
                       last_id=item.id)
    state_sha = write_state(route, reservation, plan.state_sha)
    previous = plan.state
    try:
        result = send(route, item.operation)
    except shared.TelegramRejected as exc:
        record = {"index": 1, "status": "failed", "error": str(exc)}
    except shared.TelegramUnconfirmed as exc:
        record = {"index": 1, "status": "unconfirmed", "error": str(exc)}
    else:
        record = {"index": 1, "status": "published", "message_id": result["message_id"]}
        state["message_ids"].append(result["message_id"])
    finished = time.time()
    state["items"] = [record]
    state["status"] = record["status"]
    state["finished_at"] = finished
    shared.save_receipt(f"contents/{receipt_path(item)}", state, receipt_sha, "Record scheduled delivery result")
    # Explicit rejection means nothing was published; restore preceding gap.
    if record["status"] == "failed":
        write_state(route, previous, state_sha)
    else:
        write_state(route, {"last_id": item.id, "last_finished_at": finished,
                            "not_before_next": finished + item.gap}, state_sha)
    print(f"Scheduled {route}/{item.id}: {record['status']}", flush=True)
    if record["status"] == "published" and item.history:
        try:
            record_history(item, record["message_id"])
        except (SystemExit, ValueError, KeyError) as exc:
            print(f"Confirmed delivery; optional history update failed: {exc}", flush=True)
    plan.receipts[item.id] = state
    cleanup(plan)
    return finished


def dispatch_due():
    """Unprivileged coordinator: wake workers while batches are pending.

    No Telegram token here. Cron is a recovery trigger, not the clock that has
    to land exactly on a requested minute. A live coordinator waits/polls.
    """
    deadline = time.monotonic() + WORKER_SECONDS
    recent = {}
    announced = {}
    cache = {}
    manifest_cache = {}
    while True:
        try:
            batches = list_batches(manifest_cache=manifest_cache)
        except SystemExit as exc:
            print(f"Queue discovery temporarily failed: {exc}", flush=True)
            if time.monotonic() >= deadline:
                raise
            time.sleep(POLL_SECONDS)
            continue
        if not batches:
            return
        routes = sorted({items[0].route for items in batches.values()})
        any_pending = False
        for route in routes:
            try:
                plan = selection(route, batches, cache)
            except (SystemExit, ValueError) as exc:
                print(f"Queue check for {route} temporarily failed: {exc}", flush=True)
                any_pending = True
                continue
            if plan.item is None:
                continue
            any_pending = True
            now = time.time()
            key = (route, plan.item.id)
            notice = (plan.item.id, plan.due)
            if announced.get(route) != notice:
                print(f"Next {route}/{plan.item.id} due {datetime.fromtimestamp(plan.due).astimezone().isoformat()}", flush=True)
                announced[route] = notice
            if plan.due <= now and now - recent.get(key, 0) >= DISPATCH_TIMEOUT:
                if route == "planet":
                    # Existing planet worker owns this channel and integrates
                    # explicit scheduled posts alongside automatic rubric posts.
                    path = "actions/workflows/publish-review.yml/dispatches"
                    inputs = {"queue": "planet"}
                else:
                    path = "actions/workflows/scheduled-delivery.yml/dispatches"
                    inputs = {"route": route}
                try:
                    github("POST", path, {"ref": "main", "inputs": inputs})
                except SystemExit as exc:
                    print(f"Dispatch {route} failed: {exc}; will retry", flush=True)
                recent[key] = now
        if not any_pending:
            return
        if time.monotonic() >= deadline:
            # GitHub allows workflow_dispatch from GITHUB_TOKEN.
            github("POST", "actions/workflows/scheduled-dispatcher.yml/dispatches",
                   {"ref": "main", "inputs": {"action": "run"}})
            return
        time.sleep(min(POLL_SECONDS, max(1, deadline - time.monotonic())))


def audit():
    batches = list_batches()
    for route in sorted({items[0].route for items in batches.values()}):
        plan = selection(route, batches)
        print(f"{route}: {len(plan.batches)} batches; next={plan.item.id if plan.item else 'none'}")


if __name__ == "__main__":
    command = sys.argv[1]
    if command == "dispatch":
        dispatch_due()
    elif command == "deliver":
        route = sys.argv[2]
        if route == "planet":
            raise SystemExit("Planet delivery belongs to its existing serialized worker.")
        publish_once(route)
    elif command == "audit":
        audit()
    else:
        raise SystemExit("Unknown subcommand")
