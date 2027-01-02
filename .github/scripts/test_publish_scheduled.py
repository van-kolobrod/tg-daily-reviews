"""Offline regression tests. No GitHub/Telegram access, no secrets."""
import base64
import json
from unittest import TestCase, main
from unittest.mock import patch

import publish_scheduled as q
import publish_reviews as shared

SHA = "a" * 40
BRANCH = "scheduled-outbox-neolitica-2027-01-02-test"
NOW = q.timestamp("2027-01-02T08:00:00+03:00")


def row(number=1, at="2027-01-02T08:00:00+03:00", gap=60, post=None):
    return {"id": f"2027-01-02-test-{number}", "publish_at": at,
            "min_gap_minutes": gap, "post": post or {"text": f"Test post {number}"}}


def batch(*rows, branch=BRANCH):
    return q.parse_manifest(branch, SHA, {"version": 1, "items": list(rows)})


class Fake:
    def __init__(self, items):
        self.items = items
        self.data = {}
        self.direct = set()
        self.sent = []
        self.deleted = []
        self.fail_send = None
        self.now = NOW

    def github(self, method, path, payload=None, allow_missing=False):
        if method == "GET" and path.startswith("contents/"):
            value = self.data.get(path.split("?")[0].removeprefix("contents/"))
            if value is None:
                return None
            doc, sha = value
            return {"type": "file", "encoding": "base64", "sha": sha,
                    "content": base64.b64encode(json.dumps(doc).encode()).decode()}
        if method == "GET" and path.startswith("git/ref/heads/"):
            branch = path.removeprefix("git/ref/heads/")
            return {"object": {"sha": SHA}} if branch in self.items or branch in self.direct else None
        if method == "PUT" and path.startswith("contents/"):
            key = path.removeprefix("contents/")
            current = self.data.get(key)
            if current and payload.get("sha") != current[1]:
                raise SystemExit("conflicting write")
            sha = str(len(self.data)) + str(self.now) + str(len(str(payload)))
            self.data[key] = (json.loads(base64.b64decode(payload["content"])), sha)
            return {"content": {"sha": sha}}
        raise AssertionError((method, path))

    def send(self, route, op):
        self.sent.append((route, op))
        if self.fail_send:
            raise self.fail_send
        return {"message_id": 100 + len(self.sent)}

    def delete(self, branch, expected):
        self.deleted.append(branch)


class SchedulerTests(TestCase):
    def setUp(self):
        self.fake = Fake({BRANCH: batch(row(), row(2, "2027-01-02T09:00:00+03:00"))})
        self.patchers = [
            patch.object(q, "github", self.fake.github),
            patch.object(shared, "github", self.fake.github),
            patch.object(q, "list_batches", lambda route=None: self.fake.items),
            patch.object(q, "verify", lambda route: None),
            patch.object(q, "send", self.fake.send),
            patch.object(shared, "delete_outbox", self.fake.delete),
            patch.object(q.time, "time", lambda: self.fake.now),
        ]
        for p in self.patchers:
            p.start()
            self.addCleanup(p.stop)

    def test_timezone_and_route_validation(self):
        self.assertEqual(NOW, q.timestamp("2027-01-02T05:00:00Z"))
        for bad in [row(at="2027-01-02T08:00:00"), row(gap=-1), row(gap=True),
                    row(post={"text": "a"*1025, "photo_url": "https://example.org/a.jpg"}),
                    row(post={"text": "a", "edit_message_id": 2})]:
            with self.assertRaises((ValueError, SystemExit)):
                batch(bad)
        with self.assertRaises(ValueError):
            batch(row(), row())
        with self.assertRaises(ValueError):
            batch(row(), branch="scheduled-outbox-unknown-test")

    def test_all_nine_routes(self):
        for route in q.ROUTES:
            r = row()
            if route == "editorial":
                r["post"] = "**Title**\nText"
            elif route == "planet":
                r["id"] = "scheduled-test-2027-01-02"
            items = batch(r, branch=f"scheduled-outbox-{route}-test")
            self.assertEqual(items[0].route, route)
            self.assertEqual(items[0].operation[0], "sendMessage")
        for route in ("science", "neolitica", "temple"):
            r = row(post={"format": "rich", "text": "**Title**", "photo_url": "https://example.org/a.jpg"})
            self.assertEqual(batch(r, branch=f"scheduled-outbox-{route}-test")[0].operation[0], "sendRichMessage")

    def test_not_early_one_post_gap_no_duplicates(self):
        self.fake.now = NOW - 1
        self.assertEqual(q.publish_once("neolitica"), NOW)
        self.assertEqual(self.fake.sent, [])
        self.fake.now = NOW + 100
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 1)
        self.assertEqual(self.fake.data[q.receipt_path(self.fake.items[BRANCH][0])][0]["message_ids"], [101])
        self.assertEqual(q.publish_once("neolitica"), NOW + 3700)
        self.fake.now = NOW + 3699
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 1)
        self.fake.now = NOW + 3700
        q.publish_once("neolitica")
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 2)
        self.assertIn(BRANCH, self.fake.deleted)

    def test_unconfirmed_is_not_retried(self):
        self.fake.fail_send = shared.TelegramUnconfirmed("no response")
        q.publish_once("neolitica")
        self.fake.fail_send = None
        self.assertEqual(q.get_receipt(self.fake.items[BRANCH][0])["status"], "unconfirmed")
        self.fake.now += 3600
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 2)
        self.assertEqual(q.get_receipt(self.fake.items[BRANCH][1])["status"], "published")

    def test_confirmed_rejection_does_not_restart_gap(self):
        self.fake.items = {BRANCH: batch(row(), row(2))}
        self.fake.fail_send = shared.TelegramRejected("rejected")
        q.publish_once("neolitica")
        self.fake.fail_send = None
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 2)
        self.assertEqual(q.get_receipt(self.fake.items[BRANCH][0])["status"], "failed")

    def test_crash_after_claim_never_resends(self):
        self.fake.fail_send = RuntimeError("interrupted")
        with self.assertRaises(RuntimeError):
            q.publish_once("neolitica")
        self.fake.fail_send = None
        self.assertEqual(q.get_receipt(self.fake.items[BRANCH][0])["status"], "sending")
        self.fake.now += q.UNCERTAINTY_SECONDS + 3600
        q.publish_once("neolitica")
        self.assertEqual(len(self.fake.sent), 2)
        self.assertNotIn(BRANCH, self.fake.deleted)

    def test_direct_outbox_and_existing_receipt_are_not_sent(self):
        item1, item2 = self.fake.items[BRANCH]
        self.fake.direct.add(f"neolitica-outbox-{item1.id}")
        self.fake.now += 3600
        self.fake.data[q.receipt_path(item2)] = ({"status": "published"}, "old")
        q.publish_once("neolitica")
        self.assertEqual(self.fake.sent, [])

    def test_cross_batch_conflicting_id(self):
        other = "scheduled-outbox-neolitica-other"
        self.fake.items[other] = batch(row(post={"text": "Different"}), branch=other)
        self.assertEqual(q.selection("neolitica").item.id, "2027-01-02-test-2")

    def test_planet_external_gap(self):
        r = row()
        r["id"] = "scheduled-test-2027-01-02"
        branch = "scheduled-outbox-planet-test"
        self.fake.items = {branch: batch(r, branch=branch)}
        plan = q.selection("planet", external_last=NOW - 60)
        self.assertEqual(plan.due, NOW + shared.PLANET_MIN_GAP_SECONDS - 60)

    def test_history_append_preserves_old_rows(self):
        r = row()
        r["history"] = {"rubric": "archaeology", "date": "2027-01-02", "event": "Test", "source": "https://example.org/study"}
        item = batch(r)[0]
        old = json.dumps({"event": "Earlier row"}) + chr(10)
        value = {"text": old, "sha": "original"}
        def mock(method, path, payload=None, allow_missing=False):
            if method == "GET":
                return {"content": base64.b64encode(value["text"].encode()).decode(), "sha": value["sha"]}
            self.assertEqual(payload["sha"], value["sha"])
            value["text"] = base64.b64decode(payload["content"]).decode()
            value["sha"] = "new"
        with patch.object(q, "github", mock):
            q.record_history(item, 100)
            q.record_history(item, 100)
        lines = [json.loads(line) for line in value["text"].splitlines()]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0]["event"], "Earlier row")
        self.assertEqual(lines[1]["telegram"], "https://t.me/neolitica/100")

    def test_atomic_claim_refuses_existing_receipt(self):
        item = self.fake.items[BRANCH][0]
        self.fake.data[q.receipt_path(item)] = ({"status": "published"}, "old")
        with self.assertRaises(SystemExit):
            q.atomic_claim(item, {"status": "sending"})
        self.assertEqual(q.get_receipt(item)["status"], "published")


if __name__ == "__main__":
    main(verbosity=2)
