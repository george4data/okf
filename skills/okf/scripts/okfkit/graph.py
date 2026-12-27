"""Build the concept graph from an OKF v0.3 bundle.

Emits two artifacts from one pass:

  graph.json  the machine entry point — typed edges + adjacency index, small
              enough for an agent to load whole before opening any concept.
  viz.html    the human entry point — same data, rendered with Cytoscape.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .document import (
    OKF_VERSION,
    TOOL_ACTOR,
    PATH_FIELDS,
    PATH_SUBFIELDS,
    allows_v02_root_fallback,
    bundle_okf_version,
    code_path,
    current_verified,
    is_stale,
    iter_concepts,
    normalize_sources,
    normalize_tags,
    normalize_verified,
    stale_state,
    status_of,
    trust_tier,
    utc_now,
)

# Inline markdown links whose target is a .md file, optional #fragment.
_LINK_RE = re.compile(r"\[[^\]]*\]\(\s*([^)\s]+?\.md)(?:#[^)\s]*)?\s*\)")
# Reference-style markdown link definitions: `[label]: target.md`
_REF_DEF_RE = re.compile(r"^\s*\[([^\]]+)\]:\s*<?([^>\s]+?\.md)(?:#[^>\s]*)?>?", re.M)
_REF_USE_RE = re.compile(r"\[[^\]]+\]\[([^\]]*)\]")
# URI scheme check (RFC 3986)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
# Fenced code blocks are stripped before link extraction so example markdown
# inside a ```` ``` ```` fence does not manufacture edges.
_FENCE_RE = re.compile(r"^(```|~~~).*?^\1", re.M | re.S)

EDGE_KINDS = {
    "links_to": {"label": "links to", "color": "#94a3b8", "style": "solid"},
    "derives_from": {"label": "derives from", "color": "#8b5cf6", "style": "dashed"},
    "describes": {"label": "describes", "color": "#14b8a6", "style": "dashed"},
    "computes_with": {"label": "computes with", "color": "#f59e0b", "style": "solid"},
    "superseded_by": {"label": "superseded by", "color": "#ec4899", "style": "dashed"},
    "depends_on": {"label": "depends on", "color": "#0ea5e9", "style": "dotted"},
}

TYPE_PALETTE = {
    "Codebase": "#0f172a",
    "Architecture": "#6366f1",
    "Subsystem": "#3b82f6",
    "Module": "#60a5fa",
    "Domain Entity": "#8b5cf6",
    "Business Rule": "#a855f7",
    "Interface": "#10b981",
    "API Endpoint": "#10b981",
    "Data Store": "#14b8a6",
    "Workflow": "#f59e0b",
    "Decision": "#ef4444",
    "Runbook": "#f97316",
    "Convention": "#84cc16",
    "Integration": "#06b6d4",
    "Attested Computation": "#eab308",
    "Reference": "#64748b",
    "Constraint": "#db2777",
    # Types used by the format's own data-catalog bundles, so this viewer
    # renders any OKF bundle sensibly, not only codebase ones.
    "BigQuery Dataset": "#8b5cf6",
    "BigQuery Table": "#3b82f6",
    "Metric": "#a855f7",
    "Policy": "#ef4444",
    "Playbook": "#f97316",
    "Skill": "#14b8a6",
    # Design/research workspaces: knowledge that precedes an implementation.
    "Knowledge Base": "#0f172a",
    "Product Idea": "#ec4899",
    "Product Spec": "#d946ef",
}
DEFAULT_COLOR = "#94a3b8"


def _strip_fences(body: str) -> str:
    return _FENCE_RE.sub("", body)


def _extract_body_links(body: str) -> list[str]:
    clean = _strip_fences(body)
    targets = list(_LINK_RE.findall(clean))
    ref_defs = {k.strip().casefold(): v for k, v in _REF_DEF_RE.findall(clean)}
    if ref_defs:
        for m in _REF_USE_RE.finditer(clean):
            key = m.group(1).strip().casefold()
            if key and key in ref_defs:
                targets.append(ref_defs[key])
    return targets


def _normalize_in_bundle(parts: list[str]) -> str | None:
    """Resolve path segments strictly inside the bundle root.

    Returns None if `..` escapes above the bundle root (§6: values resolving
    outside the bundle root are external).
    """
    out: list[str] = []
    for part in parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not out:
                return None
            out.pop()
            continue
        out.append(part)
    if not out:
        return None
    cid = "/".join(out)
    return cid[:-3] if cid.endswith(".md") else cid


def resolve_target(raw: str, doc_id: str, ids: set[str], *,
                   root_fallback: bool = False) -> str | None:
    """Resolve a link/path target to a concept id, or None (OKF v0.3 §6).

    Resolution order (§6):
    1. A value with a URI scheme (e.g. `https:`, `mailto:`) is external -> None.
    2. A value starting with `/` resolves from the bundle root.
    3. Any other value resolves from the directory of the file containing it.

    A path escaping above the bundle root (`..`) is external and returns None.
    `root_fallback` implements the §12.1 compatibility fallback for v0.2 or
    unversioned bundles only.
    """
    if not raw or raw.startswith("#") or _SCHEME_RE.match(raw):
        return None
    target = unquote(raw.split("#", 1)[0].split("?", 1)[0].strip())
    if not target:
        return None

    if target.startswith("/"):
        cid = _normalize_in_bundle(target.lstrip("/").split("/"))
        return cid if cid and cid in ids else None

    cid = _normalize_in_bundle(doc_id.split("/")[:-1] + target.split("/"))
    if cid and cid in ids:
        return cid
    if root_fallback and not target.startswith(".."):
        cid_root = _normalize_in_bundle(target.split("/"))
        if cid_root and cid_root in ids:
            return cid_root
    return None


def _path_relations(fm: dict[str, Any]) -> list[tuple[str, str]]:
    """(kind, raw_target) pairs carried in frontmatter (§6.2, §6.4)."""
    out: list[tuple[str, str]] = []
    if isinstance(fm.get("resource"), str):
        out.append(("describes", fm["resource"]))
    for src in normalize_sources(fm):
        res = src.get("resource")
        if isinstance(res, str):
            out.append(("derives_from", res))
    for key in PATH_FIELDS:
        val = fm.get(key)
        if isinstance(val, str) and val.strip():
            kind = "superseded_by" if key == "superseded_by" else "computes_with"
            out.append((kind, val))
    for key, sub in PATH_SUBFIELDS.items():
        val = fm.get(key)
        if isinstance(val, dict) and isinstance(val.get(sub), str):
            out.append(("computes_with", val[sub]))
    return out


def build(bundle_root: Path, *, name: str | None = None,
          scan: dict[str, Any] | None = None) -> dict[str, Any]:
    bundle_root = Path(bundle_root)
    if not bundle_root.is_dir():
        raise FileNotFoundError(f"bundle not found: {bundle_root}")

    declared_version = bundle_okf_version(bundle_root)
    use_v02_fallback = allows_v02_root_fallback(declared_version)

    docs = dict(iter_concepts(bundle_root))
    ids = set(docs)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    bodies: dict[str, str] = {}
    seen: set[tuple[str, str, str]] = set()
    unresolved: list[dict[str, str]] = []

    def add_edge(src: str, dst: str, kind: str) -> None:
        if dst == src:
            return
        key = (src, dst, kind)
        if key in seen:
            return
        seen.add(key)
        edges.append({"source": src, "target": dst, "kind": kind})

    for cid, doc in docs.items():
        fm = doc.frontmatter
        body = doc.body or ""
        bodies[cid] = body

        for raw in _extract_body_links(body):
            target = resolve_target(raw, cid, ids)
            if target:
                add_edge(cid, target, "links_to")
            elif not _SCHEME_RE.match(raw) and not raw.endswith("index.md"):
                unresolved.append({"from": cid, "target": raw})

        for kind, raw in _path_relations(fm):
            target = resolve_target(raw, cid, ids, root_fallback=use_v02_fallback)
            if target:
                add_edge(cid, target, kind)

        tags = normalize_tags(fm)
        gen = fm.get("generated") if isinstance(fm.get("generated"), dict) else {}
        sup_raw = str(fm.get("superseded_by") or "").strip()
        sup_target = (
            resolve_target(sup_raw, cid, ids, root_fallback=use_v02_fallback)
            if sup_raw else None
        )
        s_state = stale_state(fm)

        nodes.append({
            "id": cid,
            "label": str(fm.get("title") or cid.rsplit("/", 1)[-1]),
            "type": str(fm.get("type") or "Unknown"),
            "description": str(fm.get("description") or ""),
            "resource": str(fm.get("resource") or ""),
            "tags": tags,
            "dir": cid.rsplit("/", 1)[0] if "/" in cid else "",
            "status": status_of(fm),
            "superseded_by": sup_target or sup_raw,
            "trust_tier": trust_tier(fm),
            "stale": is_stale(fm),
            "stale_state": s_state,
            "stale_after": str(fm.get("stale_after") or ""),
            "generated": gen or {},
            "verified": normalize_verified(fm),
            "verified_current": current_verified(fm),
            "sources": normalize_sources(fm),
            "color": TYPE_PALETTE.get(str(fm.get("type") or ""), DEFAULT_COLOR),
            # Body length is a weak signal, so keep its influence narrow: a
            # wide range pins every substantial concept at the cap and the
            # oversized circles then bury their own labels.
            "size": 20 + min(26, len(body) // 900),
        })

    # depends_on edges lifted from a structural scan, when one is present.
    if scan:
        add_dependency_edges(scan, docs, add_edge)

    adjacency: dict[str, dict[str, list[str]]] = {
        n["id"]: {"out": [], "in": []} for n in nodes
    }
    for e in edges:
        adjacency[e["source"]]["out"].append(f"{e['kind']}:{e['target']}")
        adjacency[e["target"]]["in"].append(f"{e['kind']}:{e['source']}")

    orphans = sorted(i for i, a in adjacency.items() if not a["out"] and not a["in"])
    by_kind: dict[str, int] = {}
    for e in edges:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1

    return {
        "okf_version": declared_version or OKF_VERSION,
        "generator": TOOL_ACTOR,
        "bundle": name or bundle_root.resolve().name,
        "generated_at": utc_now(),
        "reading_note": (
            "Machine entry point for this OKF bundle. `adjacency` maps each "
            "concept id to its typed in/out edges as '<kind>:<concept id>'. "
            "Open docs/knowledge/<id>.md to read a concept. Prefer this file "
            "over viz.html, which is the same data wrapped in presentation."
        ),
        "edge_kinds": EDGE_KINDS,
        "types": sorted({n["type"] for n in nodes}),
        "stats": {
            "concepts": len(nodes),
            "edges": len(edges),
            "edges_by_kind": by_kind,
            "orphans": len(orphans),
            "unresolved_links": len(unresolved),
            "trust": {
                tier: sum(1 for n in nodes if n["trust_tier"] == tier)
                for tier in ("unverified", "machine-confirmed", "human-reviewed")
            },
            "stale": sum(1 for n in nodes if n["stale"]),
            "stale_malformed": sum(1 for n in nodes if n["stale_state"] == "malformed"),
        },
        "orphans": orphans,
        "unresolved_links": unresolved[:200],
        "nodes": sorted(nodes, key=lambda n: n["id"]),
        "edges": sorted(edges, key=lambda e: (e["source"], e["kind"], e["target"])),
        "adjacency": adjacency,
        "_bodies": bodies,
    }


def add_dependency_edges(scan: dict[str, Any], docs: dict[str, Any], add_edge) -> None:
    """Lift file-level import edges into concept-level `depends_on` edges.

    A concept claims the files listed in its `sources[].resource`; an import
    between two claimed files becomes an edge between the claiming concepts.
    """
    owner: dict[str, str] = {}
    for cid, doc in docs.items():
        for src in normalize_sources(doc.frontmatter):
            path = code_path(src.get("resource"))
            if path:
                owner.setdefault(path, cid)

    for src_file, targets in (scan.get("structure", {}).get("imports") or {}).items():
        a = owner.get(src_file.lstrip("/"))
        if not a:
            continue
        for tgt_file in targets:
            b = owner.get(str(tgt_file).lstrip("/"))
            if b and b != a:
                add_edge(a, b, "depends_on")


# Node fields that exist for rendering or that restate provenance already held
# in the concept file. They are dropped from graph.json: full `sources` alone
# ran to ~74% of the file on a well-anchored bundle, which defeats the point of
# a topology index small enough to load whole before opening any concept.
_HEAVY_NODE_FIELDS = ("sources", "generated", "verified", "verified_current", "color", "size")


def lean(graph: dict[str, Any]) -> dict[str, Any]:
    """The machine-facing projection: topology and triage signals, no payload."""
    out = dict(graph)
    out["nodes"] = [
        {**{k: v for k, v in n.items() if k not in _HEAVY_NODE_FIELDS},
         "source_count": len(n.get("sources") or [])}
        for n in graph["nodes"]
    ]
    out["reading_note"] = (
        "Machine entry point for this OKF bundle. `adjacency` maps each concept "
        "id to its typed in/out edges as '<kind>:<concept id>'. Open "
        "<bundle>/<id>.md to read a concept — its frontmatter carries the full "
        "`sources` provenance omitted here. Prefer this file over viz.html, "
        "which is the same graph wrapped in presentation."
    )
    return out


def write(bundle_root: Path, *, name: str | None = None,
          scan: dict[str, Any] | None = None,
          json_out: Path | None = None,
          html_out: Path | None = None) -> dict[str, Any]:
    from .viz_assets import render_html

    bundle_root = Path(bundle_root)
    graph = build(bundle_root, name=name, scan=scan)
    bodies = graph.pop("_bodies")

    json_path = Path(json_out) if json_out else bundle_root / "graph.json"
    json_path.parent.mkdir(parents=True, exist_ok=True)
    # default=str: YAML parses `at: 2026-08-17T00:00:00Z` and bare dates into
    # datetime/date objects, which json cannot encode on its own.
    json_path.write_text(json.dumps(lean(graph), indent=2, default=str) + "\n",
                         encoding="utf-8")

    html_path = Path(html_out) if html_out else bundle_root / "viz.html"
    html_path.write_text(render_html(graph, bodies), encoding="utf-8")

    return {
        "graph_json": str(json_path),
        "viz_html": str(html_path),
        **graph["stats"],
    }
