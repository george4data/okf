"""`okf add` and `okf set` write valid OKF v0.3, or nothing."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import context, document, verify, write


class WriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bundle = self.root / "kb"
        self.bundle.mkdir()

    def files(self):
        return {p.name: p.read_bytes() for p in self.bundle.rglob("*") if p.is_file()}

    def cli(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "okf.py"), *args, "--bundle", str(self.bundle),
             "--repo", str(self.root)], capture_output=True, text=True, input=stdin)

    def task(self, **extra):
        return write.add(self.bundle, {
            "type": "Task", "title": "Chase vendor contract", "description": "Waiting on a signature.",
            "sources": [{"id": "mail", "resource": "Email from vendor, 2026-12-01", "title": "Vendor: reply"}],
            "x-okf-state": "waiting", **extra}, "The contract is due Friday.[^mail]\n")

    def test_add_writes_a_complete_concept(self):
        got = self.task()
        self.assertEqual((got["id"], got["warnings"]), ("task/chase-vendor-contract", []))
        doc = document.Document.load(Path(got["path"]))
        self.assertEqual(doc.frontmatter["generated"]["by"], document.TOOL_ACTOR)
        self.assertIn("[^mail]: Vendor: reply", doc.body)
        rep = verify.validate(self.bundle)
        self.assertTrue(rep["conformant"])
        self.assertEqual(rep["warnings"], [])
        self.assertEqual(context.pack(self.bundle, "vendor contract")["concepts"][0]["id"], got["id"])

    def test_add_refuses_a_broken_contract_and_writes_nothing(self):
        ok = {"type": "Task", "title": "T"}
        cases = [
            ({"title": "T"}, "", "`type` is required"),
            ({**ok, "status": "in-progress"}, "", "x-okf-state"),
            ({**ok, "owner": "dana"}, "", "x-okf-owner"),
            ({**ok, "stale_after": "next week"}, "", "stale_after"),
            ({**ok, "verified": [{"by": "human:dana", "at": "2026-01-01"}]}, "", "§5.2"),
            ({**ok, "generated": {"by": "dana"}}, "", "§7"),
            ({**ok, "sources": [{"id": "a"}]}, "", "needs a `resource`"),
            ({**ok, "sources": [{"id": "a", "resource": "x y"}, {"id": "a", "resource": "z y"}]}, "", "twice"),
            ({**ok, "superseded_by": "/x.md"}, "", "deprecated"),
            (ok, "Claim.[^nope]\n", "matches no sources"),
        ]
        for fields, body, why in cases:
            with self.subTest(why=why):
                with self.assertRaises(write.Refused) as ctx:
                    write.add(self.bundle, fields, body)
                self.assertIn(why, str(ctx.exception))
        for cid in ("../out", "a/../../b", ".hidden", "x/index", "log", "a:b", ""):
            with self.subTest(cid=cid), self.assertRaises(write.Refused):
                write.add(self.bundle, {"type": "Task"}, "", cid=cid)
        self.assertEqual(self.files(), {})

    def test_add_never_overwrites(self):
        self.task()
        before = self.files()
        for cid in ("task/chase-vendor-contract", "Task/Chase-Vendor-Contract"):
            with self.assertRaises(write.Refused):
                write.add(self.bundle, {"type": "Task"}, "", cid=cid)
        self.assertEqual(self.files(), before)

    def test_set_moves_generated_and_keeps_the_rest(self):
        path = self.bundle / "a.md"
        path.write_text('---\ntype: Task   # kind\ntitle: Old\nx-okf-state: open\n'
                        'generated: { by: "human:dana", at: "2026-01-01T00:00:00Z" }\n'
                        'verified: { by: "human:dana", at: "2026-01-02T00:00:00Z" }\n---\nBody\n', encoding="utf-8")
        got = write.update(self.bundle, "a", changes=[("set", "x-okf-state", "done")], by="agent/1")
        self.assertEqual(got["changed"], ["x-okf-state", "generated"])
        text = path.read_text(encoding="utf-8")
        self.assertIn("type: Task   # kind\ntitle: Old\nx-okf-state: done\n", text)
        fm = document.Document.load(path).frontmatter
        self.assertEqual(fm["generated"]["by"], "agent/1")
        self.assertEqual(document.trust_tier(fm), "unverified")     # Dana has not read this version
        before = path.read_bytes()
        self.assertFalse(write.update(self.bundle, "a", changes=[("set", "x-okf-state", "done")])["written"])
        self.assertEqual(path.read_bytes(), before)

    def test_set_edits_lists_by_id(self):
        cid = self.task()["id"]
        write.update(self.bundle, cid, changes=[
            ("append", "tags", "legal"), ("append", "tags", "legal"),
            ("set", "sources.mail.author", "human:lee"),
            ("append", "sources", {"id": "call", "resource": "Phone call with Lee, 2026-12-03"})], minor=True)
        fm = document.Document.load(self.bundle / f"{cid}.md").frontmatter
        self.assertEqual(fm["tags"], ["legal"])
        self.assertEqual([s["id"] for s in fm["sources"]], ["mail", "call"])
        self.assertEqual(fm["sources"][0]["author"], "human:lee")
        with self.assertRaises(write.Refused) as ctx:       # the body still cites it
            write.update(self.bundle, cid, changes=[("unset", "sources.mail", None)])
        self.assertIn("[^mail]", str(ctx.exception))

    def test_set_is_not_blocked_by_an_older_problem(self):
        (self.bundle / "a.md").write_text("---\ntype: Task\nstatus: in-progress\nowner: dana\n---\n", encoding="utf-8")
        write.update(self.bundle, "a", changes=[("set", "title", "T")])
        with self.assertRaises(write.Refused):
            write.update(self.bundle, "a", changes=[("set", "status", "blocked")])

    def test_repo_files_get_a_scheme(self):
        (self.root / "app.py").write_text("x = 1\n", encoding="utf-8")
        got = write.add(self.bundle, {"type": "Note", "title": "N", "sources": [
            {"id": "s", "resource": "app.py#L1"}]}, "Sets x to one.[^s]\n", repo=self.root)
        fm = document.Document.load(Path(got["path"])).frontmatter
        self.assertEqual(fm["sources"][0]["resource"], "repo:app.py#L1")

    def test_cli(self):
        data = {"type": "Decision", "title": "Use: colons #here", "body": "Lee chose option B.[^m]",
                "sources": [{"id": "m", "resource": "Steering meeting, 2026-12-01"}]}
        proc = self.cli("add", "--data", "-", "--tag", "ops", "--by", "human:dana", "--json", stdin=json.dumps(data))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cid = json.loads(proc.stdout)["id"]
        fm = document.Document.load(self.bundle / f"{cid}.md").frontmatter
        self.assertEqual((fm["title"], fm["generated"]["by"]), ("Use: colons #here", "human:dana"))
        proc = self.cli("set", cid, "--set", "title=2026", "--set", "x-okf-n=3", "--set", "x-okf-l=[a, b]")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        fm = document.Document.load(self.bundle / f"{cid}.md").frontmatter
        self.assertEqual((fm["title"], fm["x-okf-n"], fm["x-okf-l"]), ("2026", 3, ["a", "b"]))
        proc = self.cli("set", cid, "--set", "status=doing")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("nothing was written", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)


if __name__ == "__main__":
    unittest.main()
