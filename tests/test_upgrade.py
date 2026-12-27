import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import document, upgrade


class UpgradeFrameworkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name)

    def test_v01_to_v03_chained_upgrade(self):
        (self.bundle / "metrics").mkdir()
        (self.bundle / "metrics" / "rev.md").write_text(
            """---
type: Metric
title: Revenue
timestamp: '2026-05-28T22:53:05+00:00'
tags: [finance]
---

# Definition
Total revenue.

# Citations
- https://wiki.acme/finance/revenue
- https://wiki.acme/finance/handbook
""",
            encoding="utf-8",
        )

        ver, src = upgrade.detect_version(self.bundle)
        self.assertEqual((ver, src), ("0.1", "inferred"))

        report = upgrade.upgrade(
            self.bundle,
            target_version="0.3",
            metadata={"title": "Finance KB", "license": "MIT"},
        )
        self.assertEqual([s["to"] for s in report["steps"]], ["0.2", "0.3"])
        self.assertTrue(report["conformance"]["conformant"])

        doc = document.Document.load(self.bundle / "metrics" / "rev.md")
        self.assertNotIn("timestamp", doc.frontmatter)
        self.assertEqual(doc.frontmatter["generated"]["at"], "2026-05-28T22:53:05Z")
        self.assertEqual(len(doc.frontmatter["sources"]), 2)
        self.assertNotIn("# Citations", doc.body)

        idx = document.Document.load(self.bundle / "index.md")
        self.assertEqual(idx.frontmatter["okf_version"], "0.3")
        self.assertEqual(idx.frontmatter["title"], "Finance KB")
        self.assertEqual(idx.frontmatter["license"], "MIT")
        self.assertTrue((self.bundle / "log.md").exists())
        self.assertIn("Migration", (self.bundle / "log.md").read_text(encoding="utf-8"))

    def test_v02_to_v03_dry_run_and_apply(self):
        (self.bundle / "index.md").write_text('---\nokf_version: "0.2"\n---\n', encoding="utf-8")
        (self.bundle / "computations").mkdir()
        (self.bundle / "references" / "skills").mkdir(parents=True)
        (self.bundle / "references" / "attesters").mkdir(parents=True)
        (self.bundle / "references" / "skills" / "run.md").write_text(
            "---\ntype: Reference\ntitle: Run\n---\nInstructions.\n", encoding="utf-8"
        )
        (self.bundle / "references" / "attesters" / "check.py").write_text(
            "def attest(r): return {'ok': True}\n", encoding="utf-8"
        )
        (self.bundle / "computations" / "rev.md").write_text(
            """---
type: Attested Computation
title: Revenue
runtime: bigquery
executor:
  resource: references/skills/run.md
attester:
  resource: references/attesters/check.py
generated: {by: okf-skill/0.1, at: "2026-06-28T14:00:00Z"}
verified: {by: "human:dana", at: "2026-06-25T09:00:00Z"}
stale_after: not-a-date
sources:
  - id: code
    resource: src/billing/rev.py#L10-L20
    last_modified: "2026-06-20 12:00:00+00:00"
---

# Computation

    SELECT SUM(amount) FROM revenue
""",
            encoding="utf-8",
        )
        (self.bundle / "old.md").write_text(
            "---\ntype: Subsystem\ntitle: Legacy\nstatus: deprecated\n---\nOld.\n",
            encoding="utf-8",
        )

        # Dry run must NOT modify any files
        before = {
            str(p.relative_to(self.bundle)): p.read_bytes()
            for p in self.bundle.rglob("*") if p.is_file()
        }
        dry = upgrade.upgrade(self.bundle, dry_run=True)
        after_dry = {
            str(p.relative_to(self.bundle)): p.read_bytes()
            for p in self.bundle.rglob("*") if p.is_file()
        }
        self.assertEqual(before, after_dry)
        self.assertEqual(dry["detected_version"], "0.2")
        self.assertTrue(any(c["kind"] == "rewrite_path_field" for c in dry["changes"]))
        self.assertTrue(any(c["kind"] == "fence_computation" for c in dry["changes"]))
        review_codes = {r["code"] for r in dry["review_items"]}
        self.assertIn("trust_tier_dropped", review_codes)
        self.assertIn("malformed_stale_after", review_codes)
        self.assertIn("missing_superseded_by", review_codes)

        # Apply upgrade
        applied = upgrade.upgrade(self.bundle, dry_run=False)
        self.assertTrue(applied["conformance"]["conformant"])

        rev = document.Document.load(self.bundle / "computations" / "rev.md")
        # In-bundle bare paths rewritten to `/`-prefixed
        self.assertEqual(rev.frontmatter["executor"]["resource"], "/references/skills/run.md")
        self.assertEqual(rev.frontmatter["attester"]["resource"], "/references/attesters/check.py")
        # A repo path gets a scheme, so that it no longer reads as a bundle path (§6)
        self.assertEqual(rev.frontmatter["sources"][0]["resource"], "repo:src/billing/rev.py#L10-L20")
        # Space-separated UTC timestamp normalized
        self.assertEqual(rev.frontmatter["sources"][0]["last_modified"], "2026-06-20T12:00:00Z")
        # Indented computation fenced
        self.assertIn("```\nSELECT SUM(amount) FROM revenue\n```", rev.body)
        # Never fabricated a new human verification!
        self.assertEqual(document.trust_tier(rev.frontmatter), "unverified")

        # Second run is idempotent
        second = upgrade.upgrade(self.bundle)
        self.assertTrue(second["already_current"])
        self.assertEqual(second["changes"], [])

    def test_extensible_registry_and_downgrade_rejected(self):
        with self.assertRaises(ValueError):
            upgrade.resolve_migration_path("0.3", "0.2")

        # Register a temporary 0.3 -> 0.4 step and verify chaining from 0.1
        dummy = upgrade.MigrationStep(
            from_version="0.3", to_version="0.4",
            summary="Test future step",
            run=lambda root, dry_run, opts: ([], []),
        )
        upgrade.MIGRATIONS.append(dummy)
        try:
            chain = upgrade.resolve_migration_path("0.1", "0.4")
            self.assertEqual([(s.from_version, s.to_version) for s in chain],
                             [("0.1", "0.2"), ("0.2", "0.3"), ("0.3", "0.4")])
        finally:
            upgrade.MIGRATIONS.remove(dummy)

    def test_cli_upgrade_dry_run_json(self):
        (self.bundle / "index.md").write_text('---\nokf_version: "0.2"\n---\n', encoding="utf-8")
        (self.bundle / "a.md").write_text("---\ntype: Subsystem\ntitle: A\n---\nBody.\n", encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "okf.py"), "upgrade",
             "--bundle", str(self.bundle), "--dry-run", "--json"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["dry_run"])
        self.assertEqual(data["detected_version"], "0.2")
        self.assertEqual(data["target_version"], "0.3")


if __name__ == "__main__":
    unittest.main()
