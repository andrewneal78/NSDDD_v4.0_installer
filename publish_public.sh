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
# Signed manifest (release_signing.py): every published file's SHA-256, signed with the editor's key in ~/.config/nsddd/.
# Launchers install an update only when this verifies, so the release must never go out unsigned.
VERSION_NOW="$(cat VERSION)"
if ! python3 release_signing.py sign-index; then
  git reset -q --hard; git checkout -q main; echo "Refusing to publish: the release could not be signed."; exit 1
fi
git add RELEASE_MANIFEST.json RELEASE_MANIFEST.json.minisig
git commit -q -m "${1:-NSDDD 4.0 pre-release $VERSION_NOW}" || echo "Nothing new to publish."
# Check the commit exactly as a launcher will receive it (git archive = GitHub's release zip) before anything is pushed.
CHECK_DIR="$(mktemp -d)"
git archive --format=tar --prefix=release/ refs/heads/public | tar -x -C "$CHECK_DIR"
if ! python3 release_signing.py verify-tree "$CHECK_DIR/release" "$VERSION_NOW"; then
  rm -rf "$CHECK_DIR"; git checkout -q main; echo "Refusing to push: the signed release does not verify (left unpushed on the public branch)."; exit 1
fi
rm -rf "$CHECK_DIR"
# Tag the release: launchers download the tag (fixed once published) rather than the moving branch.
git tag -f "v$VERSION_NOW" refs/heads/public >/dev/null
git push public public:main "refs/tags/v$VERSION_NOW"
git checkout -q main
echo "Published version $VERSION_NOW (signed, tagged v$VERSION_NOW)."
