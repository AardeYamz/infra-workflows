#!/usr/bin/env bash
# What diagram-lint and its mermaid-lint and d2-lint wrappers run: installs one linter's dependencies, then runs it.
# Usage: run.sh mermaid|d2, from the caller's checkout.
set -euo pipefail

case "${1:-}" in
  mermaid | d2) tool=$1 ;;
  *)
    echo "::error::The input tool must be mermaid or d2"
    exit 1
    ;;
esac
# The whole repository is downloaded with the action, so each linter (lint.mjs, package.json) sits beside this script.
dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/../$tool-lint" && pwd)

# The self-hosted runner image (infra-sites runner/Dockerfile) holds each linter's node_modules in
# /opt/lint-deps/<tool>-lint, installed the same way from main. It is used only when its package.json and lockfile are
# byte for byte this linter's, so the versions are exactly the lockfile's; otherwise (GitHub-hosted runners, or a
# lockfile the image does not have yet) npm ci. LINT_DEPS moves that directory, for the tests.
# --ignore-scripts: a compromised dependency must not run its install scripts in every caller's CI.
baked=${LINT_DEPS:-/opt/lint-deps}/$tool-lint
if [ -d "$baked/node_modules" ] && [ ! -e "$dir/node_modules" ] &&
  cmp -s "$baked/package.json" "$dir/package.json" &&
  cmp -s "$baked/package-lock.json" "$dir/package-lock.json"; then
  ln -s "$baked/node_modules" "$dir/node_modules"
  echo "Using the runner image's node_modules (same package.json and lockfile)."
else
  npm ci --ignore-scripts --no-audit --no-fund --prefix "$dir"
fi

# The linter lists the caller's files with `git ls-files`, so it runs in the caller's workspace (the current directory).
exec node "$dir/lint.mjs"
