#!/usr/bin/env python3
"""okf — deterministic tooling for building, maintaining, and upgrading an OKF v0.3
bundle from a codebase.

Every subcommand here is mechanical: no model, no network, no tokens. The
authoring pass that writes concept prose is the agent's job; everything a
regex, a parser or git can answer is answered here instead.

  okf init      scaffold a bundle in a working directory
  okf scan      passes 0-4: census, structure, git history, docs, clusters
  okf skeleton  compress source files for an authoring agent to read
  okf add       create a concept that is valid OKF v0.3, or refuse
  okf set       change a concept, touching only the values that changed
  okf context   retrieve complete concepts as budgeted JSON
  okf index     regenerate index.md at every level (§8)
  okf graph     build graph.json + viz.html
  okf verify    cross-check source anchors against the code (§5.2)
  okf validate  OKF v0.3 conformance check (§11)
  okf diagrams  audit Mermaid fences and run mermaid-design static checks
  okf upgrade   migrate an existing bundle to a newer OKF spec version
  okf state     record a scan / list concepts dirtied since it
  okf log       prepend an entry to log.md (§9)
  okf finish    index + graph + state + validate, the standard end-of-run step
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from okfkit import context as context_mod
from okfkit import diagrams as diagrams_mod    # noqa: E402
from okfkit import graph as graph_mod          # noqa: E402
from okfkit import index as index_mod          # noqa: E402
from okfkit import scan as scan_mod            # noqa: E402
from okfkit import skeleton as skel_mod        # noqa: E402
from okfkit import state as state_mod          # noqa: E402
from okfkit import upgrade as upgrade_mod      # noqa: E402
from okfkit import verify as verify_mod        # noqa: E402
from okfkit import write as write_mod          # noqa: E402
from okfkit import yamlsrc                     # noqa: E402
from okfkit.document import (                  # noqa: E402
    OKF_VERSION, OKFError, TOOL_ACTOR, dump_yaml, utc_now,
)

DEFAULT_BUNDLE = "docs/knowledge"

LAYOUT = [
    ("architecture", "System shape, boundaries, entrypoints, deployment topology"),
    ("subsystems", "One concept per cohesive area of the codebase"),
    ("domain", "Entities, invariants, business rules and vocabulary"),
    ("interfaces", "HTTP endpoints, events, CLIs, public APIs"),
    ("data", "Stores, schemas, migrations, retention"),
    ("workflows", "End-to-end flows that cross subsystem boundaries"),
    ("decisions", "Architecture decisions and the reasoning behind them"),
    ("operations", "Build, deploy, runbooks, on-call procedures"),
    ("conventions", "House patterns, and the anti-knowledge of what is NOT true"),
    ("computations", "Attested Computations: sanctioned formulas and queries"),
    ("references", "Mirrored external material and vendor documentation"),
]

LOG_TEMPLATE = """# Bundle history

## {date}

- **Initialization**: Bundle scaffolded by `{tool}` (OKF v{version}) for `{repo}`.
"""


def _out(data, as_json: bool, text: str = "") -> None:
    if as_json:
        json.dump(data, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    else:
        print(text or json.dumps(data, indent=2, default=str))


# --------------------------------------------------------------------------

def cmd_init(a: argparse.Namespace) -> int:
    bundle, repo = Path(a.bundle), Path(a.repo).resolve()
    bundle.mkdir(parents=True, exist_ok=True)
    (bundle / state_mod.STATE_DIR).mkdir(exist_ok=True)

    created = []
    idx = bundle / "index.md"
    if not idx.exists():
        root_fm: dict[str, str] = {"okf_version": OKF_VERSION}
        if a.title:
            root_fm["title"] = a.title
        if a.description:
            root_fm["description"] = a.description
        if a.license:
            root_fm["license"] = a.license
        idx.write_text(f"---\n{dump_yaml(root_fm)}\n---\n\n# Subdirectories\n",
                       encoding="utf-8")
        created.append(str(idx))
    log = bundle / "log.md"
    if not log.exists():
        log.write_text(
            LOG_TEMPLATE.format(date=utc_now()[:10], repo=repo.name, version=OKF_VERSION,
                                tool=TOOL_ACTOR),
            encoding="utf-8",
        )
        created.append(str(log))

    gitignore = bundle / state_mod.STATE_DIR / ".gitignore"
    if a.ignore_state and not gitignore.exists():
        gitignore.write_text("scan.json\n", encoding="utf-8")
        created.append(str(gitignore))

    print(f"bundle root : {bundle.resolve()}")
    print(f"repo root   : {repo}")
    print(f"okf version : {OKF_VERSION}")
    print(f"created     : {', '.join(created) or '(nothing new)'}")
    print("\nsuggested layout (directories are created as concepts land in them):")
    for name, purpose in LAYOUT:
        print(f"  {name:<14} {purpose}")
    return 0


def cmd_scan(a: argparse.Namespace) -> int:
    repo = Path(a.repo).resolve()
    result = scan_mod.run(repo, days=a.days)
    if a.out:
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
        print(f"scan written to {out}")
    if a.json:
        _out(result, True)
    else:
        print(scan_mod.summary(result))
    return 0


def cmd_skeleton(a: argparse.Namespace) -> int:
    repo = Path(a.repo).resolve()
    paths = list(a.paths)

    if a.cluster:
        scan_file = Path(a.scan) if a.scan else Path(a.bundle) / ".okf" / "scan.json"
        if not scan_file.exists():
            print(f"error: {scan_file} not found; run `okf scan --out {scan_file}` first",
                  file=sys.stderr)
            return 2
        data = json.loads(scan_file.read_text(encoding="utf-8"))
        match = [c for c in data["clusters"]["clusters"] if c["id"] == a.cluster]
        if not match:
            ids = ", ".join(c["id"] for c in data["clusters"]["clusters"])
            print(f"error: no cluster `{a.cluster}`. available: {ids}", file=sys.stderr)
            return 2
        paths = match[0]["files"]

    if not paths:
        print("error: give paths, or --cluster with a scan file", file=sys.stderr)
        return 2

    if a.no_tests:
        paths = [p for p in paths if not scan_mod.is_test(p)]

    sys.stdout.write(skel_mod.render(repo, paths, keep_depth=a.keep_depth,
                                     max_lines=a.max_lines, doc_lines=a.doc_lines))
    return 0


def cmd_index(a: argparse.Namespace) -> int:
    written = index_mod.regenerate(Path(a.bundle))
    _out({"written": written}, a.json,
         f"regenerated {len(written)} index.md file(s):\n  " + "\n  ".join(written))
    return 0


def cmd_graph(a: argparse.Namespace) -> int:
    scan_data = None
    scan_file = Path(a.scan) if a.scan else Path(a.bundle) / ".okf" / "scan.json"
    if scan_file.exists():
        try:
            scan_data = json.loads(scan_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            scan_data = None

    stats = graph_mod.write(Path(a.bundle), name=a.name, scan=scan_data)
    text = (f"graph.json  {stats['graph_json']}\n"
            f"viz.html    {stats['viz_html']}\n"
            f"concepts    {stats['concepts']}\n"
            f"edges       {stats['edges']}  {stats['edges_by_kind']}\n"
            f"orphans     {stats['orphans']}\n"
            f"unresolved  {stats['unresolved_links']}\n"
            f"trust       {stats['trust']}\n"
            f"stale       {stats['stale']}")
    _out(stats, a.json, text)
    return 0


STATE_HELP = {
    "ok": "every source matched, and the body cites them",
    "partial": "has a source that cannot be matched mechanically; not stamped",
    "uncited": "sources matched, but the body does not cite them properly; not stamped",
    "failed": "a source changed, moved out of reach or is missing",
    "no-sources": "nothing to check",
}


def _parse_value(key: str, raw: str):
    """`[a, b]`, `{k: v}` and quoted text are YAML. Anything else is taken literally."""
    if raw[:1] in ("[", "{", '"', "'"):
        try:
            return yamlsrc.load(f"v: {raw}\n")["v"]
        except yamlsrc.YamlError as exc:
            raise write_mod.Refused([f"{key}: {exc}"]) from exc
    return raw if key in write_mod.TEXT_KEYS else yamlsrc.resolve_plain(raw)


def _pairs(op: str, items: list[str]) -> list[tuple[str, str, object]]:
    out = []
    for item in items:
        key, eq, raw = item.partition("=")
        if not eq or not key.strip():
            raise write_mod.Refused([f"`{item}` must look like KEY=VALUE"])
        out.append((op, key.strip(), _parse_value(key.strip(), raw)))
    return out


def _read_arg(path: str) -> str:
    return sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")


def _report_write(result: dict, as_json: bool) -> int:
    if as_json:
        _out(result, True)
        return 0
    did = {"add": "added", "set": "updated"}[result["action"]]
    if not result["written"]:
        did = "nothing to change in" if result.get("changed") == [] else f"dry run; would have {did}"
    print(f"{did} {result['id']}  ({result['path']})")
    if result.get("changed"):
        print(f"  changed: {', '.join(result['changed'])}")
    for w in result["warnings"]:
        print(f"  warn   {w}")
    return 0


def _refused(exc: write_mod.Refused, as_json: bool) -> int:
    if as_json:
        _out({"written": False, "problems": exc.problems}, True)
    else:
        print("refused; nothing was written:", file=sys.stderr)
        for problem in exc.problems:
            print(f"  {problem}", file=sys.stderr)
    return 2


def cmd_add(a: argparse.Namespace) -> int:
    try:
        fields: dict = {}
        body = None
        cid = a.id
        if a.data:
            try:
                fields = json.loads(_read_arg(a.data))
            except json.JSONDecodeError as exc:
                raise write_mod.Refused([f"--data is not valid JSON: {exc}"]) from exc
            if not isinstance(fields, dict):
                raise write_mod.Refused(["--data must be a JSON object"])
            body = fields.pop("body", None)
            cid = cid or fields.pop("id", None)
            if body is not None and not isinstance(body, str) or cid is not None and not isinstance(cid, str):
                raise write_mod.Refused(["`id` and `body` must be text"])
        for key in ("type", "title", "description", "status"):
            if getattr(a, key) is not None:
                fields[key] = getattr(a, key)
        if a.tag:
            fields["tags"] = a.tag
        for op, key, value in _pairs("set", a.set):
            write_mod.assign(fields, key, value, op)
        if a.body_file:
            body = _read_arg(a.body_file)
        result = write_mod.add(Path(a.bundle), fields, body or "", cid=cid,
                               by=a.by or write_mod.default_actor(), repo=Path(a.repo),
                               dry_run=a.dry_run)
    except write_mod.Refused as exc:
        return _refused(exc, a.json)
    return _report_write(result, a.json)


def cmd_set(a: argparse.Namespace) -> int:
    try:
        changes = _pairs("set", a.set) + _pairs("append", a.append) \
            + [("unset", key, None) for key in a.unset]
        result = write_mod.update(
            Path(a.bundle), a.id, changes=changes,
            body=_read_arg(a.body_file) if a.body_file else None,
            by=a.by or write_mod.default_actor(), minor=a.minor, repo=Path(a.repo),
            dry_run=a.dry_run)
    except write_mod.Refused as exc:
        return _refused(exc, a.json)
    return _report_write(result, a.json)


def cmd_verify(a: argparse.Namespace) -> int:
    report = verify_mod.verify(Path(a.bundle), Path(a.repo).resolve(),
                               stamp=a.stamp, accept=a.accept)
    if a.json:
        _out(report, True)
        return 0
    print(f"checked {report['concepts']} concepts against {report['repo']}")
    for state, n in sorted(report["by_state"].items()):
        print(f"  {state:<12} {n:<4} {STATE_HELP.get(state, '')}".rstrip())
    show = [r for r in report["results"] if r["state"] != "no-sources"
            and (r["state"] != "ok" or any(c["verdict"] == "relocated" for c in r["sources"]))]
    show.sort(key=lambda r: r["state"] != "failed")
    for r in show[:40]:
        print(f"\n{r['concept']}  [{r['state']}]")
        for c in r["sources"]:
            if c["verdict"] == "relocated" or not c["checked"]:
                print(f"    {c['verdict']:<11} {c['resource']} — {c['detail']}")
    if len(show) > 40:
        print(f"\n… {len(show) - 40} more; use --json for all of them")
    if a.stamp or a.accept:
        print(f"\nstamped {len(report['stamped'])} concept(s) as "
              f"{verify_mod.VERIFIER}; followed moved code in {len(report['relocated'])}")
        if report["withdrawn"]:
            print(f"withdrew an earlier stamp from {len(report['withdrawn'])}: "
                  f"{', '.join(report['withdrawn'][:10])}")
        for u in report["unwritable"]:
            print(f"NOT WRITTEN {u['concept']}: {u['reason']}")
    return 1 if report["by_state"].get("failed") or report["unwritable"] else 0


def cmd_validate(a: argparse.Namespace) -> int:
    report = verify_mod.validate(Path(a.bundle))
    if a.json:
        _out(report, True)
        return 0 if report["conformant"] else 1
    non_c = report.get("non_concepts", 0)
    extra = f" ({non_c} non-concept .md skipped)" if non_c else ""
    print(f"{report['concepts']} concepts{extra} — "
          f"{'CONFORMANT' if report['conformant'] else 'NOT CONFORMANT'} with OKF v{OKF_VERSION}")
    for e in report["errors"]:
        print(f"  ERROR  {e['file']}: {e['error']}")
    if a.warnings:
        for w in report["warnings"]:
            print(f"  warn   {w['file']}: {w['warning']}")
    elif report["warnings"]:
        print(f"  ({len(report['warnings'])} warnings; pass --warnings to see them)")
    return 0 if report["conformant"] else 1


def cmd_diagrams(a: argparse.Namespace) -> int:
    try:
        report = diagrams_mod.audit(
            Path(a.bundle),
            repo_root=Path(a.repo).resolve(),
            run_checker=a.check,
        )
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if a.json:
        _out(report, True)
        if a.check and any(r.get("ran") and not r.get("ok") for r in report["checker_results"]):
            return 1
        return 0

    skill = report["mermaid_design_skill"] or f"(not installed — see {report['mermaid_design_repo']})"
    print(f"mermaid-design  {skill}")
    print(f"diagrams        {report['total_diagrams']} block(s) across "
          f"{len(report['concepts_with_diagrams'])} concept(s)")

    if not a.missing:
        for item in report["concepts_with_diagrams"]:
            grams = ", ".join(b["grammar"] or "empty" for b in item["blocks"])
            print(f"  {item['concept']}  [{item['type']}]  {len(item['blocks'])} fence(s): {grams}")

    if report["hygiene_warnings"] and not a.missing:
        print(f"\nhygiene warnings ({len(report['hygiene_warnings'])}):")
        for w in report["hygiene_warnings"][:40]:
            print(f"  {w['concept']}: {w['warning']}")

    if report["missing_candidates"]:
        print(f"\nrecommended diagrams to author with mermaid-design ({len(report['missing_candidates'])}):")
        for m in report["missing_candidates"][:40]:
            print(f"  {m['concept']}  [{m['type']}]  → {m['blueprint']} ({m['grammar']})")

    if a.check:
        if not report["mermaid_design_skill"]:
            print(f"\nstatic check skipped: install mermaid-design from {report['mermaid_design_repo']}")
        elif not report["checker_results"]:
            print("\nstatic check: no mermaid blocks to check")
        else:
            failed = [r for r in report["checker_results"] if r.get("ran") and not r.get("ok")]
            skipped = [r for r in report["checker_results"] if not r.get("ran")]
            passed = len(report["checker_results"]) - len(failed) - len(skipped)
            print(f"\nmermaid-design check: {passed} passed, {len(failed)} failed, {len(skipped)} skipped")
            for r in failed:
                print(f"  FAIL  {r['concept']}  (exit {r['exit_code']})")
            for r in skipped:
                print(f"  SKIP  {r['concept']}  ({r.get('reason', 'unavailable')})")
            if failed:
                return 1
    return 0


def cmd_upgrade(a: argparse.Namespace) -> int:
    metadata = {
        k: v for k, v in (
            ("title", a.title),
            ("description", a.description),
            ("license", a.license),
        ) if v is not None
    }
    try:
        report = upgrade_mod.upgrade(
            Path(a.bundle),
            target_version=a.to_version,
            from_version=a.from_version,
            dry_run=a.dry_run,
            finish=not a.no_finish,
            log=not a.no_log,
            metadata=metadata or None,
            repo_root=Path(a.repo),
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if a.json:
        _out(report, True)
        return 0 if report["conformance"]["conformant"] else 1

    mode = "DRY RUN" if report["dry_run"] else "APPLIED"
    print(f"upgrade [{mode}]  OKF v{report['detected_version']} ({report['detection_source']})"
          f" → v{report['target_version']}")
    if report["already_current"] and not report["changes"]:
        print("  bundle is already at the target OKF version")
    for step in report["steps"]:
        print(f"  step {step['from']} → {step['to']}  ({step['changes']} change(s), {step['review_items']} review item(s))")
    if report["changes"]:
        print(f"\nautomatic changes ({len(report['changes'])}):")
        for c in report["changes"][:60]:
            print(f"  {c['file']}  [{c['kind']}]  {c['detail']}")
        if len(report["changes"]) > 60:
            print(f"  … {len(report['changes']) - 60} more")
    if report["review_items"]:
        print(f"\nreview items ({len(report['review_items'])}) — requires agent/human judgment:")
        for r in report["review_items"][:60]:
            print(f"  {r['file']}  [{r['code']}]  {r['detail']}")
            print(f"      action: {r['action']}")
        if len(report["review_items"]) > 60:
            print(f"  … {len(report['review_items']) - 60} more")
    conf = report["conformance"]
    print(f"\nconformance {'OK' if conf['conformant'] else 'FAILED'} "
          f"({conf['errors']} errors, {conf['warnings']} warnings)")
    return 0 if conf["conformant"] else 1


def cmd_state(a: argparse.Namespace) -> int:
    bundle, repo = Path(a.bundle), Path(a.repo).resolve()
    if a.action == "record":
        scan_file = bundle / ".okf" / "scan.json"
        scan_data = None
        if scan_file.exists():
            try:
                scan_data = json.loads(scan_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass
        st = state_mod.record(bundle, repo, scan=scan_data, note=a.note)
        _out(st, a.json,
             f"recorded {len(st['concepts'])} concepts, "
             f"{len(st['hashes'])} tracked files @ {st['last_scan']['commit'][:8] or 'no-git'}")
        return 0

    d = state_mod.dirty(bundle, repo)
    if a.json:
        _out(d, True)
        return 0
    if not d.get("initialized"):
        print(d["reason"])
        return 2
    print(f"last scan   {d['last_commit'][:8] or '(no git)'}  →  head {d['head_commit'][:8] or '(no git)'}")
    print(f"changed     {d['changed_files']} files "
          f"(+{d['added_files']} added, -{d['removed_files']} removed)")
    print(f"\naffected concepts ({len(d['affected_concepts'])}) — re-author these:")
    for cid, files in sorted(d["affected_concepts"].items()):
        print(f"  {cid}")
        for f in files[:6]:
            print(f"      {f}")
        if len(files) > 6:
            print(f"      … {len(files) - 6} more")
    if d["orphaned_concepts"]:
        print(f"\norphaned concepts ({len(d['orphaned_concepts'])}) — sources gone, "
              f"consider status: deprecated + superseded_by:")
        for cid, files in sorted(d["orphaned_concepts"].items()):
            print(f"  {cid}  ({', '.join(files[:3])})")
    if d["unclaimed_new_files"]:
        print(f"\nnew files no concept claims ({len(d['unclaimed_new_files'])}):")
        for f in d["unclaimed_new_files"][:20]:
            print(f"  {f}")
    return 0


def cmd_log(a: argparse.Namespace) -> int:
    log = Path(a.bundle) / "log.md"
    today = utc_now()[:10]
    entry = f"- **{a.kind}**: {a.message}"

    if not log.exists():
        log.write_text(f"# Bundle history\n\n## {today}\n\n{entry}\n", encoding="utf-8")
        print(f"created {log}")
        return 0

    lines = log.read_text(encoding="utf-8").splitlines()
    heading = f"## {today}"
    if heading in lines:
        i = lines.index(heading)
        j = i + 1
        while j < len(lines) and not lines[j].startswith("## "):
            j += 1
        while j > i + 1 and not lines[j - 1].strip():
            j -= 1
        lines.insert(j, entry)
    else:
        # newest first: insert above the first existing date heading
        i = next((k for k, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
        lines[i:i] = [heading, "", entry, ""]
    log.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"logged to {log}: {entry}")
    return 0


def cmd_finish(a: argparse.Namespace) -> int:
    bundle, repo = Path(a.bundle), Path(a.repo).resolve()
    written = index_mod.regenerate(bundle)
    print(f"indexes     {len(written)} regenerated")

    scan_file = bundle / ".okf" / "scan.json"
    scan_data = None
    if scan_file.exists():
        try:
            scan_data = json.loads(scan_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    stats = graph_mod.write(bundle, name=a.name, scan=scan_data)
    print(f"graph       {stats['concepts']} concepts, {stats['edges']} edges "
          f"{stats['edges_by_kind']}, {stats['orphans']} orphans")
    if stats["orphans"]:
        print("            ^ orphans are concepts nothing links to and that link "
              "nowhere; usually a missing cross-link, not a real island")

    st = state_mod.record(bundle, repo, scan=scan_data)
    print(f"state       {len(st['concepts'])} concepts, {len(st['hashes'])} tracked files")

    report = verify_mod.validate(bundle)
    print(f"conformance {'OK' if report['conformant'] else 'FAILED'} "
          f"({len(report['errors'])} errors, {len(report['warnings'])} warnings)")
    for e in report["errors"][:20]:
        print(f"  ERROR  {e['file']}: {e['error']}")
    return 0 if report["conformant"] else 1


# --------------------------------------------------------------------------

def cmd_context(a: argparse.Namespace) -> int:
    try:
        result = context_mod.pack(Path(a.bundle), a.query, limit=a.limit,
                                  max_chars=a.max_chars,
                                  include_deprecated=a.include_deprecated)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _out(result, True)
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="okf", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, bundle=True, repo=True):
        if bundle:
            sp.add_argument("--bundle", default=DEFAULT_BUNDLE,
                            help=f"bundle root (default: {DEFAULT_BUNDLE})")
        if repo:
            sp.add_argument("--repo", default=".", help="codebase root (default: .)")
        sp.add_argument("--json", action="store_true", help="emit JSON")

    sp = sub.add_parser("init", help="scaffold a bundle")
    common(sp)
    sp.add_argument("--ignore-state", action="store_true",
                    help="write .okf/.gitignore so scan.json stays out of git")
    sp.add_argument("--title", help="bundle display title for root index.md (§8.1)")
    sp.add_argument("--description", help="one-sentence bundle scope for root index.md (§8.1)")
    sp.add_argument("--license", help="SPDX license expression or path for root index.md (§8.1)")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("scan", help="passes 0-4, deterministic")
    common(sp, bundle=False)
    sp.add_argument("--out", help="write full scan JSON here "
                                  "(convention: <bundle>/.okf/scan.json)")
    sp.add_argument("--days", type=int, default=scan_mod.DEFAULT_HISTORY_DAYS,
                    help="git history window in days")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("skeleton", help="compress sources for an authoring agent")
    common(sp)
    sp.add_argument("paths", nargs="*", help="repo-relative paths")
    sp.add_argument("--cluster", help="render a cluster id from the scan file")
    sp.add_argument("--scan", help="scan JSON path (default <bundle>/.okf/scan.json)")
    sp.add_argument("--keep-depth", type=int, default=0,
                    help="indent depth kept verbatim (default 0 = declarations only)")
    sp.add_argument("--doc-lines", type=int, default=0,
                    help="keep only N leading lines of each docstring (0 = all)")
    sp.add_argument("--max-lines", type=int, default=400, help="cap per file")
    sp.add_argument("--no-tests", action="store_true", help="drop test files")
    sp.set_defaults(func=cmd_skeleton)

    sp = sub.add_parser("index", help="regenerate index.md everywhere (§8)")
    common(sp, repo=False)
    sp.set_defaults(func=cmd_index)

    sp = sub.add_parser("graph", help="build graph.json + viz.html")
    common(sp, repo=False)
    sp.add_argument("--name", help="display name (default: bundle dir name)")
    sp.add_argument("--scan", help="scan JSON, for depends_on edges")
    sp.set_defaults(func=cmd_graph)

    sp = sub.add_parser("context", help="retrieve complete concepts as context JSON")
    common(sp, repo=False)
    sp.add_argument("--query", required=True)
    sp.add_argument("--limit", type=int, default=8)
    sp.add_argument("--max-chars", type=int, default=24000,
                    help="source Markdown character budget; excludes JSON envelope")
    sp.add_argument("--include-deprecated", action="store_true")
    sp.set_defaults(func=cmd_context)

    def writing(sp):
        common(sp)
        sp.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help="set a field; dotted keys reach inside (sources.<id>.title)")
        sp.add_argument("--body-file", help="read the body from a file, or - for stdin")
        sp.add_argument("--by", help="who wrote this: human:<name>, or producer/version "
                                     f"(default: $OKF_ACTOR, or {TOOL_ACTOR})")
        sp.add_argument("--dry-run", action="store_true", help="check, but do not write")

    sp = sub.add_parser("add", help="create a valid concept, or refuse")
    writing(sp)
    sp.add_argument("--id", help="path in the bundle without .md (default: <type>/<title>)")
    for key in ("type", "title", "description", "status"):
        sp.add_argument(f"--{key}")
    sp.add_argument("--tag", action="append", default=[], help="repeat for more tags")
    sp.add_argument("--data", help="JSON object of fields, with optional id and body; - for stdin")
    sp.set_defaults(func=cmd_add)

    sp = sub.add_parser("set", help="change a concept in place")
    writing(sp)
    sp.add_argument("id", help="concept id")
    sp.add_argument("--append", action="append", default=[], metavar="KEY=VALUE",
                    help="add an item to a list field, such as tags or sources")
    sp.add_argument("--unset", action="append", default=[], metavar="KEY")
    sp.add_argument("--minor", action="store_true",
                    help="format, whitespace or link repair: keep generated.at (§5.2)")
    sp.set_defaults(func=cmd_set)

    sp = sub.add_parser("verify", help="cross-check source anchors against code")
    common(sp)
    sp.add_argument("--accept", action="append", default=[], metavar="ID",
                    help="you re-read this concept's changed sources and it is right; "
                         "record their new content (repeatable)")
    sp.add_argument("--stamp", action="store_true",
                    help="record process:okf-verify where every source matched, "
                         "follow code that moved, and withdraw stamps that no longer hold")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("validate", help=f"OKF v{OKF_VERSION} conformance (§11)")
    common(sp, repo=False)
    sp.add_argument("--warnings", action="store_true", help="show warnings too")
    sp.set_defaults(func=cmd_validate)

    sp = sub.add_parser("diagrams", help="audit Mermaid diagrams and run mermaid-design checks")
    common(sp)
    sp.add_argument("--check", action="store_true",
                    help="run the installed mermaid-design static checker on concepts with diagrams")
    sp.add_argument("--missing", action="store_true",
                    help="show only high-value concepts lacking diagrams and suggested blueprints")
    sp.set_defaults(func=cmd_diagrams)

    sp = sub.add_parser("upgrade", help="migrate a bundle to a newer OKF spec version")
    common(sp)
    sp.add_argument("--from", dest="from_version",
                    help="override detected source version (e.g. 0.1, 0.2)")
    sp.add_argument("--to", dest="to_version", default=OKF_VERSION,
                    help=f"target OKF version (default: {OKF_VERSION})")
    sp.add_argument("--dry-run", action="store_true",
                    help="report planned changes and review items without modifying files")
    sp.add_argument("--no-finish", action="store_true",
                    help="skip regenerating index.md, graph.json, and viz.html after upgrading")
    sp.add_argument("--no-log", action="store_true",
                    help="skip recording a Migration entry in log.md")
    sp.add_argument("--title", help="set bundle title in root index.md (§8.1)")
    sp.add_argument("--description", help="set bundle description in root index.md (§8.1)")
    sp.add_argument("--license", help="set bundle license in root index.md (§8.1)")
    sp.set_defaults(func=cmd_upgrade)

    sp = sub.add_parser("state", help="record a scan, or list dirty concepts")
    sp.add_argument("action", choices=["record", "dirty"])
    common(sp)
    sp.add_argument("--note", default="", help="note stored with the state")
    sp.set_defaults(func=cmd_state)

    sp = sub.add_parser("log", help="prepend an entry to log.md (§9)")
    common(sp, repo=False)
    sp.add_argument("--kind", default="Update",
                    help="Creation | Update | Deprecation | Verification | Migration")
    sp.add_argument("--message", required=True)
    sp.set_defaults(func=cmd_log)

    sp = sub.add_parser("finish", help="index + graph + state + validate")
    common(sp)
    sp.add_argument("--name", help="display name for the graph")
    sp.set_defaults(func=cmd_finish)

    a = p.parse_args(argv)
    try:
        return a.func(a)
    except (OKFError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
