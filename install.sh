#!/bin/sh
# Install the okf skill for any agent that reads the Agent Skills standard.
#
# Claude Code users normally do not need this — install the plugin instead:
#   /plugin marketplace add george4data/okf
#   /plugin install okf@okf
set -e

usage() {
  cat <<'USAGE'
Usage: ./install.sh [host|path] [--link] [--project] [--force]

Hosts (installed to $HOME by default, or ./ with --project):
  agents    .agents/skills/okf    cross-agent default: Cursor, Codex, Gemini CLI, opencode
  claude    .claude/skills/okf    Claude Code, Claude Desktop
  cursor    .cursor/skills/okf    Cursor
  codex     .agents/skills/okf    Codex
  <path>    a directory of your choosing; the skill lands at <path>/okf

Options:
  --link      symlink instead of copy, so edits to this checkout take effect at once
  --project   install into the current directory instead of $HOME
  --force     replace an existing install (the old one is kept as okf.bak)
USAGE
}

here=$(cd -P "$(dirname "$0")" && pwd)
src=$here/skills/okf
[ -f "$src/SKILL.md" ] || { echo "error: $src/SKILL.md not found — run this from a checkout" >&2; exit 1; }

host=agents; explicit=; link=0; project=0; force=0
for arg in "$@"; do
  case $arg in
    --link)    link=1 ;;
    --project) project=1 ;;
    --force)   force=1 ;;
    -h|--help) usage; exit 0 ;;
    agents|claude|cursor|codex) host=$arg ;;
    -*) echo "error: unknown option $arg" >&2; usage >&2; exit 2 ;;
    *)  explicit=$arg ;;
  esac
done

case $host in
  agents) rel=.agents/skills ;;
  claude) rel=.claude/skills ;;
  cursor) rel=.cursor/skills ;;
  codex)  rel=.agents/skills ;;
esac

if [ -n "$explicit" ]; then base=$explicit
elif [ "$project" = 1 ];  then base=$PWD/$rel
else                           base=$HOME/$rel
fi
dest=$base/okf

if [ -e "$dest" ] || [ -L "$dest" ]; then
  if [ "$force" = 1 ]; then
    rm -rf "$dest.bak"
    mv "$dest" "$dest.bak"
    echo "existing install moved to $dest.bak"
  else
    echo "error: $dest already exists — pass --force to replace it" >&2
    exit 1
  fi
fi

mkdir -p "$base"
if [ "$link" = 1 ]; then
  ln -s "$src" "$dest"
else
  cp -R "$src" "$dest"
  find "$dest" -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
fi

command -v python3 >/dev/null || echo "warning: python3 not on PATH — the toolkit needs Python 3.9+" >&2
command -v git     >/dev/null || echo "warning: git not on PATH — history-derived signals will be empty" >&2
python3 "$dest/scripts/okf.py" --help >/dev/null 2>&1 || { echo "error: toolkit failed to run from $dest" >&2; exit 1; }

echo "okf installed at $dest"
echo 'Use $okf create in Codex, or /okf create in Claude. Restart if the skill does not appear.'
