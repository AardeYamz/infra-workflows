# Workflow audit: security, performance and code quality (December 2026)

An audit of the reusable workflows, composite actions and inline scripts in `.github/workflows/`, `deploy-cloudflare/`,
`deploy-vercel/`, `mermaid-lint/` and `d2-lint/`. Each finding below is written as an issue: what it is, where, why it
matters, and what was done about it. Findings marked **fixed** are in the accompanying pull request; findings marked
**proposed** are left for a follow-up because they need a design change or a decision, and findings marked **accepted**
are recorded so nobody has to re-litigate them.

## How this was reviewed

| Check | Result |
|---|---|
| `actionlint` 1.7.12 (with shellcheck) | clean |
| `zizmor` 1.33.1, default persona | clean (46 findings suppressed by confidence) |
| `zizmor` 1.33.1, `--persona=auditor` | 1 `excessive-permissions`, 2 `secrets-outside-env`, 3 `concurrency-limits`, 16 `undocumented-permissions`, 22 `anonymous-definition`, 2 `superfluous-actions` |
| `python3 -m unittest discover -s tests` | passing, after the change below to `tests/test_workflows.py` |
| Manual review | token handling, `eval` sites, artifact trust, `gh api` pagination, job permissions, concurrency, API call counts |

The templated workflows are unusually disciplined: every third-party action is pinned to a full commit, every checkout
sets `persist-credentials: false`, secrets are passed through `env` rather than `with`, PR builds run without a deploy
token, and package-manager caching is disabled wherever PR code runs. The linters are clean at their configured
strictness, so most of what follows is about *logic* rather than *lint*.

Severity is my judgement of impact in the context this repo is used in (public templates that other repos pin by SHA):

- **High** — silently drops work or produces a wrong published result.
- **Medium** — a secret or a privileged action is exposed in a way one bad input or one attacker-reachable path can use.
- **Low** — a latent foot-gun, a wasted runner minute, or a maintainability trap.

## Summary

| ID | Severity | Area | Finding | Status |
|---|---|---|---|---|
| AUD-01 | High | Correctness | `gh pr list` caps at 30 results in the preview pipeline | **Fixed** |
| AUD-02 | Medium | Reliability | `release.yml` concurrency drops a pending release run | **Fixed** |
| AUD-03 | Medium | Security | `release.yml` can release a non-default branch via `workflow_dispatch` | **Fixed** |
| AUD-04 | Medium | Security | Vercel deploy token passed on the command line | **Fixed** |
| AUD-05 | Low | Security | `preview-deploy.yml` accepts a PR-named artifact from any workflow event | **Not fixable here** |
| AUD-06 | Low | Correctness | `prune-versions.yml` deletes folders during a dry run | **Fixed** |
| AUD-07 | Medium | Performance | `diagram-lint.yml` starts two runners for one check | **Fixed** |
| AUD-08 | Low | Code quality | Duplicated lint steps kept in sync by comment | Partly fixed |
| AUD-09 | Low | Security | `scorecard.yml` grants `read-all` at the workflow level | **Fixed** |
| AUD-10 | Medium | Performance | `preview-deploy.yml` lists every artifact in the repo | Proposed |
| AUD-11 | Low | Performance | `bump-consumers.yml` repeats `git ls-remote` per consumer repo | Proposed |
| AUD-12 | Low | Correctness | `prune-versions.yml` caps a consumer's open PR scan at 200 | Proposed |
| AUD-13 | Low | Portability | `prune-versions.yml` needs GNU `find -printf` | Proposed |
| AUD-14 | Low | Security | App private key used without a GitHub environment | Accepted |
| AUD-15 | Low | Security | `ci.yml` always grants `security-events: write` to `lint` | Accepted |
| AUD-16 | Info | Security | `eval` of caller-supplied commands | Accepted |
| AUD-17 | Low | Code quality | Anonymous job definitions and undocumented permissions | Accepted |

---

## AUD-01 — `gh pr list` silently caps at 30 results in the preview pipeline (High, fixed)

**Where** `.github/workflows/preview-build.yml` (`list` job) and `.github/workflows/preview-deploy.yml`
(`Pick a build for each open PR`).

**What** Both calls omitted `--limit`, and `gh pr list` returns **30** results by default:

```yaml
-  gh pr list --state open --json number,headRefOid,isCrossRepository
+  gh pr list --state open --limit 1000 --json number,headRefOid,isCrossRepository
```

`sync-prs.yml` already passes `--limit 1000` and `prune-versions.yml` passes `--limit 200`, so the two in the preview path
were the outliers rather than a deliberate cap.

**Why it matters** Past 30 open PRs, the extra PRs are invisible to both workflows: `preview-build.yml` never builds them,
and `preview-deploy.yml` neither stages them nor comments their preview link. Nothing fails and nothing warns — the preview
just never appears, and a repo would only find out by counting. Because the preview site is rebuilt from the PR list on
every deploy, the effect also silently *removes* the preview of a PR that had one before it slipped past the cap.

**Fix** `--limit 1000` in both places, with a comment naming gh's default so the next reader does not remove it.

## AUD-02 — `release.yml` concurrency drops a pending release run (Medium, fixed)

**Where** `.github/workflows/release.yml`, workflow-level `concurrency`.

**What** The workflow serialises releases so two merges cannot pick the same version:

```yaml
concurrency:
  group: release
  cancel-in-progress: false
```

`cancel-in-progress: false` only protects the *running* run. A concurrency group holds one pending run by default, and
per GitHub's documentation "any existing pending job or workflow in the same concurrency group, if it exists, will be
canceled and the new queued job or workflow will take its place". So with A running, B pending and C arriving, B is
cancelled — even though `cancel-in-progress` is false.

**Why it matters** B's merge is never released. Worse, the labels that decide the bump are read from *that merge's* PR, so
a `release:major` merge immediately followed by another merge loses the major bump: the surviving run bumps from the last
tag using the newer PR's labels. Since consumers are repinned per release, that is a wrong published version, not just a
missing notification.

**Fix** `queue: max` (available since May 2026) on the same group, so up to 100 runs wait in order instead of one
displacing the other. `cancel-in-progress: false` stays, and the comment now explains why both lines are needed.

## AUD-03 — `release.yml` can release a non-default branch (Medium, fixed)

**Where** `.github/workflows/release.yml`, `release` job.

**What** The workflow is triggered by `push` to `main` and by `workflow_dispatch`. A dispatch run uses the ref it was
dispatched from — any branch. The job then tags `github.sha` and creates a GitHub release for it. Nothing checked the ref,
while the sibling `terraform-release.yml` does check it:

```yaml
if: >-
  (github.event_name == 'push' || github.event_name == 'workflow_dispatch') &&
  github.ref == format('refs/heads/{0}', github.event.repository.default_branch)
```

**Why it matters** Anyone who can run a workflow (write access) could cut a `vX.Y.Z` tag and a release, and move the
floating `v1` tag, to a commit that is not on `main` — for example an unmerged or even unreviewed branch, possibly pushed
from a fork-less collaborator account. `v1` is what downstream repos are told to pin to, so a bad `v1` reaches consumers.
`bump-consumers.yml` refuses to propagate such a tag (`git merge-base --is-ancestor`), which limits the blast radius to
this repo's own release history — but the tag and release still exist and `v1` still moved.

**Fix** The same guard `terraform-release.yml` uses, on the `release` job.

## AUD-04 — Vercel deploy token passed on the command line (Medium, fixed)

**Where** `deploy-vercel/action.yml`.

**What**

```yaml
-  npx --yes "vercel@$VERCEL_CLI_VERSION" deploy site --prod --yes --token "$VERCEL_TOKEN_INPUT"
+  npx --yes "vercel@$VERCEL_CLI_VERSION" deploy site --prod --yes
```

with `VERCEL_TOKEN` now set in the step's `env:` block, which the CLI reads.

**Why it matters** `--token` puts a live deploy credential in the process argument list for the duration of the deploy,
where any other process on the runner can read it (`/proc/<pid>/cmdline`), and where a CLI that echoes its invocation
writes it into a log. The Cloudflare action in this repo already avoids exactly this (`CLOUDFLARE_API_TOKEN` through the
environment), so the Vercel action was the inconsistent one. Every call site uses the token to publish a public preview
site, so scope-limited though it is, it is worth not spilling.

**Fix** The env var, plus a test that fails if `--token` comes back: `tests/test_workflows.py` now records `VERCEL_TOKEN`
in its stand-in `npx` and asserts the arguments carry no token.

## AUD-05 — `preview-deploy.yml` accepts a PR-named artifact from any workflow event (Low, not fixable here)

**Where** `.github/workflows/preview-deploy.yml`, the artifact query.

**What** The filter requires a same-repo run whose `head_sha` matches the name embedded in the artifact, but not the event
that produced it. A `push` or `workflow_dispatch` run uploading `pr-<n>-<sha>` would be deployed as PR #n's preview.

**Why it is not fixed** The artifacts API's `workflow_run` object carries only `id`, `repository_id`,
`head_repository_id`, `head_branch` and `head_sha`: there is no `event` to select on (a `select(.workflow_run.event ==
"pull_request")` drops every artifact and so every preview). Closing the gap needs a second call per run
(`actions/runs/<id>`), which is not worth it: pushing such a branch already requires write access.

## AUD-06 — `prune-versions.yml` deletes folders during a dry run (Low, fixed)

**Where** `.github/workflows/prune-versions.yml`, `Remove old folders`.

**What** `dry-run` was honoured by the token minting, the PR step and the tag deletion, but not by the folder removal,
which ran `rm -rf` regardless. Nothing is pushed in a dry run, so the checkout's deletions were discarded — the observable
behaviour happened to match the docs by luck rather than by design.

**Why it matters** It is a live foot-gun: the step is the only mutating step without a guard, and the moment anything after
it pushes or uploads (an artifact, a cache, a second commit), a dry run starts deleting versions for real. It also makes
the step summary report `gone=` from a state that was never intended.

**Fix** The removal and the index rewrite now both check `DRY != true`; the dry run still reports the folders it would
remove.

## AUD-07 — `diagram-lint.yml` starts two runners for one check (Medium, fixed)

**Where** `.github/workflows/diagram-lint.yml`.

**What** `mermaid` and `d2` were separate jobs. Each ran the *same* 20-line "Did a diagram file change?" step (with its own
`compare` API call), its own `actions/checkout`, and its own copy of the composite action — which each installs Node and
runs `npm ci` — for a single logical check on one repository.

**Why it matters** On the self-hosted runner most callers use (`vars.RUNNER`, one runner), the two jobs serialise anyway, so
the split bought no wall-clock time and cost a second checkout, a second dependency install and a second API call. It also
contradicts `ci.yml`, which deliberately merges diagram, actionlint and zizmor into one `lint` job with the comment "each
job costs a runner restart, and most repos have one runner".

**Fix** One `lint` job with both linters as steps, gated by their inputs. The change-detection step exists once. `with:` inputs
are unchanged, but the check names change: `<caller job> / mermaid` and `<caller job> / d2` become `<caller job> / lint`.
A repo that requires the old names (this one's `default-branch-protection.json`, updated here; the live ruleset must be
changed when this merges, and so must any other repo's) would block every PR until it is updated.

## AUD-08 — Duplicated lint steps kept in sync by comment (Low, partly fixed)

**Where** `.github/workflows/ci.yml`, `.github/workflows/diagram-lint.yml`, `.github/workflows/actionlint.yml`.

**What** The "did a diagram file change" block appeared three times (twice in `diagram-lint.yml`) and the actionlint
invocation twice, each pair annotated "keep them alike" / "the same step as in ...".

**Why it matters** A comment is not a mechanism. A fix to the 300-file compare limit or the `grep -qE '\.(md|d2)$` pattern
has to be applied in three places, and `ci.yml` and `diagram-lint.yml` are edited by different changes (the former for
callers, the latter when a linter is bumped).

**Fix** The merge in AUD-07 removed one copy. **Proposed** for the rest: move the detection step into a composite action
(for example `changed-files/action.yml` with a `paths-regex` input) and the actionlint invocation into
`actionlint-lint/action.yml`, then call them from both workflows. Not done here because it moves public entry points that
consumers pin by SHA, which is a release-sized change rather than a fix.

## AUD-09 — `scorecard.yml` grants `read-all` at the workflow level (Low, fixed)

**Where** `.github/workflows/scorecard.yml`.

**What** `permissions: read-all` at the top of a workflow whose single job declares exactly what it needs.

**Why it matters** Least privilege: the workflow-level block is the default every job in the file inherits, so a job added
later without its own `permissions:` silently gets read access to everything. zizmor reports it as
`excessive-permissions`. The job-level block is complete, so `permissions: {}` changes nothing about this run.

**Fix** `permissions: {}`, with a comment saying why.

## AUD-10 — `preview-deploy.yml` lists every artifact in the repo (Medium, proposed)

**Where** `.github/workflows/preview-deploy.yml`, `Pick a build for each open PR`.

**What** The job fetches `actions/artifacts?per_page=100` for the whole repository with `--paginate` and filters client-side,
on every deploy — and a deploy runs on every PR push. Then, for each PR with no exact-match artifact, it queries up to five
workflow runs and, for each, the run's jobs (up to 100) to find the `build (<n>, <sha>)` job.

**Why it matters** Cost scales with *all artifacts ever produced* (100 per page), not with the open PRs the deploy cares
about. For a busy repo with two-week artifact retention that is a long paginate on every deploy, plus up to six extra API
calls per unbuilt PR. It is the most expensive loop in the repo and it runs on the critical path of every preview publish.

**Proposed** Invert the lookup to the shape `preview-build.yml` already uses: one `?name=pr-<n>-<sha>` query per open PR
for the exact match, and, only when that is empty, one `actions/artifacts?per_page=100` page filtered by `created_at`
descending for that PR's newest earlier build. That makes the call count `O(open PRs)` with a small constant. It needs a
live repo with artifacts to validate the pagination behaviour, which is why it is not in this change.

## AUD-11 — `bump-consumers.yml` repeats `git ls-remote` per consumer repo (Low, proposed)

**Where** `.github/workflows/bump-consumers.yml`, the `cmd` that `bump-repos.yml` runs in each consumer's matrix job.

**What** The "is this tag older than the newest?" guard calls `git ls-remote --tags` against this repo once per consumer
repo.

**Why it matters** N identical network round-trips per release (one per repo in `repos.json`), each of which can fail
independently and turn into a confusing per-repo error. The `release` job has already checked out with `fetch-depth: 0`,
so the authoritative newest tag is available locally: `git tag --list 'v*' --sort=-v:refname | head -n1`. Passing it
through the existing `env` JSON keeps the property the current comment cares about (the check still runs inside `cmd`, so
re-running a failed matrix job does not need `release`).

**Proposed** Hoist it, when someone can run a release end to end to confirm.

## AUD-12 — `prune-versions.yml` caps a consumer's open PR scan at 200 (Low, proposed)

**Where** `.github/workflows/prune-versions.yml`, `gh pr list -R "$OWNER/$repo" --state open --limit 200`.

**What** A version mentioned only in a consumer's open PR number 201 or later is not seen, so it can be pruned while a PR
still pins it.

**Why it matters** Same class as AUD-01, but here 200 is an explicit, deliberate number rather than a forgotten default —
each listed PR is a shallow fetch, so raising it has a real cost. Worth a comment at minimum; the honest fix is to scan
PR *heads* with one fetch of `refs/pull/*/head` rather than one fetch per PR.

## AUD-13 — `prune-versions.yml` needs GNU `find -printf` (Low, proposed)

**Where** `.github/workflows/prune-versions.yml`, `find "$DIR" -mindepth 1 -maxdepth 1 -type d -printf '%f\n'`.

**What** `-printf` is a GNU extension. Every other workflow is careful to work on `vars.RUNNER` (a self-hosted image whose
OS this repo does not pin), and the rest of the scripts stick to POSIX where they can.

**Why it matters** On a busybox or BSD `find` — which is what a self-hosted macOS or minimal container image gives you —
the version list comes out empty, so the run reports "Dropping:" nothing and silently prunes nothing. A quiet no-op is
harder to notice than a failure.

**Proposed** `find ... -type d -exec basename {} \;` (portable), or `ls -1 "$DIR"` filtered by the pattern.

## AUD-14 — App private key used without a GitHub environment (Low, accepted)

**Where** `.github/workflows/bump-consumers.yml`, `.github/workflows/sync-clock.yml` (`secrets.APP_PRIVATE_KEY`).

**What** zizmor's `secrets-outside-env`: the automation App's private key is referenced with no `environment:` on the job.

**Why it matters / why accepted** Environments add required reviewers and a deployment log, and a job referencing an
environment secret can only be started by someone allowed to use it. Both of these workflows run unattended (a tag push and
an hourly chain), so an environment with no reviewers would add the audit trail but not the approval gate, and adding one
changes what the operator must maintain. Out of scope for a fix PR; recorded so the decision is deliberate.

## AUD-15 — `ci.yml` always grants `security-events: write` to `lint` (Low, accepted)

**Where** `.github/workflows/ci.yml`, `lint` job.

**What** The job uploads SARIF from zizmor and (via the `codeql` pass-through) needs `security-events: write`. It keeps
that grant even when `zizmor-advanced-security` is false and no SARIF is uploaded.

**Why it matters / why accepted** GitHub Actions permissions are static per job: there is no conditional permission, and
splitting zizmor into its own job to narrow the grant would cost a runner restart per run — the exact trade `ci.yml`'s
comment says it rejected. The alternative is documenting it, which is what the `undocumented-permissions` findings are
about (AUD-17).

## AUD-16 — `eval` of caller-supplied commands (Info, accepted)

**Where** `.github/workflows/ci.yml` (`install`, `test`, `tests[].run`, `tests[].install`),
`.github/workflows/preview-deploy.yml` (`stage-command`, `deploy-command`), `.github/workflows/bump-repos.yml`
(`cmd`, `env`), `.github/workflows/prune-versions.yml` (`pattern`, `consumers`).

**What** Several inputs are executed as shell, and one (`versions.txt` → `git grep -f`) treats filenames as fixed strings.

**Why accepted** These inputs live in the *caller's* workflow file, which is already code — a caller who can write
`test: rm -rf /` can also write a `run:` step. The trust boundary is the caller's own repository, and the templates are
explicit about it (`preview-deploy.yml`: "The commands come from the caller, never from a PR"). The one thing that must
never happen is PR-controlled data reaching those inputs, and it does not: `preview-build.yml` substitutes `{n}` from the
PR number only, and `deploy-env`/`cmd` come from the pinned caller. Worth keeping this line in mind for any future input
that does interpolate PR data — that would be a real injection, not a templating convenience.

## AUD-17 — Anonymous job definitions and undocumented permissions (Low, accepted)

**Where** 22 `anonymous-definition` and 16 `undocumented-permissions` findings across the workflows.

**Why accepted** The job ids are the documented check names (`ci / test`, `ci / gate`, `ci / lint`), and callers require
them in branch protection. Adding `name:` would rename those checks and break every consumer's required-check
configuration, so it is a breaking change disguised as a cosmetic one. The permissions findings are a comment style
question; the description of each job in the header comment already explains what it does and why it needs what it has.

## What was checked and found clean

- Every `uses:` is pinned to a 40-character commit SHA, including the composite actions this repo calls with `$/`.
- No `pull_request_target`, no `workflow_run` with a checked-out PR head (`retry-failed.yml` checks nothing out), and no
  interpolation of PR-controlled text into a `run:` block.
- `preview-deploy.yml` runs third-party build output in a job without the deploy token, and the token only appears in the
  deploy step and the deploy action. Symlinked artifacts and fork artifacts are refused.
- Package-manager caching is off wherever PR or default-branch-of-a-fork code runs; the preview deploy never restores a
  cache from the default branch's scope.
- Token handling: `actions/create-github-app-token` scoped per repo, `persist-credentials: false` everywhere, the git token
  passed via `GIT_CONFIG`/extraheader rather than a URL, and the Vercel API token written to a `umask 077` file (AUD-04 was
  the CLI equivalent of that fix).
- Every job has a `timeout-minutes`, and every retry/poll loop has a deadline.
