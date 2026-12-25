# Plan: share the PR previews grid from `preview-deploy.yml`

Tracks [#77](https://github.com/AardeYamz/infra-workflows/issues/77). Drafted 2026-12-03 against `preview-deploy.yml` at v1.9.3.

## Goal

Every repo that calls `preview-deploy.yml` can publish the same "PR previews" index page (a sortable, filterable AG Grid of
its live previews) by setting one input, instead of carrying its own copy. Today only v3.yannislam.org has it, in
`.github/pr-previews/` (`index.html`, `prs.jq`, and `grid.js` once
[v3.yannislam.org#333](https://github.com/AardeYamz/v3.yannislam.org/pull/333) merges) plus `scripts/pr-previews-prs.test.js`,
wired up in its caller's `stage-command`.

## What v3 does today

`pr-previews-deploy.yml`'s `stage-command`:

1. `gh pr list --state open --json number,title,author,headRefName,isDraft,updatedAt,url` into `$RUNNER_TEMP/open.json`.
2. `jq -Rn --slurpfile open ... -f .github/pr-previews/prs.jq < site/.previews > site/prs.json`: joins the staged previews
   (`<n> <sha7>` per line) with the open PRs; a preview whose PR is no longer open is dropped.
3. Reads the theme version from `theme.json` and `sed`s it into `index.html`'s `{{THEME}}` (yl-theme CSS and JS from
   `theme.yannislam.org`), written to `site/index.html`.
4. Writes `site/vercel.json` (headers). This part is v3-specific and stays in the caller.

The page loads AG Grid 36.3.0 from jsDelivr with an SRI hash, sets `suppressDragLeaveHidesColumns: true`, and links each
PR number to a hard-coded `/pr-<n>/`.

## Design

### A composite action next to the deploy actions

Add `preview-index/` beside `deploy-cloudflare/` and `deploy-vercel/`, called from `preview-deploy.yml` with
`uses: $/preview-index` (this repo at the workflow's own commit, so the page always matches the pinned release and never
comes from a PR):

```
preview-index/
  action.yml       inputs below; runs the steps of "What v3 does today" 1–3
  index.html       v3's template, with placeholders for title, theme and the grid script
  grid.js          from v3.yannislam.org#333
  prs.jq           from v3, plus a `preview` field (see "Links")
  prs.test.js      v3's scripts/pr-previews-prs.test.js, FILTER path adjusted
```

The action reads the staged list from `site/.previews`, so it runs in `preview-deploy.yml` after **Stage site/** and before
**Stage extras**: the caller's `stage-command` still runs last and can add headers, or overwrite the page.

### New `preview-deploy.yml` inputs

All optional; with `index: false` (the default) nothing changes for existing callers.

| Input              | Default       | Meaning                                                                                                                                                                               |
| ------------------ | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `index`            | `false`       | Write the grid page and `prs.json`.                                                                                                                                                   |
| `index-path`       | `''`          | Folder under `site/` for the page (`''` is the site root). Must not collide with `main-dest`.                                                                                         |
| `index-title`      | `PR previews` | Page title and heading.                                                                                                                                                               |
| `index-theme`      | `''`          | Base URL of a theme folder holding `yl-theme.css` and `yl-theme.js`; `{version}` is replaced by the version read from `index-theme-file`. Empty: no theme, AG Grid's own Quartz look. |
| `index-theme-file` | `theme.json`  | JSON file in the caller's default-branch checkout whose `.version` fills `{version}`. Read only when `index-theme` contains `{version}`; fails the job if missing.                    |

Nothing repo-specific goes into this public repo: the theme host, title and path all come from the caller. v3's caller
would set:

```yaml
index: true
index-theme: https://theme.yannislam.org/{version}
```

### Links

v3 links each row to `/pr-<n>/`, which is wrong for callers whose previews live elsewhere (`/37/pr-<n>/`,
`/trips/pr-<n>/`). `prs.jq` gets `$url` (the `preview-url` input) and adds a `preview` field with `{n}` replaced;
`grid.js` links the number column to `p.data.preview` instead of building the path. The test gains a case for this.

### Kept as is

- `suppressDragLeaveHidesColumns: true` (columns cannot be dragged off; v3's 2026-12-03 fix).
- The AG Grid script tag with its version and `integrity` hash. Dependabot does not see a CDN URL, so a comment in `index.html` notes
  how to bump it (new version, then the hash from `https://www.jsdelivr.com/package/npm/ag-grid-community` or
  `curl -s <url> | openssl dgst -sha384 -binary | openssl base64 -A`).
- `gh pr list --limit 1000`, matching the PR cap fix from #66 (v3 uses 200).
- `<meta name="robots" content="noindex">` and the `<noscript>` link to `prs.json`.

### Tests

- `node --test preview-index/*.test.js` joins the `tests` matrix in `selftest.yml` (needs `jq`, present on the runners).
- `tests/test_workflows.py`: the new inputs are documented in the header comment and the README row, and
  `preview-index` is only reached through `$/`.
- Selftest job: run the action against a fake `site/.previews` and `open.json` (no `gh` call: an input or env var
  points it at a fixture) and check `site/index.html` has no unreplaced placeholder and `site/prs.json` parses.

## Per-caller notes

| Repo             | Provider            | Where the page could go    | Watch out for                                                                                                                                                                                                                                                                                                                                                                                      |
| ---------------- | ------------------- | -------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| v3.yannislam.org | Vercel              | `''` (root; no main build) | Drop steps 1–3 from `stage-command`, keep `vercel.json`.                                                                                                                                                                                                                                                                                                                                           |
| lam-yan-lik      | Cloudflare          | `prs` (main is the root)   | Its `_headers` rule covers `/pr-*` only; add `noindex` for `/prs/*`.                                                                                                                                                                                                                                                                                                                               |
| yl-37-bestick-rd | Cloudflare          | `37/prs`                   | Its `/*` CSP allows scripts from `'self'` and cdnjs only, so AG Grid (jsDelivr) and the theme JS would be blocked. Either detach the CSP for `/37/prs/*` (`! Content-Security-Policy` in `_headers`) and set a looser one there, or add jsDelivr and `theme.yannislam.org` to `script-src`. The Worker route is `projects.yannislam.org/37*`; check the page is reachable at the preview host too. |
| yl-timeline      | Cloudflare (Access) | `timeline/prs`             | Behind Access like the rest of its previews; nothing else.                                                                                                                                                                                                                                                                                                                                         |
| yl-trips         | Cloudflare          | open question              | Staged under `_main` / `_prs/{n}` and mapped by the Worker and exact routes in `wrangler.jsonc`. Needs a new route (`pr.yannisl.am/trips/prs*`) and a Worker mapping, or skip it here.                                                                                                                                                                                                             |

## Steps

1. **Wait for v3.yannislam.org#333** so `grid.js` exists to move.
2. **infra-workflows PR** (closes #77): add `preview-index/`, the inputs and step in `preview-deploy.yml`, the header
   comment and README row, and the tests. Run `act -l` and the selftest jobs locally, and the node test.
3. **Release** `v1.10.0` (new inputs, no breaking change) and let **Bump consumers** open the pin bumps.
4. **v3.yannislam.org PR**: set `index: true` and `index-theme`, delete `.github/pr-previews/` and
   `scripts/pr-previews-prs.test.js`, trim `stage-command` to `vercel.json`. Verify the root shows the grid.
5. **One PR per other caller**, in the order lam-yan-lik, yl-timeline, yl-37-bestick-rd, yl-trips, each with the notes
   above and a link from its README or docs to the page.

## Verify

For each caller, after its deploy: the previews root (or `index-path`) shows the grid with exactly its open, built PRs;
each number opens that PR's preview; each title opens the PR; dragging a column header out of the grid does not hide it;
the browser console shows no CSP or SRI errors.

## Open questions

- yl-trips: worth a new route and Worker mapping, or leave it without a grid?
- Should the page also list PRs that did not build (the `skipped.txt` list), with a link to the failed run? It would need
  `preview-deploy.yml` to write that list to `site/.previews` too; out of scope for #77 unless wanted.
