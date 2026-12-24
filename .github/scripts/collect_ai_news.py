"""Hourly collector of AI news headlines. Uses no model tokens and no secrets.

Reads lab news pages, GitHub and Hugging Face organisations, OpenRouter, two
public Telegram channels, plus two side topics: brain-computer interfaces and
unusual new devices. Keeps only headline, link and date of what is new.

Usage: collect_ai_news.py collect DIR | since DIR ISO_TIME | selftest
"""
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import gzip
import html
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urljoin, urlsplit
import urllib.request
import xml.etree.ElementTree as ET

AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
KEEP_DAYS = 14      # how long items stay in items.jsonl
FRESH_DAYS = 3      # an older dated item is remembered but not reported
SHARE_SHIFT = 5.0   # percentage points of OpenRouter tokens per vendor

FEEDS = {
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google AI": "https://blog.google/technology/ai/rss/",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Google Research": "https://research.google/blog/rss/",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
    "METR": "https://metr.org/feed.xml",
    "George Hotz": "https://geohot.github.io/blog/feed.xml",
    "Simon Willison": "https://simonwillison.net/atom/everything/",
    "Interconnects": "https://www.interconnects.ai/feed",
    "Sebastian Raschka": "https://magazine.sebastianraschka.com/feed",
    "Import AI": "https://jack-clark.net/feed/",
    "Boris Cherny": "https://borischerny.com/feed.xml",
    "One Useful Thing": "https://www.oneusefulthing.org/feed",
    "Understanding AI": "https://www.understandingai.org/feed",
    "Zvi Mowshowitz": "https://thezvi.wordpress.com/feed/",
    "Alignment Forum": "https://www.alignmentforum.org/feed.xml",
    "The Decoder": "https://the-decoder.com/feed/",
    "IEEE Spectrum AI": "https://spectrum.ieee.org/feeds/topic/artificial-intelligence.rss",
    "Microsoft Research": "https://www.microsoft.com/en-us/research/blog/feed/",
    "AIhub": "https://aihub.org/feed/",
    "Hacker News 300+": "https://hnrss.org/frontpage?points=300",
}
# source: (page, pattern of article paths)
PAGES = {
    "Anthropic News": ("https://www.anthropic.com/news", r"/news/[\w.-]+"),
    "Anthropic Research": ("https://www.anthropic.com/research", r"/research/[\w.-]+"),
    "Anthropic Engineering": ("https://www.anthropic.com/engineering", r"/(?:engineering|research)/[\w.-]+"),
    "Mistral": ("https://mistral.ai/news/", r"/news/[\w.-]+"),
    "Thinking Machines": ("https://thinkingmachines.ai/blog/", r"/(?:blog|news)/[\w.‑-]+"),
    "DeepSeek": ("https://api-docs.deepseek.com/", r"/news/[\w.-]+"),
    "Andon Labs": ("https://andonlabs.com/publications", r"/blog/[\w.-]+"),
    "Epoch AI": ("https://epoch.ai/gradient-updates", r"/gradient-updates/[\w.-]+"),
    "ARC Prize": ("https://arcprize.org/blog", r"/blog/[\w.-]+"),
    "Anthropic Alignment": ("https://alignment.anthropic.com/", r"/20\d\d/[\w.-]+/?"),
    "Transformer Circuits": ("https://transformer-circuits.pub/", r"/20\d\d/[\w.-]+/(?:index\.html)?"),
    "Anthropic Red Team": ("https://www.anthropic.com/research/team/frontier-red-team", r"/research/[\w.-]+"),
    "Physical Intelligence": ("https://www.pi.website/blog", r"/blog/[\w.-]+"),
    "Palisade Research": ("https://palisaderesearch.org/blog", r"/blog/[\w.-]+"),
    "Apollo Research": ("https://www.apolloresearch.ai/blog", r"/blog/[\w.-]+"),
    "Ai2": ("https://allenai.org/blog", r"/blog/[\w.-]+"),
    "Sakana AI": ("https://sakana.ai/blog/", r"/[\w.-]+/"),
}
# Links to press articles on other sites, without social networks.
PRESS = r"https://(?!(?:[\w-]+\.)*(?:{own}|linkedin|twitter|x|instagram|facebook|bsky|threads|google|apple)\.)[^/]+/.{{12,}}"
# Brain-computer interfaces: a separate topic that is never published without the user's approval.
BCI_FEEDS = {
    "Inside BCI": "https://insidebci.com/rss.xml",
    "Paradromics": "https://paradromics.com/feed/",
    "CorTec": "https://cortec-neuro.com/news.rss",
    "Blackrock Neurotech": "https://blackrockneurotech.com/feed/",
    "INBRAIN": "https://www.inbrain.tech/feed/",
    "ONWARD": "https://www.onwd.com/feed/",
    "Clinatec": "https://fonds-clinatec.fr/feed/",
}
BCI_PAGES = {
    "Neuralink": ("https://neuralink.com/updates/", r"/updates/[\w.-]+|" + PRESS.format(own="neuralink")),
    "Science Corp": ("https://science.xyz/news/", r"/news/[\w.-]+"),
    "Synchron": ("https://synchron.com/news", r"/news/[\w.-]+|" + PRESS.format(own="synchron")),
    "Precision Neuroscience": ("https://www.precisionneuro.io/articles/press",
                               r"/articles/(?!press$)[\w.-]+|" + PRESS.format(own="precisionneuro")),
    "NeuroXess": ("https://www.neuroxess.com/news/", r"/news/[\w.-]+"),
    "StairMed": ("https://www.stairmed.com/", r"/news/[\w.-]+"),
}
# Single pages without a list of posts: a new heading is the news.
BCI_HEADINGS = {"Merge Labs": "https://www.merge.io/blog"}
# Sites whose pages the script cannot read, but which publish a sitemap: a new address is the news.
BCI_SITEMAPS = {"Neuracle": ("https://www.neuracle.cn/sitemap.xml", r"/newsinfo/\d+\.html")}
# Unusual new devices and ways of making things that ordinary people can get.
DEVICE_FEEDS = {
    "3D Printing Industry": "https://3dprintingindustry.com/feed/",
    "VoxelMatters": "https://www.voxelmatters.com/feed/",
    "3Dnatives": "https://www.3dnatives.com/en/feed/",
    "Tom's Hardware 3D": "https://www.tomshardware.com/feeds/tag/3d-printing",
    "3DToday": "https://3dtoday.ru/rss",
    "New Atlas": "https://newatlas.com/index.rss",
    "CNX Software": "https://www.cnx-software.com/feed/",
    "Hackaday": "https://hackaday.com/feed/",
    "Make": "https://makezine.com/feed/",
    "IEEE Spectrum Robotics": "https://spectrum.ieee.org/feeds/topic/robotics.rss",
    "IEEE Spectrum Consumer Electronics": "https://spectrum.ieee.org/feeds/topic/consumer-electronics.rss",
    "Liliputing": "https://liliputing.com/feed/",
    "TechCrunch Gadgets": "https://techcrunch.com/category/gadgets/feed/",
    "TechCrunch Hardware": "https://techcrunch.com/category/hardware/feed/",
}
# Robots: mostly Chinese and industry news that AI and gadget feeds miss.
ROBOT_FEEDS = {
    "Humanoid Guide": "https://humanoid.guide/feed/",
    "Pandaily": "https://pandaily.com/feed/",
    "TechNode": "https://technode.com/feed/",
    "SCMP Tech": "https://www.scmp.com/rss/36/feed",
    "CGTN Sci-Tech": "https://www.cgtn.com/subscribe/rss/section/tech-sci.xml",
    "Robohub": "https://robohub.org/feed/",
    "TechXplore Robotics": "https://techxplore.com/rss-feed/robotics-news/",
}
# Side topics are listed for the user and never published without approval.
TOPICS = {
    **dict.fromkeys([*BCI_FEEDS, *BCI_PAGES, *BCI_HEADINGS, *BCI_SITEMAPS], "bci"),
    **dict.fromkeys(DEVICE_FEEDS, "devices"),
    **dict.fromkeys(ROBOT_FEEDS, "robots"),
}
SECTION_PATHS = {"/news/announcements", "/news/features"}
CHANNELS = ["turboproject", "data_secrets", "singularityp0int"]
GITHUB_ORGS = [
    "openai", "anthropics", "google-deepmind", "google-research", "facebookresearch", "deepseek-ai",
    "QwenLM", "mistralai", "NVIDIA", "microsoft", "huggingface", "thinking-machines-lab",
]
GITHUB_COMMITS = ["openai/math"]
HF_ORGS = ["openai", "google", "meta-llama", "deepseek-ai", "Qwen", "mistralai", "nvidia", "microsoft"]


def fetch(url, headers=None):
    request = urllib.request.Request(url, headers={"User-Agent": AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        body = response.read()
    if body[:2] == b"\x1f\x8b":  # some servers compress without being asked
        body = gzip.decompress(body)
    return body.decode("utf-8", "replace")


def clean(text, limit=200):
    text = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def to_iso(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")


def item(url, title, published=None, **extra):
    return {"id": url, "url": url, "title": clean(title), "published": to_iso(published), **extra}


def parse_feed(text, base):
    found = []
    text = text.lstrip()
    try:
        root = ET.fromstring(text)
    except ET.ParseError:  # some feeds use namespace prefixes they never declare
        root = ET.fromstring(re.sub(r"(</?|\s)[A-Za-z][\w.-]*:(?=[A-Za-z][\w.-]*[\s=/>])", r"\1", text))
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        fields = {}
        for child in node:
            name = child.tag.rsplit("}", 1)[-1]
            fields.setdefault(name, (child.text or child.get("href") or "").strip())
        if fields.get("link"):
            date = fields.get("pubDate") or fields.get("published") or fields.get("updated")
            found.append(item(urljoin(base, fields["link"]), fields.get("title", ""), date))
    return found


def find_date(text):
    """Date written as 'Dec 8, 2026', 'December 8, 2026' or '2026.12.10'."""
    match = re.search(r"\b(20\d\d)[.-](\d{1,2})[.-](\d{1,2})\b", text)
    if match:
        parts = [int(x) for x in match.groups()]
    else:
        match = re.search(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}), (20\d\d)\b", text)
        if not match:
            return None
        month = "JanFebMarAprMayJunJulAugSepOctNovDec".index(match.group(1)) // 3 + 1
        parts = [int(match.group(3)), month, int(match.group(2))]
    try:
        return datetime(*parts, tzinfo=timezone.utc).isoformat()
    except ValueError:
        return None


def parse_page(text, base, pattern):
    found = {}
    host = urlsplit(base).netloc
    for href, body in re.findall(r'<a\b[^>]*?href="([^"]+)"[^>]*>(.*?)</a>', text, re.S):
        link = urljoin(base, html.unescape(href).strip()).split("#")[0]
        parsed = urlsplit(link)
        path = parsed.path.rstrip("/")
        own = parsed.netloc.removeprefix("www.") == host.removeprefix("www.")
        if not re.fullmatch(pattern, path if own else link) or path in SECTION_PATHS:
            continue
        parts = [clean(part) for part in re.split(r"<[^>]+>", body)]
        date = next(filter(None, map(find_date, (p for p in parts if len(p) <= 24))), None)
        parts = [p for p in parts if len(p) >= 12 and not p.startswith("·") and not re.fullmatch(r"\w{3,9}\.? \d{1,2}, \d{4}", p)
                 and p.lower() not in ("read the report", "read the paper", "view our recap and results", "click for details")]
        old_title, old_date = found.get(urljoin(base, path) if own else link, ("", None))
        found[urljoin(base, path) if own else link] = (old_title or (parts[0] if parts else ""), old_date or date)
    return [item(url, title or url.rstrip("/").rsplit("/", 1)[-1].replace("-", " "), date)
            for url, (title, date) in found.items()]


def parse_headings(text, url):
    titles = [clean(t) for t in re.findall(r"<h[1-3]\b[^>]*>(.*?)</h[1-3]>", text, re.S)]
    date = find_date(clean(text, len(text)))
    return [{**item(url, title, date), "id": f"{url}#{title}"} for title in dict.fromkeys(titles) if len(title) >= 12]


def parse_sitemap(text, pattern):
    links = [html.unescape(link.strip()) for link in re.findall(r"<loc>(.*?)</loc>", text, re.S)]
    return [item(link, "Новая страница на сайте, открыть вручную") for link in links
            if re.fullmatch(pattern, urlsplit(link).path)]


def article_date(url):
    """Publication date from the article itself, for listings that show none."""
    try:
        text = fetch(url)
    except Exception:  # the date is a hint; the item is still reported without it
        return None
    match = (re.search(r'"datePublished\\*"\s*:\s*\\*"([^"\\]+)', text)
             or re.search(r'<meta[^>]+published_time"[^>]+content="([^"]+)"', text))
    if match and to_iso(match.group(1)):
        return to_iso(match.group(1))
    label = re.search(r"Published\s+(\S+ \d{1,2}, 20\d\d)", clean(text, len(text)))
    return find_date(label.group(1)) if label else None


def parse_channel(text, channel):
    found = []
    for block in text.split("tgme_widget_message_wrap")[1:]:
        post = re.search(r'data-post="([\w/]+)"', block)
        date = re.search(r'<time[^>]*datetime="([^"]+)"', block)
        if not post:
            continue
        # The message text ends where the footer begins; a reply quote uses another class.
        body = re.search(r'js-message_text"[^>]*>(.*?)<div class="tgme_widget_message_(?:footer|reactions)', block, re.S)
        body = body.group(1) if body else ""
        lines = [clean(line) for line in re.split(r"<br\s*/?>", body)]
        lines = [line for line in lines if len(line) > 3]
        lead = lines[0] if lines else "(пост без текста)"
        if len(lead) < 80 and len(lines) > 1:  # a teaser headline says too little on its own
            lead = clean(f"{lead} | {lines[1]}")
        links = []
        for link in re.findall(r'href="(https?://[^"]+)"', body):
            link = html.unescape(link)
            if not re.match(r"https?://t\.me/", link) and link not in links:
                links.append(link)
        found.append(item(f"https://t.me/{post.group(1)}", lead, date and date.group(1), links=links[:5]))
    return found


def parse_rankings(text):
    """Return {date, top, vendors} for the newest period in the page's embedded data.

    Shares are among the models listed on the page, not among all OpenRouter tokens.
    """
    text = text.replace('\\"', '"')
    pattern = re.compile(
        r'"date":"(\d{4}-\d{2}-\d{2})[^"]*","model_permaslug":"([^"]+)","variant":"([^"]+)",'
        r'"total_completion_tokens":(\d+),"total_prompt_tokens":(\d+)')
    rows = {}
    for date, model, variant, output, prompt in pattern.findall(text):
        key = (date, model, variant)
        rows[key] = max(rows.get(key, 0), int(output) + int(prompt))
    if not rows:
        raise ValueError("ranking data not found in the page")
    newest = max(date for date, _, _ in rows)
    models = {}
    for (date, model, _), tokens in rows.items():
        if date == newest:
            models[model] = models.get(model, 0) + tokens
    total = sum(models.values())
    vendors = {}
    for model, tokens in models.items():
        vendor = model.split("/")[0]
        vendors[vendor] = vendors.get(vendor, 0) + tokens
    order = sorted(models, key=models.get, reverse=True)
    return {
        "date": newest,
        "models_listed": len(models),
        "top": [{"model": m, "tokens": models[m], "share": round(100 * models[m] / total, 1)} for m in order[:10]],
        "vendors": {v: round(100 * t / total, 1) for v, t in sorted(vendors.items(), key=lambda x: -x[1])[:10]},
    }


def ranking_changes(old, new):
    """Compare against the last reported snapshot, so slow drift adds up to a signal."""
    if not old:
        return []
    changes = []
    if old["top"][0]["model"] != new["top"][0]["model"]:
        changes.append(f"новый лидер {new['top'][0]['model']} (был {old['top'][0]['model']})")
    for vendor in sorted(set(old["vendors"]) | set(new["vendors"])):
        before, after = old["vendors"].get(vendor, 0), new["vendors"].get(vendor, 0)
        if abs(after - before) >= SHARE_SHIFT:
            changes.append(f"доля {vendor} {before}% → {after}%")
    return changes


def github_api(path):
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return json.loads(fetch("https://api.github.com/" + path, headers))


def github_repos(org):
    rows = github_api(f"orgs/{org}/repos?type=public&sort=created&direction=desc&per_page=30")
    return [item(r["html_url"], f"{r['full_name']}: {r.get('description') or 'без описания'}", r["created_at"])
            for r in rows if not r.get("fork")]


def github_commits(repo):
    return [item(r["html_url"], f"{repo}: {r['commit']['message'].splitlines()[0]}", r["commit"]["committer"]["date"])
            for r in github_api(f"repos/{repo}/commits?per_page=20")]


def hf_models(org):
    rows = json.loads(fetch(f"https://huggingface.co/api/models?author={org}&sort=createdAt&direction=-1&limit=20"))
    return [item(f"https://huggingface.co/{r['id']}", f"Новая модель {r['id']}", r.get("createdAt")) for r in rows]


def openrouter_models():
    rows = json.loads(fetch("https://openrouter.ai/api/v1/models"))["data"]
    return [item(f"https://openrouter.ai/{r['id']}", f"Новая модель на OpenRouter: {r['name']}",
                 datetime.fromtimestamp(r["created"], timezone.utc).isoformat()) for r in rows]


def sources():
    jobs = {}
    for name, url in {**FEEDS, **BCI_FEEDS, **DEVICE_FEEDS, **ROBOT_FEEDS}.items():
        jobs[name] = lambda url=url: parse_feed(fetch(url), url)
    for name, (url, pattern) in {**PAGES, **BCI_PAGES}.items():
        jobs[name] = lambda url=url, pattern=pattern: parse_page(fetch(url), url, pattern)
    for name, url in BCI_HEADINGS.items():
        jobs[name] = lambda url=url: parse_headings(fetch(url), url)
    for name, (url, pattern) in BCI_SITEMAPS.items():
        jobs[name] = lambda url=url, pattern=pattern: parse_sitemap(fetch(url), pattern)
    for channel in CHANNELS:
        jobs[f"Telegram {channel}"] = lambda c=channel: parse_channel(fetch(f"https://t.me/s/{c}"), c)
    for org in GITHUB_ORGS:
        jobs[f"GitHub {org}"] = lambda org=org: github_repos(org)
    for repo in GITHUB_COMMITS:
        jobs[f"GitHub {repo}"] = lambda repo=repo: github_commits(repo)
    for org in HF_ORGS:
        jobs[f"Hugging Face {org}"] = lambda org=org: hf_models(org)
    jobs["OpenRouter models"] = openrouter_models
    jobs["OpenRouter rankings"] = lambda: parse_rankings(fetch("https://openrouter.ai/rankings"))
    return jobs


def attempt(job, pause=5):
    error = ""
    for retry in (False, True):
        if retry:
            time.sleep(pause)
        try:
            result = job()
            if result:
                return result, None
            error = "empty: the page layout may have changed"
        except Exception as problem:  # one broken source must not stop the others
            error = f"{type(problem).__name__}: {problem}"[:200]
    return None, error


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def read_items(folder):
    path = folder / "items.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line] if path.exists() else []


def run_jobs(jobs, seconds=150):
    """Run all jobs at once; a source that hangs counts as failed."""
    pool = ThreadPoolExecutor(16)
    running = {name: pool.submit(attempt, job) for name, job in jobs.items()}
    wait(running.values(), timeout=seconds)
    pool.shutdown(wait=False, cancel_futures=True)
    return {name: task.result() if task.done() and not task.cancelled() else (None, f"no answer in {seconds} s")
            for name, task in running.items()}


def merge(name, found, seen, now, dated=lambda url: None):
    """Register found items in seen; return those worth reporting."""
    known = seen.get(name)
    fresh = []
    for entry in found:
        if known is not None and entry["id"] in known:
            continue
        seen.setdefault(name, []).append(entry["id"])
        if not entry["published"] and known is not None:
            entry = {**entry, "published": dated(entry["url"])}
        published = entry["published"]
        if published:
            report = datetime.fromisoformat(published) >= now - timedelta(days=FRESH_DAYS)
        else:
            report = known is not None  # undated links on the first visit are the archive
        if report:
            topic = {"topic": TOPICS[name]} if name in TOPICS else {}
            fresh.append({**entry, **topic, "source": name, "first_seen": now.isoformat(timespec="seconds")})
    return fresh


def collect(folder):
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    stamp = now.isoformat(timespec="seconds")
    seen = load(folder / "seen.json", {})
    status = load(folder / "status.json", {"sources": {}})
    rankings = load(folder / "openrouter.json", {})
    kept = [i for i in read_items(folder) if datetime.fromisoformat(i["first_seen"]) >= now - timedelta(days=KEEP_DAYS)]

    jobs = sources()
    results = run_jobs(jobs)
    fresh, states = [], {}
    for name, (found, error) in results.items():
        state = dict(status["sources"].get(name, {}))
        if error:
            state.update(ok=False, error=error, failures=state.get("failures", 0) + 1)
        else:
            state = {"ok": True, "last_ok": stamp, "failures": 0}
            if name == "OpenRouter rankings":
                changes = ranking_changes(rankings.get("reported"), found)
                if changes:
                    entry = item("https://openrouter.ai/rankings", "Рейтинг OpenRouter (доли среди моделей на странице): " + "; ".join(changes), stamp)
                    fresh.append({**entry, "id": f"openrouter-rankings-{stamp}", "source": name, "first_seen": stamp})
                rankings = {"latest": found, "reported": found if changes or not rankings else rankings["reported"]}
            else:
                state["seen"] = len(found)
                fresh += merge(name, found, seen, now, article_date)
        states[name] = state
    if all(not s["ok"] for s in states.values()):
        raise SystemExit("Every source failed; the previous feed is left unchanged.")

    lines = [json.dumps(i, ensure_ascii=False) for i in kept + fresh]
    (folder / "items.jsonl").write_text("".join(line + "\n" for line in lines), encoding="utf-8")
    (folder / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=0), encoding="utf-8")
    (folder / "openrouter.json").write_text(json.dumps(rankings, ensure_ascii=False, indent=1), encoding="utf-8")
    report = {"checked_at": stamp, "new_items": len(fresh), "sources": states}
    (folder / "status.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"{len(fresh)} new items; {sum(s['ok'] for s in states.values())}/{len(states)} sources ok.")
    for name, state in states.items():
        if not state["ok"]:
            print(f"FAILED {name}: {state['error']}")
    for entry in fresh:
        print(f"{entry['source']} | {entry['title']} | {entry['url']}")


def since(folder, moment):
    border = datetime.fromisoformat(moment.replace("Z", "+00:00"))
    if border.tzinfo is None:
        raise SystemExit("Give the time with an offset, e.g. 2026-12-22T09:00:00+03:00.")
    status = load(folder / "status.json", {"sources": {}})
    print("checked_at", status.get("checked_at"))
    for name, state in status["sources"].items():
        if not state["ok"]:
            print(f"FAILED {name} (last ok {state.get('last_ok')}): {state['error']}")
    entries = [e for e in read_items(folder) if datetime.fromisoformat(e["first_seen"]) > border]
    for topic, heading in ((None, "AI"), ("bci", "BCI: list for the user, do not publish"),
                           ("devices", "Devices: list for the user, do not publish"),
                           ("robots", "Robots: list for the user, do not publish")):
        chosen = [e for e in entries if e.get("topic") == topic]
        print(f"== {heading}: {len(chosen)}")
        for entry in chosen:
            print(json.dumps({k: entry[k] for k in ("source", "title", "url", "published", "links") if entry.get(k)},
                             ensure_ascii=False))


def selftest():
    feed = "<rss><channel><item><title>A &amp; B</title><link>https://e.org/a</link><pubDate>Wed, 16 Dec 2026 20:03:38 +0000</pubDate></item></channel></rss>"
    assert parse_feed(feed, "https://e.org") == [item("https://e.org/a", "A & B", "2026-12-16T20:03:38+00:00")]
    broken = feed.replace("</item>", '<media:content url="https://e.org/i.png"/></item>')
    assert parse_feed(broken, "https://e.org") == parse_feed(feed, "https://e.org")
    page = '<a href="/news">News</a><a href="/news/x-y"><img></a><a class="c" href="/news/x-y"><h3>A real headline</h3><p>Longer text here</p></a><a href="/news/z-w/"></a>'
    assert [i["title"] for i in parse_page(page, "https://e.org", r"/news/[\w.-]+")] == ["A real headline", "z w"]
    listing = '<a href="news/a-b"><p>2026.12.10</p><h3>Long enough headline</h3></a><a href="https://press.org/2026/some-long-story">Press story headline</a><a href="https://x.com/some/long/path/here">Follow us on social</a>'
    parsed = parse_page(listing, "https://e.org/", r"/news/[\w.-]+|" + PRESS.format(own="e"))
    assert [(i["url"], i["published"]) for i in parsed] == [
        ("https://e.org/news/a-b", "2026-12-10T00:00:00+00:00"), ("https://press.org/2026/some-long-story", None)]
    assert find_date("Dec 8, 2026") == "2026-12-08T00:00:00+00:00" and find_date("2026.13.40") is None
    single = parse_headings("<h1>Introducing the Company</h1><p>Jan 15, 2026</p>", "https://e.org/blog")
    assert [(i["title"], i["published"][:10]) for i in single] == [("Introducing the Company", "2026-01-15")]
    assert len(parse_sitemap("<urlset><loc>http://e.org/newsinfo/5.html</loc><loc>http://e.org/a</loc></urlset>",
                             r"/newsinfo/\d+\.html")) == 1
    post = ('<div class="tgme_widget_message_wrap"><div data-post="chan/5"><div class="t js-message_text" dir="auto"><b>Заголовок</b><br/>'
            'Текст <a href="https://e.org/p">x</a></div><div class="tgme_widget_message_footer"><time datetime="2026-12-22T04:08:10+00:00"></time>')
    entry = parse_channel(post, "chan")[0]
    assert (entry["title"], entry["url"], entry["links"]) == ("Заголовок | Текст x", "https://t.me/chan/5", ["https://e.org/p"])
    row = '{\\"date\\":\\"2026-12-21 00:00:00\\",\\"model_permaslug\\":\\"%s\\",\\"variant\\":\\"standard\\",\\"total_completion_tokens\\":%d,\\"total_prompt_tokens\\":0}'
    old, new = parse_rankings(row % ("a/m", 60) + row % ("b/n", 40)), parse_rankings(row % ("a/m", 40) + row % ("b/n", 60))
    assert old["vendors"] == {"a": 60.0, "b": 40.0} and not ranking_changes(old, old)
    assert len(ranking_changes(old, new)) == 3 and not ranking_changes(None, new)
    replies = iter([[], ["ok"]])
    assert attempt(lambda: next(replies), pause=0) == (["ok"], None)
    assert attempt(lambda: 1 / 0, pause=0)[1].startswith("ZeroDivisionError")
    now, seen = datetime(2026, 12, 22, tzinfo=timezone.utc), {}
    undated, old_item = item("https://e.org/1", "one"), item("https://e.org/2", "two", "2026-12-01T00:00:00Z")
    recent = item("https://e.org/3", "three", "2026-12-21T00:00:00Z")
    assert [i["url"] for i in merge("s", [undated, old_item, recent], seen, now)] == ["https://e.org/3"]
    assert merge("s", [undated, old_item, recent], seen, now) == []
    assert len(merge("s", [item("https://e.org/4", "four")], seen, now)) == 1
    old_date = lambda url: "2026-11-04T00:00:00+00:00"
    assert merge("s", [item("https://e.org/5", "five")], seen, now, old_date) == []
    assert merge("Neuralink", [recent], {}, now)[0]["topic"] == "bci"
    assert run_jobs({"slow": lambda: time.sleep(1) or ["x"]}, seconds=0.05)["slow"][0] is None
    print("selftest ok")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "collect" and len(sys.argv) == 3:
        collect(Path(sys.argv[2]))
        sys.stdout.flush()
        os._exit(0)  # do not wait for a source that hangs
    elif command == "since" and len(sys.argv) == 4:
        since(Path(sys.argv[2]), sys.argv[3])
    elif command == "selftest":
        selftest()
    else:
        raise SystemExit(__doc__)
