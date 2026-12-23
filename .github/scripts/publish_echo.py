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

from publish_reviews import PHOTO_UPLOAD_TIMEOUT_SECONDS, TelegramRejected, TelegramUnconfirmed, telegram, check_permissions, github, delete_outbox, plan_post, deliver_outbox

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
        with urlopen(request, timeout=PHOTO_UPLOAD_TIMEOUT_SECONDS) as response:
            result = json.load(response)
    except HTTPError as error:
        try:
            result = json.load(error)
        except ValueError:
            raise TelegramUnconfirmed(f"Telegram sendPhoto returned HTTP {error.code} without details.") from None
    except (OSError, ValueError):
        raise TelegramUnconfirmed("Telegram sendPhoto did not return a response.") from None
    if not result.get("ok"):
        description = str(result.get("description", "Telegram returned an error."))
        raise TelegramRejected("sendPhoto: " + description.replace(token, "[redacted]"))
    return result["result"]


def prepare_images(operations):
    images = {}
    for index, (method, params) in enumerate(operations, 1):
        if method != "sendPhoto":
            continue
        try:
            images[index] = download_photo(params["photo"])
        except Exception as error:
            # Telegram will try the URL itself; a bad image must not stop the batch.
            print(f"Photo {index} preflight failed ({type(error).__name__}: {error}); sending by URL.", flush=True)
            continue
        print(f"Photo {index} downloaded and normalized ({len(images[index])} bytes).", flush=True)
    return images


def plan(data):
    posts = data if isinstance(data, list) else [data]
    if not posts or len(posts) > 30 or any(not isinstance(p, dict) for p in posts):
        raise ValueError("Expected 1–30 Echo Rus post objects.")
    if len({p.get("text", "") for p in posts if isinstance(p.get("text"), str)}) != len(posts):
        raise ValueError("Invalid or duplicate post text.")
    return [op for p in posts for op in plan_post(p, allow_split=False)]




def publish():
    deliver_outbox(
        channel=CHANNEL, label="Echo Rus", receipts="echo-receipts",
        branch_pattern=BRANCH.pattern, input_path=INPUT, plan=plan,
        verify=lambda: check_permissions(CHANNEL),
        prepare=prepare_images,
        send=lambda index, method, params, images: (
            send_photo_file(params, images[index]) if images.get(index)
            else telegram(method, chat_id=CHANNEL, **params)),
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
    body = multipart_photo({"chat_id": CHANNEL, "photo": photo, "caption": "тест"}, b"\xff\xd8\xffTEST", "test-boundary")
    assert b'filename="photo.jpg"' in body and b"\xff\xd8\xffTEST" in body
    assert "тест".encode("utf-8") in body and photo.encode() not in body
    assert body.endswith(b"--test-boundary--\r\n")
    print("Echo Rus format and multipart tests passed.")


if __name__ == "__main__":
    {"permissions": lambda: check_permissions(CHANNEL), "selftest": selftest, "publish": publish}[sys.argv[1]]()
