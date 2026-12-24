"""Candidate collection for archaeology. No publication, paid APIs or model tokens."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit, parse_qsl
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from threading import BoundedSemaphore
from time import sleep
import argparse
import json
import re
import tempfile
import xml.etree.ElementTree as ET

SOURCES = Path(__file__).with_name("archaeology_sources.json")
AGENT = "RoboreviewArchaeology/1.0 (+https://github.com/van-kolobrod/tg-daily-reviews)"
CROSSREF_SLOTS = BoundedSemaphore(1)
SEARCH_SLOTS = BoundedSemaphore(2)
KEEP = timedelta(days=45)
NEWS_WINDOW = timedelta(days=7)
JOURNAL_WINDOW = timedelta(days=30)
KEYWORDS = re.compile(r"archaeolog|archeolog|archaeogenet|archaeometric|archaeobotan|archaeozool|archeogenet|prehistor|palaeo|paleo|mesolith|neolith|chalcolith|bronze age|iron age|stone age|ancient (?:dna|genom|human|population|civilization|ancestry|genetic)|hominin|neanderthal|denisovan|lithic|hunter.gatherer|excavation|archéolog|préhistor|prähistor|archäolog|arqueolog|arkeolo|археолог|палеолит|мезолит|неолит|энеолит|древн|раскоп|ископаем|дольмен|курган|артефакт|городищ|петроглиф|考古|発掘|遺跡|발굴|고고학|حفريات|آثار|اكتشاف أثري|पुरातत्व|उत्खनन|khảo cổ|arkeolog|fouill|prehist|Ausgrabung|wykopalisk", re.I)
ARTICLE = re.compile(r"/(?:articles?|news|blog|actualit[eé]s?|noticias|noticia|nachrichten|presse|press|story|stories|research|releases|novosti|novost|publication|posts?|article-pdf|doi|lot|auction|catalogue|catalog|podcast|episode|watch)(?:/|\.|[-_])|/\d{4}/\d{1,2}/|/science/article/|/10\.\d{4,9}/|/article/view/|/cms/c_\d+/|/n\d+\.html", re.I)
TRACK = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "source"}
NO_TITLE = re.compile(r"^(?:read more|more|latest|news|home|learn more|читать далее|подробнее|новости|главная|view all|all articles|next page|previous page)$", re.I)


def stamp(value=None):
    return (value or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_date(value):
    if not value:
        return None
    try:
        v = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        try:
            v = parsedate_to_datetime(str(value))
        except (TypeError, ValueError, OverflowError):
            return None
    return v.replace(tzinfo=v.tzinfo or timezone.utc).astimezone(timezone.utc)


def clean(value):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]*>", " ", str(value or "")))).strip()


def canonical(url):
    if not isinstance(url, str):
        return None
    u = urlsplit(url.strip())
    if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
        return None
    # DOI identity is case insensitive, even when the publisher URL embeds it.
    doi = re.search(r"10\.\d{4,9}/[^\s?#]+", u.path, re.I)
    if doi and (u.hostname in ("doi.org", "dx.doi.org") or "/doi/" in u.path):
        return "https://doi.org/" + doi.group().lower().rstrip("/")
    q = urlencode([(k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                   if not k.lower().startswith("utm_") and k.lower() not in TRACK])
    return urlunsplit((u.scheme, u.netloc.lower(), u.path.rstrip("/") or "/", q, ""))


def item(title, url, published=None, **extra):
    title, url = clean(title), canonical(url)
    if not url or len(title) < 10 or NO_TITLE.fullmatch(title):
        return None
    d = parse_date(published)
    return {"id": url, "url": url, "title": title, "published": stamp(d) if d else None, **extra}


def fetch(url):
    host = urlsplit(url).hostname
    if host == "api.crossref.org":
        with CROSSREF_SLOTS:
            return rate_limited_fetch(url, 1.2)
    if host == "news.google.com":
        with SEARCH_SLOTS:
            return rate_limited_fetch(url, 0.3)
    return get(url)


def rate_limited_fetch(url, delay):
    # Honor server throttling with bounded retries and spread requests out.
    for attempt in range(3):
        sleep(delay)
        try:
            return get(url)
        except HTTPError as e:
            if e.code not in (429, 503) or attempt == 2:
                raise
            retry = e.headers.get("Retry-After", "")
            sleep(min(20, max(2 ** (attempt + 1), int(retry) if retry.isdigit() else 0)))


def get(url):
    # Only unauthenticated public HTTP resources; cap response size.
    with urlopen(Request(url, headers={"User-Agent": AGENT, "Accept": "*/*"}), timeout=18) as r:
        data = r.read(8_000_001)
        if len(data) > 8_000_000:
            raise ValueError("response exceeds 8 MB")
        return data.decode("utf-8", "replace"), r.geturl()


def parse_feed(body, base):
    try:
        root = ET.fromstring(body)
    except ET.ParseError:
        # Some RSS feeds contain unescaped ampersands or invalid control bytes.
        repaired = re.sub(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[\da-fA-F]+);)", "&amp;", body)
        repaired = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", repaired)
        root = ET.fromstring(repaired)
    tag = lambda node: node.tag.rsplit("}", 1)[-1]
    if tag(root) not in ("rss", "RDF", "feed"):
        raise ValueError("not RSS/Atom")
    rows = []
    for entry in root.iter():
        if tag(entry) not in ("item", "entry"):
            continue
        fields = {}
        for child in entry:
            name = tag(child)
            if name == "link":
                if child.get("rel", "alternate") == "alternate":
                    fields["link"] = child.get("href") or child.text
            elif name not in fields:
                fields[name] = "".join(child.itertext())
        if fields.get("link"):
            row = item(fields.get("title"), urljoin(base, fields["link"]),
                       fields.get("published") or fields.get("pubDate") or fields.get("date"),
                       date_kind="feed_publication")
            if row:
                rows.append(row)
    return rows


class Page(HTMLParser):
    """Extract advertised RSS/Atom links, links with readable labels, and JSON-LD."""
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.feeds, self.links, self.structured = [], [], []
        self.anchor, self.script = None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "link" and "alternate" in a.get("rel", "").split() and (
                "rss" in a.get("type", "") or "atom" in a.get("type", "")):
            if a.get("href"):
                self.feeds.append(urljoin(self.base, a["href"]))
        if tag == "a" and a.get("href"):
            self.anchor = [urljoin(self.base, a["href"]), a.get("title", ""), []]
        if tag == "script" and a.get("type") == "application/ld+json":
            self.script = []

    def handle_data(self, data):
        if self.anchor is not None:
            self.anchor[2].append(data)
        if self.script is not None:
            self.script.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.anchor is not None:
            url, title, words = self.anchor
            self.links.append((url, clean(" ".join(words)) or title))
            self.anchor = None
        if tag == "script" and self.script is not None:
            try:
                self.structured.append(json.loads("".join(self.script)))
            except ValueError:
                pass
            self.script = None

    def candidates(self, journal=False, path_pattern=None):
        rows = []
        def visit(obj):
            if isinstance(obj, list):
                for v in obj:
                    visit(v)
            elif isinstance(obj, dict):
                kind = obj.get("@type", [])
                if isinstance(kind, str):
                    kind = [kind]
                if any(str(k).endswith(("Article", "BlogPosting", "VideoObject", "PodcastEpisode")) for k in kind):
                    url = obj.get("url") or obj.get("mainEntityOfPage")
                    if isinstance(url, dict):
                        url = url.get("@id")
                    if isinstance(url, str):
                        r = item(obj.get("headline") or obj.get("name"), urljoin(self.base, url),
                                 obj.get("datePublished") or obj.get("uploadDate"), date_kind="page_publication")
                        if r:
                            rows.append(r)
                for v in obj.values():
                    if isinstance(v, (dict, list)):
                        visit(v)
        for obj in self.structured:
            visit(obj)
        for url, title in self.links:
            u = urlsplit(url)
            if u.hostname != urlsplit(self.base).hostname:
                continue
            if not ARTICLE.search(u.path) and not (journal and ("10." in u.path or "/pii/" in u.path)) and not (path_pattern and re.search(path_pattern, u.path, re.I)):
                continue
            if canonical(url) == canonical(self.base):
                continue
            match = re.search(r"/(20\d{2})/(\d{1,2})/(\d{1,2})(?:/|$)", u.path)
            inferred = None
            if match:
                try:
                    inferred = stamp(datetime(*map(int, match.groups()), tzinfo=timezone.utc))
                except ValueError:
                    pass
            r = item(title, url, inferred, date_kind="path_date" if inferred else "unknown")
            if r:
                rows.append(r)
        return rows


def crossref_date(record):
    for field in ("published-online", "published", "issued", "published-print"):
        parts = (record.get(field) or {}).get("date-parts", [[]])[0]
        if len(parts) == 3:
            try:
                return datetime(*parts, tzinfo=timezone.utc), field
            except (ValueError, TypeError):
                continue
    return None, "unknown"


def index(source, start, now):
    # Query by ISSN, independent of the publisher page. Page through the
    # results; mark the limit as truncated, rather than claiming full coverage.
    cursor = "*"
    rows = []
    scanned = 0
    for _ in range(20):
        query = {"filter": f"from-pub-date:{start.date()},until-pub-date:{now.date()}",
                 "rows": 100, "cursor": cursor,
                 "select": "DOI,title,container-title,published-online,published,issued,published-print,abstract"}
        url = "https://api.crossref.org/journals/" + source["issn"] + "/works?" + urlencode(query)
        try:
            data = json.loads(fetch(url)[0])["message"]
            records = data["items"]
        except Exception as e:
            if not scanned:
                raise
            return rows, {"status": "partial_error", "scanned": scanned, "error": clean(str(e))[:500]}
        scanned += len(records)
        for record in records:
            titles = record.get("title", [])
            title = titles[0] if titles else ""
            if source.get("broad") and not KEYWORDS.search(title + " " + clean(record.get("abstract"))):
                continue
            d, kind = crossref_date(record)
            if not record.get("DOI"):
                continue
            r = item(title, "https://doi.org/" + record["DOI"], stamp(d) if d else None,
                     date_kind=kind, journal=(record.get("container-title") or [""])[0])
            if r:
                rows.append(r)
        next_cursor = data.get("next-cursor")
        if len(records) < 100:
            return rows, {"status": "ok", "scanned": scanned}
        if not next_cursor:
            break
        cursor = next_cursor
    return rows, {"status": "truncated", "scanned": scanned}


def search_url(query, lang="en", country="US"):
    return "https://news.google.com/rss/search?" + urlencode({
        "q": query, "hl": lang, "gl": country, "ceid": country + ":" + lang.split("-")[0]})


def scan(source, now, prior=None):
    group = source["group"]
    start = now - (JOURNAL_WINDOW if group == "A" else NEWS_WINDOW)
    prior = prior or {}
    # Keep the old attempted boundary through total outages, with a 48h
    # overlap on recovery. This is acquisition, not editorial coverage.
    if prior.get("status") == "unavailable":
        old_start = parse_date(prior.get("window_from"))
        if old_start:
            start = min(start, old_start)
    results, methods = [], []
    def attempt(kind, url, action):
        try:
            rows, metadata = action()
            if (source.get("broad") or (group == "A" and kind == "domain_search")) and kind != "crossref":
                # Preserve Crossref results already matched against abstracts.
                rows = [r for r in rows if KEYWORDS.search(r["title"])]
            for row in rows:
                row["source"] = source["name"]
                row["group"] = group
                row["method"] = kind
                row["window_from"] = stamp(start)
                results.append(row)
            methods.append({"method": kind, "url": url, "count": len(rows), **metadata})
        except Exception as e:
            methods.append({"method": kind, "url": url, "status": "error", "error": clean(str(e))[:500]})

    def feed(url):
        body, actual = fetch(url)
        rows = parse_feed(body, actual)
        return rows, {"status": "ok", "oldest_dated": min((r["published"] for r in rows if r["published"]), default=None)}

    if group == "D":
        url = search_url(source["query"] + " after:" + str(start.date()), source["lang"], source["country"])
        attempt("regional_search", url, lambda: feed(url))
    else:
        advertised = []
        def page():
            body, actual = fetch(source["page"])
            p = Page(actual)
            p.feed(body)
            advertised.extend(p.feeds)
            rows = p.candidates(group == "A", source.get("path_pattern"))
            return rows, {"status": "ok" if rows else "no_parseable_entries"}
        attempt("page", source["page"], page)
        for url in dict.fromkeys(([source["feed"]] if source.get("feed") else []) + advertised[:3]):
            attempt("feed", url, lambda url=url: feed(url))
        if group == "A":
            attempt("crossref", "https://api.crossref.org/journals/" + source["issn"] + "/works",
                    lambda: index(source, start, now))
        # Always run independent domain search for missing/undated page entries.
        # A search result is a lead, not the primary source or proof of coverage.
        domain = urlsplit(source["page"]).hostname
        if group in ("B", "C", "S") or not any(m["method"] == "crossref" and m["status"] == "ok" for m in methods):
            local, country, words = "en", "US", "archaeology OR excavation OR prehistoric"
            for suffix, locale in {".ru": ("ru", "RU", "археология OR раскопки OR палеолит"),
                                   ".fr": ("fr", "FR", "archéologie OR fouilles OR préhistoire"),
                                   ".de": ("de", "DE", "Archäologie OR Ausgrabung OR Steinzeit"),
                                   ".cn": ("zh-CN", "CN", "考古 OR 发掘 OR 旧石器"),
                                   ".jp": ("ja", "JP", "考古学 OR 発掘 OR 遺跡"),
                                   ".mx": ("es", "MX", "arqueología OR excavación OR hallazgo"),
                                   ".pe": ("es", "PE", "arqueología OR excavación OR hallazgo"),
                                   ".br": ("pt", "BR", "arqueologia OR escavação OR descoberta")}.items():
                if domain.endswith(suffix):
                    local, country, words = locale
                    break
            terms = " (" + words + ")" if group in ("B", "C", "A") else ""
            if group == "A":
                terms += ' "' + source["name"] + '"'
            # Restrict a shared host, such as YouTube, to the source name.
            if domain.endswith("youtube.com"):
                terms += ' "' + source["name"] + '"'
            url = search_url("site:" + domain + terms + " after:" + str(start.date()), local, country)
            attempt("domain_search", url, lambda: feed(url))

    usable = any(m["status"] == "ok" or (m["status"] in ("truncated", "partial_error") and m.get("count", 0) > 0) for m in methods)
    direct = [m for m in methods if m["method"] in ("page", "feed") and m["status"] == "ok"]
    # Even a successful automated scrape cannot certify the editorial A-D pass.
    status = "partial" if usable else "unavailable"
    return results, {"name": source["name"], "group": group, "status": status,
                     "checked_at": stamp(now), "window_from": stamp(start), "window_to": stamp(now),
                     "direct_available": bool(direct), "methods": methods}


def read_jsonl(path):
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows), encoding="utf-8")


def merge(old, new, now):
    by_id = {r["id"]: r for r in old}
    changed = 0
    for row in new:
        ident = row["id"]
        d = parse_date(row["published"])
        window = JOURNAL_WINDOW if row["group"] == "A" else NEWS_WINDOW
        if d and (d < (parse_date(row.get("window_from")) or now - window) or d > now + timedelta(days=1)):
            continue
        sighting = {"source": row["source"], "group": row["group"], "method": row["method"]}
        prior = by_id.get(ident)
        if prior:
            if sighting not in prior["sightings"]:
                prior["sightings"].append(sighting)
            if (prior["published"] is None or (prior["date_kind"] == "path_date" and row["date_kind"] != "path_date")) and row["published"]:
                prior["published"] = row["published"]
                prior["date_kind"] = row["date_kind"]
            prior["last_seen"] = stamp(now)
        else:
            by_id[ident] = {**row, "first_seen": stamp(now), "last_seen": stamp(now), "sightings": [sighting]}
            changed += 1
    retained = [r for r in by_id.values() if parse_date(r["first_seen"]) >= now - KEEP or
                parse_date(r["last_seen"]) >= now - KEEP]
    return sorted(retained, key=lambda r: (r["first_seen"], r["id"])), changed


def collect(directory):
    directory.mkdir(parents=True, exist_ok=True)
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    coverage, candidates = [], []
    last = directory / "status.json"
    previous = {r["name"]: r for r in json.loads(last.read_text(encoding="utf-8"))["sources"]} if last.exists() else {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        tasks = {pool.submit(scan, s, now, previous.get(s["name"])): s for s in sources}
        for f in as_completed(tasks):
            source = tasks[f]
            try:
                rows, result = f.result()
                candidates.extend(rows)
            except Exception as e:
                result = {"name": source["name"], "group": source["group"], "status": "unavailable",
                          "checked_at": stamp(now), "methods": [], "error": clean(str(e))[:500]}
            coverage.append(result)
            print(source["group"], source["name"], result["status"], flush=True)
    coverage.sort(key=lambda r: (r["group"], r["name"]))
    old = read_jsonl(directory / "items.jsonl")
    # On upgrade remove only clearly out-of-scope general-source results;
    # the previous feed commit remains accessible, and genuine alternate
    # sightings from specialist sources are kept.
    source_by_name = {s["name"]: s for s in sources}
    def relevant(row):
        if KEYWORDS.search(row["title"]):
            return True
        return any(s["method"] == "crossref" or
                   (not source_by_name.get(s["source"], {}).get("broad") and
                    not (s["group"] == "A" and s["method"] == "domain_search"))
                   for s in row["sightings"])
    old = [r for r in old if relevant(r)]
    rows, additions = merge(old, candidates, now)
    write_jsonl(directory / "items.jsonl", rows)
    report = {"checked_at": stamp(now), "completed_at": stamp(), "status": "partial",
              "sources_total": len(sources), "sources_attempted": len(coverage),
              "sources_unavailable": sum(r["status"] == "unavailable" for r in coverage),
              "new_candidates": additions, "retained_candidates": len(rows), "sources": coverage,
              "note": "Automatic discovery only; verify first publication, originals, semantic duplicates and A-D editorial coverage."}
    (directory / "status.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Keep per-run coverage rather than overwriting failures with later results.
    history = directory / "coverage" / (str(now.date()) + ".jsonl")
    history.parent.mkdir(exist_ok=True)
    with history.open("a", encoding="utf-8") as f:
        f.write(json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"Attempted {len(coverage)}/{len(sources)} sources; new candidates: {additions}; unavailable: {report['sources_unavailable']}")


def since(directory, value):
    cutoff = parse_date(value)
    if cutoff is None:
        raise ValueError("since requires an ISO date/time")
    for row in read_jsonl(directory / "items.jsonl"):
        if parse_date(row["first_seen"]) >= cutoff or (row["published"] and parse_date(row["published"]) >= cutoff):
            print(json.dumps(row, ensure_ascii=False))


def selftest():
    sources = json.loads(SOURCES.read_text(encoding="utf-8"))
    assert len({s["name"] for s in sources}) == len(sources)
    assert {s["group"] for s in sources} == set("ABCDS")
    assert all(s.get("page") or s.get("query") for s in sources)
    assert all(re.fullmatch(r"\d{4}-[\dX]{4}", s["issn"]) for s in sources if s["group"] == "A")
    rss = """<rss><channel><item><title>Mesolithic throwing sticks</title><link>https://example.org/news/one?utm_source=x</link><pubDate>Wed, 23 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
    atom = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Ancient DNA results</title><link href="https://example.org/news/two"/><published>2026-12-23T12:00:00Z</published></entry></feed>"""
    p = Page("https://example.org/")
    p.feed('<link rel="alternate" type="application/rss+xml" href="/rss"><a href="/news/one"><h2>Mesolithic throwing sticks</h2></a><script type="application/ld+json">{"@type":"NewsArticle","headline":"Ancient bone tools","url":"/news/three","datePublished":"2026-12-23"}</script>')
    assert p.feeds == ["https://example.org/rss"]
    assert len(p.candidates()) == 2
    broken = rss.replace("Mesolithic throwing sticks", "Mesolithic & throwing sticks")
    assert parse_feed(broken, "https://example.org/")[0]["title"] == "Mesolithic & throwing sticks"
    a, b = parse_feed(rss, "https://example.org/"), parse_feed(atom, "https://example.org/")
    assert a[0]["id"] == "https://example.org/news/one" and b[0]["published"].startswith("2026-12-23")
    for row in a+b+p.candidates():
        row.update({"source": "fixture", "group": "B", "method": "test"})
    now = parse_date("2026-12-24")
    rows, added = merge([], a+b+[dict(r, source="fixture", group="B", method="page") for r in p.candidates()], now)
    assert added == 3 and len(rows) == 3
    rows2, added2 = merge(rows, a, now)
    assert added2 == 0 and len(rows2) == 3
    assert crossref_date({"published-online":{"date-parts":[[2026,12,23]]},"issued":{"date-parts":[[2027,1,1]]}})[1] == "published-online"
    assert crossref_date({"issued":{"date-parts":[[2026]]}})[0] is None
    assert canonical("https://doi.org/10.1234/ABC") == "https://doi.org/10.1234/abc"
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "items.jsonl"
        write_jsonl(path, rows2)
        assert read_jsonl(path) == rows2
    # A successful fallback must not hide a failed direct check.
    from unittest.mock import patch
    def fixture_fetch(url):
        if "news.google.com" in url:
            return rss, url
        raise OSError("fixture blocked")
    with patch(__name__ + ".fetch", fixture_fetch):
        found, outcome = scan({"name":"fixture", "group":"B", "page":"https://example.org/"}, now)
        assert found and outcome["status"] == "partial" and not outcome["direct_available"]
        assert outcome["methods"][0]["status"] == "error"
    with patch(__name__ + ".fetch", side_effect=OSError("fixture blocked")):
        found, outcome = scan({"name":"fixture", "group":"D", "query":"test", "lang":"en", "country":"US"}, now)
        assert not found and outcome["status"] == "unavailable"
        found, recovered = scan({"name":"fixture", "group":"D", "query":"test", "lang":"en", "country":"US"}, now, {"status":"unavailable", "window_from":"2026-11-01T00:00:00+00:00"})
        assert recovered["window_from"].startswith("2026-11-01")
    # Crossref may return the same cursor; a short page signals completion.
    rec = {"DOI":"10.1234/foo", "title":["Stone tools"], "published-online":{"date-parts":[[2026,12,23]]}}
    with patch(__name__ + ".fetch", side_effect=[
        (json.dumps({"message":{"items":[rec]*100,"next-cursor":"same"}}),""),
        (json.dumps({"message":{"items":[rec]*100,"next-cursor":"same"}}),""),
        (json.dumps({"message":{"items":[rec],"next-cursor":"same"}}),""),
    ]):
        found, status = index({"issn":"0000-0000"}, now-timedelta(days=30), now)
        assert status["status"] == "ok" and status["scanned"] == 201 and len(found) == 201
    print(f"selftest OK: {len(sources)} source/query entries, RSS/Atom/HTML/date/dedup/JSONL")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("selftest")
    sub.add_parser("collect").add_argument("directory", type=Path)
    s = sub.add_parser("since")
    s.add_argument("directory", type=Path)
    s.add_argument("time")
    args = parser.parse_args()
    if args.command == "selftest":
        selftest()
    elif args.command == "collect":
        collect(args.directory)
    else:
        since(args.directory, args.time)


if __name__ == "__main__":
    main()
