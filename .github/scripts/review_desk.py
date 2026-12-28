#!/usr/bin/env python3
"""Рабочий стол разборов новостей для любого агента: только Python и git.

  feed                              свежая лента с момента последнего разбора
  check ФАЙЛ                        проверка текста поста без отправки
  publish ФАЙЛ ID СОБЫТИЕ ЖУРНАЛ    публикация одобренного поста и запись в журнал
  queue ФАЙЛ.json                   публикация одного поста, которому пришло время
  selftest

ID: ГГГГ-ММ-ДД-тема. СОБЫТИЕ: часть поля event, которая есть ровно в одной строке
журнала. ЖУРНАЛ: ai, devices или neurointerface.
Очередь: [{"at": "2026-12-29T14:09+03:00", "file": "...", "id": "...", "event": "...", "journal": "ai"}]
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
FINAL = {"published", "partial", "unconfirmed", "failed"}
JOURNALS = {"ai", "devices", "neurointerface"}
CHANNEL = "https://t.me/science_frontir_news/"


def git(*args, cwd=ROOT, check=True):
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if check and result.returncode:
        raise SystemExit(f"git {args[0]}: {result.stderr.strip()}")
    return result.stdout if result.returncode == 0 else None


def problems(text):
    import publish_science
    found = []
    lines = text.split("\n")
    title = re.fullmatch(r"\*\*(.+)\*\*", lines[0].strip())
    if not title:
        found.append("первая строка должна быть заголовком в **звёздочках**")
    elif len(title[1]) > 95:
        found.append(f"заголовок {len(title[1])} знаков, нужно примерно до 90")
    if "—" in text:
        found.append("в тексте есть длинное тире")
    links = [line for line in lines if "](" in line]
    if not links:
        found.append("нет ссылки на источник")
    for line in links:
        if not re.fullmatch(r"🔗 \[[^\]]+\]\(https://\S+\)", line.strip()):
            found.append(f"ссылка должна стоять на своей строке в виде 🔗 [Название](https://...): {line[:60]}")
    try:
        publish_science.plan([{"text": text}])
    except (SystemExit, Exception) as error:
        found.append(f"скрипт отправки не принимает текст: {error}")
    return found


def receipt(post_id):
    git("fetch", "-q", "origin", "main")
    raw = git("show", f"origin/main:.github/science-receipts/{post_id}.json", check=False)
    return json.loads(raw) if raw else None


def mark(text, event, message_id):
    lines = text.split("\n")
    rows = [i for i, line in enumerate(lines) if line.strip() and event in json.loads(line)["event"]]
    if len(rows) != 1:
        raise SystemExit(f"событие найдено в журнале {len(rows)} раз, нужно ровно 1")
    row = json.loads(lines[rows[0]])
    if row.get("delivery") == "telegram_native":
        raise SystemExit("пост уже стоит в отложенных сообщениях Telegram: второй раз не отправляй")
    row.update(status="published", approved_by_user=True, telegram=CHANNEL + str(message_id))
    lines[rows[0]] = json.dumps(row, ensure_ascii=False)
    return "\n".join(lines)


class Tree:
    """Отдельная копия main: рабочая папка агента не меняется."""

    def __enter__(self):
        self.base = Path(tempfile.mkdtemp())
        self.path = self.base / "tree"
        git("fetch", "-q", "origin", "main")
        git("worktree", "add", "-q", "--detach", str(self.path), "origin/main")
        return self.path

    def __exit__(self, *_):
        git("worktree", "remove", "--force", str(self.path), check=False)
        shutil.rmtree(self.base, ignore_errors=True)


def record(post_id, event, journal, message_id):
    for _ in range(4):
        with Tree() as tree:
            path = tree / "review-history" / f"{journal}.jsonl"
            path.write_text(mark(path.read_text(encoding="utf-8"), event, message_id), encoding="utf-8", newline="\n")
            if not git("status", "--porcelain", cwd=tree):
                return
            git("commit", "-qam", f"Journal: {post_id} published (/{message_id})", cwd=tree)
            if git("push", "-q", "origin", "HEAD:refs/heads/main", cwd=tree, check=False) is not None:
                return
        time.sleep(3)
    raise SystemExit("пост вышел, но журнал не записался: повтори ту же команду, второй раз пост не уйдёт")


def publish(file, post_id, event, journal):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d-[a-z0-9-]+", post_id) or journal not in JOURNALS:
        raise SystemExit("неверный ID или журнал")
    text = Path(file).read_text(encoding="utf-8").strip()
    if problems(text):
        raise SystemExit("\n".join(problems(text)))
    done, branch = receipt(post_id), f"science-outbox-{post_id}"
    mark(git("show", f"origin/main:review-history/{journal}.jsonl"), event, 0)
    if not done:
        if git("ls-remote", "origin", f"refs/heads/{branch}"):
            raise SystemExit("ветка уже отправлена, квитанции ещё нет: смотри Actions, не отправляй заново")
        with Tree() as tree:
            (tree / "science-outbox.json").write_text(json.dumps([{"text": text}], ensure_ascii=False, indent=1), encoding="utf-8")
            git("add", "science-outbox.json", cwd=tree)
            git("commit", "-qm", f"Science News: {post_id}", cwd=tree)
            git("push", "-q", "origin", f"HEAD:refs/heads/{branch}", cwd=tree)
        for _ in range(40):
            time.sleep(6)
            done = receipt(post_id)
            if done and done.get("status") in FINAL:
                break
    print("КВИТАНЦИЯ", json.dumps(done, ensure_ascii=False))
    if not done or done.get("status") != "published":
        raise SystemExit("публикация не подтверждена: действуй по разделу AGENTS.md о квитанциях")
    record(post_id, event, journal, done["message_ids"][0])
    print("ВЫШЛО", CHANNEL + str(done["message_ids"][0]))


def queue(file):
    now = datetime.now(timezone.utc)
    for job in sorted(json.loads(Path(file).read_text(encoding="utf-8")), key=lambda j: datetime.fromisoformat(j["at"])):
        if datetime.fromisoformat(job["at"]) > now:
            break
        if (receipt(job["id"]) or {}).get("status") not in FINAL:
            return publish(job["file"], job["id"], job["event"], job["journal"])
    print("Сейчас публиковать нечего.")


def feed():
    git("fetch", "-q", "origin", "main")
    names = git("ls-tree", "-r", "--name-only", "origin/main", ".github/review-coverage/ainews/").split()
    last = max(json.loads(row)["window_to"] for name in names if name.endswith("-slot.jsonl")
               for row in git("show", f"origin/main:{name}").splitlines() if '"window_to"' in row)
    start = datetime.now(timezone.utc).isoformat()
    fresh = False
    if shutil.which("gh"):
        fresh = subprocess.run(["gh", "workflow", "run", "collect-ai-news.yml", "--ref", "main"], cwd=ROOT).returncode == 0
    folder = Path(tempfile.mkdtemp())
    for _ in range(30 if fresh else 1):
        if fresh:
            time.sleep(8)
        git("fetch", "-q", "origin", "+ai-news-feed:refs/remotes/origin/ai-news-feed")
        for name in ("items.jsonl", "status.json"):
            (folder / name).write_text(git("show", f"origin/ai-news-feed:{name}"), encoding="utf-8")
        if json.loads((folder / "status.json").read_text(encoding="utf-8"))["checked_at"] > start:
            break
    else:
        print("ВНИМАНИЕ: свежий сбор не запущен, посмотри checked_at и запусти collect-ai-news.yml в Actions")
    print("Новое после", last, flush=True)
    subprocess.run([sys.executable, str(Path(__file__).with_name("collect_ai_news.py")), "since", str(folder), last], check=True)


def selftest():
    good = "**Учёные нашли воду**\n\nТекст.\n\n🔗 [Статья](https://example.org/a)"
    assert not problems(good), problems(good)
    assert problems(good.replace("🔗 ", "")) and problems(good.replace("**", "")) and problems(good + " · [Б](https://b.org)")
    log = '{"event": "Вода на Луне", "status": "approved"}\n{"event": "Марс", "status": "found"}\n'
    row = json.loads(mark(log, "Вода", 7).split("\n")[0])
    assert row["status"] == "published" and row["telegram"].endswith("/7")
    log += '{"event": "Титан", "delivery": "telegram_native"}\n'
    for bad in ("а", "Венера", "Титан"):
        try:
            mark(log, bad, 1)
        except SystemExit:
            continue
        raise AssertionError(bad)
    print("ok")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    command, args = (sys.argv[1:2] or [""])[0], sys.argv[2:]
    if command == "check" and len(args) == 1:
        issues = problems(Path(args[0]).read_text(encoding="utf-8").strip())
        print("\n".join(issues) or "Текст можно показывать.")
        sys.exit(bool(issues))
    elif command == "publish" and len(args) == 4:
        publish(*args)
    elif command == "queue" and len(args) == 1:
        queue(args[0])
    elif command in ("feed", "selftest") and not args:
        {"feed": feed, "selftest": selftest}[command]()
    else:
        sys.exit(__doc__)
