"""A stamp must mean that every source was opened, matched and cited."""
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import citations, document, graph, state, upgrade, verify

RULE = "def is_refundable(o):\n    return o.age_days <= 30\n"


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "repo"
        self.bundle = Path(self.tmp.name) / "kb"
        (self.repo / "src").mkdir(parents=True)
        self.bundle.mkdir()
        (self.bundle / "index.md").write_text('---\nokf_version: "0.3"\n---\n', encoding="utf-8")
        self.code = self.repo / "src" / "r.py"
        self.code.write_text(RULE, encoding="utf-8")

    def concept(self, sources, body="Refundable for 30 days.[^r]\n\n[^r]: rule\n", extra="", name="refund"):
        path = self.bundle / f"{name}.md"
        path.write_text(f"---\ntype: Business Rule\ndescription: d\n{extra}sources:\n{sources}---\n{body}",
                        encoding="utf-8")
        return path

    def anchored(self, **kw):
        return self.concept('  - id: r\n    resource: repo:src/r.py#L1-L2\n    anchor: "def is_refundable"\n', **kw)

    def run_verify(self, **kw):
        rep = verify.verify(self.bundle, self.repo, **kw)
        return rep, {r["concept"]: r["state"] for r in rep["results"]}

    def tier(self, name="refund"):
        return document.trust_tier(document.Document.load(self.bundle / f"{name}.md").frontmatter)

    def test_changed_code_is_drift_even_when_the_anchor_survives(self):
        path = self.anchored()
        self.run_verify(stamp=True)
        self.assertEqual(self.tier(), "machine-confirmed")
        self.code.write_text(RULE.replace("30", "7"), encoding="utf-8")
        rep, states = self.run_verify(stamp=True)
        self.assertEqual(states["refund"], "failed")
        self.assertEqual(rep["results"][0]["sources"][0]["verdict"], "drifted")
        self.assertEqual(rep["withdrawn"], ["refund"])
        self.assertEqual(self.tier(), "unverified")
        # It stays failed until somebody re-reads it and says so.
        self.assertEqual(self.run_verify(stamp=True)[1]["refund"], "failed")
        path.write_text(path.read_text(encoding="utf-8").replace("30 days", "7 days"), encoding="utf-8")
        self.assertEqual(self.run_verify(accept=["refund"])[1]["refund"], "ok")
        self.assertEqual(self.run_verify()[1]["refund"], "ok")
        with self.assertRaises(document.OKFError):
            self.run_verify(accept=["nope"])

    def test_code_that_only_moved_is_followed(self):
        path = self.anchored()
        self.run_verify(stamp=True)
        self.code.write_text("import os\n\n\n" + RULE, encoding="utf-8")
        rep, states = self.run_verify(stamp=True)
        self.assertEqual((states["refund"], rep["relocated"]), ("ok", ["refund"]))
        self.assertIn("repo:src/r.py#L4-L5", path.read_text(encoding="utf-8"))

    def test_unanchored_span_moves_only_when_unambiguous(self):
        self.concept("  - id: r\n    resource: repo:src/r.py#L1-L2\n")
        self.run_verify(stamp=True)
        self.code.write_text("x = 1\n" + RULE, encoding="utf-8")
        self.assertEqual(self.run_verify()[1]["refund"], "ok")
        self.code.write_text("x = 1\n" + RULE + RULE, encoding="utf-8")
        self.assertEqual(self.run_verify()[1]["refund"], "failed")

    def test_anchor_must_be_inside_the_cited_lines(self):
        self.code.write_text("import os\nimport re\n" + RULE, encoding="utf-8")
        self.anchored()
        rep, states = self.run_verify(stamp=True)
        self.assertEqual(rep["results"][0]["sources"][0]["verdict"], "misanchored")
        self.assertEqual(self.tier(), "unverified")

    def test_unmatched_sources_are_never_stamped(self):
        cases = {
            "web": "https://example.com/policy",
            "mail": '"Email from vendor, 2026-12-01"',
            "whole": "repo:src/r.py",
            "folder": "repo:src",
        }
        for name, res in cases.items():
            self.concept(f"  - id: r\n    resource: {res}\n", name=name)
        # One good source does not make up for one that was not checked.
        self.concept("  - id: r\n    resource: repo:src/r.py#L1-L2\n  - id: w\n    resource: https://e.com\n",
                     name="mixed")
        rep, states = self.run_verify(stamp=True)
        self.assertEqual(set(states.values()), {"partial"})
        self.assertEqual(rep["stamped"], [])
        self.assertIn("anchor_sha", (self.bundle / "mixed.md").read_text(encoding="utf-8"))

    def test_uncited_claims_are_not_stamped(self):
        self.anchored(body="The API deletes all users nightly.\n")
        self.concept("  - id: r\n    resource: repo:src/r.py#L1-L2\n", body="Claim here.[^typo]\n", name="typo")
        rep, states = self.run_verify(stamp=True)
        self.assertEqual(states, {"refund": "uncited", "typo": "uncited"})
        self.assertEqual(rep["stamped"], [])

    def test_false_stamp_from_an_older_release_is_withdrawn_but_others_stay(self):
        path = self.concept("  - id: r\n    resource: https://e.com\n",
                            extra='verified:\n  - { by: "human:dana", at: "2026-01-02" }\n'
                                  '  - { by: "process:okf-verify/0.1", at: "2026-01-03T00:00:00Z" }\n')
        self.run_verify(stamp=True)
        self.assertEqual(document.Document.load(path).frontmatter["verified"],
                         [{"by": "human:dana", "at": "2026-01-02"}])
        self.assertEqual(self.tier(), "human-reviewed")

    def test_history_is_kept_and_does_not_grow(self):
        old = '{ by: "process:okf-verify/0.1", at: "2026-01-01T00:00:00Z" }'
        path = self.anchored(extra='generated: { by: a/1, at: "2026-02-01T00:00:00Z" }\n'
                                   f"verified:\n  - {old}\n")
        for _ in range(3):
            self.run_verify(stamp=True)
        self.assertEqual(len(document.Document.load(path).frontmatter["verified"]), 2)
        self.assertIn(old, path.read_text(encoding="utf-8"))

    def test_read_only_without_stamp(self):
        path = self.anchored()
        before = path.read_bytes()
        self.run_verify()
        self.assertEqual(path.read_bytes(), before)

    def test_source_forms(self):
        (self.bundle / "docs").mkdir()
        (self.bundle / "docs" / "note.txt").write_text("one\ntwo\n", encoding="utf-8")
        (self.repo / "my file.py").write_text("a\n", encoding="utf-8")
        body = "Claim.[^r]\n\n[^r]: r\n"
        self.concept("  - id: r\n    resource: src/r.py#L1-L2\n", name="legacy")
        self.concept("  - id: r\n    resource: /src/r.py#L1-L2\n", name="slashed")
        self.concept("  - id: r\n    resource: note.txt#L1-L2\n", name="docs/beside", body=body)
        self.concept("  - id: r\n    resource: ../../repo/src/r.py#L1-L2\n", name="docs/dotted", body=body)
        self.concept("  - id: r\n    resource: repo:my%20file.py#L1\n", name="spaced", body=body)
        self.concept("  - id: r\n    resource: repo:../../etc/passwd#L1\n", name="escape", body=body)
        states = self.run_verify()[1]
        self.assertEqual(states, {"legacy": "ok", "slashed": "ok", "docs/beside": "ok", "docs/dotted": "ok",
                                  "spaced": "ok", "escape": "partial"})
        owned = state.concept_sources(self.bundle, self.repo)
        self.assertEqual(owned, {"legacy": ["src/r.py"], "slashed": ["src/r.py"], "docs/dotted": ["src/r.py"], "spaced": ["my file.py"]})
        warned = [w["file"] for w in verify.validate(self.bundle)["warnings"] if "repo:<path>" in w["warning"]]
        self.assertEqual(warned, ["legacy.md"])

    def test_upgrade_labels_code_sources_in_current_bundles(self):
        path = self.concept('  - id: r\n    resource: src/r.py#L1-L2   # the rule\n'
                            '  - id: m\n    resource: "Email from vendor"\n'
                            "  - id: gone\n    resource: src/gone.py\n")
        dry = upgrade.upgrade(self.bundle, repo_root=self.repo, dry_run=True)
        self.assertEqual([c["kind"] for c in dry["changes"]], ["label_code_source"])
        self.assertEqual([r["code"] for r in dry["review_items"]], ["ambiguous_source_path"])
        self.assertNotIn("repo:", path.read_text(encoding="utf-8"))
        upgrade.upgrade(self.bundle, repo_root=self.repo)
        self.assertIn("resource: repo:src/r.py#L1-L2   # the rule", path.read_text(encoding="utf-8"))
        self.assertEqual(upgrade.upgrade(self.bundle, repo_root=self.repo)["changes"], [])

    def test_upgrade_labels_paths_written_from_the_repo_root(self):
        path = self.concept("  - id: r\n    resource: /src/r.py#L1-L2\n")
        upgrade.upgrade(self.bundle, repo_root=self.repo)
        self.assertIn("resource: repo:src/r.py#L1-L2\n", path.read_text(encoding="utf-8"))

    def test_concept_resource_is_a_graph_edge(self):
        (self.bundle / "dana.md").write_text("---\ntype: Person\n---\n", encoding="utf-8")
        (self.bundle / "sync.md").write_text("---\ntype: Meeting\nresource: dana.md\n---\n", encoding="utf-8")
        edges = {(e["source"], e["kind"], e["target"]) for e in graph.build(self.bundle)["edges"]}
        self.assertEqual(edges, {("sync", "describes", "dana")})


class CitationTests(unittest.TestCase):
    FM = {"sources": [{"id": "a", "resource": "x"}, {"id": "b", "resource": "y"}]}

    def test_audit(self):
        body = ("# Heading words do not count here\n\n"
                "A sourced claim is fine.[^a]\n\n"
                "This claim has no source at all.\n\n"
                "See [the other concept](x.md) for details.\n\n"
                "```\nnot a claim, just code [^zz]\n```\n\n"
                "Broken reference `[^code]` here.[^typo]\n\n"
                "[^a]: A\n")
        got = citations.audit(self.FM, body)
        self.assertEqual(got["cited"], ["a", "typo"])
        self.assertEqual(got["unknown"], ["typo"])
        self.assertEqual(got["undefined"], ["typo"])
        self.assertEqual(got["unused"], ["b"])
        self.assertEqual(got["uncited_lines"], [5])

    def test_warnings(self):
        text = " ".join(citations.warnings(self.FM, "Nothing here cites a source.\n"))
        self.assertIn("a, b never cited", text)
        self.assertIn("without a citation at body line 1", text)
        claim = "Somebody decided this last week.\n"
        self.assertTrue(citations.warnings({"generated": {"by": "agent/1"}}, claim))
        self.assertEqual(citations.warnings({"generated": {"by": "human:dana"}}, claim), [])


if __name__ == "__main__":
    unittest.main()
