"""Ranking, filters, links, the AGENTS.md pointer and the question set."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import context, document, evaluate, pointer, write


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bundle = self.root / "kb"
        self.cli("init", "--profile", "code", "--profile", "project", "--title", "Shop",
                 "--description", "How the shop works.")

    def cli(self, cmd, *args, code=0, stdin=None):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "okf.py"), cmd, *map(str, args), "--bundle", "kb"],
                              capture_output=True, text=True, input=stdin, cwd=self.root)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def add(self, type_, title, body="", **fields):
        return write.add(self.bundle, {"type": type_, "title": title, "description": f"{title}.", **fields},
                         body, repo=None)["id"]

    def ids(self, *args, **kw):
        return [c["id"] for c in context.pack(self.bundle, *args, **kw)["concepts"]]


class RankingTests(Base):
    def test_common_words_do_not_decide(self):
        self.add("Subsystem", "Session lifecycle", "Sessions expire after a day.\n")
        self.add("Subsystem", "Billing and how the invoices are sent to the customer",
                 "This is how the invoices work and what the customer sees in the end.\n")
        self.add("Subsystem", "Search", "The index is built at night.\n")
        self.assertEqual(self.ids("How does the session lifecycle work and what is the end of it?")[0],
                         "subsystems/session-lifecycle")

    def test_word_forms_and_code_names(self):
        self.add("Subsystem", "Auth", "`createSession` signs it; `revoke_token` ends it. Policies apply.\n")
        self.add("Subsystem", "Other", "Nothing here.\n")
        for q in ("session", "sessions", "create_session", "createSession", "revoked tokens", "policy"):
            self.assertEqual(self.ids(q), ["subsystems/auth"], q)
        for word in ("status", "analysis", "class", "access", "bus", "is", "Überweisung", "数据"):
            self.assertIn(context._stem(word.casefold()), word.casefold())

    def test_long_concepts_get_no_advantage(self):
        self.add("Subsystem", "Refund", "Refunds take 30 days.\n")
        self.add("Subsystem", "Everything", "Refund " + "lorem ipsum dolor sit amet " * 400)
        self.assertEqual(self.ids("refund")[0], "subsystems/refund")

    def test_says_what_did_not_match(self):
        self.add("Subsystem", "Login", "Checks credentials.\n")
        got = context.pack(self.bundle, "login authentication")
        self.assertEqual((got["unmatched_words"], got["concepts"][0]["matched_words"]), (["authentication"], ["login"]))
        got = context.pack(self.bundle, "kubernetes")
        self.assertEqual(got["concepts"], [])
        self.assertIn("does not cover it", got["advice"])
        self.assertEqual(self.ids("the and of"), [])       # only common words: search for them, do not fail

    def test_filters(self):
        self.add("Task", "Call Lee", **{"x-okf-owner": "human:dana", "x-okf-state": "waiting", "tags": ["legal"]})
        self.add("Task", "Call Kim", **{"x-okf-owner": "human:kim", "tags": ["legal", "urgent"]})
        self.add("Meeting", "Call notes", **{"x-okf-date": "2026-11-02"})
        self.add("Meeting", "Call notes", **{"x-okf-date": "2026-12-02"})
        self.assertEqual(self.ids("call", types=["task"], owner="Dana"), ["tasks/call-lee"])
        self.assertEqual(self.ids(state="waiting"), ["tasks/call-lee"])
        self.assertEqual(self.ids("call", tags=["legal", "urgent"]), ["tasks/call-kim"])
        self.assertEqual(self.ids(types=["Meeting"]), ["meetings/2026-12-02-call-notes", "meetings/2026-11-02-call-notes"])
        self.assertEqual(self.ids(types=["Meeting"], since="2026-11-15", until="2026-12-31"), ["meetings/2026-12-02-call-notes"])
        for bad in ({}, {"since": "May"}, {"linked": -1, "types": ["Task"]}):
            with self.assertRaises(ValueError):
                context.pack(self.bundle, "", **bad)
        out = json.loads(self.cli("context", "--type", "Task", "--owner", "kim"))
        self.assertEqual([c["id"] for c in out["concepts"]], ["tasks/call-kim"])
        self.cli("context", "--since", "May", code=2)

    def test_linked_concepts(self):
        self.add("Subsystem", "Payments", "Takes money.\n")
        self.add("Subsystem", "Unrelated", "Nothing.\n")
        self.add("Workflow", "Checkout", "Uses [payments](../subsystems/payments.md).\n")
        old = self.add("Subsystem", "Retired", "See [checkout](../workflows/checkout.md).\n", status="deprecated")
        self.assertEqual(self.ids("checkout"), ["workflows/checkout"])
        got = context.pack(self.bundle, "checkout", linked=5)["concepts"]
        self.assertEqual([c["id"] for c in got], ["workflows/checkout", "subsystems/payments"])
        self.assertEqual(got[1]["linked_with"], ["workflows/checkout"])
        self.assertNotIn(old, [c["id"] for c in got])
        self.assertEqual(self.ids("payments", linked=1), ["subsystems/payments", "workflows/checkout"])
        size = len((self.bundle / "workflows/checkout.md").read_text(encoding="utf-8"))
        small = context.pack(self.bundle, "checkout", linked=5, max_chars=size)
        self.assertEqual(([c["id"] for c in small["concepts"]], small["omitted"]),
                         (["workflows/checkout"], [{"id": "subsystems/payments", "reason": "budget"}]))


class PointerTests(Base):
    def test_only_the_block_is_touched(self):
        self.add("Task", "T")
        target = self.root / "AGENTS.md"
        target.write_text("# Mine\n\nKeep this.\n", encoding="utf-8")
        self.assertIn("added to", self.cli("pointer", "--file", "AGENTS.md"))
        text = target.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("# Mine\n\nKeep this.\n\n<!-- okf:start -->\n## Shop\n"))
        self.assertIn("`kb/index.md`", text)
        self.assertIn("- Task: One thing somebody has to do", text)
        self.assertNotIn("- Subsystem", text)
        self.assertIn("unchanged", self.cli("pointer", "--file", "AGENTS.md"))
        target.write_text(text + "\nAfter.\n", encoding="utf-8")
        self.add("Subsystem", "S")
        self.assertIn("updated", self.cli("pointer", "--file", "AGENTS.md"))
        new = target.read_text(encoding="utf-8")
        self.assertIn("- Subsystem", new)
        self.assertTrue(new.startswith("# Mine\n\nKeep this.\n") and new.endswith("\nAfter.\n"))
        self.assertEqual(new.count(pointer.START), 1)

    def test_paths_links_line_ends_and_damage(self):
        (self.root / "sub").mkdir()
        self.cli("pointer", "--file", "sub/AGENTS.md")
        self.assertIn("`../kb/index.md`", (self.root / "sub/AGENTS.md").read_text(encoding="utf-8"))
        real = self.root / "AGENTS.md"
        real.write_bytes(b"One\r\n")
        link = self.root / "CLAUDE.md"
        link.symlink_to("AGENTS.md")
        self.cli("pointer", "--file", "CLAUDE.md")
        self.assertTrue(link.is_symlink())
        raw = real.read_bytes()
        self.assertTrue(raw.startswith(b"One\r\n\r\n<!-- okf:start -->\r\n"))
        self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"))
        real.write_text(f"{pointer.START}\nno end\n", encoding="utf-8")
        before = real.read_bytes()
        self.assertIn("damaged", self.cli("pointer", "--file", "AGENTS.md", code=2))
        self.assertEqual(real.read_bytes(), before)
        before = sorted(p.name for p in self.root.iterdir())
        self.assertIn("okf:start", self.cli("pointer"))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), before)


class EvalTests(Base):
    QUESTIONS = """questions:
  - id: refunds
    ask: How long can a customer ask for a refund?
    concepts: [domain/refund-window]
    must: ["30 days", [Stripe, PayPal]]
    must_not: ["14 days"]
  - ask: What colour is the logo?
    must: [blue]
"""

    def setUp(self):
        super().setUp()
        self.add("Business Rule", "Refund window", "30 days, through Stripe.\n")
        (self.bundle / ".okf/questions.yaml").write_text(self.QUESTIONS, encoding="utf-8")

    def test_retrieval(self):
        self.assertIn("found       1 of 1 in the first 8, 1 of them first", self.cli("eval"))
        (self.bundle / ".okf/questions.yaml").write_text(
            self.QUESTIONS.replace("[domain/refund-window]", "[domain/refund-window, domain/gone]"), encoding="utf-8")
        self.assertIn("domain/gone  (not in this bundle)", self.cli("eval", code=1))

    def test_export_never_gives_the_answer_away(self):
        got = json.loads(self.cli("eval", "--export"))
        self.assertEqual([(g["id"], g["arm"]) for g in got],
                         [("refunds", "without"), ("refunds", "with"), ("q2", "without"), ("q2", "with")])
        self.assertNotIn("30 days", got[0]["prompt"])
        self.assertIn("30 days, through Stripe", got[1]["prompt"])
        self.assertNotIn("14 days", got[1]["prompt"])
        self.assertNotIn("blue", got[2]["prompt"] + got[3]["prompt"])

    def test_score(self):
        answers = {"without": {"refunds": "Probably 14 days.", "q2": "I do not know."},
                   "with": {"refunds": "Within 30\ndays, by PayPal.", "q2": "Bluebell."}}
        got = evaluate.score(evaluate.load(self.bundle / evaluate.DEFAULT), answers)
        self.assertEqual(got["rows"], [{"id": "refunds", "without": "wrong", "with": "right"},
                                       {"id": "q2", "without": "incomplete", "with": "incomplete"}])
        out = self.cli("eval", "--answers", "-", stdin=json.dumps(answers))
        self.assertIn("0 of 2", out)
        self.assertIn("1 of 2", out)
        for bad in ("[]", "{}", '{"with": {"nope": "x"}}', "{"):
            self.cli("eval", "--answers", "-", stdin=bad, code=2)

    def test_guide_example_loads(self):
        text = (SCRIPTS.parent / "reference/evaluating.md").read_text(encoding="utf-8")
        path = self.root / "q.yaml"
        path.write_text(re.search(r"```yaml\n(.*?)```", text, re.S).group(1), encoding="utf-8")
        self.assertEqual(evaluate.load(path)[0]["must"], ["30 days", ["Stripe", "PayPal"]])

    def test_bad_questions(self):
        path = self.bundle / ".okf/questions.yaml"
        for text in ("questions: []\n", "questions:\n  - must: [x]\n", "questions:\n  - {ask: a, expects: b}\n",
                     "questions:\n  - {id: a, ask: x}\n  - {id: a, ask: y}\n"):
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(document.OKFError):
                evaluate.load(path)
        path.unlink()
        self.cli("eval", code=2)


if __name__ == "__main__":
    unittest.main()
