#!/bin/bash
# Publish the current main to the public repo as one new commit on the 'public' branch.
# usage: ./publish_public.sh "message"   (bump VERSION and push main to origin first)
set -e
cd "$(dirname "$0")"
git diff --quiet && git diff --cached --quiet || { echo "Commit your changes on main first."; exit 1; }
[ "$(git branch --show-current)" = main ] || { echo "Run this from the main branch."; exit 1; }
git checkout -q public
git checkout main -- .
# files deleted or renamed on main must disappear from the public branch too
git ls-files -z | while IFS= read -r -d '' f; do git cat-file -e "main:$f" 2>/dev/null || git rm -q -f -- "$f"; done
git rm -q -r --cached --ignore-unmatch FIXES_REPORT_*.md INSTALLATION_AUDIT_*.md WORKSPACE_NOTES.md >/dev/null
# Private folders: kept on main (the private repo), never published (editor, 2026-11-27: threat-label research).
# Removed from the public branch's files too; 'git checkout main' below brings them back from main.
PRIVATE_DIRS=(threat_labels_v4)
git rm -q -r -f --ignore-unmatch -- "${PRIVATE_DIRS[@]}" >/dev/null
for d in "${PRIVATE_DIRS[@]}"; do
  if [ -n "$(git ls-files -- "$d")" ]; then
    git reset -q --hard; git checkout -q main; echo "Refusing to publish: $d is still in the public tree."; exit 1
  fi
done
git commit -q -m "${1:-NSDDD 4.0 pre-release $(cat VERSION)}" || echo "Nothing new to publish."
git push public public:main
git checkout -q main
echo "Published version $(cat VERSION)."
