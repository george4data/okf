import datetime as dt
import os
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import context, document, graph, index, verify


class OkfV03Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name)

    def test_rfc3339_timestamps_and_stale_state(self):
        now = dt.datetime(2026, 7, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
        self.assertIsNotNone(document.parse_timestamp("2026-06-30T14:00:00Z"))
        self.assertIsNotNone(document.parse_timestamp("2026-06-30T14:00:00+02:00"))
        self.assertEqual(
            document.parse_timestamp("2026-06-30"),
            dt.datetime(2026, 6, 30, 0, 0, 0, tzinfo=dt.timezone.utc),
        )
        # Naive datetime without UTC offset is invalid per OKF v0.3 §5
        self.assertIsNone(document.parse_timestamp("2026-06-30T14:00:00"))

        self.assertEqual(document.stale_state({}, now=now), "none")
        self.assertEqual(document.stale_state({"stale_after": ""}, now=now), "none")
        self.assertEqual(document.stale_state({"stale_after": "2026-07-02"}, now=now), "fresh")
        self.assertEqual(document.stale_state({"stale_after": "2026-07-01"}, now=now), "stale")
        self.assertEqual(document.stale_state({"stale_after": "not-a-date"}, now=now), "malformed")
        # §5.5 / §11.2: malformed stale_after MUST NOT be treated as fresh
        self.assertTrue(document.is_stale({"stale_after": "not-a-date"}, today=now))
        self.assertFalse(document.is_stale({"stale_after": "2026-07-02"}, today=now))

    def test_trust_tier_uses_current_verifications_only(self):
        # Verified BEFORE last meaningful change -> unverified (§5.3)
        fm_stale_ver = {
            "generated": {"by": "okf-skill/0.2", "at": "2026-06-28T14:00:00Z"},
            "verified": {"by": "human:dana", "at": "2026-06-25T09:00:00Z"},
        }
        self.assertEqual(document.trust_tier(fm_stale_ver), "unverified")

        # Verified AFTER last change by human -> human-reviewed
        fm_human = {
            "generated": {"by": "okf-skill/0.2", "at": "2026-06-20T14:00:00Z"},
            "verified": {"by": "human:dana", "at": "2026-06-25T09:00:00Z"},
        }
        self.assertEqual(document.trust_tier(fm_human), "human-reviewed")

        # Verified by team: -> machine-confirmed (§7)
        fm_team = {
            "generated": {"by": "okf-skill/0.2", "at": "2026-06-20T14:00:00Z"},
            "verified": {"by": "team:platform", "at": "2026-06-25T09:00:00Z"},
        }
        self.assertEqual(document.trust_tier(fm_team), "machine-confirmed")

        # Missing `at` is ignored (§5.2)
        fm_no_at = {"verified": {"by": "human:dana"}}
        self.assertEqual(document.trust_tier(fm_no_at), "unverified")

    def test_non_concept_markdown_skipped_and_warned_not_errored(self):
        (self.bundle / "README.md").write_text("# Just a readme\n", encoding="utf-8")
        (self.bundle / "notes.md").write_text("---\ntitle: Draft note\n---\nNo type here.\n", encoding="utf-8")
        (self.bundle / "auth.md").write_text(
            '---\ntype: Subsystem\ntitle: Auth\ndescription: Auth subsystem.\ngenerated: {by: okf-skill/0.2, at: "2026-08-17T09:00:00Z"}\n---\nBody.\n',
            encoding="utf-8",
        )

        concepts = dict(document.iter_concepts(self.bundle))
        self.assertEqual(list(concepts), ["auth"])

        report = verify.validate(self.bundle)
        self.assertTrue(report["conformant"])
        self.assertEqual(report["concepts"], 1)
        self.assertEqual(report["non_concepts"], 2)
        warn_files = {w["file"] for w in report["warnings"]}
        self.assertIn("README.md", warn_files)
        self.assertIn("notes.md", warn_files)

    def test_validate_catches_duplicate_keys_and_log_frontmatter(self):
        (self.bundle / "dup.md").write_text(
            "---\ntype: Subsystem\ntype: Module\n---\nBody\n", encoding="utf-8"
        )
        (self.bundle / "log.md").write_text(
            "---\ntitle: Bad log\n---\n## 2026-08-17\n- entry\n", encoding="utf-8"
        )
        report = verify.validate(self.bundle)
        self.assertFalse(report["conformant"])
        err_files = {e["file"] for e in report["errors"]}
        self.assertIn("dup.md", err_files)
        self.assertIn("log.md", err_files)

    def test_index_preserves_root_bundle_metadata(self):
        (self.bundle / "index.md").write_text(
            '---\nokf_version: "0.3"\ntitle: Acme KB\ndescription: Core knowledge.\nlicense: CC-BY-4.0\nx-acme-team: core\n---\n\n# Old\n',
            encoding="utf-8",
        )
        (self.bundle / "auth.md").write_text(
            "---\ntype: Subsystem\ntitle: Auth\ndescription: Handles auth.\n---\nBody.\n",
            encoding="utf-8",
        )

        index.regenerate(self.bundle)
        root_doc = document.Document.load(self.bundle / "index.md")
        self.assertEqual(root_doc.frontmatter["okf_version"], "0.3")
        self.assertEqual(root_doc.frontmatter["title"], "Acme KB")
        self.assertEqual(root_doc.frontmatter["description"], "Core knowledge.")
        self.assertEqual(root_doc.frontmatter["license"], "CC-BY-4.0")
        self.assertEqual(root_doc.frontmatter["x-acme-team"], "core")
        self.assertIn("[Auth](auth.md)", root_doc.body)

    def test_v03_path_resolution_and_superseded_by_edge(self):
        (self.bundle / "index.md").write_text('---\nokf_version: "0.3"\n---\n', encoding="utf-8")
        (self.bundle / "metrics").mkdir()
        (self.bundle / "references").mkdir()
        (self.bundle / "references" / "skill.md").write_text(
            "---\ntype: Reference\ntitle: Runner\n---\nRun.\n", encoding="utf-8"
        )
        (self.bundle / "metrics" / "new.md").write_text(
            "---\ntype: Metric\ntitle: Margin v2\n---\nCurrent margin.\n", encoding="utf-8"
        )
        (self.bundle / "metrics" / "old.md").write_text(
            "---\ntype: Metric\ntitle: Margin v1\nstatus: deprecated\nsuperseded_by: /metrics/new.md\nexecutor:\n  resource: references/skill.md\n---\nOld margin.\n",
            encoding="utf-8",
        )

        g = graph.build(self.bundle)
        edges = {(e["source"], e["kind"], e["target"]) for e in g["edges"]}
        self.assertIn(("metrics/old", "superseded_by", "metrics/new"), edges)
        # In v0.3, bare `references/skill.md` inside `metrics/old.md` resolves
        # relative to `metrics/` (not bundle root), so it must NOT create an edge.
        self.assertNotIn(("metrics/old", "computes_with", "references/skill"), edges)

        # Escaping bundle root via `..` must return None (external)
        self.assertIsNone(graph.resolve_target("../../outside.md", "metrics/old", {"outside"}))

        # Context follows superseded_by and excludes unknown statuses
        (self.bundle / "metrics" / "custom.md").write_text(
            "---\ntype: Metric\ntitle: Margin archived\nstatus: archived\n---\nMargin custom.\n",
            encoding="utf-8",
        )
        res = context.pack(self.bundle, "Margin v1")
        ids = [c["id"] for c in res["concepts"]]
        self.assertIn("metrics/new", ids)
        self.assertNotIn("metrics/old", ids)
        self.assertNotIn("metrics/custom", ids)
        new_entry = next(c for c in res["concepts"] if c["id"] == "metrics/new")
        self.assertEqual(new_entry.get("superseded_from"), ["metrics/old"])

    def test_symlink_outside_bundle_ignored(self):
        with tempfile.TemporaryDirectory() as outside:
            ext = Path(outside) / "secret.md"
            ext.write_text("---\ntype: Subsystem\ntitle: Secret\n---\nOutside.\n", encoding="utf-8")
            link = self.bundle / "leak.md"
            os.symlink(ext, link)
            self.assertEqual(list(document.iter_concepts(self.bundle)), [])

    def test_stdlib_fallback_yaml_roundtrip(self):
        sample = {
            "okf_version": "0.3",
            "type": "Subsystem",
            "tags": ["auth", "security"],
            "generated": {"by": "okf-skill/0.2", "at": "2026-08-17T09:00:00Z"},
            "sources": [
                {"id": "s1", "resource": "src/a.py#L1-L5", "author": "human:dana"},
            ],
        }
        dumped = document._fallback_dump(sample)
        parsed = document._fallback_parse(dumped)
        self.assertEqual(parsed["okf_version"], "0.3")
        self.assertEqual(parsed["tags"], ["auth", "security"])
        self.assertEqual(parsed["generated"]["at"], "2026-08-17T09:00:00Z")
        self.assertIsInstance(parsed["sources"], list)
        self.assertEqual(parsed["sources"][0]["id"], "s1")
        self.assertEqual(parsed["sources"][0]["author"], "human:dana")


if __name__ == "__main__":
    unittest.main()
