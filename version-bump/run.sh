#!/usr/bin/env bash
# What every version-bump-<language> action runs: git's identity and credentials, then version.sh <mode>.
set -euo pipefail

# The push token goes to git through the environment, never its arguments (a process list shows those).
if [ -n "${GH_TOKEN:-}" ]; then
  basic=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')
  echo "::add-mask::$basic"
  export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="http.${GITHUB_SERVER_URL}/.extraheader" \
    GIT_CONFIG_VALUE_0="AUTHORIZATION: basic $basic"
fi
export GIT_AUTHOR_NAME='github-actions[bot]' GIT_AUTHOR_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME" GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
exec bash "$(dirname "$0")/version.sh" "$@"
