# Issues board, December 2026

The cards from [`review-2026-12.md`](review-2026-12.md), split into what to do now, next and later, plus the few that need a decision first. One card is one pull request, and the card ID is the review's ID, so the two files stay in step.

| Lane | Meaning |
|---|---|
| **Now** | A wrong state or a green run that hid a failure. Do this first. |
| **Next** | A real bug with a small blast radius, or a test that is missing where it counts. |
| **Later** | Deletion and consolidation. Worth it, not urgent. |
| **Decide** | The fix depends on a choice only the owner can make. |

## Now

| Card | What | Size |
|---|---|---|
| B6 | Mark the state ahead after the apply, not before (`terraform-apply.yml:372-379`) | S |
| B5 | Give the drift check the `tofu-state-<dir>` lock (`terraform-drift.yml:169-170`) | S |
| B4 | Give the tofu plan a `concurrency:` group (`terraform-plan.yml`, tofu job) | S |
| B9 | Check the `gh` status before `test "$have" -gt 0` (`preview-build.yml:124`) | S |

## Next

| Card | What | Size |
|---|---|---|
| B10 | Move the `__main__` block to the end of `tests/test_workflows.py` | S |
| B11 | Validate `max-branches` as a number (`branch-limit/action.yml:50`) | S |
| B2 | Read the labels of every PR the commit lists (`release.yml:72`) | S |
| B3 | Walk back to the newest tag, not 50 commits (`version-bump/version.sh:159`) | S |
| B8 | Copy the `mergedBy` guard into `automerge-broker.yml` | S |
| B7 | Pick the gitleaks and Opengrep asset from `uname -m` (`ci.yml:274`, `:455`) | M |
| M3 | A test for `tofu-fallback` (root with and without `cloud {}`) | M |
| M4 | A test for the release version pick | M |
| M1 | `set -euo pipefail` in `deploy-cloudflare`'s run block | S |
| M2 | Name the PRs whose comment failed in the step summary | S |
| M7 | Add the third signal to the two retry headers | S |
| M6 | Fix the README rows for `ci.yml`, `preview-build.yml`, `preview-deploy.yml` | S |

## Later

| Card | What | Size |
|---|---|---|
| C4 | One linter action, picked by a `tool` input | S |
| C5 | One version-bump action with `language:` | S |
| C1 | One "did a diagram change?" action for `ci.yml` and `diagram-lint.yml` | M |
| C3 | One wait-and-merge action for `bump-consumers.yml` and `bump-repos.yml` | M |
| C2 | One setup-and-test action for four call sites | M |
| C7 | One drift-issue action | M |
| C6 | One `$/tofu-env` action for the state plumbing | L |
| M5 | Say why `zap-baseline` skips `vars.RUNNER` | S |
| R1 | One table of pinned tool versions in the README | S |
| R2 | Split the `ci.yml` README row | S |
| R3 | Add `required` and the allowed skips to `docs/pipeline.md` | S |

## Decide

| Card | Question | Default |
|---|---|---|
| B1 | Should `required` be able to spare a failed zizmor or actionlint? Today it cannot, because the three share the `lint` job and the gate fails any failure. Split the job, or say in the input that it cannot? | Say it in the input description: the split costs two runner starts per run |
| D1 | Delete `sync-prs.yml`, or keep it with a note? No callers; `pr-sync` covers it | Delete, and its README row |
| D2 | Drop `retry-check`'s `max-attempts`, or enforce it there? | Enforce it there, so a caller that forgets its `if:` cannot loop |

## Low priority

Nothing here changes a result; each is a line or two of tidying found on the way.

| Where | What |
|---|---|
| `docs/pipeline.md` | The job table has no line for `required` (that is R3) |
| `README.md:35`, `release.yml:10` | Both still say a merge touching only "the ruleset or `repos.json`" releases nothing; `repos.json` now lives in dev-repos |
| `terraform-drift.yml:93` | Points at `terraform-plan-comment.yml`, which does not exist |
| `vercel-deploy-budget.yml:8` | The header says pagination runs until the window is covered; it stops at 50 pages |
| `trivy-images.yml:53-54` | The concurrency group is the fixed name `trivy-images`, so two callers in one repo queue |
| `d2-render-broker.yml:54` | The job has no `if:`, so any event the caller lists starts a runner to render nothing |
| `branch-limit-broker.yml:54` | An empty PR list skips the job with no notice |
| `pr-sync/action.yml:32-34` | The `x-access-token` header block is also in `version-bump/run.sh:5-10`, with a different base64 flag (`base64 -w0` is GNU-only) |
| `tofu-fallback/action.yml:28` | The state file is named after the repo only, so two roots of one repo share one unless each caller sets `state-directory` |
