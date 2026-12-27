#!/usr/bin/env python3
"""okf — deterministic tooling for building, maintaining, and upgrading an OKF v0.3
bundle: a codebase, a project, a work log, or a domain of your own.

Every subcommand here is mechanical: no model, no network, no tokens. The
authoring pass that writes concept prose is the agent's job; everything a
regex, a parser or git can answer is answered here instead.

  okf init      start a bundle, or add a profile to one
  okf profile   list the profiles, or show one's types and fields
  okf scan      passes 0-4: census, structure, git history, docs, clusters
  okf skeleton  compress source files for an authoring agent to read
  okf add       create a concept that is valid OKF v0.3, or refuse
  okf set       change a concept, touching only the values that changed
  okf capture   record facts from messages without making duplicates
  okf due       what is late, due soon, waiting, or due for a second look
  okf since     what was added, changed or closed since a date
  okf context   retrieve complete concepts as budgeted JSON
  okf pointer   tell agents the bundle exists, in AGENTS.md
  okf eval      check a set of questions with and without the bundle
  okf index     regenerate index.md at every level (§8)
  okf graph     build graph.json + viz.html
  okf verify    cross-check source anchors against the code (§5.2)
  okf validate  OKF v0.3 conformance check (§11)
  okf diagrams  audit Mermaid fences and run mermaid-design static checks
  okf upgrade   migrate an existing bundle to a newer OKF spec version
  okf state     record a scan / list concepts dirtied since it
  okf log       add an entry to log.md, for the bundle or one project (§9)
  okf finish    index + graph + state + validate, the standard end-of-run step
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from okfkit import context as context_mod
from okfkit import diagrams as diagrams_mod    # noqa: E402
from okfkit import graph as graph_mod          # noqa: E402
from okfkit import index as index_mod          # noqa: E402
from okfkit import capture as capture_mod      # noqa: E402
from okfkit import due as due_mod              # noqa: E402
from okfkit import evaluate as eval_mod        # noqa: E402
from okfkit import history as history_mod      # noqa: E402
from okfkit import pointer as pointer_mod      # noqa: E402
from okfkit import profiles as profiles_mod    # noqa: E402
from okfkit import scan as scan_mod            # noqa: E402
from okfkit import skeleton as skel_mod        # noqa: E402
from okfkit import state as state_mod          # noqa: E402
from okfkit import upgrade as upgrade_mod      # noqa: E402
from okfkit import verify as verify_mod        # noqa: E402
from okfkit import write as write_mod          # noqa: E402
from okfkit import yamlsrc                     # noqa: E402
from okfkit.document import (                  # noqa: E402
    Document, OKF_VERSION, OKFError, TOOL_ACTOR, atomic_write, edit_text, utc_now,
)

DEFAULT_BUNDLE = "docs/knowledge"

LOG_TEMPLATE = """# Bundle history

## {date}

- **Initialization**: Bundle scaffolded by `{tool}` (OKF v{version}){what}.
"""


def _out(data, as_json: bool, text: str = "") -> None:
    if as_json:
        json.dump(data, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    else:
        print(text or json.dumps(data, indent=2, default=str))


# --------------------------------------------------------------------------

def _find_bundle() -> str:
    """The working directory when it is a bundle, or the usual place in a repo."""
    return "." if "okf_version" in profiles_mod.root_metadata(Path(".")) else DEFAULT_BUNDLE


def _repo(a: argparse.Namespace, *, quiet: bool = False) -> Path | None:
    repo, note = profiles_mod.resolve_repo(Path(a.bundle), a.repo)
    if note and not quiet and not a.json:
        print(f"note: {note}")
    return repo


def _pick_profile(ref: str, bundle: Path) -> tuple[profiles_mod.Profile, str]:
    """A profile, and the text to copy into the bundle when `ref` is a file."""
    if not ref.endswith((".yaml", ".yml")):
        return profiles_mod.load(ref, bundle), ""
    prof = profiles_mod.read(Path(ref), bundle)
    text = Path(ref).read_text(encoding="utf-8")
    dest = _profile_copy(bundle, prof)
    if (profiles_mod.BUILTIN / f"{prof.name}.yaml").exists():
        raise OKFError(f"`{prof.name}` is a built-in profile; give yours another name")
    if dest.exists() and dest.read_text(encoding="utf-8") != text:
        raise OKFError(f"{dest} exists and is different; edit that copy instead")
    return prof, text


def _profile_copy(bundle: Path, prof: profiles_mod.Profile) -> Path:
    return bundle / state_mod.STATE_DIR / "profiles" / f"{prof.name}.yaml"


def cmd_init(a: argparse.Namespace) -> int:
    bundle = Path(a.bundle)
    idx, log = bundle / "index.md", bundle / "log.md"
    old = idx.read_text(encoding="utf-8") if idx.exists() else ""
    root_fm = dict(Document.parse(old, path=idx).frontmatter) if old else {}
    fresh = not old
    root_fm.setdefault("okf_version", OKF_VERSION)
    for key in ("title", "description", "license"):
        if getattr(a, key) and key not in root_fm:
            root_fm[key] = getattr(a, key)

    # Check everything before anything is written.
    if a.repo and not Path(a.repo).is_dir():
        raise OKFError(f"--repo {a.repo}: no such directory")
    have = profiles_mod.declared(bundle)
    picked = [_pick_profile(p, bundle) for p in a.profile]
    # A bundle from before profiles is `code`; adding one must not take that away.
    base = have or ([] if fresh else ["code"])
    names = list(dict.fromkeys(base + [p.name for p, _ in picked])) if picked else have
    if not names and fresh:
        names = ["code"]
    if names and names != have:
        root_fm[profiles_mod.PROFILE_KEY] = names[0] if len(names) == 1 else names
    by_name = {p.name: p for p, _ in picked}
    chosen = [by_name.get(n) or profiles_mod.load(n, bundle) for n in names or ["code"]]
    about_code = any(p.scan for p in chosen)
    repo = Path(a.repo or ".").resolve() if a.repo or (fresh and about_code) else None
    if repo is not None:
        rel = Path(os.path.relpath(repo, bundle.resolve())).as_posix()
        root_fm[profiles_mod.REPO_KEY] = rel

    created = []
    text = edit_text(old or "# Subdirectories\n", root_fm)
    for prof, source in picked:
        if source:
            atomic_write(_profile_copy(bundle, prof), source)
    if text != old:
        atomic_write(idx, text)
        created.append(str(idx))
    (bundle / state_mod.STATE_DIR).mkdir(exist_ok=True)
    if not log.exists():
        log.write_text(
            LOG_TEMPLATE.format(date=utc_now()[:10], version=OKF_VERSION, tool=TOOL_ACTOR,
                                what=f" for `{repo.name}`" if repo else ""),
            encoding="utf-8",
        )
        created.append(str(log))
    gitignore = bundle / state_mod.STATE_DIR / ".gitignore"
    if a.ignore_state and not gitignore.exists():
        gitignore.write_text("scan.json\n", encoding="utf-8")
        created.append(str(gitignore))

    print(f"bundle root : {bundle.resolve()}")
    print(f"profile     : {', '.join(p.name for p in chosen)}")
    print(f"repo root   : {repo or root_fm.get(profiles_mod.REPO_KEY) or '(none)'}")
    print(f"okf version : {root_fm['okf_version']}")
    print(f"written     : {', '.join(created) or '(nothing new)'}")
    print("\nconcept types (folders are created as concepts land in them):")
    _print_types(profiles_mod.types_of(bundle))
    return 0


def _print_types(types: dict) -> None:
    for t in types.values():
        print(f"  {t.name:<21} {(t.folder or '.') + '/':<15} {t.purpose}")


def _describe_field(key: str, spec: dict) -> str:
    what = " | ".join(map(str, spec["values"])) if spec["kind"] == "choice" else \
        {"date": "YYYY-MM-DD", "actor": "human:<name>", "actors": "[human:<name>, ...]",
         "text": "text"}[spec["kind"]]
    notes = [n for n in ("required" if spec.get("required") else "",
                         f"default {spec['default']}" if spec.get("default") is not None else "") if n]
    return f"{key}: {what}" + (f"  ({', '.join(notes)})" if notes else "")


def cmd_profile(a: argparse.Namespace) -> int:
    bundle = Path(a.bundle)
    if not a.name:
        inside = bundle if bundle.is_dir() else None
        used = profiles_mod.declared(bundle)
        rows = [profiles_mod.load(n, inside) for n in profiles_mod.available(inside)]
        if a.json:
            _out([{"name": p.name, "title": p.title, "description": p.description,
                   "used": p.name in used} for p in rows], True)
            return 0
        for p in rows:
            print(f"{'*' if p.name in used else ' '} {p.name:<12} {p.description}")
        if used:
            print("\n* used by this bundle")
        return 0
    prof = profiles_mod.load(a.name, bundle)
    if a.json:
        data = asdict(prof)
        data["path"] = str(prof.path)
        _out(data, True)
        return 0
    print(f"{prof.name}: {prof.description}")
    for t in prof.types.values():
        name = f"{'<date>-' if t.dated else ''}<title>.md"
        print(f"\n{t.name}  ({t.folder + '/' if t.folder else ''}{name})\n  {t.purpose}")
        if t.body:
            print(f"  headings: {', '.join(t.body)}")
        for key, spec in t.fields.items():
            print(f"  {_describe_field(key, spec)}")
    return 0


def cmd_scan(a: argparse.Namespace) -> int:
    repo = Path(a.repo or ".").resolve()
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
    repo = _repo(a, quiet=True) or Path(".").resolve()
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
    "unreachable": "cites a repo that is not available here; stamps left as they are",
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


def _sensitive(a: argparse.Namespace) -> str:
    return "allow" if a.allow_sensitive else "warn"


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
                               by=a.by or write_mod.default_actor(), repo=_repo(a, quiet=True),
                               dry_run=a.dry_run, sensitive=_sensitive(a))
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
            by=a.by or write_mod.default_actor(), minor=a.minor, repo=_repo(a, quiet=True),
            dry_run=a.dry_run, sensitive=_sensitive(a))
    except write_mod.Refused as exc:
        return _refused(exc, a.json)
    return _report_write(result, a.json)


def cmd_verify(a: argparse.Namespace) -> int:
    report = verify_mod.verify(Path(a.bundle), _repo(a),
                               stamp=a.stamp, accept=a.accept)
    if a.json:
        _out(report, True)
        return 0
    print(f"checked {report['concepts']} concepts"
          + (f" against {report['repo']}" if report["repo"] else ""))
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
            repo_root=_repo(a, quiet=True),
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
            repo_root=_repo(a),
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
    bundle, repo = Path(a.bundle), _repo(a)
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
             f"recorded {len(st['concepts'])} concepts citing code, "
             f"{len(st['hashes'])} tracked files @ {st['last_scan']['commit'][:8] or 'no-git'}")
        return 0

    d = state_mod.dirty(bundle, repo)
    if a.json:
        _out(d, True)
        return 0
    if not d.get("initialized"):
        print(d["reason"])
        return 2
    if d["repo"]:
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


def cmd_capture(a: argparse.Namespace) -> int:
    bundle = Path(a.bundle)
    if a.check:
        raw = _read_arg(a.check)
        try:
            ids = json.loads(raw) if raw.lstrip().startswith("[") else raw.splitlines()
        except json.JSONDecodeError as exc:
            raise OKFError(f"--check is not a valid JSON list: {exc}") from exc
        rows = capture_mod.check(bundle, [str(i) for i in ids])
        if a.json:
            _out(rows, True)
            return 0
        for r in rows:
            print(f"{'new ' if r['new'] else 'done'}  {r['message']}"
                  + (f"  → {', '.join(r['concepts'])}" if r["concepts"] else ""))
        return 0
    try:
        try:
            data = json.loads(_read_arg(a.data))
        except json.JSONDecodeError as exc:
            raise write_mod.Refused([f"--data is not valid JSON: {exc}"]) from exc
        result = capture_mod.capture(bundle, data, by=a.by or write_mod.default_actor(),
                                     repo=_repo(a, quiet=True), dry_run=a.dry_run,
                                     allow_sensitive=a.allow_sensitive)
    except write_mod.Refused as exc:
        return _refused(exc, a.json)
    if a.json:
        _out(result, True)
        return 1 if result["needs_decision"] else 0
    if a.dry_run:
        print("dry run; nothing was written")
    for r in result["items"]:
        print(f"{r['outcome']:<8} {r['id'] or r['title'] or 'item ' + str(r['item'])}"
              + (f"  ({r['detail']})" if r.get("detail") else "")
              + (f"  replaces {r['replaces']}" if r.get("replaces") else "")
              + (f"  changed: {', '.join(r['changed'])}" if r.get("changed") else ""))
        for c in r.get("candidates", []):
            print(f"           {c['id']}  \"{c['title']}\"  {c['why']}"
                  + (f", {c['state']}" if c["state"] else ""))
        for p in r.get("problems", []):
            print(f"           {p}")
        for w in r.get("warnings", []):
            print(f"  warn     {w}")
    if any(r["outcome"] == "unsure" for r in result["items"]):
        print("\nunsure: send the item again with \"id\" set to the one it is about, or \"new\": true")
    if result["messages_done"]:
        print(f"{result['messages_done']} message(s) remembered as read")
    return 1 if result["needs_decision"] else 0


def _near(a: argparse.Namespace) -> set[str] | None:
    return history_mod.around(Path(a.bundle), a.about) if a.about else None


def cmd_due(a: argparse.Namespace) -> int:
    try:
        today = date.fromisoformat(a.today) if a.today else None
    except ValueError as exc:
        raise OKFError(f"--today {a.today}: must be YYYY-MM-DD") from exc
    if not Path(a.bundle).is_dir():
        raise OKFError(f"no bundle at {a.bundle}")
    got = due_mod.collect(Path(a.bundle), today=today, days=a.days, owner=a.owner or "", only=_near(a))
    if a.json:
        _out(got, True)
        return 0
    titles = {"overdue": "Overdue", "soon": f"Due within {a.days} days", "waiting": "Waiting or blocked",
              "recheck": "Time to check again", "unreadable": "Dates that cannot be read"}
    if a.all:
        titles.update({"later": "Later", "undated": "No due date"})
    print(f"as of {got['today']}")
    for group, title in titles.items():
        if got[group]:
            print(f"\n{title} ({len(got[group])})")
            for r in got[group]:
                more = [f"recheck: {r['recheck']}"] if group in ("recheck", "unreadable") and r["recheck"] else []
                print(f"  {r['title']}  [{', '.join(r['labels'] + more)}]\n    {r['id']}")
    if not any(got[g] for g in titles):
        print("\nnothing needs attention" + (" in the files that could be read" if got["broken_files"] else ""))
    if got["broken_files"]:
        print(f"\ncould not read, so not listed (run `okf validate`): {', '.join(got['broken_files'])}")
    if not a.all and (got["later"] or got["undated"]):
        print(f"\nalso open: {len(got['later'])} due later, {len(got['undated'])} with no due date (--all)")
    return 0


def cmd_since(a: argparse.Namespace) -> int:
    got = history_mod.since(Path(a.bundle), a.when, only=_near(a))
    if a.json:
        _out(got, True)
        return 0
    print(f"since {got['since']}  (from {got['basis']})")
    for key in ("added", "changed", "removed"):
        if got[key]:
            print(f"\n{key.capitalize()} ({len(got[key])})")
            for r in got[key]:
                print(f"  {r['title']}" + (f"  [{'; '.join(r['what'])}]" if r.get("what") else "")
                      + f"\n    {r['id']}")
    if got["log"]:
        print(f"\nLog ({len(got['log'])})")
        for e in got["log"]:
            print(f"  {e['date']}  {e['scope'] + ': ' if e['scope'] else ''}{e['entry']}")
    if not any(got[k] for k in ("added", "changed", "removed", "log")):
        print("\nno changes")
    return 0


def cmd_log(a: argparse.Namespace) -> int:
    path, entry = history_mod.log(Path(a.bundle), a.kind, a.message, a.scope or "")
    print(f"logged to {path}: {entry}")
    return 0


def cmd_finish(a: argparse.Namespace) -> int:
    bundle, repo = Path(a.bundle), _repo(a)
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
    print(f"state       {len(st['concepts'])} concepts citing code, {len(st['hashes'])} code files, "
          f"{len(st['assets'])} cited files in the bundle")

    report = verify_mod.validate(bundle)
    print(f"conformance {'OK' if report['conformant'] else 'FAILED'} "
          f"({len(report['errors'])} errors, {len(report['warnings'])} warnings)")
    for e in report["errors"][:20]:
        print(f"  ERROR  {e['file']}: {e['error']}")
    return 0 if report["conformant"] else 1


# --------------------------------------------------------------------------

def cmd_context(a: argparse.Namespace) -> int:
    try:
        result = context_mod.pack(Path(a.bundle), a.query or "", limit=a.limit,
                                  max_chars=a.max_chars,
                                  include_deprecated=a.include_deprecated, linked=a.linked,
                                  types=a.type, tags=a.tag, owner=a.owner or "", state=a.state or "",
                                  since=a.since or "", until=a.until or "")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    _out(result, True)
    return 0


def cmd_pointer(a: argparse.Namespace) -> int:
    if not a.file:
        print(pointer_mod.block(Path(a.bundle), Path(".")))
        return 0
    print(f"{pointer_mod.write(Path(a.bundle), Path(a.file))} {a.file}")
    return 0


def cmd_eval(a: argparse.Namespace) -> int:
    bundle = Path(a.bundle)
    if not bundle.is_dir():
        raise OKFError(f"no bundle at {bundle}")
    questions = eval_mod.load(Path(a.questions) if a.questions else bundle / eval_mod.DEFAULT)
    if a.export:
        _out(eval_mod.export(bundle, questions, limit=a.limit), True)
        return 0
    if a.answers:
        try:
            answers = json.loads(_read_arg(a.answers))
        except json.JSONDecodeError as exc:
            raise OKFError(f"--answers is not valid JSON: {exc}") from exc
        got = eval_mod.score(questions, answers)
        if a.json:
            _out(got, True)
            return 0
        arms = [arm for arm in eval_mod.ARMS if arm in got["totals"]]
        print(f"{'question':<28}" + "".join(f"{arm + ' bundle':<18}" for arm in arms))
        for r in got["rows"]:
            print(f"{r['id']:<28}" + "".join(f"{r[arm]:<18}" for arm in arms))
        print(f"{'right':<28}" + "".join(f"{got['totals'][arm]['right']} of {got['asked']:<13}" for arm in arms))
        return 0
    got = eval_mod.retrieval(bundle, questions, limit=a.limit)
    if a.json:
        _out(got, True)
    else:
        print(f"found       {got['found']} of {got['asked']} in the first {a.limit}, "
              f"{got['first']} of them first")
        for r in got["rows"]:
            for c in r["missing"]:
                print(f"  missed    {r['id']}: {c}" + ("  (not in this bundle)" if c in r["not_in_bundle"] else ""))
    return 0 if got["found"] == got["asked"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="okf", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp, bundle=True, repo=True):
        if bundle:
            sp.add_argument("--bundle",
                            help="bundle root (default: this directory if it is a bundle, "
                                 f"else {DEFAULT_BUNDLE})")
        if repo:
            sp.add_argument("--repo", help="code the bundle describes (default: the one recorded "
                                            "in index.md; else . for a code bundle)")
        sp.add_argument("--json", action="store_true", help="emit JSON")

    sp = sub.add_parser("init", help="start a bundle, or add a profile to one")
    common(sp)
    sp.add_argument("--profile", action="append", default=[], metavar="NAME|FILE",
                    help="kind of knowledge: code (default), project, worklog, or your own "
                         "YAML file; repeat to combine")
    sp.add_argument("--ignore-state", action="store_true",
                    help="write .okf/.gitignore so scan.json stays out of git")
    sp.add_argument("--title", help="bundle display title for root index.md (§8.1)")
    sp.add_argument("--description", help="one-sentence bundle scope for root index.md (§8.1)")
    sp.add_argument("--license", help="SPDX license expression or path for root index.md (§8.1)")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("profile", help="list profiles, or show one's types and fields")
    common(sp, repo=False)
    sp.add_argument("name", nargs="?")
    sp.set_defaults(func=cmd_profile)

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
    sp.add_argument("--query", help="what you want to know; may be left out if you filter")
    sp.add_argument("--limit", type=int, default=8)
    sp.add_argument("--linked", type=int, default=0, metavar="N",
                    help="also add up to N concepts linked with the matches")
    sp.add_argument("--type", action="append", default=[], help="only this type (repeatable)")
    sp.add_argument("--tag", action="append", default=[], help="only with this tag (repeat for all of them)")
    sp.add_argument("--owner", help="only what this person owns")
    sp.add_argument("--state", help="only in this x-okf-state, such as waiting")
    sp.add_argument("--since", help="only dated on or after YYYY-MM-DD")
    sp.add_argument("--until", help="only dated on or before YYYY-MM-DD")
    sp.add_argument("--max-chars", type=int, default=24000,
                    help="source Markdown character budget; excludes JSON envelope")
    sp.add_argument("--include-deprecated", action="store_true")
    sp.set_defaults(func=cmd_context)

    sp = sub.add_parser("pointer", help="tell agents the bundle exists, in AGENTS.md")
    common(sp, repo=False)
    sp.add_argument("--file", help="write it here, such as AGENTS.md (default: only print it)")
    sp.set_defaults(func=cmd_pointer)

    sp = sub.add_parser("eval", help="check a set of questions: is the right concept found, and does it help?")
    common(sp, repo=False)
    sp.add_argument("--questions", help=f"YAML or JSON file (default: <bundle>/{eval_mod.DEFAULT})")
    sp.add_argument("--limit", type=int, default=8)
    which = sp.add_mutually_exclusive_group()
    which.add_argument("--export", action="store_true", help="print prompts, with and without the bundle")
    which.add_argument("--answers", help='score answers: JSON {"with": {id: text}, "without": {id: text}}')
    sp.set_defaults(func=cmd_eval)

    def writing(sp):
        common(sp)
        sp.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help="set a field; dotted keys reach inside (sources.<id>.title)")
        sp.add_argument("--body-file", help="read the body from a file, or - for stdin")
        sp.add_argument("--by", help="who wrote this: human:<name>, or producer/version "
                                     f"(default: $OKF_ACTOR, or {TOOL_ACTOR})")
        sensitive(sp)

    def sensitive(sp):
        sp.add_argument("--dry-run", action="store_true", help="check, but do not write")
        sp.add_argument("--allow-sensitive", action="store_true",
                        help="write even what looks like a password or key; git keeps it for ever")

    def about(sp):
        sp.add_argument("--about", metavar="ID", help="only this concept and those linked with it")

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

    sp = sub.add_parser("capture", help="record facts from messages without making duplicates")
    common(sp)
    what = sp.add_mutually_exclusive_group(required=True)
    what.add_argument("--data", help='JSON {"messages": [ids read], "items": [concepts]}; - for stdin')
    what.add_argument("--check", metavar="FILE",
                      help="message ids, one per line, or - for stdin: which are not recorded yet?")
    sp.add_argument("--by", help="who wrote this (default: $OKF_ACTOR, or the tool)")
    sensitive(sp)
    sp.set_defaults(func=cmd_capture)

    sp = sub.add_parser("due", help="what is late, due soon, waiting, or due for a second look")
    common(sp, repo=False)
    sp.add_argument("--days", type=int, default=7, help="how far ahead `due soon` looks (default 7)")
    sp.add_argument("--owner", help="only what this person owns")
    about(sp)
    sp.add_argument("--all", action="store_true", help="also list what is due later or has no date")
    sp.add_argument("--today", help="pretend it is this date: YYYY-MM-DD")
    sp.set_defaults(func=cmd_due)

    sp = sub.add_parser("since", help="what was added, changed or closed since a date")
    common(sp, repo=False)
    sp.add_argument("when", help="YYYY-MM-DD, or a git commit")
    about(sp)
    sp.set_defaults(func=cmd_since)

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
    sp.add_argument("--in", dest="scope", metavar="PLACE",
                    help="keep a separate log for a folder or one concept, such as projects/launch")
    sp.set_defaults(func=cmd_log)

    sp = sub.add_parser("finish", help="index + graph + state + validate")
    common(sp)
    sp.add_argument("--name", help="display name for the graph")
    sp.set_defaults(func=cmd_finish)

    a = p.parse_args(argv)
    if getattr(a, "bundle", "") is None:
        a.bundle = _find_bundle()
    try:
        return a.func(a)
    except (OKFError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
