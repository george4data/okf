"""Editing frontmatter must change what was asked for, and nothing else."""
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import document, index, upgrade, yamlsrc

SAMPLE = """\
# who owns this: ops
type: Meeting   # keep this comment
title: 'Weekly sync'
description: >
  Weekly sync covering the
  vendor contract
x-okf-notes: |
  line one: keep me
  line two
tags: [ops,   vendor]
sources:
    - id: mail
      resource: "Email from vendor"   # their words
      x-extra: {a: 1,  b: [2,3]}
    - {id: two, resource: 'https://example.com/a#b'}
x-okf-when: 12:30
"""


class YamlSourceTests(unittest.TestCase):
    def test_reads_block_scalars_and_core_schema(self):
        got = yamlsrc.load(SAMPLE)
        self.assertEqual(got["description"], "Weekly sync covering the vendor contract\n")
        self.assertEqual(got["x-okf-notes"], "line one: keep me\nline two\n")
        self.assertEqual(got["x-okf-when"], "12:30")
        self.assertEqual(got["sources"][0]["x-extra"], {"a": 1, "b": [2, 3]})
        core = yamlsrc.load("a: no\nb: 010\nc: 2026-01-01\nd: null\ne: True\nf: 1.5\ng:\n")
        self.assertEqual(core, {"a": "no", "b": 10, "c": "2026-01-01", "d": None,
                                "e": True, "f": 1.5, "g": None})

    @unittest.skipUnless(document._yaml, "PyYAML not installed")
    def test_both_parsers_agree(self):
        text = SAMPLE + "n: no\no: 010\nd: 2026-01-01\n"
        self.assertTrue(yamlsrc.same(yamlsrc.load(text), document.parse_yaml(text)))

    def test_rejects_what_it_cannot_represent(self):
        for text in ("a: &x 1\nb: *x\n", "a: !!int '3'\n", "? k\n: v\n", "a: b: c\n",
                     "a: 'open\n", "a: [1, 2\n", "a: 1\n   b: 2\n", "\ta: 1\n"):
            with self.subTest(text=text), self.assertRaises(yamlsrc.YamlError):
                yamlsrc.load(text)

    def test_patch_touches_only_the_changed_values(self):
        new = yamlsrc.load(SAMPLE)
        new["sources"][0]["resource"] = "Email from vendor, 2026-12-01"
        new["sources"].append({"id": "three", "resource": "repo:a.py#L1-L2"})
        new["verified"] = [{"by": "process:x/1", "at": "2026-12-01T00:00:00Z"}]
        out = yamlsrc.patch(SAMPLE, new)
        self.assertTrue(yamlsrc.same(yamlsrc.load(out), new))
        gone = [ln for ln in SAMPLE.splitlines() if ln not in out.splitlines()]
        self.assertEqual(gone, ['      resource: "Email from vendor"   # their words'])
        self.assertIn("# their words", out)

    def test_patch_refuses_rather_than_corrupts(self):
        with self.assertRaises(yamlsrc.YamlError):
            yamlsrc.patch("a: 1\na: 2\n", {"a": 3})
        with self.assertRaises(yamlsrc.YamlError):
            yamlsrc.patch("a: &x 1\nb: 2\n", {"a": 1, "b": 3})

    def test_random_edits_read_back_exactly(self):
        rnd = random.Random(7)
        words = ["a", "no", "12:30", "", "a: b", "x #y", "- q", "l1\nl2\n", " pad ", 'q"\'', "é😀",
                 "{x", "2026-01-01", "\u2028", "tab\t", "null", 3, 1.5, True, None]

        def value(depth):
            roll = rnd.random()
            if depth == 0 or roll < .5:
                return rnd.choice(words)
            if roll < .75:
                return {k: value(depth - 1) for k in rnd.sample("abcde", rnd.randint(0, 3))}
            return [value(depth - 1) for _ in range(rnd.randint(0, 3))]

        for _ in range(400):
            old = {k: value(2) for k in rnd.sample("abcdefg", 4)}
            text = yamlsrc.dump(old) + "\n"
            self.assertTrue(yamlsrc.same(yamlsrc.load(text), old), text)
            new = {**old, rnd.choice(list(old)): value(2), "z": value(2)}
            self.assertTrue(yamlsrc.same(yamlsrc.load(yamlsrc.patch(text, new)), new), text)


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name)

    def _each_parser(self):
        for lib in ([document._yaml, None] if document._yaml else [None]):
            with self.subTest(pyyaml=bool(lib)), mock.patch.object(document, "_yaml", lib):
                yield

    def test_save_keeps_everything_else_with_and_without_pyyaml(self):
        path = self.bundle / "a.md"
        for _ in self._each_parser():
            path.write_text(f"---\n{SAMPLE}---\n\n\nBody  \n\nno newline at end", encoding="utf-8")
            doc = document.Document.load(path)
            doc.frontmatter["title"] = "Monthly sync"
            self.assertTrue(doc.save())
            want = SAMPLE.replace("'Weekly sync'", "Monthly sync")
            self.assertEqual(path.read_text(encoding="utf-8"),
                             f"---\n{want}---\n\n\nBody  \n\nno newline at end")
            self.assertFalse(document.Document.load(path).save())

    def test_windows_newlines_survive(self):
        path = self.bundle / "a.md"
        path.write_bytes(b"---\r\ntype: Note\r\ntitle: Old\r\n---\r\n\r\nOne\r\nTwo\r\n")
        doc = document.Document.load(path)
        doc.frontmatter["title"] = "New"
        doc.save()
        self.assertEqual(path.read_bytes(),
                         b"---\r\ntype: Note\r\ntitle: New\r\n---\r\n\r\nOne\r\nTwo\r\n")

    def test_unsafe_edit_leaves_the_file_alone(self):
        path = self.bundle / "a.md"
        text = "---\ntype: Note\nx-a: &k {v: 1}\nx-b: *k\n---\nBody\n"
        for _ in self._each_parser():
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(document.OKFError):
                doc = document.Document.load(path)
                doc.frontmatter["title"] = "New"
                doc.save()
            self.assertEqual(path.read_text(encoding="utf-8"), text)

    def test_unreadable_root_metadata_is_never_regenerated_away(self):
        idx = self.bundle / "index.md"
        text = '---\nokf_version: "0.3"\ntitle: Mine: all mine\n---\n\n# Old\n'
        idx.write_text(text, encoding="utf-8")
        for _ in self._each_parser():
            with self.assertRaises(document.OKFError):
                index.regenerate(self.bundle)
            with self.assertRaises(document.OKFError):
                upgrade.upgrade(self.bundle, metadata={"license": "MIT"})
            self.assertEqual(idx.read_text(encoding="utf-8"), text)

    def test_index_keeps_root_metadata_verbatim(self):
        idx = self.bundle / "index.md"
        head = '---\nokf_version: "0.3"   # pinned\ntitle: >\n  Long\n  title\n---\n'
        idx.write_text(head + "\n# Old\n", encoding="utf-8")
        for _ in self._each_parser():
            index.regenerate(self.bundle)
            self.assertTrue(idx.read_text(encoding="utf-8").startswith(head))


if __name__ == "__main__":
    unittest.main()
