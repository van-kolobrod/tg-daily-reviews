"""Manual delivery to Echo Rus; no posts on the permissions path."""
import base64
import json
import os
from pathlib import Path
import re
import sys
import shutil
import subprocess
import tempfile
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from publish_reviews import telegram, check_permissions, github, delete_outbox, plan_post

CHANNEL = "@ekho_rusi"
INPUT = Path("echo-outbox.json")
BRANCH = re.compile(r"echo-outbox-(\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]{0,80})")



MAX_DOWNLOAD = 20 * 1024 * 1024
MAX_PHOTO = 10 * 1024 * 1024


def download_photo(url):
    """Fetch approved external image without sending Telegram credentials."""
    parsed = urlsplit(url)
    request = Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; EchoRusPublisher/1.0)",
        "Accept": "image/*,*/*;q=0.5",
        "Referer": f"{parsed.scheme}://{parsed.netloc}/",
    })
    with urlopen(request, timeout=20) as response:
        if urlsplit(response.geturl()).scheme != "https":
            raise ValueError("Non-HTTPS image redirect.")
        data = response.read(MAX_DOWNLOAD + 1)
    if not data or len(data) > MAX_DOWNLOAD:
        raise ValueError("Image is empty or exceeds download limit.")
    # Ensure the runtime dependency is available before normalizing photos.
    converter = shutil.which("magick") or shutil.which("convert")
    if not converter:
        subprocess.run(["sudo", "apt-get", "update", "-qq"], check=True, timeout=90)
        subprocess.run(["sudo", "apt-get", "install", "-y", "-qq", "imagemagick"], check=True, timeout=120)
        converter = shutil.which("magick") or shutil.which("convert")
    if not converter:
        raise RuntimeError("ImageMagick installation failed.")
    with tempfile.TemporaryDirectory() as directory:
        source = Path(directory) / "source.img"
        source.write_bytes(data)
        # Restrict to raster signatures before passing untrusted data to a decoder.
        if data.startswith(b"\xff\xd8\xff"):
            kind = "jpeg"
        elif data.startswith(b"\x89PNG\r\n\x1a\n"):
            kind = "png"
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            kind = "webp"
        elif data.startswith((b"GIF87a", b"GIF89a")):
            kind = "gif"
        else:
            raise ValueError("URL did not return a supported raster image.")
        result = subprocess.run(
            [converter, "-limit", "memory", "128MiB", "-limit", "map", "256MiB",
             f"{kind}:{source}[0]", "-auto-orient", "-background", "white",
             "-alpha", "remove", "-alpha", "off", "-resize", "2000x2000>",
             "-strip", "-quality", "88", "jpeg:-"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30, check=True,
        ).stdout
    if not result.startswith(b"\xff\xd8\xff") or len(result) > MAX_PHOTO:
        raise ValueError("Converted photo is invalid or too large.")
    return result


def multipart_photo(params, image, boundary):
    chunks = []
    for key, value in params.items():
        if key == "photo":
            continue
        chunks.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
            .encode("ascii") + str(value).encode("utf-8") + b"\r\n"
        )
    chunks.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; '
        'filename="photo.jpg"\r\nContent-Type: image/jpeg\r\n\r\n'
        .encode("ascii") + image + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(chunks)


def send_photo_file(params, image):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    if not token:
        raise SystemExit("Missing Telegram bot token.")
    boundary = "echo-" + uuid.uuid4().hex
    request = Request(
        f"https://api.telegram.org/bot{token}/sendPhoto",
        data=multipart_photo({"chat_id": CHANNEL, **params}, image, boundary),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    try:
        with urlopen(request, timeout=60) as response:
            result = json.load(response)
    except HTTPError as error:
        result = json.load(error)
    except (URLError, TimeoutError):
        raise SystemExit("Telegram sendPhoto did not return a response; check delivery before retrying.") from None
    if not result.get("ok"):
        description = str(result.get("description", "Telegram returned an error."))
        raise SystemExit("sendPhoto: " + description.replace(token, "[redacted]"))
    return result["result"]


def prepare_images(operations):
    images = {}
    for index, (method, params) in enumerate(operations, 1):
        if method != "sendPhoto":
            continue
        try:
            images[index] = download_photo(params["photo"])
        except Exception as error:
            raise SystemExit(f"Photo {index} preflight failed: {type(error).__name__}: {error}") from None
        print(f"Photo {index} downloaded and normalized ({len(images[index])} bytes).", flush=True)
    return images


def plan(data):
    posts = data if isinstance(data, list) else [data]
    if not posts or len(posts) > 30 or any(not isinstance(p, dict) for p in posts):
        raise ValueError("Expected 1–30 Echo Rus post objects.")
    if len({p.get("text", "") for p in posts if isinstance(p.get("text"), str)}) != len(posts):
        raise ValueError("Invalid or duplicate post text.")
    return [op for p in posts for op in plan_post(p, allow_split=False)]


def save_receipt(path, state, sha=None):
    payload = {
        "branch": "main",
        "message": "Record Echo Rus delivery status",
        "content": base64.b64encode(json.dumps(state).encode("utf-8")).decode("ascii"),
    }
    if sha is not None:
        payload["sha"] = sha
    return github("PUT", path, payload)["content"]["sha"]


def publish():
    branch = os.environ["GITHUB_REF_NAME"]
    match = BRANCH.fullmatch(branch)
    if not match:
        raise SystemExit("Unexpected Echo Rus outbox branch.")
    if not INPUT.is_file() or INPUT.is_symlink():
        raise SystemExit("Expected a regular echo-outbox.json file.")
    operations = plan(json.loads(INPUT.read_text(encoding="utf-8")))
    commit = os.environ["GITHUB_SHA"]
    path = f"contents/.github/echo-receipts/{match.group(1)}.json"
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
    images = prepare_images(operations)
    state = {"status": "sending", "count": len(operations), "message_ids": [], "run_id": os.environ["GITHUB_RUN_ID"]}
    sha = save_receipt(path, state)
    for index, (method, params) in enumerate(operations, 1):
        result = (send_photo_file(params, images[index]) if method == "sendPhoto"
                  else telegram(method, chat_id=CHANNEL, **params))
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
    body = multipart_photo({"chat_id": CHANNEL, "photo": photo, "caption": "тест"}, b"\xff\xd8\xffTEST", "test-boundary")
    assert b'filename="photo.jpg"' in body and b"\xff\xd8\xffTEST" in body
    assert "тест".encode("utf-8") in body and photo.encode() not in body
    assert body.endswith(b"--test-boundary--\r\n")
    print("Echo Rus format and multipart tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
