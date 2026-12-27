"""One core, many domains: profiles, and bundles that describe no repo."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import document, graph, index, profiles, state, verify, write


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.bundle = self.root / "kb"

    def cli(self, *args, cwd=None, ok=True, stdin=None):
        proc = subprocess.run([sys.executable, str(SCRIPTS / "okf.py"), *map(str, args)],
                              capture_output=True, text=True, cwd=cwd or self.root, input=stdin)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.returncode == 0, ok, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def init(self, *profs, **kw):
        args = [x for p in profs for x in ("--profile", p)]
        return self.cli("init", "--bundle", self.bundle, *args, **kw)

    def test_builtin_profiles_are_valid(self):
        self.assertEqual(profiles.available(), ["code", "project", "research", "worklog"])
        for name in profiles.available():
            prof = profiles.load(name)
            self.assertEqual((prof.name, prof.scan), (name, name == "code"))
            for t in prof.types.values():
                self.assertTrue(t.purpose and t.color, t.name)
        work = profiles.load("worklog").types
        self.assertIn("Task", work)             # inherited from project
        self.assertNotIn("Risk", work)          # omitted

    def test_bad_profiles_are_rejected(self):
        cases = {
            "name: Bad Name\ntypes: { A: {} }\n": "lowercase",
            "name: x\n": "no types",
            "name: x\nextends: x\n": "itself",
            "name: x\nextends: nope\n": "does not exist",
            "name: x\ntypes: { A: { folder: ../up } }\n": "inside the bundle",
            "name: x\ntypes: { A: { folder: .git } }\n": "inside the bundle",
            "name: x\ntypes: { A: { colour: red } }\n": "may only have",
            "name: x\ntypes:\n  A:\n    fields:\n      due: { kind: date }\n": "x-okf-due",
            "name: x\ntypes:\n  A:\n    fields:\n      x-a: { kind: choice }\n": "values",
            "name: x\ntypes:\n  A:\n    fields:\n      x-a: { kind: choice, values: [a], default: b }\n": "one of a",
            "name: x\ntypes: { A: { dated: x-when } }\n": "date fields",
            "name: x\nscna: true\ntypes: { A: {} }\n": "scna",
        }
        path = self.root / "x.yaml"
        for text, why in cases.items():
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(document.OKFError) as ctx:
                    profiles.read(path)
                self.assertIn(why, str(ctx.exception))
        for name in ("../code", "a/b", ""):
            with self.assertRaises(document.OKFError):
                profiles.load(name, self.root)

    def test_worklog_needs_no_repo(self):
        out = self.init("worklog")
        self.assertIn("(none)", out)
        self.assertNotIn("subsystems", out)
        self.assertNotIn(profiles.REPO_KEY, (self.bundle / "index.md").read_text(encoding="utf-8"))
        (self.root / "private.txt").write_text("not ours to read", encoding="utf-8")
        write.add(self.bundle, {"type": "Task", "title": "Chase contract", "description": "Waiting.",
                                "x-okf-state": "waiting", "x-okf-due": "2027-01-08", "x-okf-owner": "human:dana",
                                "sources": [{"id": "m", "resource": "Email from Lee, 2026-12-01"}]},
                  "Lee will sign it.[^m]\n", repo=None)
        for cmd in ("finish", "verify", "state"):
            args = ["state", "dirty"] if cmd == "state" else [cmd]
            self.cli(*args, "--bundle", self.bundle)
        st = state.load(self.bundle)
        self.assertEqual((st["hashes"], st["repo_root"]), ({}, ""))
        idx = (self.bundle / "tasks" / "index.md").read_text(encoding="utf-8")
        self.assertIn("state: waiting, owner: dana, due: 2027-01-08", idx)
        self.assertTrue(verify.validate(self.bundle)["conformant"])
        self.assertEqual(verify.validate(self.bundle)["warnings"], [])

    def test_fields_defaults_and_dated_names(self):
        self.init("project")
        got = write.add(self.bundle, {"type": "Meeting", "title": "Weekly sync", "x-okf-date": "2026-12-01"}, "")
        self.assertEqual(got["id"], "meetings/2026-12-01-weekly-sync")
        got = write.add(self.bundle, {"type": "Task", "title": "T"}, "")
        fm = document.Document.load(Path(got["path"])).frontmatter
        self.assertEqual((got["id"], fm["x-okf-state"]), ("tasks/t", "open"))
        for fields, why in [({"type": "Meeting", "title": "No date"}, "needs `x-okf-date`"),
                            ({"type": "Task", "title": "B", "x-okf-state": "doing"}, "must be one of open"),
                            ({"type": "Task", "title": "B", "x-okf-due": "Friday"}, "YYYY-MM-DD"),
                            ({"type": "Task", "title": "B", "x-okf-owner": "Dana"}, "human:name")]:
            with self.subTest(why=why), self.assertRaises(write.Refused) as ctx:
                write.add(self.bundle, fields, "")
            self.assertIn(why, str(ctx.exception))
        with self.assertRaises(write.Refused):
            write.update(self.bundle, "tasks/t", changes=[("set", "x-okf-state", "doing")])
        # Types stay open (§4.1): an unknown one is written, with a note.
        self.assertIn("not in this bundle's profiles",
                      write.add(self.bundle, {"type": "Tsak", "title": "x"}, "")["warnings"][-1])
        # Hand-written mistakes show up in validate, and never fail conformance.
        (self.bundle / "tasks" / "hand.md").write_text(
            "---\ntype: Task\ndescription: d\nx-okf-state: doing\n---\n", encoding="utf-8")
        rep = verify.validate(self.bundle)
        self.assertTrue(rep["conformant"])
        self.assertTrue(any("x-okf-state: doing" in w["warning"] for w in rep["warnings"]))

    def test_profiles_combine_and_init_keeps_what_is_there(self):
        self.init("project")
        idx = self.bundle / "index.md"
        idx.write_text(idx.read_text(encoding="utf-8").replace('"0.3"', '"0.3"   # pinned'), encoding="utf-8")
        self.init("code")
        self.assertEqual(profiles.declared(self.bundle), ["project", "code"])
        self.assertIn("# pinned", idx.read_text(encoding="utf-8"))
        types = profiles.types_of(self.bundle)
        self.assertIn("Task", types)
        self.assertIn("Subsystem", types)
        self.assertIn("x-okf-date", types["Decision"].fields)
        before = idx.read_bytes()
        self.init("code")
        self.assertEqual(idx.read_bytes(), before)

    def test_custom_profile_travels_with_the_bundle(self):
        mine = self.root / "recipes.yaml"
        mine.write_text("name: recipes\nextends: worklog\ntypes:\n  Recipe:\n    folder: food\n    color: '#123456'\n",
                        encoding="utf-8")
        self.init(str(mine))
        mine.unlink()
        got = write.add(self.bundle, {"type": "Recipe", "title": "Soup"}, "")
        self.assertEqual(got["id"], "food/soup")
        colors = {n["id"]: n["color"] for n in graph.build(self.bundle)["nodes"]}
        self.assertEqual(colors["food/soup"], "#123456")
        # Somebody opens the bundle without the file: reading still works.
        (self.bundle / ".okf" / "profiles" / "recipes.yaml").unlink()
        index.regenerate(self.bundle)
        self.assertTrue(any("no profile `recipes`" in w["warning"]
                            for w in verify.validate(self.bundle)["warnings"]))

    def test_adding_a_profile_to_an_older_bundle_keeps_code(self):
        self.bundle.mkdir()
        idx = self.bundle / "index.md"
        idx.write_text('---\nokf_version: "0.3"\n---\n# Subdirectories\n', encoding="utf-8")
        self.init()
        self.assertEqual(profiles.declared(self.bundle), [])
        self.init("worklog")
        self.assertEqual(profiles.declared(self.bundle), ["code", "worklog"])

    def test_failed_init_writes_nothing(self):
        self.init("nope", ok=False)
        mine = self.root / "mine.yaml"
        mine.write_text("name: mine\ntypes: { A: {} }\n", encoding="utf-8")
        self.init(mine, "nope", ok=False)
        self.cli("init", "--bundle", self.bundle, "--repo", self.root / "gone", ok=False)
        self.assertFalse(self.bundle.exists())


class RepoLocationTests(ProfileTests):
    """A bundle remembers where its code is, so commands work from anywhere."""

    def setUp(self):
        super().setUp()
        self.repo = self.root / "app"
        self.repo.mkdir()
        (self.repo / "a.py").write_text("def f():\n    return 1\n", encoding="utf-8")

    # Run only this class's own tests.
    for _name in [n for n in dir(ProfileTests) if n.startswith("test_")]:
        locals()[_name] = None
    del _name

    def make(self):
        self.cli("init", "--bundle", self.bundle, "--repo", self.repo)
        for n in range(3):
            write.add(self.bundle, {"type": "Subsystem", "title": f"S{n}", "sources": [
                {"id": "f", "resource": "a.py#L1-L2", "anchor": "def f"}]}, "F returns one here.[^f]\n",
                repo=self.repo)

    def test_repo_is_recorded_and_found_from_any_directory(self):
        self.make()
        self.assertEqual(profiles.root_metadata(self.bundle)[profiles.REPO_KEY], "../app")
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        self.assertIn("ok           3", self.cli("verify", "--stamp", "--bundle", self.bundle, cwd=elsewhere))
        self.assertIn("ok           3", self.cli("verify", cwd=self.bundle))     # --bundle is implied
        self.cli("finish", cwd=self.bundle)
        (self.repo / "a.py").write_text("def f():\n    return 2\n", encoding="utf-8")
        self.assertIn("affected concepts (3)", self.cli("state", "dirty", cwd=self.bundle))

    def test_missing_or_wrong_repo_never_costs_a_stamp(self):
        self.make()
        self.cli("verify", "--stamp", cwd=self.bundle)
        path = self.bundle / "subsystems" / "s0.md"
        before = path.read_bytes()
        wrong = self.root / "wrong"
        wrong.mkdir()
        self.assertIn("is --repo right", self.cli("verify", "--stamp", "--repo", wrong, cwd=self.bundle, ok=False))
        self.repo.rename(self.root / "moved")
        out = self.cli("verify", "--stamp", cwd=self.bundle)
        self.assertIn("not on this machine", out)
        self.assertIn("unreachable  3", out)
        self.assertEqual(path.read_bytes(), before)

    def test_bundle_inside_the_repo_does_not_track_itself(self):
        inside = self.repo / "docs" / "knowledge"
        self.cli("init", cwd=self.repo)
        self.assertEqual(profiles.root_metadata(inside)[profiles.REPO_KEY], "../..")
        self.cli("finish", cwd=self.repo)
        self.assertEqual(list(state.load(inside)["hashes"]), ["a.py"])

    def test_changed_attachment_marks_its_concept(self):
        self.init("worklog")
        (self.bundle / "references").mkdir()
        doc = self.bundle / "references" / "minutes.txt"
        doc.write_text("Option A\n", encoding="utf-8")
        write.add(self.bundle, {"type": "Decision", "title": "D", "sources": [
            {"id": "m", "resource": "/references/minutes.txt#L1", "anchor": "Option A"}]},
            "We chose option A.[^m]\n", repo=None)
        self.assertIn("ok           1", self.cli("verify", "--stamp", cwd=self.bundle))
        self.cli("finish", cwd=self.bundle)
        self.assertIn("affected concepts (0)", self.cli("state", "dirty", cwd=self.bundle))
        doc.write_text("Option B\n", encoding="utf-8")
        out = self.cli("state", "dirty", cwd=self.bundle)
        self.assertIn("decisions/d", out)
        self.assertIn("references/minutes.txt", out)

    def test_profile_command(self):
        self.assertIn("worklog", self.cli("profile"))
        out = self.cli("profile", "worklog")
        self.assertIn("x-okf-state: open | waiting | blocked | done | cancelled  (default open)", out)
        self.assertEqual(json.loads(self.cli("profile", "code", "--json"))["scan"], True)
        self.cli("profile", "nope", ok=False)


class GuideTests(unittest.TestCase):
    """The examples in the guides must work as written."""

    SKILL = SCRIPTS.parent

    def test_examples_in_guides_are_accepted(self):
        cases = {"SKILL.md": "code", "reference/profile-project.md": "project"}
        for name, prof in cases.items():
            text = (self.SKILL / name).read_text(encoding="utf-8")
            examples = re.findall(r"<<'JSON'\n(.*?)\nJSON\n", text, re.S)
            self.assertTrue(examples, name)
            for raw in examples:
                with self.subTest(guide=name), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp).resolve()
                    (root / "src/auth").mkdir(parents=True)
                    (root / "src/auth/session.py").write_text(
                        "\n" * 40 + "def create_session():\n" + "    pass\n" * 60, encoding="utf-8")
                    okf = [sys.executable, str(SCRIPTS / "okf.py")]
                    subprocess.run([*okf, "init", "--profile", prof, "--bundle", "kb"],
                                   cwd=root, check=True, capture_output=True)
                    got = subprocess.run([*okf, "add", "--bundle", "kb", "--data", "-"], input=raw,
                                         cwd=root, capture_output=True, text=True)
                    self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
                    cid = next(p for p in (root / "kb").rglob("*.md")
                               if p.name not in ("index.md", "log.md"))
                    # Any `okf set` shown for this concept must name it correctly.
                    shown = re.search(r'"\$OKF" set (\S+)[^\n]*\\\n(?:[^\n]*\\\n)*[^\n]*body-file', text)
                    if shown:
                        self.assertEqual(cid.relative_to(root / "kb").with_suffix("").as_posix(),
                                         shown.group(1))
                    self.assertEqual(verify.validate(root / "kb")["warnings"], [])

    def test_worklog_capture_examples_run_in_order(self):
        text = (self.SKILL / "reference/profile-worklog.md").read_text(encoding="utf-8")
        examples = re.findall(r"<<'JSON'\n(.*?)\nJSON\n", text, re.S)
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp).resolve() / "kb"
            okf = [sys.executable, str(SCRIPTS / "okf.py")]
            subprocess.run([*okf, "init", "--profile", "worklog", "--bundle", bundle], check=True,
                           capture_output=True)
            for raw, outcome in zip(examples, ("added", "updated")):
                got = subprocess.run([*okf, "capture", "--bundle", bundle, "--data", "-", "--json"],
                                     input=raw, capture_output=True, text=True)
                self.assertEqual(got.returncode, 0, got.stdout + got.stderr)
                self.assertEqual([r["outcome"] for r in json.loads(got.stdout)["items"]], [outcome])
            self.assertEqual(len(examples), 2)
            fm = document.Document.load(bundle / "tasks/get-the-signed-contract-from-lee.md").frontmatter
            self.assertEqual(([s["id"] for s in fm["sources"]], fm["x-okf-state"]),
                             (["lee-1201", "lee-0107"], "done"))
            self.assertEqual(verify.validate(bundle)["warnings"], [])

    def test_custom_profile_example_loads(self):
        text = (self.SKILL / "reference/custom-profiles.md").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "hiring.yaml"
            path.write_text(re.search(r"```yaml\n(.*?)```", text, re.S).group(1), encoding="utf-8")
            types = profiles.read(path).types
        self.assertIn("Interview", types)
        self.assertNotIn("Conversation", types)

    def test_links_between_guides_resolve(self):
        for path in [self.SKILL / "SKILL.md", *(self.SKILL / "reference").glob("*.md")]:
            text = re.sub(r"```.*?```|~~~.*?~~~", "", path.read_text(encoding="utf-8"), flags=re.S)
            for link in re.findall(r"\]\((?!https?:|#|/)([^)#]+)", re.sub(r"``.*?``|`[^`\n]*\]\([^`]*`", "", text)):
                if link.startswith("../") or "://" in link:
                    continue
                self.assertTrue((path.parent / link).exists(), f"{path.name} -> {link}")

    def test_every_builtin_profile_has_a_guide(self):
        skill = (self.SKILL / "SKILL.md").read_text(encoding="utf-8")
        for name in profiles.available():
            self.assertIn(f"(reference/profile-{name}.md)", skill)


if __name__ == "__main__":
    unittest.main()
