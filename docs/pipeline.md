# How a change goes through CI

From a push to a deploy, what each step checks, and which jobs may write. The diagram source is [`pipeline.d2`](pipeline.d2). Each numbered dotted box in the diagram is the step of the same number below. After editing it run `d2 --layout elk --pad 20 docs/pipeline.d2 docs/pipeline.svg` and commit both.

![The CI pipeline, from PR to deploy](pipeline.svg)

## Steps

1. **A PR is opened or pushed**: by a person, Claude, Dependabot, `chore/workflows-bump` (bump-consumers), or `sync-prs-broker` merging `main` into it.
2. **The repo's `ci.yml` is a thin caller.** It owns the triggers (`pull_request`, `push` to `main`, `workflow_dispatch`), the concurrency group (a newer commit cancels a PR's older run) and the permissions, and calls `AardeYamz/infra-workflows/.github/workflows/ci.yml@<sha> # vX.Y.Z` with its own inputs (`d2`, `test`, `branch-limit`, ...). The logic lives here, pinned by SHA.
3. **One CI run, checks named `ci / <job>`:**

   | Job | Guards against | Fails the gate when |
   |---|---|---|
   | `changes` | wasted runs | (decides only) a docs-only PR skips the tests; a pins-only merge to `main` that already passed on its PR skips lint and tests |
   | `lint`: actionlint | broken workflows | a syntax, expression or input error, or a shellcheck warning in a `run:` script |
   | `lint`: zizmor | insecure workflows | template injection, unpinned actions, persisted credentials, overscoped tokens (SARIF to code scanning on public repos, annotations on private) |
   | `lint`: mermaid-lint, d2-lint | broken docs diagrams | a mermaid block fails to parse, a D2 file fails to compile and lay out |
   | `gitleaks` | leaked secrets | any finding in the run's new commits |
   | `osv-scanner` | vulnerable dependencies | a PR adds a known vulnerability (known ones are reported, not blocking) |
   | `sast` (Opengrep) | vulnerable code | a PR adds an ERROR-level security finding |
   | `codeql` (opt-in) | vulnerable code, deeper | an alert at code scanning's threshold |
   | `dependency-review` (opt-in, PRs) | vulnerable new packages | a PR adds a package at or above `moderate` |
   | `Branch limit` (PRs) | branch sprawl | the repo has more than 40 branches, the PR's own not counted |
   | `test` / `tests (<name>)` | regressions | the repo's own install and test commands fail |
   | `gate` | merging half-checked code | any required job failed, was cancelled or was skipped without a reason; this is the one required check |

   Site repos also build a **PR preview** alongside CI: `preview-build` builds each PR commit once into an artifact `pr-<n>-<sha>` with no secrets, and `preview-deploy` (one lane, holding the deploy secret, running no PR code) deploys the newest build of every open PR and comments the link.
4. **After CI completes**, `workflow_run` callers run `main`'s copy of their file, never the PR's, with a one-hour App token from the token broker: `branch-limit-comment` lists the branches to delete, `retry` re-runs jobs lost with a self-hosted runner (up to 3 tries, real failures are left alone), and `automerge` merges safe Dependabot bumps whose gate passed.
5. **Review and merge**: the preview link, the check results and resolved threads. The merge pushes to `main`, which runs CI again (a pins-only merge skips lint and tests).
6. **On `main`**, deploy, release and `terraform-release` jobs `needs:` the CI job and use secrets in protected environments; `sync-prs-broker` merges `main` into every open, behind PR, which starts step 1 for each.

**On a schedule**, each repo's own cron runs `terraform-drift` (plan without apply, one issue while drifted), `trivy-images` (fixable HIGH and CRITICAL image CVEs), `zap-baseline` (a passive scan of the live site) and Scorecard; `sync-clock` starts infra-sites' hourly PR sync and retry of lost runs.

**Changing a shared workflow**: a PR here runs Self-test (the linters against broken fixtures, the templates at the PR's commit); merging releases `vX.Y.Z` and moves `v1`; `bump-consumers` opens a `chore/workflows-bump` PR in every repo, which goes through steps 1 to 6 and is merged once green.

## Rules every template follows

- `pull_request` and `push` to the default branch only; never `push` on every branch alongside `pull_request`.
- Concurrency per PR with `cancel-in-progress` for checks and builds; one group without cancelling for deploys and pushes (GitHub keeps one waiting run and drops older waiting ones, which debounces a burst).
- Build artifacts are named by commit and reused; no run rebuilds a commit another run built. The Cloudflare and Vercel sites serve `main` and every preview from one deployment, which replaces all assets, so previews are built once per commit and assembled by a single deploy instead of every run rebuilding `main` plus every open PR.
- A private repo short of artifact quota can skip artifacts with `preview-deploy.yml`'s `pr-data-paths`: `main`'s build runs over each PR's data in the deploy job, so no PR code runs there. With `install`, the default branch's packages are installed once and linked into every build; they then run beside the deploy token, so keep to a locked `npm ci --ignore-scripts`. A cache hand-off was rejected: PR code can write the archive that the token-holding job would extract.
- Path filtering happens inside the run (`changes`), so required checks still report on a docs-only PR.
- `timeout-minutes` on every job; preview artifacts kept 14 days.
- Write tokens only in jobs that run `main`'s copy of a file (`workflow_run`, `push`), never in a job that checks out PR code.
- `runs-on: ${{ inputs.runs-on || vars.RUNNER || 'ubuntu-26.04' }}`, so private repos stay on the self-hosted runners.
