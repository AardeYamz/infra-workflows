#!/usr/bin/env bash
# Applies .github/repo-settings.json to this repo and every repo in AardeYamz/dev-repos repos.json
# (or to the repos given as arguments, as `name` or `owner/name`). Needs `gh` logged in with admin on them.
# Repo settings can't be set from workflow YAML, so run this by hand after changing the JSON or adding a consumer.
# It also turns on "Require actions to be pinned to a full-length commit SHA" (Settings > Actions > General), keeping each
# repo's allowed-actions choice: every `uses:` must be a SHA pin, so a later edit cannot slip in a moving tag.
# And it creates the `no-sync` label, which opts a PR out of the hourly merge from main (repos.py sync-prs).
set -euo pipefail
cd "$(dirname "$0")/.."
owner=AardeYamz

if [ $# -gt 0 ]; then
  repos=("$@")
else
  repos=()
  while read -r r; do repos+=("$r"); done < <(gh api -H 'Accept: application/vnd.github.raw' repos/AardeYamz/dev-repos/contents/repos.json | grep -oP '"repo": *"\K[^"]+')
fi

for r in "${repos[@]}"; do
  [[ $r == */* ]] || r="$owner/$r"
  if gh api -X PATCH "repos/$r" --input .github/repo-settings.json --silent \
    && allowed=$(gh api "repos/$r/actions/permissions" --jq .allowed_actions) \
    && gh api -X PUT "repos/$r/actions/permissions" -F enabled=true -f allowed_actions="$allowed" -F sha_pinning_required=true --silent \
    && gh label create no-sync -R "$r" --force --color cfd3d7 --description "Do not merge main into this PR automatically" > /dev/null; then
    echo "ok   $r"
  else
    echo "FAIL $r" >&2
    failed=1
  fi
done
exit "${failed:-0}"
