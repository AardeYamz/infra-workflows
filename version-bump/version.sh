#!/usr/bin/env bash
# Keeps a Cargo package's minor version moving: every PR that changes code, and every Dependabot PR, bumps it, and the
# commit that lands on the default branch is tagged vX.Y.Z. Run from a checkout of the repo.
#
#   version.sh check   on a pull_request checkout of the merge commit (fetch-depth 2): fails when a bump is due and missing
#   version.sh bump    on the default branch with full history: commits the bump on each open PR that needs one
#   version.sh tag     on the default branch with full history: tags the commits that raised the version
#
# Env: MANIFEST, LOCK (paths), CODE_PATHS (extended regex of the files that count as code); check also PR_AUTHOR;
# bump also GH_TOKEN, GH_REPO, BASE. Nothing from a PR is ever run: its files are only read and diffed.
set -euo pipefail

MANIFEST=${MANIFEST:?} LOCK=${LOCK:?} CODE_PATHS=${CODE_PATHS:?}

# The [package] value of $1 (name or version) in the manifest text on stdin.
package_field() {
  awk -v key="$1" '/^\[/ { p = $0 == "[package]" } p && $1 == key { gsub(/"/, "", $3); print $3; exit }'
}

version_at() {  # <rev>
  local v
  v=$(git show "$1:$MANIFEST" | tr -d '\r' | package_field version)
  [[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "::error::No plain x.y.z version in $MANIFEST at $1" >&2; return 1; }
  echo "$v"
}

higher() {  # <a> <b>: is a > b
  [ "$1" != "$2" ] && [ "$(printf '%s\n' "$1" "$2" | sort -V | tail -n1)" = "$1" ]
}

highest_tag() {  # the highest vX.Y.Z tag on origin, without the v (0.0.0 when none)
  { echo 0.0.0; git ls-remote --tags --refs origin | sed -n 's|.*refs/tags/v\([0-9]*\.[0-9]*\.[0-9]*\)$|\1|p'; } |
    sort -V | tail -n1
}

next_minor() {
  local major minor _
  IFS=. read -r major minor _ <<< "$1"
  echo "$major.$((minor + 1)).0"
}

# The manifest or lock file at a rev, with the package's own version blanked, so that a version bump alone is no change.
unversioned() {  # <rev> <file> <package>
  git show "$1:$2" 2>/dev/null | tr -d '\r' | awk -v lock="$([ "$2" = "$LOCK" ] && echo 1)" -v name="\"$3\"" '
    /^\[/ { p = $0 == "[package]" }
    lock && $1 == "name" { mine = $3 == name; print; next }
    $1 == "version" && (lock ? mine : p) { print "version = *"; next }
    { print }'
}

# Is a bump due for the changes between two revs? Every Dependabot PR counts, whatever it touches.
needs_bump() {  # <from> <to> <author>
  [ "$3" != "dependabot[bot]" ] || return 0
  local file package
  package=$(git show "$2:$MANIFEST" | tr -d '\r' | package_field name)
  while IFS= read -r file; do
    if [ "$file" = "$MANIFEST" ] || [ "$file" = "$LOCK" ]; then
      [ "$(unversioned "$1" "$file" "$package")" = "$(unversioned "$2" "$file" "$package")" ] || return 0
    elif grep -qE "$CODE_PATHS" <<< "$file"; then
      return 0
    fi
  done < <(git diff --no-renames --name-only "$1" "$2")
  return 1
}

set_version() {  # <version>: in the working tree
  local f package
  # A PR could make either file a link to somewhere else on the runner.
  for f in "$MANIFEST" "$LOCK"; do
    [ -f "$f" ] && [ ! -L "$f" ] || { echo "::warning::$f is not a plain file"; return 1; }
  done
  package=$(tr -d '\r' < "$MANIFEST" | package_field name)
  awk -v v="$1" '/^\[/ { p = /^\[package\]/ } p && /^version *=/ { sub(/"[^"]*"/, "\"" v "\"") } { print }' "$MANIFEST" > "$MANIFEST.new"
  cat "$MANIFEST.new" > "$MANIFEST" && rm "$MANIFEST.new"
  awk -v v="$1" -v name="\"$package\"" '/^name *=/ { mine = $3; sub(/\r$/, "", mine); mine = mine == name }
    mine && /^version *=/ { sub(/"[^"]*"/, "\"" v "\""); mine = 0 } { print }' "$LOCK" > "$LOCK.new"
  cat "$LOCK.new" > "$LOCK" && rm "$LOCK.new"
}

commit_version() {  # <version>
  set_version "$1" || return 1
  git diff --quiet -- "$MANIFEST" "$LOCK" ||
    git commit --quiet -m "Bump version to $1" -m "[dependabot skip]" -- "$MANIFEST" "$LOCK"
}

check() {
  local base head floor
  needs_bump HEAD^1 HEAD "${PR_AUTHOR:-}" || { echo "No code or dependency change: no version bump needed."; return 0; }
  base=$(version_at HEAD^1)
  head=$(version_at HEAD)
  floor=$(highest_tag)
  higher "$floor" "$base" || floor=$base
  if higher "$head" "$floor"; then
    echo "Version $head is above $floor."
  else
    echo "::error::This change needs a minor version bump: $MANIFEST has $head, and it must be above $floor (such as $(next_minor "$floor")). The Version workflow commits it to PR branches; otherwise change $MANIFEST and $LOCK."
    return 1
  fi
}

# Bumps one PR. Its caller carries on to the next PR when this fails.
bump_one() {  # <number> <branch> <sha> <author>
  local number=$1 branch=$2 sha=$3 author=$4 mb current base floor target behind=''
  git fetch --quiet origin "refs/heads/$branch"
  [ "$(git rev-parse FETCH_HEAD)" = "$sha" ] || { echo "PR #$number moved on; the next run takes it."; return 0; }
  mb=$(git merge-base "origin/$BASE" "$sha")
  needs_bump "$mb" "$sha" "$author" || return 0
  current=$(version_at "$sha")
  base=$(version_at "origin/$BASE")
  floor=$(highest_tag)
  higher "$floor" "$base" || floor=$base
  git merge-base --is-ancestor "origin/$BASE" "$sha" || behind=1
  # Nothing else updates a Dependabot branch, and the required checks must run on an up-to-date one.
  if higher "$current" "$floor" && ! { [ -n "$behind" ] && [ "$author" = "dependabot[bot]" ]; }; then return 0; fi
  target=$current
  higher "$current" "$floor" || target=$(next_minor "$floor")

  git checkout --quiet --force --detach "$sha"
  if [ -n "$behind" ]; then
    # Back to the version the branch started from, so that two version lines never conflict in the merge.
    commit_version "$(version_at "$mb")" || return 1
    if ! git merge --quiet --no-edit "origin/$BASE"; then
      git merge --abort
      echo "::warning::PR #$number conflicts with $BASE: not bumped."
      return 0
    fi
  fi
  commit_version "$target" || return 1
  git push --quiet origin "HEAD:refs/heads/$branch" || { echo "::warning::PR #$number: push refused (the branch moved?)."; return 0; }
  echo "PR #$number: version $target."
}

bump() {
  local prs number branch sha author failed=0
  # Open, ready, same-repo PRs into the base branch. A PR labelled no-sync is left alone.
  prs=$(gh api --paginate "repos/$GH_REPO/pulls?state=open&base=$BASE&sort=created&direction=asc&per_page=100" --jq "
    .[] | select(.draft | not) | select(.head.repo.full_name == \"$GH_REPO\")
    | select([.labels[].name] | index(\"no-sync\") | not) | [.number, .head.ref, .head.sha, .user.login] | @tsv")
  [ -n "$prs" ] || return 0
  while IFS=$'\t' read -r number branch sha author; do
    author=${author%$'\r'}
    bump_one "$number" "$branch" "$sha" "$author" < /dev/null ||
      { echo "::warning::PR #$number: could not bump."; failed=1; }
  done <<< "$prs"
  return "$failed"
}

tag() {
  local commit version top
  top=$(highest_tag)
  # Oldest first, along the default branch itself: each commit that raised the version past every tag gets one.
  for commit in $(git log --first-parent --max-count=50 --format=%H HEAD -- "$MANIFEST" | tac); do
    version=$(version_at "$commit")
    higher "$version" "$top" || continue
    git tag -a "v$version" "$commit" -m "v$version: $(git log -1 --format=%s "$commit")"
    git push --quiet origin "refs/tags/v$version"
    echo "Tagged v$version at $commit."
    top=$version
  done
}

case "${1:-}" in
  check | bump | tag) "$1" ;;
  *) echo "usage: version.sh check|bump|tag" >&2; exit 2 ;;
esac
