# Joins the staged previews (stdin, raw lines "<pr number> <sha>") with `gh pr list` output (--slurpfile open) into the rows of
# prs.json. $link is the preview's address from the list page, with `{n}` for the PR number. A staged preview whose PR is no
# longer open is dropped.
[inputs | split(" ") | {n: .[0], sha: .[1]}] as $live
| [$live[] | . as $l | $open[0][] | select(.number == ($l.n | tonumber))
   | {number, title, author: .author.login, branch: .headRefName, draft: .isDraft, sha: $l.sha, updated: .updatedAt, url,
      review: .reviewDecision, merge: .mergeStateStatus, requests: ((.reviewRequests // []) | length),
      preview: ($link | gsub("\\{n\\}"; $l.n))}]
