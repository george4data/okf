"""Capture without duplicates, follow-up, history, and keeping secrets out of git."""
import datetime as dt
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import capture, document, due, history, index, privacy, verify, write

TODAY = dt.date(2026, 12, 10)


def task(title="Get the signed contract from Lee", msg="mid:a1@example.com", sid="m1", **more):
    return {"type": "Task", "title": title, "description": "Lee owes the contract.",
            "sources": [{"id": sid, "resource": msg, "title": "Email"}],
            "body": f"# Latest\n\nLee will send it.[^{sid}]\n", **more}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bundle = self.root / "kb"
        self.cli("init", "--profile", "worklog", "--profile", "project")

    def cli(self, cmd, *args, code=0, stdin=None):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "okf.py"), cmd, *map(str, args),
                               "--bundle", str(self.bundle)], capture_output=True, text=True, input=stdin)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def capture(self, *items, **kw):
        return capture.capture(self.bundle, list(items), **kw)["items"]

    def load(self, cid):
        return document.Document.load(self.bundle / f"{cid}.md")

    def files(self):
        return {p: p.read_bytes() for p in self.bundle.rglob("*") if p.is_file()}


class CaptureTests(Base):
    CID = "tasks/get-the-signed-contract-from-lee"

    def test_same_batch_twice_changes_nothing(self):
        self.assertEqual([r["outcome"] for r in self.capture(task())], ["added"])
        before = self.files()
        self.assertEqual(self.capture(task())[0]["outcome"], "seen")
        self.assertEqual(self.capture(task(msg="<a1@example.com>"))[0]["outcome"], "seen")
        self.assertEqual(self.files(), before)

    def test_a_reworded_repeat_is_questioned_not_written(self):
        self.capture(task())
        before = self.files()
        # The same message, summarized in other words on another day.
        got = self.capture(task("Chase Lee about paperwork"))[0]
        self.assertEqual((got["outcome"], got["candidates"][0]["id"]), ("unsure", self.CID))
        # Another message about what is clearly the same task.
        got = self.capture(task("Signed contract from Lee", msg="mid:b2@example.com"))[0]
        self.assertEqual((got["outcome"], got["candidates"][0]["why"]), ("unsure", "has a similar title"))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.capture(task("Chase Lee about paperwork", new=True))[0]["outcome"], "added")
        self.assertEqual(self.capture(task("Book the venue", msg="mid:c3@example.com"))[0]["outcome"], "added")

    def test_one_message_can_hold_two_tasks(self):
        got = self.capture(task("Send the invoice"), task("Book the venue"))
        self.assertEqual([r["outcome"] for r in got], ["added", "added"])

    def test_update_keeps_what_each_message_said(self):
        self.capture(task())
        # The new source reuses the label `m1` for a different message.
        up = {"id": self.CID, "x-okf-state": "done", "note": "Lee sent it.[^m1]", "note_date": "2026-12-09",
              "tags": ["legal"], "sources": [{"id": "m1", "resource": "mid:b2@example.com", "title": "Reply"}]}
        got = self.capture(up)[0]
        self.assertEqual(got["outcome"], "updated")
        doc = self.load(self.CID)
        self.assertEqual([s["id"] for s in doc.frontmatter["sources"]], ["m1", "m1-2"])
        self.assertEqual((doc.frontmatter["x-okf-state"], doc.frontmatter["tags"]), ("done", ["legal"]))
        self.assertIn("Lee will send it.[^m1]", doc.body)
        self.assertIn("# History\n\n- **2026-12-09** Lee sent it.[^m1-2]", doc.body)
        self.assertIn("[^m1-2]: Reply", doc.body)
        before = self.files()
        self.assertEqual(self.capture(up)[0]["outcome"], "seen")
        self.assertEqual(self.files(), before)
        self.capture({"id": self.CID, "note": "Filed.", "note_date": "2026-12-10",
                      "sources": [{"id": "x", "resource": "mid:c3@example.com"}]})
        self.assertIn("[^m1-2]\n- **2026-12-10** Filed.[^x]\n", self.load(self.CID).body)
        self.assertEqual(verify.validate(self.bundle)["warnings"], [])

    def test_two_updates_to_one_concept_in_a_batch(self):
        self.capture(task())
        got = self.capture(*[{"id": self.CID, "note": f"Step {n}.", "note_date": f"2026-12-0{n}",
                              "sources": [{"id": f"s{n}", "resource": f"mid:s{n}@example.com"}]} for n in (1, 2)])
        self.assertEqual([r["outcome"] for r in got], ["updated", "updated"])
        body = self.load(self.CID).body
        self.assertLess(body.index("Step 1."), body.index("Step 2."))

    def test_supersede_keeps_the_old_page(self):
        plan = {**task("Launch plan"), "type": "Plan"}
        self.capture(plan)
        new = {**task("Launch plan v2", msg="mid:z@example.com"), "type": "Plan", "supersedes": "plans/launch-plan"}
        got = self.capture(new)[0]
        self.assertEqual((got["outcome"], got["replaces"]), ("added", "plans/launch-plan"))
        old = self.load("plans/launch-plan").frontmatter
        self.assertEqual((old["status"], old["superseded_by"]), ("deprecated", "/plans/launch-plan-v2.md"))
        self.assertEqual(self.capture({**new, "supersedes": "plans/nope"})[0]["outcome"], "refused")

    def test_meetings_with_one_title_are_told_apart_by_date(self):
        def meet(day, msg):
            return {**task("Weekly sync", msg=msg), "type": "Meeting", "x-okf-date": day}
        got = self.capture(meet("2026-12-01", "mid:1@x.com")) + self.capture(meet("2026-12-08", "mid:2@x.com"))
        self.assertEqual([r["outcome"] for r in got], ["added", "added"])
        self.assertEqual(self.capture(meet("2026-12-08", "mid:3@x.com"))[0]["outcome"], "unsure")

    def test_messages_with_nothing_in_them_are_remembered(self):
        data = {"messages": ["mid:dull@example.com", "mid:a1@example.com", "mid:bad@example.com"],
                "items": [task(), task("X", msg="mid:bad@example.com", **{"x-okf-state": "nope"})]}
        got = capture.capture(self.bundle, data)
        self.assertEqual((got["needs_decision"], got["messages_done"]), (1, 2))
        new = {r["message"]: r["new"] for r in capture.check(
            self.bundle, ["<dull@example.com>", "mid:a1@example.com", "mid:bad@example.com", "mid:later@example.com"])}
        self.assertEqual(list(new.values()), [False, False, True, True])
        self.assertNotIn("dull", (self.bundle / capture.STORE).read_text(encoding="utf-8"))
        out = self.cli("capture", "--check", "-", stdin="mid:a1@example.com\nmid:later@example.com\n")
        self.assertIn(f"done  mid:a1@example.com  → {self.CID}", out)
        self.assertIn("new   mid:later@example.com", out)

    def test_message_identity(self):
        same = [("mid:%3Ca%40x.com%3E", "a@x.com"), ("MID:a@x.com", "<a@x.com>"),
                ("https://teams.microsoft.com/l/message/19:abc@thread.v2/17000?tenantId=1&context=x",
                 "https://teams.microsoft.com/l/message/19%3Aabc%40thread.v2/17000?tenantId=2"),
                ("https://acme.slack.com/archives/C1/p17?thread_ts=1", "https://acme.slack.com/archives/C1/p17"),
                ("Email from  Lee, 2026-12-01", "email from Lee, 2026-12-01")]
        for a, b in same:
            self.assertEqual(capture.identity(a), capture.identity(b))
        self.assertNotEqual(capture.identity("https://mail.google.com/mail/u/0/#inbox/A1"),
                            capture.identity("https://mail.google.com/mail/u/0/#inbox/B2"))
        self.assertNotEqual(capture.identity("https://x.com/a?id=1"), capture.identity("https://x.com/a?id=2"))
        self.assertEqual(capture.identity("repo:src/a.py#L1"), "")

    def test_bad_input_and_dry_run_write_nothing(self):
        self.capture(task())
        before = self.files()
        for bad in ({"type": "Task", "title": "No source"}, "text", {**task("T2"), "id": 5},
                    {**task("T3", msg="mid:t3@x.com"), "note": "n", "note_date": "Friday"},
                    {"id": self.CID, "supersedes": "tasks/x", "sources": [{"id": "q", "resource": "mid:q@x.com"}]}):
            with self.subTest(bad=bad):
                self.assertEqual(self.capture(bad)[0]["outcome"], "refused")
        self.assertEqual(self.capture(task("Book it", msg="mid:n@x.com"), dry_run=True)[0]["outcome"], "added")
        self.cli("capture", "--data", "-", stdin="{not json", code=2)
        self.assertEqual(self.files(), before)
        self.assertIn("unsure", self.cli("capture", "--data", "-", stdin=json.dumps([task("Contract from Lee, signed")]), code=1))


class PrivacyTests(Base):
    # Built here, so that this file does not itself look like a leak.
    KEY = "ghp_" + "a1B2" * 9

    def test_shapes(self):
        sure = [self.KEY, "AKIA" + "ABCDEFGH12345678", "-----BEGIN RSA " + "PRIVATE KEY-----", "xoxb-" + "123456789012-abc"]
        for text in sure:
            self.assertTrue(privacy.credentials(f"Use {text} for it"), text)
        for text in ("The wifi password is Hunter22x", "api_key: q9w8e7r6t5", "postgres://bob:s3cr3tt@db/x",
                     "card 4111 1111 1111 1111 please", "From: Lee\nTo: Dana\nSubject: Hi\n\nHello",
                     "On Tue, 1 Dec 2026 at 10:00, Lee Example <lee@example.com> wrote:\n> hi"):
            self.assertTrue(privacy.suspicious(text), text)
        fine = ["Passwords are hashed with bcrypt12 before storage.", "The token is refreshed by `refresh_token()`.",
                "password: ${DB_PASSWORD1}", "Set `api_key: example123`.", "AKIAIOSFODNN7EXAMPLE",
                "Order 4111-22 and ticket 1700000000000 are done.", "scikit: sk-learn-is-a-long-package-name",
                "The secret is stored in `config/auth2.py`.", "From: line 3\nTo: line 9"]
        for text in fine:
            self.assertEqual(privacy.credentials(text) + privacy.suspicious(text), [], text)

    def test_credentials_never_reach_the_disk(self):
        before = self.files()
        for item in (task(body=f"Token {self.KEY}[^m1]"), task(description=f"Use {self.KEY}"),
                     task(body="The password is Hunter22x[^m1]")):
            got = self.capture(item)[0]
            self.assertEqual(got["outcome"], "refused")
            self.assertNotIn(self.KEY, json.dumps(got))
            self.assertNotIn("Hunter22x", json.dumps(got))
        with self.assertRaises(write.Refused):
            write.add(self.bundle, {"type": "Task", "title": "T"}, self.KEY)
        self.assertEqual(self.files(), before)
        self.assertEqual(self.capture(task(body="The password is Hunter22x[^m1]"), allow_sensitive=True)[0]["outcome"], "added")

    def test_existing_secret_warns_but_does_not_block_other_edits(self):
        path = self.bundle / "tasks" / "old.md"
        path.parent.mkdir()
        path.write_text(f"---\ntype: Task\ntitle: Old\n---\n\nUse {self.KEY}\n", encoding="utf-8")
        write.update(self.bundle, "tasks/old", changes=[("set", "description", "d")])
        self.assertTrue(any("GitHub token" in w["warning"] for w in verify.validate(self.bundle)["warnings"]))
        with self.assertRaises(write.Refused):
            write.update(self.bundle, "tasks/old", changes=[("set", "description", "ghp_" + "Z9y8" * 9)])


class DueTests(Base):
    def make(self, title, kind="Task", **fields):
        return write.add(self.bundle, {"type": kind, "title": title, "description": "d", **{
            "stale_after" if k == "stale" else f"x-okf-{k.replace('_', '-')}": v for k, v in fields.items()}}, "")["id"]

    def test_groups(self):
        self.make("Late", due="2026-12-09")
        self.make("Today", due="2026-12-10")
        self.make("Week", due="2026-12-17", owner="human:dana")
        self.make("Far", due="2026-12-18")
        self.make("Waiting", state="waiting", waiting_on="human:lee")
        self.make("Look again", state="waiting", due="2027-03-01")
        self.make("Stale", kind="Decision", stale="2026-12-01")
        self.make("Undated")
        self.make("Done late", due="2026-12-01", state="done")
        self.make("Old risk", kind="Risk", state="closed", stale="2026-12-01")
        write.update(self.bundle, self.make("Gone", due="2026-12-01"), changes=[("set", "status", "deprecated")])
        (self.bundle / "tasks" / "typo.md").write_text(
            "---\ntype: Task\ntitle: Typo\nx-okf-due: next Friday\n---\n", encoding="utf-8")
        got = due.collect(self.bundle, today=TODAY)
        self.assertEqual({g: sorted(r["title"] for r in got[g]) for g in due.GROUPS}, {
            "overdue": ["Late"], "soon": ["Today", "Week"], "waiting": ["Look again", "Waiting"],
            "recheck": ["Stale"], "unreadable": ["Typo"], "later": ["Far"], "undated": ["Undated"]})
        mine = due.collect(self.bundle, today=TODAY, owner="Dana")
        self.assertEqual([r["title"] for g in due.GROUPS for r in mine[g]], ["Week"])
        out = self.cli("due", "--today", "2026-12-10")
        self.assertIn("Overdue (1)\n  Late  [state: open, due: 2026-12-09]\n    tasks/late", out)
        self.assertIn("also open: 1 due later, 1 with no due date", out)
        self.cli("due", "--today", "tomorrow", code=2)

    def test_a_broken_file_is_reported_not_skipped_in_silence(self):
        (self.bundle / "tasks").mkdir()
        (self.bundle / "tasks/bad.md").write_text("---\ntype: Task\ntitle: [oops\n---\n", encoding="utf-8")
        out = self.cli("due")
        self.assertIn("in the files that could be read", out)
        self.assertIn("tasks/bad.md", out)
        self.assertEqual(json.loads(self.cli("context", "--query", "oops"))["broken_files"], ["tasks/bad.md"])

    def test_due_date_is_a_calendar_day(self):
        self.make("Evening", due="2026-12-10T23:30:00-08:00")      # already the 11th in UTC
        self.assertEqual(len(due.collect(self.bundle, today=TODAY + dt.timedelta(1))["overdue"]), 1)

    def test_about_limits_to_linked_concepts(self):
        self.make("Near", due="2026-12-01")
        self.make("Other", due="2026-12-01")
        write.add(self.bundle, {"type": "Project", "title": "Launch"}, "See [near](../tasks/near.md).\n")
        out = self.cli("due", "--about", "projects/launch", "--today", "2026-12-10")
        self.assertIn("tasks/near", out)
        self.assertNotIn("tasks/other", out)
        self.cli("due", "--about", "projects/nope", code=2)


class HistoryTests(Base):
    def git(self, *args, day="2026-12-01"):
        when = f"{day}T12:00:00"
        env = {"GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when, "HOME": str(self.root), "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True, env=env)

    def test_a_log_per_project(self):
        write.add(self.bundle, {"type": "Project", "title": "Launch", "description": "d"}, "Text.\n")
        self.cli("log", "--message", "Whole\nbundle")
        self.cli("log", "--in", "projects/launch", "--message", "Moved to January")
        self.cli("log", "--in", "projects/launch", "--message", "Again")
        text = (self.bundle / "projects/launch/log.md").read_text(encoding="utf-8")
        self.assertEqual(text.count("## "), 1)
        self.assertLess(text.index("Moved"), text.index("Again"))
        self.assertIn("Whole bundle", (self.bundle / "log.md").read_text(encoding="utf-8"))
        for bad in ("projects/nope", "../outside", ".git"):
            self.cli("log", "--in", bad, "--message", "x", code=2)
        index.regenerate(self.bundle)
        self.assertTrue(verify.validate(self.bundle)["conformant"])
        out = self.cli("since", "2026-01-01", "--about", "projects/launch")
        self.assertIn("projects/launch: **Update**: Moved to January", out)
        self.assertNotIn("Whole bundle", out)

    def test_since_with_git(self):
        self.git("init", "-q")
        for t in ("Keep", "Change", "Drop", "Checked"):
            write.add(self.bundle, {"type": "Task", "title": t, "description": "d"}, "Text.\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "one", day="2026-12-01")
        write.update(self.bundle, "tasks/change", changes=[("set", "x-okf-state", "waiting")], body="New.\n")
        self.git("commit", "-qam", "two", day="2026-12-05")
        write.update(self.bundle, "tasks/change", changes=[("set", "x-okf-state", "done")])
        (self.bundle / "tasks/drop.md").unlink()
        write.add(self.bundle, {"type": "Task", "title": "Neü one"}, "")      # not committed, not ASCII
        doc = self.load("tasks/checked")
        doc.frontmatter["verified"] = [{"by": "human:dana", "at": "2026-12-06T00:00:00Z"}]
        doc.save()
        got = history.since(self.bundle, "2026-12-03")
        self.assertEqual(got["basis"], "git")
        self.assertEqual([r["title"] for r in got["added"]], ["Neü one"])
        self.assertEqual([(r["id"], r["what"]) for r in got["changed"]],
                         [("tasks/change", ["state: open → done", "text"])])
        self.assertEqual([r["id"] for r in got["removed"]], ["tasks/drop"])
        got = history.since(self.bundle, "2026-12-06")
        self.assertEqual([r["what"] for r in got["changed"]], [["state: waiting → done"]])
        self.assertEqual(len(history.since(self.bundle, "2026-11-01")["added"]), 4)     # before the first commit
        self.assertEqual(history.since(self.bundle, "HEAD")["changed"][0]["id"], "tasks/change")
        self.cli("since", "no-such-ref", code=2)
        self.cli("since", "2026-02-31", code=2)

    def test_since_without_git(self):
        for t, at in (("Old", "2026-11-01T00:00:00Z"), ("New", "2026-12-04T00:00:00Z")):
            write.add(self.bundle, {"type": "Task", "title": t, "generated": {"by": "human:dana", "at": at}}, "")
        got = history.since(self.bundle, "2026-12-01")
        self.assertIn("not in git", got["basis"])
        self.assertEqual([r["id"] for r in got["changed"]], ["tasks/new"])
        self.cli("since", "HEAD", code=2)


if __name__ == "__main__":
    unittest.main()
