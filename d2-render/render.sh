#!/usr/bin/env bash
# Re-renders the .d2 files each open PR changes to the .svg beside them, and commits the new pictures to the PR's branch.
# Run in a checkout of the default branch with full history, with `d2` on PATH and GH_TOKEN (the pushing App token), GH_REPO
# and BASE set. D2_LAYOUT and D2_PAD, when set, override every diagram's own layout engine and padding. The only thing taken from a PR is its .d2 text, which d2 reads as data; no script of the PR runs.
set -euo pipefail

# The push token goes to git through the environment, never its arguments (a process list shows those).
if [ -n "${GH_TOKEN:-}" ]; then
  basic=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')
  echo "::add-mask::$basic"
  export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="http.${GITHUB_SERVER_URL:-https://github.com}/.extraheader" \
    GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $basic"
fi
export GIT_AUTHOR_NAME='github-actions[bot]' GIT_AUTHOR_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

flags=()
[ -z "${D2_LAYOUT:-}" ] || flags+=(--layout "$D2_LAYOUT")
[ -z "${D2_PAD:-}" ] || flags+=(--pad "$D2_PAD")

# Renders one PR. Its caller carries on to the next PR when this fails.
render_one() {  # <number> <branch> <sha>
  local number=$1 branch=$2 sha=$3 mb file out changed=0
  git fetch --quiet origin "refs/heads/$branch"
  [ "$(git rev-parse FETCH_HEAD)" = "$sha" ] || { echo "PR #$number moved on; the next run takes it."; return 0; }
  git fetch --quiet origin "$BASE"
  mb=$(git merge-base "origin/$BASE" "$sha")
  git checkout --quiet --force --detach "$sha"
  # Files the PR changed (not deleted). A name starting with `_` is an include, not a picture of its own.
  while IFS= read -r -d '' file; do
    case "$(basename "$file")" in _*) continue ;; esac
    out="${file%.d2}.svg"
    d2 "${flags[@]}" "$file" "$out" > /dev/null 2>&1 || { echo "::warning::PR #$number: d2 could not render $file; left alone."; continue; }
    git add -- "$out"
  done < <(git diff --name-only --diff-filter=d -z "$mb" "$sha" -- '*.d2')
  git diff --cached --quiet && { echo "PR #$number: pictures are current."; return 0; }
  git commit --quiet -m "docs: re-render diagrams"
  git push --quiet origin "HEAD:refs/heads/$branch" || { echo "::warning::PR #$number: push refused (the branch moved?)."; return 0; }
  echo "PR #$number: pictures re-rendered."
}

prs=$(gh api --paginate "repos/$GH_REPO/pulls?state=open&base=$BASE&sort=created&direction=asc&per_page=100" --jq '
  .[] | select(.draft | not) | select(.head.repo.full_name == "'"$GH_REPO"'")
  | select([.labels[].name] | index("no-sync") | not) | [.number, .head.ref, .head.sha] | @tsv')
failed=0
if [ -n "$prs" ]; then
  while IFS=$'\t' read -r number branch sha; do
    sha=${sha%$'\r'}
    render_one "$number" "$branch" "$sha" < /dev/null || { echo "::warning::PR #$number: could not render."; failed=1; }
  done <<< "$prs"
fi
exit "$failed"
