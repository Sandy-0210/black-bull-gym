#!/bin/sh
# Commits and pushes any changes to the private GitHub repo. Run by the Claude Code Stop hook.
# Refuses to commit anything that looks like a secret or a database.
cd "$(dirname "$0")/.." || exit 0

say() { printf '{"systemMessage": "%s"}\n' "$1"; exit 0; }

[ "$(git branch --show-current 2>/dev/null)" = "main" ] || exit 0
git add -A || say "Auto-push: could not stage the changes."

if ! git diff --cached --quiet; then
  if git diff --cached --name-only --diff-filter=AM | grep -v '\.env\.example$' \
       | grep -qE '(^|/)\.env($|\.)|\.db($|-)|credentials|\.pem$|\.key$|(^|/)uploads/'; then
    git reset -q
    say "Auto-push stopped: a secret or database file would have been uploaded. Nothing was pushed."
  fi
  if git diff --cached -U0 | grep '^+' \
       | grep -qE 'sk-ant-[A-Za-z0-9_-]{20}|EAA[A-Za-z0-9]{60}|gh[pousr]_[A-Za-z0-9]{30}|BEGIN [A-Z ]*PRIVATE KEY'; then
    git reset -q
    say "Auto-push stopped: the changes contain what looks like a key or token. Nothing was pushed."
  fi
  files=$(git diff --cached --name-only | head -5 | xargs -n1 basename | paste -sd, -)
  git commit -q -m "Update: $files" || say "Auto-push: commit failed."
fi

# Also retries a commit that could not be pushed earlier (for example, while offline).
[ "$(git rev-list --count '@{u}..HEAD' 2>/dev/null || echo 0)" = "0" ] && exit 0
GIT_TERMINAL_PROMPT=0 git push -q origin main 2>/dev/null || say "Auto-push: the push failed. It will retry next time."
say "Auto-push: changes uploaded to GitHub."
