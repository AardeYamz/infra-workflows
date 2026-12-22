#!/usr/bin/env bash
# Applies .github/repo-settings.json to this repo and every repo in AardeYamz/dev-repos repos.json
# (or to the repos given as arguments, as `name` or `owner/name`). Needs `gh` logged in with admin on them.
# Repo settings can't be set from workflow YAML, so run this by hand after changing the JSON or adding a consumer.
# It also turns on "Require actions to be pinned to a full-length commit SHA" (Settings > Actions > General), keeping each
# repo's allowed-actions choice: every `uses:` must be a SHA pin, so a later edit cannot slip in a moving tag.
# And it creates the `no-sync` label, which opts a PR out of the hourly merge from main (repos.py sync-prs).
# On a public repo it also asks for approval before every external contributor's fork-PR workflow runs (not only the
# first-time ones), so a later fork PR cannot run CI without a review.
set -euo pipefail
cd "$(dirname "$0")/.."
owner=AardeYamz

# Public repos only: approval for all external contributors' fork-PR runs. Private repos are left alone.
fork_pr_approval() {
  local r=$1 vis
  vis=$(gh api "repos/$r" --jq .visibility) || return 1
  [ "$vis" = public ] || return 0
  gh api -X PUT "repos/$r/actions/permissions/fork-pr-contributor-approval" -f approval_policy=all_external_contributors --silent
}

if [ $# -gt 0 ]; then
  repos=("$@")
else
  # Fail loudly: an unreadable list used to leave the loop empty and the run green, with nothing applied.
  list=$(gh api -H 'Accept: application/vnd.github.raw' repos/AardeYamz/dev-repos/contents/repos.json --jq '.[].repo') ||
    { echo "cannot read repos.json from dev-repos" >&2; exit 1; }
  [ -n "$list" ] || { echo "repos.json lists no repos" >&2; exit 1; }
  repos=()
  while read -r r; do if [ -n "$r" ]; then repos+=("$r"); fi; done <<< "$list"
fi

for r in "${repos[@]}"; do
  [[ $r =~ ^[A-Za-z0-9_.-]+(/[A-Za-z0-9_.-]+)?$ ]] || { echo "FAIL $r: not a repo name" >&2; failed=1; continue; }
  [[ $r == */* ]] || r="$owner/$r"
  if gh api -X PATCH "repos/$r" --input .github/repo-settings.json --silent \
    && allowed=$(gh api "repos/$r/actions/permissions" --jq .allowed_actions) \
    && gh api -X PUT "repos/$r/actions/permissions" -F enabled=true -f allowed_actions="$allowed" -F sha_pinning_required=true --silent \
    && gh label create no-sync -R "$r" --force --color cfd3d7 --description "Do not merge main into this PR automatically" > /dev/null \
    && fork_pr_approval "$r"; then
    echo "ok   $r"
  else
    echo "FAIL $r" >&2
    failed=1
  fi
done
exit "${failed:-0}"
