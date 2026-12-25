# What the callers repeat, and what can move into `ci.yml`, December 2026

A read of every consumer's `.github/workflows/` on `main` (2026-12-13, all 24 repos fast-forwarded first), looking for jobs that each repo copies next to its `ci.yml` call and that could become an opt-in input of `ci.yml` instead. Issues are linked per item; they are on the Personal Infra board.

## Short answer

| Repeated job                                            | Repos         | Into `ci.yml`?                                                                                 | Issue                                                                                                                            |
| ------------------------------------------------------- | ------------- | ---------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `branch-limit` job beside `ci`                          | 24 of 24 read | **Yes**: `branch-limit: true` (opt-in), counted by `ci / gate`                                 | [#165](https://github.com/AardeYamz/infra-workflows/issues/165)                                                                  |
| `sync.yml` (`sync-prs-broker.yml` on push to `main`)    | 7             | **Yes, opt-in, pilot first**: `sync-prs: true` + `broker-url`                                  | [#166](https://github.com/AardeYamz/infra-workflows/issues/166)                                                                  |
| `dependabot-auto-merge.yml` (job in CI, or own file)    | 11 + 2        | **No**: #108 moves every repo to `automerge-broker.yml`, which must run on `workflow_run`      | [#108](https://github.com/AardeYamz/infra-workflows/issues/108)                                                                  |
| `retry.yml`, `automerge.yml` (`workflow_run`)           | 16, 4         | **No**: a different trigger; one after-run caller instead                                      | [#106](https://github.com/AardeYamz/infra-workflows/issues/106), [#107](https://github.com/AardeYamz/infra-workflows/issues/107) |
| Terraform jobs (`terraform-ci.yml` beside `ci`)         | 3             | **No**: per-root inputs and write/OIDC permissions; already one call each                      | –                                                                                                                                |
| Scheduled scans (`trivy-images`, `zap-baseline`, drift) | 2–3 each      | **No**: schedule-only; `ci.yml` runs on push and PR                                            | –                                                                                                                                |
| Per-repo `build.yml`                                    | 5             | **No**: bespoke (publish, commit back, OS matrix); `tests:` already covers plain test commands | –                                                                                                                                |

Moving the callers once the inputs ship: [#167](https://github.com/AardeYamz/infra-workflows/issues/167).

## Inventory

What each repo's workflows call from here (`main`, 2026-12-13). `ci` and `branch-limit` are in every row and left out.

| Repo                                       | Pin          | Also calls                                                                                                                            |
| ------------------------------------------ | ------------ | ------------------------------------------------------------------------------------------------------------------------------------- |
| dev-claude                                 | v1.24.7      | –                                                                                                                                     |
| dev-repos                                  | v1.24.7      | dependabot-auto-merge, retry-failed                                                                                                   |
| scripts-finance                            | v1.24.7      | dependabot-auto-merge, retry-failed                                                                                                   |
| scripts-organize                           | v1.24.7      | dependabot-auto-merge, retry-failed                                                                                                   |
| yl-messages                                | v1.24.7      | dependabot-auto-merge, retry-failed                                                                                                   |
| infra-home-server                          | v1.24.6/7    | dependabot-auto-merge, retry-failed, trivy-images                                                                                     |
| infra-dns, infra-dns-access, infra-tailnet | v1.24.6      | dependabot-auto-merge, retry-failed, terraform-ci, terraform-drift-ci, terraform-manual                                               |
| infra-cf-worker                            | v1.24.7      | dependabot-auto-merge                                                                                                                 |
| infra-sites                                | v1.24.7      | dependabot-auto-merge, retry-broker, sync-prs-broker, vercel-deploy-budget, broker-token (7)                                          |
| infra-token-broker                         | **v1.16.10** | – ([infra-token-broker#59](https://github.com/AardeYamz/infra-token-broker/issues/59))                                                |
| net-archer-c9                              | v1.24.7      | –                                                                                                                                     |
| net-unifi                                  | v1.24.6      | – (self-hosted, no retry: [#168](https://github.com/AardeYamz/infra-workflows/issues/168))                                            |
| yl-resume                                  | v1.24.7      | –                                                                                                                                     |
| yl-theme                                   | v1.24.6      | dependabot-auto-merge, bump-repos-broker, prune-versions-broker, retry-broker, sync-prs-broker                                        |
| oneplus-dodge-updater                      | v1.24.6      | dependabot-auto-merge (own file), retry-broker, sync-prs-broker, version-bump-broker, version-bump-cargo                              |
| v3.yannislam.org                           | v1.24.6      | dependabot-auto-merge (own file), preview-build, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker, zap-baseline |
| lam-yan-lik                                | v1.24.6      | automerge-broker, preview-build, preview-deploy, preview-dispatch-broker, retry-broker, zap-baseline                                  |
| yl-37-bestick-rd, yl-timeline, yl-trips    | v1.24.6/7    | automerge-broker, preview-deploy, preview-dispatch-broker, retry-broker, sync-prs-broker (yl-trips also preview-build)                |

`scripts-cbcogb` is in `repos.json` but has no local clone and was not read. `personal-server` and `personal-financial-scripts` / `Finance-Automation-scripts` are old-named clones of infra-home-server and scripts-finance; `workflows` is an old clone of this repo.

## 1. `branch-limit` → `ci.yml` input ([#165](https://github.com/AardeYamz/infra-workflows/issues/165))

Every CI caller has the same job:

```yaml
branch-limit:
  if: github.event_name == 'pull_request'
  permissions:
    contents: read
    pull-requests: write
  uses: AardeYamz/infra-workflows/.github/workflows/branch-limit.yml@<sha> # <tag>
```

`ci.yml`'s header kept it out "so that only that check gets a token that can comment". That still holds if it moves in: a nested job can only narrow what its caller grants, and every job in `ci.yml` sets its own `permissions:` (or gets the file's `contents: read`). So the caller grants `pull-requests: write` to the `ci` job and only the nested branch-limit job uses it, exactly as `security-events: write` reaches only `lint` and `codeql` today.

Shape:

- `branch-limit` (boolean, default `false`) and `max-branches` (number, default `40`).
- A job `branch-limit` that calls `./.github/workflows/branch-limit.yml` (the same nesting as `codeql` and `dependency-review`), on `pull_request` only.
- `ci / gate` counts it, and `required` accepts `branch-limit`. Skipped outside a PR counts as passed.
- Default `false`, but **that does not protect callers**. GitHub checks a nested job's `permissions:` when the run starts, even when its `if:` is false (seen on #171's first push: `startup_failure`). So once `ci.yml` has the nested `branch-limit` and `sync-prs` jobs, every caller must grant `pull-requests: write` and `id-token: write` on its `ci` job, whether or not it turns them on, or its CI does not start.

Order that keeps every repo green ([#167](https://github.com/AardeYamz/infra-workflows/issues/167)):

1. In each caller, add `pull-requests: write` and `id-token: write` to the `ci` job's grants. This works with today's `ci.yml` too: its jobs set their own `permissions:`, so the extra grants are not used.
2. Only when all 24 callers have them, merge and release the `ci.yml` change. Bump consumers merges its repin PRs on its own (`auto-merge`), so releasing first would break CI in every repo that lacks the grants.
3. Then turn the inputs on and drop the copied jobs.

Required check name: the check's name becomes `ci / branch-limit / Branch limit`. The four public repos with rulesets (v3.yannislam.org, oneplus-dodge-updater, lam-yan-lik, infra-cf-worker) require `branch-limit / Branch limit` by name, so drop that context in the same change (the gate covers it) or their PRs wait for a check that never comes. Private repos have no rulesets on this plan.

## 2. `sync.yml` → `ci.yml` input ([#166](https://github.com/AardeYamz/infra-workflows/issues/166))

Seven repos carry a 25-line `sync.yml` that only calls `sync-prs-broker.yml` on a push to `main`. CI already runs on that push.

- `sync-prs` (boolean, default `false`), `broker-url`, `ci-owned-paths`. The job runs on a push to the default branch, needs nothing (it does not wait for lint or tests), and is not counted by the gate.
- The broker's `sync` grant is keyed to `AardeYamz/infra-workflows/.github/workflows/sync-prs-broker.yml`, event `push`, ref `main` (`infra-token-broker/src/policy.mjs`). That is the job's `job_workflow_ref`, which a nested call keeps, so the policy should not need a change. The pilot confirms it.
- Trade-off: the sync then shares CI's `ci-refs/heads/main` concurrency group, so it waits behind a running main CI instead of starting at once (today it has its own `sync-prs` group). A pending run superseded by a newer push is dropped, which is fine: the newer sync covers it. Pilot on one repo before moving the rest.

## 3. Why not Dependabot auto-merge

Eleven repos add an `auto-merge` job (`dependabot-auto-merge.yml`, `needs: ci`) to their CI caller, and an input would remove it just as for branch-limit. But [#108](https://github.com/AardeYamz/infra-workflows/issues/108) is moving every repo to `automerge-broker.yml`, which merges as the App so the push to `main` starts CI and deploys ([#15](https://github.com/AardeYamz/infra-workflows/issues/15)). The broker gives write tokens only to main's copy of a workflow, so that merge has to run on `workflow_run`, not inside a `pull_request` CI run. Adding the job-token path to `ci.yml` would entrench the path #108 retires. Leave it to #108 and the after-run caller of #106.

## 4. Other findings

- **infra-token-broker is eight releases behind** (v1.16.10 vs v1.24.7). Bump consumers skips it and Dependabot is meant to repin it, but Dependabot has never opened a PR there: [infra-token-broker#59](https://github.com/AardeYamz/infra-token-broker/issues/59).
- **dev-claude and net-unifi lose jobs with their runner and nothing re-runs them.** Both have a self-hosted runner but no `retry.yml`, and neither is in infra-sites' `retry-lost-runs.json`: [#168](https://github.com/AardeYamz/infra-workflows/issues/168).
- **The README's Consumers table is stale**: five repos, old workflow names, and "lam-yan-lik is not in repos.json" (it is): [#169](https://github.com/AardeYamz/infra-workflows/issues/169).
- **Pins differ by one patch** (v1.24.6 vs v1.24.7) across repos; the open bump PRs cover it.
- **Retry has two shapes** (8 `retry-failed.yml`, 8 `retry-broker.yml` callers): already [#107](https://github.com/AardeYamz/infra-workflows/issues/107).
