import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))
from okfkit.context import pack


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name)
        self.content = """---
type: Subsystem
title: Session cookies
stale_after: 2000-01-01
sources:
  - id: impl
    resource: src/session.py#L1-L3
---
Cookies are signed.[^impl]

[^impl]: Implementation
"""
        (self.bundle / "session.md").write_text(self.content)
        (self.bundle / "old.md").write_text(
            "---\ntype: Subsystem\nstatus: deprecated\n---\nSession cookies")
        (self.bundle / "index.md").write_text("# Session cookies")

    def test_preserves_evidence_and_reports_freshness(self):
        result = pack(self.bundle, "session cookies")
        self.assertEqual([c["id"] for c in result["concepts"]], ["session"])
        self.assertEqual(result["concepts"][0]["content"], self.content)
        self.assertTrue(result["concepts"][0]["stale"])
        self.assertEqual(result["concepts"][0]["trust_tier"], "unverified")
        self.assertEqual(result["budget"]["used_chars"], len(self.content))

    def test_budget_does_not_truncate_citations(self):
        result = pack(self.bundle, "session", max_chars=len(self.content) - 1)
        self.assertEqual(result["concepts"], [])
        self.assertEqual(result["omitted"], [{"id": "session", "reason": "budget"}])

    def test_deprecated_opt_in_and_no_match(self):
        self.assertEqual(pack(self.bundle, "session", include_deprecated=True)["matched"], 2)
        self.assertEqual(pack(self.bundle, "unrelated")["matched"], 0)

    def test_invalid_inputs(self):
        for kwargs in ({"limit": 0}, {"max_chars": -1}):
            with self.assertRaises(ValueError):
                pack(self.bundle, "session", **kwargs)
        with self.assertRaises(ValueError):
            pack(self.bundle, "!!!")
        with self.assertRaises(ValueError):
            pack(self.bundle / "missing", "session")

    def test_cli_is_read_only_and_emits_json(self):
        before = {p.name: p.read_bytes() for p in self.bundle.iterdir()}
        result = subprocess.run([sys.executable, str(SCRIPTS / "okf.py"),
                                 "context", "--bundle", str(self.bundle),
                                 "--query", "cookies"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["matched"], 1)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.bundle.iterdir()})


if __name__ == "__main__":
    unittest.main()
