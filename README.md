# GitHub Actions Library (infra-workflows)

[![Self-test](https://github.com/AardeYamz/infra-workflows/actions/workflows/selftest.yml/badge.svg)](https://github.com/AardeYamz/infra-workflows/actions/workflows/selftest.yml)
[![codecov](https://codecov.io/gh/AardeYamz/infra-workflows/graph/badge.svg)](https://codecov.io/gh/AardeYamz/infra-workflows)
[![Release](https://img.shields.io/github/v/release/AardeYamz/infra-workflows?sort=semver&logo=github)](https://github.com/AardeYamz/infra-workflows/releases/latest)
[![Bump consumers](https://github.com/AardeYamz/infra-workflows/actions/workflows/bump-consumers.yml/badge.svg)](https://github.com/AardeYamz/infra-workflows/actions/workflows/bump-consumers.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/AardeYamz/infra-workflows/badge)](https://scorecard.dev/viewer/?uri=github.com/AardeYamz/infra-workflows)
[![zizmor](https://img.shields.io/badge/workflows-zizmor-6E40C9)](https://zizmor.sh/)
[![Mermaid](https://img.shields.io/badge/Mermaid-12.3-FF3670?logo=mermaid&logoColor=white)](https://mermaid.js.org/)
[![D2](https://img.shields.io/badge/D2.js-0.1-2A2A72)](https://d2lang.com/)
[![Node](https://img.shields.io/badge/Node-LTS-5FA04E?logo=nodedotjs&logoColor=white)](https://nodejs.org/)
[![Dependabot](https://img.shields.io/badge/dependencies-Dependabot-025E8C?logo=dependabot&logoColor=white)](https://github.com/dependabot)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Shared GitHub Actions for the AardeYamz repos: reusable workflows and the diagram linters they run. Each repo keeps a short caller workflow (its own triggers, concurrency and permissions) that `uses:` a template from here pinned by SHA, so CI logic and action bumps live in one place.

Public on purpose: a public repo can only use workflows from public repos. Keep it free of secrets, hostnames and anything repo-specific; those belong in the callers.

## How it works

```mermaid
flowchart LR
    subgraph here["AardeYamz/infra-workflows"]
        pr["PR"] -->|"Self-test passes"| merge["merge to main"]
        merge --> rel["release.yml: tag vX.Y.Z, release, move v1"]
        rel -->|"dispatch"| bump["bump-consumers.yml"]
        tpl["reusable workflows and linters"]
    end
    bump -->|"opens chore/workflows-bump PR"| callers["consumer repos"]
    callers -->|"uses: ...@sha"| tpl
```

The whole pipeline a consumer's change goes through, step by step with what each check guards against, is in [docs/pipeline.md](docs/pipeline.md) (D2 diagram).

1. A PR here runs [`selftest.yml`](.github/workflows/selftest.yml): the linters from source, their broken-diagram fixtures, and the templates at the PR's commit. A docs-only PR skips the linter tests.
2. Merging releases it: [`release.yml`](.github/workflows/release.yml) tags the next `vX.Y.Z` (patch by default, minor when the merge adds a new workflow file under `.github/workflows/`; label the PR `release:minor`, `release:major` or `release:skip`), creates a release and moves `v1`. Merges touching only Markdown, `LICENSE` or the ruleset release nothing. **Run workflow** on Release does it by hand.
3. It then dispatches [`bump-consumers.yml`](.github/workflows/bump-consumers.yml), which opens or updates a `chore/workflows-bump` PR in each consumer, repinning `uses: AardeYamz/infra-workflows/...@<sha> # vX.Y.Z`. Uses one-hour tokens of the AardeYamz automation GitHub App, one per consumer and limited to it, from the token broker (variable `BROKER_URL`). `infra-token-broker` is skipped; its Dependabot repins it. Only a tag whose commit is on `main` is bumped to. Consumers merge it like any other PR; a branch left behind a repo that requires up-to-date branches is updated and waited on again. A release older than the newest tag is refused, so an old run cannot move a consumer back (`allow-older` overrides it on a manual run).

## Repo layout

```
.github/
  workflows/        reusable templates (workflow_call) and this repo's own workflows
  rulesets/         default-branch ruleset (JSON, applied with gh api)
  (the repo list lives in AardeYamz/dev-repos: Bump consumers and apply-repo-settings.sh read it)
  repo-settings.json  repo settings every repo gets (applied by scripts/apply-repo-settings.sh)
  dependabot.yml    weekly action and npm bumps
  zizmor.yml        zizmor settings for this repo
mermaid-lint/       composite action: action.yml + lint.mjs, fixtures in test/
d2-lint/            same, for D2
prettier/           composite action: `prettier --check` with the version pinned here (ci.yml `prettier`)
iac-cli/            composite action: Terraform and OpenTofu, from the runner image or downloaded (terraform-*.yml)
tofu-env/           composite action: state encryption, mount and token checks, identity token (terraform-*.yml)
actionlint/         composite action: actionlint and shellcheck, pinned by SHA-256 (ci.yml, actionlint.yml)
zizmor/             composite action: zizmor, pinned by SHA-256; SARIF or annotations (ci.yml, zizmor.yml)
diagram-changes/    composite action: did a *.md or *.d2 file change? (ci.yml, diagram-lint.yml)
pin-only/           composite action: was this push a tested merge of version pins only? (ci.yml)
drift-issue/        composite action: the one issue about a plan's pending changes (terraform-drift.yml)
deploy-cloudflare/  composite action: preview-deploy.yml's Cloudflare deploy (installs infra-cf-worker when access-gated)
deploy-vercel/      same, for Vercel
preview-index/      composite action: preview-deploy.yml's page listing the open PRs' previews
theme-fetch/        theme.js: fetches and bumps a repo's pinned yl-theme files (one file, no dependencies)
playback-lib/       lib.mjs: browser test helpers shared by the yl-timeline and yl-trips playback suites (downloaded at a pinned commit)
version-bump/       the language-independent version rule: version.sh checks, bumps and tags (version-bump-broker.yml)
version-bump-cargo/ composite action: version-bump/ for Cargo.toml and Cargo.lock
version-bump-npm/   same, for package.json and package-lock.json
version-bump-python/ same, for pyproject.toml and uv.lock
d2-install/        composite action: installs the pinned d2 (checked by SHA-256) into $RUNNER_TEMP/d2/bin
d2-check/          composite action: fails when a committed .svg differs from a fresh render (ci.yml `d2-check`)
workflow-run-names/ composite action: fails when a workflow_run list names no workflow (ci.yml `workflow-lint`)
d2-render/         composite action: needs `d2-install` first; re-renders PRs' changed .d2 files to .svg and commits them (d2-render-broker.yml)
broker-token/       composite action: an App token from a token broker, else the fallback token
pr-sync/            composite action: repos.py sync-prs for the calling repo, with a given token
branch-limit/       composite action: counts branches against the limit, comments on the PR, fails (branch-limit*.yml)
test-run/           composite action: sets up Node and Python, then installs and runs a command (ci.yml, preview-*.yml)
retry-check/        composite action: waits with backoff and decides whether a failed run was lost with its runner (retry-*.yml)
scripts/            apply-repo-settings.sh, plus the local DevOps scripts (git/, github/, github-desktop/, shared common/)
SECURITY.md
```

## Reusable workflows

Every one also takes `runs-on` (default: the caller's `vars.RUNNER`, else `ubuntu-26.04`; `zap-baseline.yml` ignores `vars.RUNNER`). Each file's header has a sample caller. Grant every permission listed: a called job can't get more than its caller grants.

| Workflow | Inputs | Caller grants | What it does |
|---|---|---|---|
| [`ci.yml`](.github/workflows/ci.yml) | `require-pr` (`true`; private repos only), `diagrams`, `d2`, `d2-check`, `d2-layout`, `d2-pad`, `prettier` (`false`), `workflow-lint`, `zizmor`, `zizmor-advanced-security` (`true`; public repos only upload), `gitleaks` (`true`; `auto`: public repos only; `false`), `osv-scanner` (`true`), `sast` (`true`), `sast-languages`, `codeql`, `codeql-languages` (`javascript-typescript,actions`), `dependency-review`, `dependency-review-severity` (`moderate`), `test`, `install`, `node-version`, `python-version`, `node-cache`, `python-cache`, `cache-dependency-path` (opt-in dependency caching), `docs-only-paths`, `branch-limit` (`false`; needs `pull-requests: write`), `max-branches` (`40`), `require-private` (`false`), `sync-prs` (`false`; needs `id-token: write`), `broker-url`, `ci-owned-paths`, `required`, `tests`, `harden-runner` (`false`; public repos only), `timeout-minutes` (`15`; test job) | `contents: read`, `pull-requests: write`, `security-events: write`, `actions: read`, `id-token: write`, even with those checks off (GitHub checks at run start) | One entry point for CI: runs every check the caller turns on in one run, ending in `ci / gate`. See [ci.yml](#ciyml) |
| [`diagram-lint.yml`](.github/workflows/diagram-lint.yml) | `mermaid` (`true`), `d2` (`false`), `changed-only` (`true`) | `contents: read` | Runs `mermaid-lint` and/or `d2-lint`. On a PR or push that changes no `*.md` or `*.d2` file, the job passes without linting |
| [`zizmor.yml`](.github/workflows/zizmor.yml) | `advanced-security` (`true`) | `contents: read`, `security-events: write`, `actions: read` | Lints workflow files with zizmor and uploads SARIF from public repos; private repos (no code scanning on a personal plan) and `false` get annotations and a failing job instead |
| [`codeql.yml`](.github/workflows/codeql.yml) | `languages` (`javascript-typescript,actions`) | `contents: read`, `security-events: write`, `actions: read` | CodeQL analysis, one job per language at once, uploaded to code scanning (needs code scanning); check `Analyze (CodeQL)` passes once every language has |
| [`dependency-review.yml`](.github/workflows/dependency-review.yml) | `fail-on-severity` (`moderate`) | `contents: read` | Fails a PR that adds a vulnerable dependency (`pull_request` only) |
| [`actionlint.yml`](.github/workflows/actionlint.yml) | none | Lints the caller's workflow files with [actionlint](https://github.com/rhysd/actionlint) (syntax, expressions, action inputs, shellcheck on `run:` scripts) |
| [`terraform-lint.yml`](.github/workflows/terraform-lint.yml) | `directory`, versions | `contents: read` | fmt and validate under Terraform and, with the fallback's changes, OpenTofu |
| [`terraform-plan.yml`](.github/workflows/terraform-plan.yml) | `engine`, `directory`, `speculative-plan` | `contents: read`, `pull-requests: write`, `id-token: write` | A PR's plan as comments: OpenTofu's every time, and HCP's while it is up |
| [`terraform-apply.yml`](.github/workflows/terraform-apply.yml) | `engine`, `directory`, `plan-run-id` | `contents: read`, `actions: read`, `id-token: write` | Saves and later applies an OpenTofu plan |
| [`terraform-tag.yml`](.github/workflows/terraform-tag.yml) | `paths`, `directory` | `contents: write` | Tags the commit tf-* for HCP Terraform |
| [`terraform-drift.yml`](.github/workflows/terraform-drift.yml) | `engine`, `directory` | `contents: read`, `issues: write`, `id-token: write` | Drift issues: OpenTofu every time, and HCP while it is up |
| [`terraform-mirror.yml`](.github/workflows/terraform-mirror.yml) | `directory`, `state-directory` | `contents: read` | Copies HCP's state into the fallback's encrypted local state |
| [`terraform-failback.yml`](.github/workflows/terraform-failback.yml) | `confirm`, `directory`, `state-directory` | `contents: read` | Pushes the fallback's state back to HCP after a fallback apply |
| [`terraform-ci.yml`](.github/workflows/terraform-ci.yml) | `directory`, `state-directory`, `paths`, `broker-targets`, `speculative-plan` | `contents: write`, `pull-requests: write`, `actions: read`, `id-token: write` | All of a root's Terraform CI in one job: lint, engine, PR plan comment and release, HCP first with the OpenTofu fallback |
| [`terraform-drift-ci.yml`](.github/workflows/terraform-drift-ci.yml) | `directory`, `state-directory`, `broker-targets` | `contents: read`, `issues: write`, `id-token: write` | The daily drift check and state copy |
| [`terraform-manual.yml`](.github/workflows/terraform-manual.yml) | `action`, `plan-run-id`, `confirm`, `broker-targets` | `contents: read`, `actions: read`, `id-token: write` | The manual fallback apply and the failback to HCP |
| [`terraform-engine.yml`](.github/workflows/terraform-engine.yml) | `directory`, `state-directory`, `force` (secret `tf-api-token`) | `contents: read` | Outputs `engine`: `terraform` (HCP, the primary), or `tofu` when HCP answers 5xx or does not answer at all, when a fallback apply is not yet pushed back, or when forced. A 4xx (a bad or expired token, a wrong workspace, a rate limit) fails the run: HCP is up, so the fallback must not take over |
| [`trivy-images.yml`](.github/workflows/trivy-images.yml) | `images`, `image-files` (git pathspecs whose `image:` lines are scanned) | `contents: read`, `issues: write` | Scans container images with Trivy (pinned, checksum-checked; straight from the registry, no Docker) for fixable HIGH and CRITICAL vulnerabilities; writes the table to the step summary and opens or updates one issue while any CRITICAL remains, closing it when none. The caller owns the schedule |
| [`zap-baseline.yml`](.github/workflows/zap-baseline.yml) | `target` (required), `rules-file`, `minutes` (`2`), `runs-on` (`ubuntu-26.04`; needs Docker) | `contents: read`, `issues: write` | OWASP ZAP baseline (passive) scan of a live URL with the pinned ZAP image; keeps one issue per target with the report (missing security headers, cookie flags, mixed content) and uploads the full report as an artifact. The caller owns the schedule |
| [`retry-failed.yml`](.github/workflows/retry-failed.yml) | `max-attempts` (default 3), `delay-seconds`, `max-delay-seconds`, `only-infra` (default true), `rerun` (default true), `runs-on` (default `ubuntu-26.04`, GitHub-hosted, so a retry does not queue on the self-hosted pool it is retrying for) | Re-runs only the failed jobs of a run that ended in `failure` (by default only when a job was lost with its runner: shutdown signal, lost communication), up to `max-attempts` in all, with exponential backoff between attempts. The caller owns the `workflow_run` trigger and lists the workflows to retry. It never sees runs started with `GITHUB_TOKEN` (GitHub starts no `workflow_run` for them); infra-sites' `retry-lost-runs.yml` covers those hourly. Needs `actions: write` |
| [`retry-broker.yml`](.github/workflows/retry-broker.yml) | `broker-url`, `max-attempts` (3), `delay-seconds`, `max-delay-seconds`, `only-infra` (true), `check` (true), `runs-on` (`ubuntu-26.04`) | `actions: write`, `id-token: write` | The whole retry in one job: waits and decides as `retry-failed.yml` does (the shared [`retry-check`](retry-check/action.yml) action), then re-runs the failed jobs with a one-hour App token from a token broker ([`broker-token`](broker-token/action.yml)), or `GITHUB_TOKEN` when it gives none, so the re-run's end starts `workflow_run` workflows. The caller's retry workflow is this one job. `check: false` keeps the older shape, where a `retry-failed.yml` job with `rerun: false` decides first. Each caller also needs the repo variable `BROKER_URL` and its repo in the broker's policy |
| [`sync-prs-broker.yml`](.github/workflows/sync-prs-broker.yml) | `broker-url`, `ci-owned-paths` | `contents: read`, `id-token: write` | After a push to `main`, merges it into the caller's open, behind PRs at once, as the App, with a broker token (grant `sync`) and the [`pr-sync`](pr-sync/action.yml) action (`repos.py sync-prs` for that repo only). Without a broker token it does nothing and the 6-hourly sync covers it |
| [`sync-prs.yml`](.github/workflows/sync-prs.yml) | `base` (`main`), `ci-owned-paths`, `dispatch-workflows`, `dispatch-on-base` | `contents: write`, `pull-requests: write`, `actions: write` | **Deprecated, no callers; kept for later use.** infra-sites merges the default branch into PRs a few times a day instead (`repos.py sync-prs`). Merges the base into each open, behind, same-repo PR; comments on conflicts; skips Dependabot PRs and merges that would change `.github/workflows/**`; can re-run workflows on each updated branch or once on the base |
| [`vercel-deploy-budget.yml`](.github/workflows/vercel-deploy-budget.yml) | `team-id` (or secret `vercel-team-id`; one is required), `project-ids`, `limit` (100), `warn-at` (80), `fail-at` (100), `window-hours` (24); secret `vercel-token` | `contents: read` | Counts Vercel deployments in a rolling window against the plan's cap, with a summary of the busiest hours, projects and branches; warns at `warn-at`, fails at `fail-at`. The caller owns the schedule |
| [`bump-repos-broker.yml`](.github/workflows/bump-repos-broker.yml) | `repos`, `broker-url`, `grant`, `branch`, `title`, `body`, `cmd`, `paths`, `env` | `id-token: write` | Opens one PR per listed repo that runs a bump command there, with broker tokens, for private callers; the bump command runs in a job with no token or identity. No auto-merge |
| [`prune-versions-broker.yml`](.github/workflows/prune-versions-broker.yml) | `keep` (`3`), `dir`, `index`, `tags`, `pattern` (`^v[0-9]`), `consumers`, `broker-url`, `branch`, `dry-run`, `runs-on` | `contents: write`, `pull-requests: write`, `id-token: write` | Deletes old versions in a PR and/or as tags, with broker tokens (grants `theme-consumers`, `prune-pr`) |
| [`dependabot-auto-merge.yml`](.github/workflows/dependabot-auto-merge.yml) | `merge-method` (`squash`), `required-workflow`, `wait-for-preview` (`false`), `timeout-minutes` (`30`) | `contents: write`, `pull-requests: write` | Merges Dependabot's patch/minor and dev-only major PRs; comments on the PR that the jobs passed, merges, then updates the comment with what was updated, the commit tested and the run. Call it from CI on `pull_request` with `needs:` on the CI job. The older `required-workflow` polling mode holds a runner while it waits ([#10](https://github.com/AardeYamz/infra-workflows/issues/10)) |
| [`automerge-broker.yml`](.github/workflows/automerge-broker.yml) | `broker-url`, `merge-method` (`squash`), `fallback-dispatch`, `review-branches` (head branch prefixes left for review) | `contents: write`, `pull-requests: write`, `actions: write`, `id-token: write` | Called from a `workflow_run` (CI completed) caller: merges a safe, verified Dependabot PR whose head CI passed on, as the App with a broker token (grant `merge`), so the push to main starts CI and deploys by itself. Without a broker token it merges with `GITHUB_TOKEN` and dispatches `fallback-dispatch`. Replaces `dependabot-auto-merge` plus `dispatch-after-merge` |
| [`branch-limit.yml`](.github/workflows/branch-limit.yml) | `max-branches` (`40`), `comment` (`true`) | `contents: read`, `pull-requests: write` | A second job of the caller's CI workflow, so only it gets `pull-requests: write`. Required check on every PR (`branch-limit / Branch limit`): fails while the repo has more than `max-branches` branches, not counting the PR's own branch (it goes when the PR merges). With `comment`, comments as github-actions[bot] how many over, listing the branches whose PRs are merged or closed and the command to delete them. Deletes nothing |
| [`branch-limit-broker.yml`](.github/workflows/branch-limit-broker.yml) | `broker-url`, `max-branches` (`40`) | `contents: read`, `pull-requests: write`, `id-token: write` | Called from a `workflow_run` caller (Branch limit completed; skip cancelled runs): posts the same comment as the App with a broker token (grant `pr-comment`), Dependabot PRs included; GITHUB_TOKEN without one. Pair it with `branch-limit.yml` set to `comment: false`. Not needed when `branch-limit.yml` comments itself (the default) |
| [`version-bump-broker.yml`](.github/workflows/version-bump-broker.yml) | `broker-url`, `language` (required: `cargo`, `npm`, `python`), `manifest`, `lock`, `code-paths` (`^src/`) | `contents: write`, `pull-requests: read`, `id-token: write` | Called from a `workflow_run` caller: tags the default branch's new version `vX.Y.Z`, then commits the next minor version on each open PR that changes code or dependencies (Dependabot's included), merging the default branch into a stale one, as the App with a broker token (grant `version-bump`). Without a token it only tags. Pair it with the language's action ([`cargo`](version-bump-cargo/action.yml), [`npm`](version-bump-npm/action.yml), [`python`](version-bump-python/action.yml)) in `check` mode in the required CI job, which fails a PR whose bump is missing |
| [`d2-render-broker.yml`](.github/workflows/d2-render-broker.yml) | `broker-url`, `layout`, `pad` | `contents: read`, `pull-requests: read`, `id-token: write` | Called from a `workflow_run` caller on CI's `requested`: on each open PR that changes a `.d2` file, renders it with the pinned native d2 and commits the changed `.svg` beside it to the PR branch, as the App with a broker token (grant `d2-render`). A name starting with `_` is an include and gets no picture. Without a token it renders nothing |
| [`dispatch-after-merge.yml`](.github/workflows/dispatch-after-merge.yml) | `workflows` (required) | `contents: read`, `actions: write` | Runs workflows on the default branch with `workflow_dispatch`, for a deploy after an auto-merge (which starts no `push` runs). The caller job `needs:` the auto-merge job and checks its `merged` output |
| [`preview-build.yml`](.github/workflows/preview-build.yml) | `build`, `output`, `deploy-workflow`, `dispatch` (default true), `install`, `node-version`, `python-version`, `timeout-minutes` (`15`), `retention-days` (default 3), `harden-runner` (`false`; public repos only) | Builds each open same-repo PR once per commit into an artifact `pr-<n>-<sha>` (no secrets), then dispatches the caller's deploy. A push builds one PR, not every open PR. Dependabot PRs are built by their own run (the caller's `permissions:` block gives it a write token) |
| [`preview-dispatch-broker.yml`](.github/workflows/preview-dispatch-broker.yml) | `deploy-workflow`, `broker-url` | `contents: read`, `actions: write`, `id-token: write` | Starts the deploy for `preview-build.yml` with `dispatch: false` (output `ready`), with a broker token as above. Live on v3.yannislam.org; the other preview and retry callers are moving to it ([infra-token-broker#1](https://github.com/AardeYamz/infra-token-broker/issues/1)). Each caller also needs the repo variable `BROKER_URL` and its repo in the broker's policy |
| [`preview-deploy.yml`](.github/workflows/preview-deploy.yml) | `build-workflow` or `pr-data-paths` (builds each PR's data with `main`'s code in the deploy job, storing no artifacts; the build sees `PREVIEW_PR`), `provider` (`cloudflare`, `vercel`) or `deploy-command`, `access-gated`, `keep-routes`, `vercel-org-id`, `vercel-project-id`, `preview-url`, `pr-path`, `main-build`, `main-output`, `main-dest`, `index-path`, `index-title`, `index-pr-path`, `stage-command`, `deploy-env`, `install`, `node-version`, `python-version`, `timeout-minutes` (`15`) | Stages the newest build of every open PR (plus the default branch, optionally, built in a separate job without secrets), deploys with `deploy-token` / `deploy-account-id` secrets through [`deploy-cloudflare`](deploy-cloudflare/action.yml) (with `access-gated`, it first installs the Access-gated Worker package from [infra-cf-worker](https://github.com/AardeYamz/infra-cf-worker), so the caller's Worker imports `@aardeyamz/infra-cf-worker`), [`deploy-vercel`](deploy-vercel/action.yml) or the caller's command, with `index-path`, writes a page listing them ([`preview-index`](preview-index/action.yml)), and comments each PR's preview link. Single-lane: a burst of builds ends in one or two deploys |

```yaml
jobs:
  diagrams:
    uses: AardeYamz/infra-workflows/.github/workflows/diagram-lint.yml@<sha> # v1.0.1
    with:
      d2: true
```

### ci.yml

One entry point for CI. The caller turns checks on with inputs; [docs/pipeline.md](docs/pipeline.md) says what each one guards against.

- **Lint** (`ci / lint`): the diagram and workflow linters, as steps of one job. `d2-check` also fails on a stale `.svg`; `prettier` fails on unformatted files (the repo's `.prettierrc` and `.prettierignore` apply).
- **Scans** (`ci / scan`): each PR fails only on what it adds, except gitleaks, which fails on any finding.
  - gitleaks reads the run's new commits (pinned, checksum-checked binary; values redacted; the repo's `.gitleaks.toml` and `.gitleaksignore` apply).
  - osv-scanner checks dependencies in every ecosystem osv.dev knows; known vulnerabilities are reported.
  - sast runs Opengrep with the vulnerability-grade rules of semgrep/semgrep-rules; only ERROR findings fail.
- **Test** (`test`, or `tests` for a matrix): a docs-only PR skips it, so required checks still report.
- **Branch limit** (`ci / branch-limit`): fails a PR while the repo is over `max-branches` (the nested `branch-limit.yml`; only that job can comment).
- **Pull request required** (`ci / reviewed`, private repos, `require-pr`): a push to the default branch fails when a commit in it has no merged PR (bot commits aside). It stands in for branch protection, which the free plan lacks on private repos; public repos use a ruleset.
- **Private repo** (`require-private`): `ci / gate` fails unless the repo is private.
- **Sync PRs** (`sync-prs`): on a push to the default branch, merges it into open PRs through the token broker (the nested `sync-prs-broker.yml`; no `needs:`, not gated).
- **Gate** (`ci / gate`): fails unless every required job succeeded, so a repo can require just this check. `required` narrows which jobs it waits for (default: every enabled one); [allowed skips](docs/pipeline.md#the-gate).

A pins-only merge that already passed on its PR is not checked again on the default branch.

## Opt-ins and secrets for public repos

- **`harden-runner: true`** (`ci.yml`, `preview-build.yml`) records the outbound connections of the jobs that install and
  run code, with [step-security/harden-runner](https://github.com/step-security/harden-runner) in audit mode. It is ignored
  in a private repo. In `ci.yml` the test jobs are then `ci / test-hardened` and `ci / tests-hardened (<name>)`, so require
  `ci / gate`.
- **`CODECOV_TOKEN`** is per repo: each repo that uploads coverage to Codecov needs its own secret, set from the repo's
  upload token with `gh secret set CODECOV_TOKEN -R <owner>/<repo>` (paste at the prompt). No workflow here uploads
  coverage; the repo's own job does. Without the secret the upload is tokenless.
- **Scorecard** cannot publish from a reusable workflow: copy [`scorecard.yml`](.github/workflows/scorecard.yml).

## Workflows this repo runs itself

| Workflow | Runs on | What it does |
|---|---|---|
| [`selftest.yml`](.github/workflows/selftest.yml) | PR, push to `main`, manual | Linters from source and their fixtures, then `diagram-lint`, `zizmor`, `codeql` and `dependency-review` called locally (`./`); these are the required checks |
| [`release.yml`](.github/workflows/release.yml) | Push to `main`, manual | Tags and releases the next version, moves `v1`, dispatches Bump consumers |
| [`bump-consumers.yml`](.github/workflows/bump-consumers.yml) | Dispatched by Release, manual | Repin PR in each consumer repo; live table in the issue "Bump consumers status" in the private dev-repos |
| [`sync-clock.yml`](.github/workflows/sync-clock.yml) | Starts its own next run; schedule as a restart; manual | Every hour starts infra-sites' retry of lost runs, and about every 6 hours its PR sync, with an App token, then waits in the `hourly` environment (a wait timer, no runner) |
| [`scorecard.yml`](.github/workflows/scorecard.yml) | Weekly, push to `main`, branch protection changes, manual | OpenSSF Scorecard (repo-only; Scorecard won't publish from a reusable workflow) |

The [`release-tags` ruleset](.github/rulesets/release-tags.json) stops a `vX.Y.Z` tag being moved or deleted. The [default-branch ruleset](.github/rulesets/default-branch-protection.json) blocks deletion and force-push on `main`, requires PRs with resolved threads, the Self-test checks and a code scanning gate; admins bypass through a PR only. Apply it with `gh api repos/AardeYamz/infra-workflows/rulesets --method POST --input .github/rulesets/default-branch-protection.json` (`/rulesets/<id> --method PUT` to update). Secret scanning and push protection are on.

## Pinned tool versions

Besides actions (pinned by SHA in each `uses:`). Change the version in the file named, and this table with it. The self-hosted runner image (`runner/Dockerfile` in infra-sites) ships most of them at the same versions, so jobs there download nothing: bump it too.

| Tool | Version | Pinned in |
|---|---|---|
| gitleaks | `8.30.1` | [`ci.yml`](.github/workflows/ci.yml) |
| Opengrep | `2.2.0` | [`ci.yml`](.github/workflows/ci.yml) |
| semgrep-rules | `a5ad1714f00c` | [`ci.yml`](.github/workflows/ci.yml) |
| osv-scanner | `2.7.1` | [`ci.yml`](.github/workflows/ci.yml) |
| actionlint | `1.7.12` | [`actionlint`](actionlint/action.yml) |
| shellcheck | `0.12.0` | [`actionlint`](actionlint/action.yml) |
| zizmor | `1.33.1` | [`zizmor`](zizmor/action.yml) |
| Trivy | `0.77.0` | [`trivy-images.yml`](.github/workflows/trivy-images.yml) |
| ZAP (image digest) | `d0fa70b1d435` | [`zap-baseline.yml`](.github/workflows/zap-baseline.yml) |
| d2 | `0.11.0` | [`d2-install`](d2-install/action.yml) |
| `@terrastruct/d2` | `^0.3.0` | [`d2-lint`](d2-lint/package.json) |
| Prettier | `3.10.3` | [`prettier`](prettier/package.json) |
| mermaid | `^12.4.1` | [`mermaid-lint`](mermaid-lint/package.json) |
| jsdom | `^31.3.0` | [`mermaid-lint`](mermaid-lint/package.json) |
| Wrangler | `4.169.1` | [`deploy-cloudflare`](deploy-cloudflare/action.yml) |
| Vercel CLI | `68.0.0` | [`deploy-vercel`](deploy-vercel/action.yml) |
| Terraform (default) | `1.17.3` | [`terraform-*.yml`](.github/workflows) (`terraform-version` inputs) |
| OpenTofu (default) | `1.13.12` | [`terraform-*.yml`](.github/workflows) (`tofu-version` inputs) |

## Testing workflows locally

`act -l` over the whole repo stops with `Unknown Property queue`: act does not know `concurrency: queue`, which `release.yml` and some `terraform-*.yml` files need ([nektos/act#6096](https://github.com/nektos/act/pull/6096), still open as of act 0.2.99). Until it does, list and run one file at a time:

```bash
for f in .github/workflows/*.yml; do grep -q 'queue: max' "$f" || act -l -W "$f"; done
```

act cannot parse the files it skips; `actionlint` covers them.

## Diagram linters

Also usable directly: `uses: AardeYamz/infra-workflows/mermaid-lint@<sha>` (or `d2-lint`), after `actions/checkout`. `mermaid-lint` parses every mermaid block in tracked `*.md` files (jsdom supplies the DOM); `d2-lint` compiles every tracked `*.d2` file and d2 block with D2.js, the WASM build of d2, layout included, with `@import`s between tracked files resolved. Each prints `file:line: message`, adds `::error` annotations and exits 1 on any failure. Locally, from the repo you edited, with this one cloned next to it:

```
npm ci --prefix ../infra-workflows/mermaid-lint && node ../infra-workflows/mermaid-lint/lint.mjs
npm ci --prefix ../infra-workflows/d2-lint && node ../infra-workflows/d2-lint/lint.mjs
```

## Consumers

23 repos call this one (every active repo in dev-repos' `repos.json` except this one), each from its own caller workflows, pinned by SHA. Every one calls `ci` and `branch-limit`; the table lists the rest, read from each repo's `main` branch. Per-repo build and key details: `docs/gitops.md` in the private dev-repos. Adding one: add its caller, then add it to repos.json in the private [dev-repos](https://github.com/AardeYamz/dev-repos) (the one repo list, also read by infra-sites) and to the GitHub App's installation, then run **Bump consumers** by hand (editing the list releases nothing, so nothing else gets a PR).

| Repo | Calls (besides `ci` and `branch-limit`, which every one calls) |
|---|---|
| [yl-37-bestick-rd](https://github.com/AardeYamz/yl-37-bestick-rd) | automerge-broker, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker |
| [dev-claude](https://github.com/AardeYamz/dev-claude) | – |
| [oneplus-dodge-updater](https://github.com/AardeYamz/oneplus-dodge-updater) | dependabot-auto-merge, retry-broker, sync-prs-broker, version-bump-broker |
| [scripts-organize](https://github.com/AardeYamz/scripts-organize) | dependabot-auto-merge, retry-failed |
| [infra-dns](https://github.com/AardeYamz/infra-dns) | dependabot-auto-merge, retry-failed, terraform-ci, terraform-drift-ci, terraform-manual |
| [infra-dns-access](https://github.com/AardeYamz/infra-dns-access) | dependabot-auto-merge, retry-failed, terraform-ci, terraform-drift-ci, terraform-manual |
| [infra-sites](https://github.com/AardeYamz/infra-sites) | dependabot-auto-merge, retry-broker, sync-prs-broker, vercel-deploy-budget |
| [scripts-finance](https://github.com/AardeYamz/scripts-finance) | dependabot-auto-merge, retry-failed |
| [yl-messages](https://github.com/AardeYamz/yl-messages) | dependabot-auto-merge, retry-failed |
| [dev-repos](https://github.com/AardeYamz/dev-repos) | dependabot-auto-merge, retry-failed |
| [infra-home-server](https://github.com/AardeYamz/infra-home-server) | dependabot-auto-merge, retry-failed, trivy-images |
| [infra-tailnet](https://github.com/AardeYamz/infra-tailnet) | dependabot-auto-merge, retry-failed, terraform-ci, terraform-drift-ci, terraform-manual |
| [yl-timeline](https://github.com/AardeYamz/yl-timeline) | automerge-broker, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker |
| [yl-trips](https://github.com/AardeYamz/yl-trips) | automerge-broker, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker |
| [net-unifi](https://github.com/AardeYamz/net-unifi) | – |
| [net-archer-c9](https://github.com/AardeYamz/net-archer-c9) | – |
| [v3.yannislam.org](https://github.com/AardeYamz/v3.yannislam.org) | dependabot-auto-merge, preview-build, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker, zap-baseline |
| [yl-theme](https://github.com/AardeYamz/yl-theme) | bump-repos-broker, dependabot-auto-merge, prune-versions-broker, retry-broker, sync-prs-broker |
| [infra-cf-worker](https://github.com/AardeYamz/infra-cf-worker) | dependabot-auto-merge |
| [infra-token-broker](https://github.com/AardeYamz/infra-token-broker) | – |
| [yl-resume](https://github.com/AardeYamz/yl-resume) | – |
| [lam-yan-lik](https://github.com/AardeYamz/lam-yan-lik) | automerge-broker, preview-build, preview-deploy, preview-dispatch-broker, retry-broker, zap-baseline |
| [scripts-cbcogb](https://github.com/AardeYamz/scripts-cbcogb) | dependabot-auto-merge, retry-failed |

Repo settings that workflow YAML can't set (currently "Always suggest updating pull request branches", the `no-sync` label, and on public repos approval for every external contributor's fork-PR workflow runs) live in [`.github/repo-settings.json`](.github/repo-settings.json). Run `scripts/apply-repo-settings.sh` after changing it or adding a consumer; it patches this repo and every repo in dev-repos `repos.json` with your own `gh` login (admin needed), or just the repos you pass as arguments.

When a linter changes, bump the SHA `diagram-lint.yml` pins it to in a follow-up PR, so the next release carries it.

## Local DevOps scripts

Run by hand on a workstation (moved here from scripts-organize); infra-sites also runs `worktrees.py prune` and `repos.py` across the personal repos from its own workflows. Dry runs unless `--apply`, and `--repo` takes one or more names (comma separated or repeated) to limit any of them.

| Script | What it does |
|---|---|
| `scripts/git/worktrees.py sync` | Fetches every repo under `~/GitHub`, fast-forwards each main checkout to `origin/<default>` and merges `origin/<default>` into each clean worktree in `~/GitHub/.worktrees`. Skips dirty trees, detached HEADs and merged branches; a conflicting merge is aborted and reported. Never pushes. |
| `scripts/git/worktrees.py prune` | Removes worktrees and local branches whose tip is merged into `origin/<default>` or is the head of a merged PR (squash merges count; needs `gh`). Keeps anything dirty, detached or unmerged and says why. `--remote` also deletes merged branches on origin. |
| `scripts/git/rename_clone.py OLD_FOLDER NEW_NAME` | Renames one clone on this machine: the folder, the `origin` URL, `git worktree repair`, its Claude Code project folders in `~/.claude/projects`, and the paths in `~/GitHub/*.code-workspace`; lists what is left by hand. Takes one folder (no `--repo`) and never touches GitHub. |
| `scripts/git/rename_check.py OLD_NAME...` | Lists what still names a renamed repo (`AardeYamz/<old>`, `../<old>`, `GitHub/<old>`, `vendor/<old>`) on every checkout's default branch, the workspace files and `~/.claude/CLAUDE.md`, code apart from docs. Read only; exits 1 if code has a hit. |
| `scripts/github/repos.py builds` | Starts the build workflows (those with a `pull_request` trigger, or the ones named with `--workflow`) on each repo's default branch, and with `--prs` on every open same-repo PR branch. Dispatches a workflow that has `workflow_dispatch`, else re-runs its latest run on that branch. Only repos you own (`--owner`, default your `gh` login). |
| `scripts/github/repos.py sync-prs` | Merges `origin/<default>` (main or master) into every open PR branch that is behind and pushes it, in a throwaway worktree. Paths listed as `ci-owned-paths` in dev-repos `repos.json` (`--list`), or in the repo's own `sync-prs.yml`, take the default branch's copy. A PR labelled `no-sync` is skipped. `--comment` comments on each conflicting PR, once per branch head. infra-sites' `bulk-repos.yml` runs it, started about every 6 hours by `sync-clock.yml`. Conflicting PRs are reported and left alone (the dry run finds them too); fork and Dependabot PRs are skipped. |
| `scripts/github/repos.py open-prs` | For every branch on origin that has never had a PR (open, closed or merged), merges `origin/<default>` in as `sync-prs` does, pushes, and opens a draft PR (`--ready` for a ready one). Skips `gh-pages`, `dependabot/` and branches with no common history or nothing the default branch lacks; a branch that conflicts, or whose changes are already on the default branch, is reported and left alone. |
| `scripts/github/repos.py archive` | Archives repos on GitHub (read-only, undo with `gh repo unarchive`) picked by `--older-than DAYS` (last commit on the default branch; branches with newer commits are listed), `--match REGEX` and/or `--repo`; at least one is required. `--exclude` protects repos, and one with open issues or PRs is skipped unless `--include-open`. Needs no local checkout. |
| `scripts/github/projects.py archive-closed` | Archives every Projects board item whose issue is closed (by issue state, not the Status column, so an open issue marked Done stays). Dry run unless `--apply`; `--owner`, `--project 2,5`, `--include-prs` for closed and merged PRs. Needs `gh` with the `project` scope. Archived items are restorable from the board's Archive view. |
| `scripts/github-desktop/relocate.mjs` | After moving folders, rewrites the repo paths GitHub Desktop (Windows, Node 22+) stores, `github-desktop --from OLD --to NEW [--clone-dir DIR]`, or `claude-sessions` for Claude Code session paths. See its [SKILL.md](scripts/github-desktop/SKILL.md). |
| `scripts/apply-repo-settings.sh` | Applies [`.github/repo-settings.json`](.github/repo-settings.json) to this repo and every consumer; see [Consumers](#consumers). |
