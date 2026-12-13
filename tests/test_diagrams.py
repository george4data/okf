import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/okf/scripts"
sys.path.insert(0, str(SCRIPTS))

from okfkit import diagrams, graph, verify


class DiagramsIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bundle = Path(self.tmp.name)

    def test_extract_mermaid_blocks_and_audit(self):
        (self.bundle / "workflows").mkdir()
        (self.bundle / "architecture").mkdir()
        (self.bundle / "workflows" / "checkout.md").write_text(
            """---
type: Workflow
title: Checkout
description: Checkout payment flow.
---

# Flow

```mermaid
sequenceDiagram
    accTitle: Checkout flow
    accDescr: Client posts order and receives 201 or 402.
    participant client as Client
    participant api as Checkout API
    client->>api: POST /checkout
```
""",
            encoding="utf-8",
        )
        (self.bundle / "workflows" / "missing-acc.md").write_text(
            """---
type: Workflow
title: Refund
description: Refund flow.
---

```mermaid
flowchart LR
    a["Start"] --> b["End"]
```
""",
            encoding="utf-8",
        )
        (self.bundle / "architecture" / "overview.md").write_text(
            """---
type: Architecture
title: System overview
description: High-level topology.
---

Prose only.
""",
            encoding="utf-8",
        )

        report = diagrams.audit(self.bundle)
        self.assertEqual(report["total_diagrams"], 2)
        by_cid = {c["concept"]: c for c in report["concepts_with_diagrams"]}
        self.assertIn("workflows/checkout", by_cid)
        self.assertEqual(by_cid["workflows/checkout"]["blocks"][0]["grammar"], "sequenceDiagram")
        self.assertEqual(by_cid["workflows/checkout"]["blocks"][0]["acc_title"], "Checkout flow")
        self.assertIn("Client posts order", by_cid["workflows/checkout"]["blocks"][0]["acc_descr"])

        # Hygiene warnings only for missing-acc (checkout has both accTitle & accDescr)
        warned_cids = {w["concept"] for w in report["hygiene_warnings"]}
        self.assertEqual(warned_cids, {"workflows/missing-acc"})

        # Architecture concept without a diagram gets service-topology recommendation
        missing_by_cid = {m["concept"]: m for m in report["missing_candidates"]}
        self.assertIn("architecture/overview", missing_by_cid)
        self.assertEqual(missing_by_cid["architecture/overview"]["blueprint"], "service-topology")

        # validate() warns on missing accTitle/accDescr but stays conformant
        vreport = verify.validate(self.bundle)
        self.assertTrue(vreport["conformant"])
        self.assertTrue(any("accTitle" in w["warning"] for w in vreport["warnings"]))

    def test_locate_mermaid_design_via_env_and_cli_json(self):
        fake_skill = self.bundle / "_fake_skill"
        fake_skill.mkdir()
        (fake_skill / "SKILL.md").write_text("---\nname: mermaid-design\n---\n", encoding="utf-8")
        (self.bundle / "arch.md").write_text(
            "---\ntype: Architecture\ntitle: Core\n---\nNo diagram yet.\n", encoding="utf-8"
        )

        old = os.environ.get("MERMAID_DESIGN_SKILL")
        os.environ["MERMAID_DESIGN_SKILL"] = str(fake_skill)
        try:
            located = diagrams.locate_mermaid_design()
            self.assertEqual(located, fake_skill.resolve())

            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "okf.py"), "diagrams",
                 "--bundle", str(self.bundle), "--json"],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["mermaid_design_skill"], str(fake_skill.resolve()))
            self.assertEqual(len(data["missing_candidates"]), 1)
        finally:
            if old is None:
                os.environ.pop("MERMAID_DESIGN_SKILL", None)
            else:
                os.environ["MERMAID_DESIGN_SKILL"] = old

    def test_viz_html_includes_mermaid_support_and_graph_ignores_mermaid_links(self):
        (self.bundle / "a.md").write_text(
            """---
type: Architecture
title: A
---

```mermaid
flowchart LR
    accTitle: Topology
    accDescr: A calls B.
    a["[A](not-a-link.md)"] --> b["B"]
```
""",
            encoding="utf-8",
        )
        stats = graph.write(self.bundle)
        self.assertEqual(stats["unresolved_links"], 0)
        viz = (self.bundle / "viz.html").read_text(encoding="utf-8")
        self.assertIn("mermaid.min.js", viz)
        self.assertIn("language-mermaid", viz)


if __name__ == "__main__":
    unittest.main()
