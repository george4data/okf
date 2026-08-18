"""Deterministic codebase passes 0-4. Zero LLM tokens.

  0 census     inventory, languages, manifests, entrypoints
  1 structure  import graph, symbols, routes, data models, config surface
  2 history    churn, co-change coupling, ownership, recency  (git)
  3 harvest    existing docs, specs, ADRs, migrations
  4 cluster    subsystem proposal + inter-cluster coupling

Everything here is mechanically derivable. The authoring pass that follows
should never spend a token rediscovering any of it.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

MAX_FILE_BYTES = 400_000
MAX_COMMIT_FILES = 40      # skip sweeping commits when computing coupling
DEFAULT_HISTORY_DAYS = 365

LANGS = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".tsx": "typescript",
    ".go": "go", ".rs": "rust", ".rb": "ruby", ".php": "php",
    ".java": "java", ".kt": "kotlin", ".scala": "scala", ".cs": "csharp",
    ".swift": "swift", ".m": "objc", ".mm": "objc",
    ".c": "c", ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp",
    ".sql": "sql", ".sh": "shell", ".bash": "shell", ".zsh": "shell",
    ".tf": "terraform", ".yaml": "yaml", ".yml": "yaml", ".json": "json",
    ".toml": "toml", ".md": "markdown", ".proto": "protobuf",
    ".rst": "restructuredtext", ".adoc": "asciidoc",
    ".vue": "vue", ".svelte": "svelte", ".ex": "elixir", ".exs": "elixir",
    ".dart": "dart", ".clj": "clojure", ".erl": "erlang", ".hs": "haskell",
}
CODE_LANGS = {
    "python", "javascript", "typescript", "go", "rust", "ruby", "php", "java",
    "kotlin", "scala", "csharp", "swift", "objc", "c", "cpp", "elixir", "dart",
    "clojure", "erlang", "haskell", "vue", "svelte",
}
SKIP_DIRS = {
    ".git", "node_modules", "vendor", "dist", "build", "target", "out",
    ".venv", "venv", "__pycache__", ".next", ".nuxt", ".cache", "coverage",
    ".pytest_cache", ".mypy_cache", ".tox", "site-packages", ".terraform",
    "Pods", ".gradle", ".idea", ".vscode", "bin", "obj",
}
MANIFESTS = {
    "package.json": "node", "pyproject.toml": "python", "setup.py": "python",
    "requirements.txt": "python", "Pipfile": "python", "go.mod": "go",
    "Cargo.toml": "rust", "Gemfile": "ruby", "composer.json": "php",
    "pom.xml": "java", "build.gradle": "java", "build.gradle.kts": "kotlin",
    "Dockerfile": "docker", "docker-compose.yml": "docker",
    "Makefile": "make", "justfile": "just",
}
TEST_HINTS = ("test", "spec", "__tests__", "e2e", "fixtures", "conftest")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _git(root: Path, *args: str, check: bool = False) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), *args],
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0 and check:
            raise RuntimeError(r.stderr.strip())
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def is_git_repo(root: Path) -> bool:
    return bool(_git(root, "rev-parse", "--git-dir").strip())


def _read(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def list_files(root: Path) -> list[str]:
    """Repo-relative file list, honouring .gitignore when git is available.

    `--others --exclude-standard` includes files that exist but are not yet
    committed: a new module is exactly the thing a knowledge scan must see,
    and plain `ls-files` would hide it until someone remembered to `git add`.
    """
    if is_git_repo(root):
        out = _git(root, "ls-files", "-z", "--cached", "--others",
                   "--exclude-standard")
        files = sorted({f for f in out.split("\0") if f})
        if files:
            return files
    found: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            if fn.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(dirpath, fn), root)
            found.append(rel.replace(os.sep, "/"))
    return sorted(found)


def lang_of(path: str) -> str:
    return LANGS.get(Path(path).suffix.lower(), "other")


def is_test(path: str) -> bool:
    low = path.lower()
    return any(h in low for h in TEST_HINTS)


# --------------------------------------------------------------------------
# Pass 0 — census
# --------------------------------------------------------------------------

ENTRY_PATTERNS = [
    "main.py", "__main__.py", "app.py", "wsgi.py", "asgi.py", "manage.py",
    "index.js", "index.ts", "main.js", "main.ts", "server.js", "server.ts",
    "main.go", "main.rs", "Program.cs", "Application.java",
]


def census(root: Path, files: list[str]) -> dict[str, Any]:
    langs = Counter()
    loc = Counter()
    dir_files = Counter()
    manifests: dict[str, str] = {}
    entrypoints: list[str] = []

    for rel in files:
        lang = lang_of(rel)
        langs[lang] += 1
        top = rel.split("/")[0] if "/" in rel else "."
        dir_files[top] += 1
        name = Path(rel).name
        if name in MANIFESTS:
            manifests[rel] = MANIFESTS[name]
        if name in ENTRY_PATTERNS and not is_test(rel):
            entrypoints.append(rel)
        if lang in CODE_LANGS:
            text = _read(root / rel)
            if text:
                loc[rel] = text.count("\n") + 1

    code_files = [f for f in files if lang_of(f) in CODE_LANGS]
    return {
        "root": str(root.resolve()),
        "file_count": len(files),
        "code_file_count": len(code_files),
        "test_file_count": sum(1 for f in code_files if is_test(f)),
        "total_loc": sum(loc.values()),
        "languages": dict(langs.most_common()),
        "primary_languages": [l for l, _ in langs.most_common() if l in CODE_LANGS][:4],
        "top_level_dirs": dict(dir_files.most_common(40)),
        "manifests": manifests,
        "entrypoints": sorted(entrypoints)[:40],
        "largest_files": [
            {"path": p, "loc": n} for p, n in loc.most_common(30)
        ],
    }


# --------------------------------------------------------------------------
# Pass 1 — structure
# --------------------------------------------------------------------------

IMPORT_RES: dict[str, list[re.Pattern]] = {
    "python": [
        re.compile(r"^\s*from\s+([.\w]+)\s+import\b", re.M),
        re.compile(r"^\s*import\s+([\w.]+)", re.M),
    ],
    "javascript": [
        re.compile(r"""\bfrom\s+['"]([^'"]+)['"]""", re.M),
        re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""", re.M),
        re.compile(r"""\bimport\(\s*['"]([^'"]+)['"]\s*\)""", re.M),
    ],
    "go": [re.compile(r'^\s*(?:[\w.]+\s+)?"([^"]+)"', re.M)],
    "rust": [re.compile(r"^\s*(?:pub\s+)?use\s+([\w:]+)", re.M)],
    "ruby": [re.compile(r"""^\s*require(?:_relative)?\s+['"]([^'"]+)['"]""", re.M)],
    "java": [re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)", re.M)],
    "csharp": [re.compile(r"^\s*using\s+([\w.]+)\s*;", re.M)],
    "php": [re.compile(r"^\s*use\s+([\w\\]+)", re.M)],
    "c": [re.compile(r'^\s*#include\s+"([^"]+)"', re.M)],
    "elixir": [re.compile(r"^\s*(?:alias|import|use)\s+([\w.]+)", re.M)],
}
IMPORT_RES["typescript"] = IMPORT_RES["javascript"]
IMPORT_RES["vue"] = IMPORT_RES["javascript"]
IMPORT_RES["svelte"] = IMPORT_RES["javascript"]
IMPORT_RES["cpp"] = IMPORT_RES["c"]
IMPORT_RES["kotlin"] = IMPORT_RES["java"]
IMPORT_RES["scala"] = IMPORT_RES["java"]

SYMBOL_RES: dict[str, re.Pattern] = {
    "python": re.compile(r"^(?:class|def|async def)\s+(\w+)", re.M),
    "javascript": re.compile(
        r"^\s*export\s+(?:default\s+)?(?:async\s+)?"
        r"(?:function\*?|class|const|let|var)\s+(\w+)", re.M),
    "go": re.compile(r"^func\s+(?:\([^)]*\)\s*)?([A-Z]\w*)|^type\s+([A-Z]\w*)", re.M),
    "rust": re.compile(r"^\s*pub\s+(?:fn|struct|enum|trait|type)\s+(\w+)", re.M),
    "java": re.compile(r"^\s*public\s+(?:\w+\s+)*(?:class|interface|enum|record)\s+(\w+)", re.M),
    "ruby": re.compile(r"^\s*(?:class|module|def)\s+([\w:.]+)", re.M),
    "php": re.compile(r"^\s*(?:class|interface|trait|function)\s+(\w+)", re.M),
}
SYMBOL_RES["typescript"] = SYMBOL_RES["javascript"]
SYMBOL_RES["kotlin"] = SYMBOL_RES["java"]
SYMBOL_RES["csharp"] = SYMBOL_RES["java"]

ROUTE_RES = [
    # python: fastapi / flask / django
    re.compile(r"""@\w+\.(get|post|put|patch|delete|route)\(\s*['"]([^'"]+)['"]"""),
    re.compile(r"""\bpath\(\s*['"]([^'"]*)['"]"""),
    # express / koa / hono
    re.compile(r"""\b(?:app|router|api)\.(get|post|put|patch|delete|use)\(\s*['"]([^'"]+)['"]"""),
    # spring
    re.compile(r"""@(?:Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*)?['"]([^'"]+)['"]"""),
    # go net/http, gin, chi, echo
    re.compile(r"""\b(?:HandleFunc|Handle)\(\s*['"]([^'"]+)['"]"""),
    re.compile(r"""\br\.(?:Get|Post|Put|Patch|Delete)\(\s*['"]([^'"]+)['"]"""),
    # rails routes.rb
    re.compile(r"""^\s*(get|post|put|patch|delete)\s+['"]([^'"]+)['"]""", re.M),
]

MODEL_RES = [
    ("sql_table", re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?([\w.]+)", re.I)),
    ("prisma_model", re.compile(r"^\s*model\s+(\w+)\s*\{", re.M)),
    ("django_model", re.compile(r"^class\s+(\w+)\s*\(\s*(?:models\.)?Model\s*\)", re.M)),
    ("sqlalchemy", re.compile(r"__tablename__\s*=\s*['\"](\w+)['\"]")),
    ("pydantic", re.compile(r"^class\s+(\w+)\s*\(\s*BaseModel\s*\)", re.M)),
    ("typeorm", re.compile(r"@Entity\([^)]*\)\s*(?:export\s+)?class\s+(\w+)")),
    ("mongoose", re.compile(r"""(?:new\s+)?(?:mongoose\.)?Schema\(\s*\{""")),
    ("graphql_type", re.compile(r"^\s*type\s+(\w+)\s*(?:implements[^{]*)?\{", re.M)),
    ("protobuf", re.compile(r"^\s*message\s+(\w+)\s*\{", re.M)),
]

ENV_RE = re.compile(r"""(?:os\.environ(?:\.get)?\[?\s*['"](\w+)['"]|process\.env\.(\w+)|getenv\(\s*['"](\w+)['"])""")


# Directories that act as import roots (src-layout and friends). Seeded with
# the usual suspects, then extended per-repo by `detect_package_roots`.
_SEED_PY_ROOTS = ("src", "lib", "app")
_SEED_JS_ROOTS = ("src", "lib", "app", "packages")
PY_PACKAGE_ROOTS: list[str] = list(_SEED_PY_ROOTS)
JS_PACKAGE_ROOTS: list[str] = list(_SEED_JS_ROOTS)


def detect_package_roots(files: list[str]) -> None:
    """Reset the import-root lists, then extend with roots this repo uses.

    Reset first: these are module-level so the resolver can stay a pure
    function, which means a second scan in the same process would otherwise
    inherit the previous repo's roots and resolve imports against directories
    that do not exist here.
    """
    global PY_PACKAGE_ROOTS, JS_PACKAGE_ROOTS
    py, js = set(_SEED_PY_ROOTS), set(_SEED_JS_ROOTS)
    fileset = set(files)
    for f in files:
        parts = f.split("/")
        if len(parts) >= 3 and parts[-1] == "__init__.py":
            parent = "/".join(parts[:-2])
            # a root is a dir holding a package but not itself a package
            if parent and f"{parent}/__init__.py" not in fileset:
                py.add(parent)
    PY_PACKAGE_ROOTS = sorted(py, key=len)
    JS_PACKAGE_ROOTS = sorted(js, key=len)


def _resolve_import(spec: str, src: str, lang: str, index: dict[str, str]) -> str | None:
    """Best-effort map an import specifier to a repo-relative file."""
    src_dir = str(Path(src).parent)

    if lang in ("javascript", "typescript", "vue", "svelte"):
        exts = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue", ".svelte", "")
        if spec.startswith("."):
            bases = [os.path.normpath(os.path.join(src_dir, spec)).replace(os.sep, "/")]
        elif spec.startswith(("@/", "~/", "#")):
            # common bundler aliases for the project root
            tail = spec.lstrip("@~#").lstrip("/")
            bases = [tail] + [f"{p}/{tail}" for p in JS_PACKAGE_ROOTS]
        else:
            # A bare specifier is usually an npm package, but monorepos import
            # local workspaces the same way; only accept it if it hits a file.
            bases = [f"{p}/{spec}" for p in JS_PACKAGE_ROOTS]
        for base in bases:
            for cand in (base, f"{base}/index"):
                for ext in exts:
                    if cand + ext in index:
                        return index[cand + ext]
        return None

    if lang == "python":
        if spec.startswith("."):
            up = len(spec) - len(spec.lstrip("."))
            parts = spec.lstrip(".").split(".") if spec.lstrip(".") else []
            base_parts = Path(src).parent.parts[: len(Path(src).parent.parts) - (up - 1)]
            bases = ["/".join(list(base_parts) + parts)]
        else:
            # Absolute imports resolve against the repo root and against the
            # common package roots, so a src-layout package (src/flask/…)
            # imported as `flask` still produces an internal edge.
            rel = spec.replace(".", "/")
            bases = [rel] + [f"{p}/{rel}" for p in PY_PACKAGE_ROOTS]
        for base in bases:
            for cand in (f"{base}.py", f"{base}/__init__.py"):
                if cand in index:
                    return index[cand]
        return None

    if lang == "c" or lang == "cpp":
        base = os.path.normpath(os.path.join(src_dir, spec)).replace(os.sep, "/")
        return index.get(base) or index.get(spec)

    if lang == "ruby":
        base = os.path.normpath(os.path.join(src_dir, spec)).replace(os.sep, "/")
        for cand in (f"{base}.rb", f"{spec}.rb"):
            if cand in index:
                return index[cand]
        return None

    # go / java / rust / others: suffix match on the dotted or slashed path
    tail = spec.replace(".", "/").replace("::", "/").split("/")
    for depth in (3, 2):
        if len(tail) >= depth:
            needle = "/".join(tail[-depth:])
            for cand in index:
                if cand.startswith(needle + ".") or f"/{needle}." in cand:
                    return index[cand]
    return None


def structure(root: Path, files: list[str]) -> dict[str, Any]:
    detect_package_roots(files)
    index = {f: f for f in files}
    for f in files:                      # extensionless lookups for JS resolution
        index.setdefault(str(Path(f).with_suffix("")), f)

    imports: dict[str, list[str]] = {}
    external: Counter = Counter()
    symbols: dict[str, list[str]] = {}
    routes: list[dict[str, str]] = []
    models: list[dict[str, str]] = []
    env_vars: Counter = Counter()

    for rel in files:
        lang = lang_of(rel)
        if lang not in CODE_LANGS and lang not in ("sql", "protobuf"):
            continue
        text = _read(root / rel)
        if not text:
            continue

        for pat in IMPORT_RES.get(lang, []):
            for m in pat.finditer(text):
                spec = m.group(1)
                if not spec:
                    continue
                tgt = _resolve_import(spec, rel, lang, index)
                if tgt and tgt != rel:
                    imports.setdefault(rel, [])
                    if tgt not in imports[rel]:
                        imports[rel].append(tgt)
                elif not spec.startswith(".") and "/" not in spec[:1]:
                    external[spec.split(".")[0].split("/")[0]] += 1

        pat = SYMBOL_RES.get(lang)
        if pat:
            names = [next(g for g in m.groups() if g) for m in pat.finditer(text)
                     if any(m.groups())]
            if names:
                symbols[rel] = sorted(set(names))[:60]

        for rp in ROUTE_RES:
            for m in rp.finditer(text):
                groups = [g for g in m.groups() if g]
                if not groups:
                    continue
                path_part = groups[-1]
                if not path_part.startswith("/") and "/" not in path_part:
                    continue
                verb = groups[0].upper() if len(groups) > 1 else "ANY"
                routes.append({"file": rel, "method": verb, "path": path_part,
                               "test": is_test(rel)})

        for kind, mp in MODEL_RES:
            for m in mp.finditer(text):
                name = (m.group(1) if m.groups() else Path(rel).stem)
                if name:
                    models.append({"file": rel, "kind": kind, "name": name})

        for m in ENV_RE.finditer(text):
            name = next((g for g in m.groups() if g), None)
            if name:
                env_vars[name] += 1

    # dedupe routes/models, cap output. Non-test definitions win a collision so
    # a route declared in app code is not shadowed by a fixture of the same path.
    seen_r, uniq_routes = set(), []
    routes.sort(key=lambda r: (r["test"], r["file"]))
    for r in routes:
        k = (r["method"], r["path"])
        if k not in seen_r:
            seen_r.add(k)
            uniq_routes.append(r)
    seen_m, uniq_models = set(), []
    for m in models:
        k = (m["kind"], m["name"])
        if k not in seen_m:
            seen_m.add(k)
            uniq_models.append(m)

    fan_in: Counter = Counter()
    for targets in imports.values():
        fan_in.update(targets)

    return {
        "imports": imports,
        "external_deps": dict(external.most_common(60)),
        "symbols": symbols,
        "routes": uniq_routes[:400],
        "data_models": uniq_models[:300],
        "env_vars": dict(env_vars.most_common(80)),
        "most_depended_on": [{"path": p, "fan_in": n} for p, n in fan_in.most_common(30)],
    }


# --------------------------------------------------------------------------
# Pass 2 — history (git)
# --------------------------------------------------------------------------

def history(root: Path, files: list[str], days: int = DEFAULT_HISTORY_DAYS) -> dict[str, Any]:
    if not is_git_repo(root):
        return {"available": False, "reason": "not a git repository"}

    sep = "\x1e"
    raw = _git(root, "log", f"--since={days}.days.ago", "--no-merges",
               f"--format={sep}%H|%an|%ae|%aI|%s", "--name-only")
    if not raw.strip():
        raw = _git(root, "log", "--no-merges", f"--format={sep}%H|%an|%ae|%aI|%s",
                   "--name-only", "-n", "2000")

    known = set(files)
    churn: Counter = Counter()
    authors: dict[str, Counter] = defaultdict(Counter)
    last_seen: dict[str, str] = {}
    coupling: Counter = Counter()
    commit_count = 0
    subjects: list[str] = []

    for block in raw.split(sep):
        block = block.strip("\n")
        if not block:
            continue
        lines = block.split("\n")
        head = lines[0]
        parts = head.split("|", 4)
        if len(parts) < 5:
            continue
        _sha, author, _email, when, subject = parts
        touched = [p for p in lines[1:] if p.strip() and p in known]
        if not touched:
            continue
        commit_count += 1
        if len(subjects) < 400:
            subjects.append(subject.strip())
        for p in touched:
            churn[p] += 1
            authors[p][author] += 1
            last_seen.setdefault(p, when[:10])
        if len(touched) <= MAX_COMMIT_FILES:
            uniq = sorted(set(touched))
            for i in range(len(uniq)):
                for j in range(i + 1, len(uniq)):
                    coupling[(uniq[i], uniq[j])] += 1

    def dominant(p: str) -> str:
        c = authors.get(p)
        return c.most_common(1)[0][0] if c else ""

    top_coupled = [
        {"a": a, "b": b, "commits": n}
        for (a, b), n in coupling.most_common(150) if n >= 2
    ]

    # directory-level coupling: the architectural signal imports cannot see
    dir_coupling: Counter = Counter()
    for (a, b), n in coupling.items():
        da, db = str(Path(a).parent), str(Path(b).parent)
        if da != db:
            dir_coupling[tuple(sorted((da, db)))] += n

    return {
        "available": True,
        "window_days": days,
        "commits_analyzed": commit_count,
        "head": _git(root, "rev-parse", "HEAD").strip(),
        "hot_files": [
            {"path": p, "commits": n, "author": dominant(p),
             "last_modified": last_seen.get(p, "")}
            for p, n in churn.most_common(50)
        ],
        "churn": dict(churn),
        "last_modified": last_seen,
        "owners": {p: dominant(p) for p in list(churn)[:2000]},
        "coupled_files": top_coupled,
        "coupled_dirs": [
            {"a": a, "b": b, "commits": n}
            for (a, b), n in dir_coupling.most_common(60) if n >= 3
        ],
        "recent_subjects": subjects[:200],
    }


# --------------------------------------------------------------------------
# Pass 3 — harvest existing documentation
# --------------------------------------------------------------------------

DOC_SIGNALS = {
    "readme": re.compile(r"(^|/)readme[^/]*$", re.I),
    "adr": re.compile(r"(^|/)(adr|decisions?|rfcs?)/", re.I),
    "changelog": re.compile(r"(^|/)changelog[^/]*$", re.I),
    "contributing": re.compile(r"(^|/)contributing[^/]*$", re.I),
    "api_spec": re.compile(r"(openapi|swagger|asyncapi)[^/]*\.(ya?ml|json)$", re.I),
    "graphql": re.compile(r"\.graphql$|schema\.gql$", re.I),
    "protobuf": re.compile(r"\.proto$", re.I),
    "migration": re.compile(r"(^|/)(migrations?|db/migrate)/", re.I),
    "iac": re.compile(r"\.tf$|(^|/)(k8s|kubernetes|helm|charts)/", re.I),
    "ci": re.compile(r"(^|/)\.github/workflows/|(^|/)\.gitlab-ci\.yml$|(^|/)Jenkinsfile$", re.I),
    "agent_instructions": re.compile(r"(^|/)(CLAUDE|AGENTS?|CURSOR|COPILOT)[^/]*\.md$", re.I),
    "doc": re.compile(r"(^|/)docs?/.*\.(md|rst|txt|html)$", re.I),
}


def harvest(root: Path, files: list[str]) -> dict[str, Any]:
    buckets: dict[str, list[str]] = defaultdict(list)
    for rel in files:
        for kind, pat in DOC_SIGNALS.items():
            if pat.search(rel):
                buckets[kind].append(rel)
    headings: dict[str, list[str]] = {}
    for rel in buckets.get("readme", [])[:5] + buckets.get("doc", [])[:40]:
        text = _read(root / rel)
        hs = re.findall(r"^#{1,3}\s+(.+)$", text, re.M)
        if hs:
            headings[rel] = [h.strip() for h in hs[:30]]
    return {
        "by_kind": {k: sorted(v)[:200] for k, v in buckets.items()},
        "counts": {k: len(v) for k, v in buckets.items()},
        "headings": headings,
    }


# --------------------------------------------------------------------------
# Pass 4 — cluster into candidate subsystems
# --------------------------------------------------------------------------

def _cluster_key(path: str, depth: int) -> str:
    parts = path.split("/")[:-1]
    if not parts:
        return "(root)"
    return "/".join(parts[:depth]) or "(root)"


def cluster(files: list[str], struct: dict[str, Any], hist: dict[str, Any],
            *, target_min: int = 6, target_max: int = 40) -> dict[str, Any]:
    code = [f for f in files if lang_of(f) in CODE_LANGS]
    if not code:
        return {"depth": 1, "clusters": [], "coupling": []}

    # Pick the shallowest directory depth that lands in the target cluster count.
    depth = 1
    for d in (1, 2, 3):
        n = len({_cluster_key(f, d) for f in code})
        depth = d
        if target_min <= n <= target_max:
            break
        if n > target_max:
            depth = max(1, d - 1)
            break

    members: dict[str, list[str]] = defaultdict(list)
    for f in code:
        members[_cluster_key(f, depth)].append(f)

    churn = hist.get("churn", {}) if hist.get("available") else {}
    owners = hist.get("owners", {}) if hist.get("available") else {}
    last_mod = hist.get("last_modified", {}) if hist.get("available") else {}
    imports = struct.get("imports", {})

    def route_count(paths: set[str]) -> int:
        return sum(1 for r in struct.get("routes", [])
                   if r["file"] in paths and not r.get("test"))

    def model_names(paths: set[str]) -> list[str]:
        return sorted({m["name"] for m in struct.get("data_models", [])
                       if m["file"] in paths})[:20]

    clusters = []
    for key, paths in sorted(members.items()):
        pset = set(paths)
        tests = [p for p in paths if is_test(p)]
        owner_counts = Counter(owners.get(p, "") for p in paths if owners.get(p))
        syms: list[str] = []
        for p in paths:
            syms.extend(struct.get("symbols", {}).get(p, [])[:8])
        clusters.append({
            "id": key,
            "files": sorted(paths),
            "file_count": len(paths),
            "test_file_count": len(tests),
            "commits": sum(churn.get(p, 0) for p in paths),
            "last_modified": max((last_mod.get(p, "") for p in paths), default=""),
            "owner": owner_counts.most_common(1)[0][0] if owner_counts else "",
            "languages": dict(Counter(lang_of(p) for p in paths).most_common(3)),
            "routes": route_count(pset),
            "data_models": model_names(pset),
            "key_symbols": sorted(set(syms))[:25],
            "entry_hint": sorted(p for p in paths
                                 if Path(p).name in ENTRY_PATTERNS)[:3],
        })

    # inter-cluster coupling: static imports + git co-change
    inter: Counter = Counter()
    for src, targets in imports.items():
        a = _cluster_key(src, depth)
        for t in targets:
            b = _cluster_key(t, depth)
            if a != b:
                inter[tuple(sorted((a, b)))] += 1
    cochange: Counter = Counter()
    for entry in hist.get("coupled_files", []) if hist.get("available") else []:
        a, b = _cluster_key(entry["a"], depth), _cluster_key(entry["b"], depth)
        if a != b:
            cochange[tuple(sorted((a, b)))] += entry["commits"]

    coupling = [
        {"a": a, "b": b, "imports": inter.get((a, b), 0),
         "co_changes": cochange.get((a, b), 0)}
        for (a, b) in sorted(set(inter) | set(cochange),
                             key=lambda k: -(inter.get(k, 0) + cochange.get(k, 0)))
    ][:80]

    return {"depth": depth, "clusters": clusters, "coupling": coupling}


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------

def run(root: Path, *, days: int = DEFAULT_HISTORY_DAYS) -> dict[str, Any]:
    root = Path(root).resolve()
    files = list_files(root)
    cen = census(root, files)
    struct = structure(root, files)
    hist = history(root, files, days=days)
    docs = harvest(root, files)
    clus = cluster(files, struct, hist)
    return {
        "okf_scan_version": "0.1",
        "census": cen,
        "structure": struct,
        "history": hist,
        "docs": docs,
        "clusters": clus,
    }


def summary(scan: dict[str, Any]) -> str:
    """A compact human/agent-readable digest of a scan."""
    c, s, h, d, cl = (scan["census"], scan["structure"], scan["history"],
                      scan["docs"], scan["clusters"])
    lines = [
        f"root            {c['root']}",
        f"files           {c['file_count']} ({c['code_file_count']} code, "
        f"{c['test_file_count']} test), {c['total_loc']} LOC",
        f"languages       {', '.join(f'{k}:{v}' for k, v in list(c['languages'].items())[:6])}",
        f"manifests       {', '.join(sorted(set(c['manifests'].values()))) or '—'}",
        f"entrypoints     {', '.join(c['entrypoints'][:6]) or '—'}",
        f"imports         {len(s['imports'])} files with resolved internal imports",
        f"routes          {len(s['routes'])}",
        f"data models     {len(s['data_models'])}",
        f"external deps   {', '.join(list(s['external_deps'])[:10]) or '—'}",
    ]
    if h.get("available"):
        lines += [
            f"git             {h['commits_analyzed']} commits in {h['window_days']}d "
            f"@ {h['head'][:8]}",
            f"hot files       " + ", ".join(x["path"] for x in h["hot_files"][:5]),
            f"coupled dirs    " + ", ".join(
                f"{x['a']}~{x['b']}({x['commits']})" for x in h["coupled_dirs"][:5]) or "—",
        ]
    else:
        lines.append(f"git             unavailable ({h.get('reason')})")
    lines += [
        f"docs found      " + ", ".join(f"{k}:{v}" for k, v in d["counts"].items()) or "—",
        f"clusters        {len(cl['clusters'])} at depth {cl['depth']}",
    ]
    for cc in cl["clusters"][:25]:
        lines.append(
            f"  - {cc['id']:<28} {cc['file_count']:>4} files  "
            f"{cc['commits']:>4} commits  routes:{cc['routes']:<3} "
            f"models:{len(cc['data_models']):<3} owner:{cc['owner'][:18]}")
    return "\n".join(lines)
