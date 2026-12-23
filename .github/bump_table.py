#!/usr/bin/env python3
"""Keeps bump-consumers.yml's table (repo, PR, hash, status) in one issue, filled in as each bump job finishes.

Env: GH_TOKEN, REPO (owner/name), RUN_ID, TAG, REPOS (the matrix JSON), SERVER_URL. `--watch` polls until every
bump job is done; without it the table is written once, to the issue and to the run summary.
"""
import json
import os
import re
import subprocess
import sys
import time

TITLE = "Bump consumers status"
NOTE = "bump-row"  # the title of the annotation each bump job leaves
NOTICE = "**Perpetual tracker: keep this issue open.** Each Bump consumers run rewrites this description."
POLL_SECONDS = 20
WATCH_MINUTES = 140  # past the bump jobs' own timeout


def api(path, *args):
    out = subprocess.run(["gh", "api", path, *args], check=True, capture_output=True, text=True, encoding="utf-8")
    return out.stdout


def lines(path, jq):
    return [json.loads(line) for line in api(path, "--paginate", "--jq", jq).splitlines() if line]


def read_jobs(repo, run_id):
    """Every attempt's jobs: "Re-run failed jobs" leaves the other repos' rows on an earlier attempt."""
    return lines(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=all&per_page=100",
                 ".jobs[] | {id, name, status, conclusion, run_attempt} | tojson")


def read_note(repo, job_id):
    notes = lines(f"repos/{repo}/check-runs/{job_id}/annotations?per_page=100",
                  f'.[] | select(.title == "{NOTE}") | .message')
    return notes[-1] if notes else None


def rows(names, jobs, note):
    """(name, job status, the job's {pr, sha} or None) per repo. `note(job_id)` reads a finished job's annotation."""
    out = []
    for name in names:
        mine = sorted((j for j in jobs if j["name"] == f"bump ({name})"), key=lambda j: -j["run_attempt"])
        if not mine or mine[0]["status"] in ("queued", "waiting", "pending"):
            status = "pending"
        elif mine[0]["status"] != "completed":
            status = "running"
        else:
            status = {"success": "done", "failure": "failed"}.get(mine[0]["conclusion"], mine[0]["conclusion"])
        found = None
        if status not in ("pending", "running"):
            found = next((n for n in (note(j["id"]) for j in mine) if n), None)
        out.append((name, status, found))
    return out


def table(rows_, owner_url, tag, run_url, run_id):
    out = [f"<!-- run:{run_id} -->", f"### Bump consumers to {tag}", "", NOTICE, "", f"From [this run]({run_url}).", "",
           "| repo | PR | hash | status |", "| --- | --- | --- | --- |"]
    for name, status, found in rows_:
        url = f"{owner_url}/{name}"
        pr = commit = "-"
        if found:
            pr = f"[#{found['pr']}]({url}/pull/{found['pr']})" if found["pr"] else "none"
            if found["pr"] and found["sha"]:
                commit = f"[`{found['sha'][:7]}`]({url}/commit/{found['sha']})"
        out.append(f"| [{name}]({url}) | {pr} | {commit} | {status} |")
    return "\n".join(out) + "\n"


def publish(repo, body, run_id):
    """Writes the issue, unless a newer run has it. Only an issue the workflow itself opened is used."""
    found = lines(f"repos/{repo}/issues?state=open&creator=github-actions%5Bbot%5D&per_page=100",
                  f'.[] | select(.title == "{TITLE}" and (.pull_request | not)) | {{number, body}} | tojson')
    if not found:
        api(f"repos/{repo}/issues", "-f", f"title={TITLE}", "-f", f"body={body}", "--silent")
        return
    newer = re.match(r"<!-- run:(\d+) -->", found[0]["body"] or "")
    if (newer and int(newer[1]) > int(run_id)) or found[0]["body"] == body:
        return
    api(f"repos/{repo}/issues/{found[0]['number']}", "-X", "PATCH", "-f", f"body={body}", "--silent")


def main(watch):
    env = os.environ
    repo, run_id, tag = env["REPO"], env["RUN_ID"], env["TAG"]
    names = [entry["repo"] for entry in json.loads(env["REPOS"])]
    owner_url = f"{env['SERVER_URL']}/{repo.split('/')[0]}"
    run_url = f"{env['SERVER_URL']}/{repo}/actions/runs/{run_id}"
    notes = {}

    def note(job_id):
        if job_id not in notes:
            found = read_note(repo, job_id)
            if not found:
                return None  # ask again: it can arrive after the job reads as completed
            notes[job_id] = found
        return notes[job_id]

    deadline = time.monotonic() + 60 * WATCH_MINUTES
    while True:
        try:
            state = rows(names, read_jobs(repo, run_id), note)
            body = table(state, owner_url, tag, run_url, run_id)
            if not watch:
                # The summary first: it must not depend on the issue being writable.
                with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
                    summary.write(body)
            publish(repo, body, run_id)
            if not watch or all(status not in ("pending", "running") for _, status, _ in state):
                return
        except subprocess.CalledProcessError as error:
            print(f"::warning::{error.stderr.strip()}", flush=True)
            if not watch:
                raise
        if time.monotonic() > deadline:
            sys.exit("::error::the bump jobs did not finish in time")
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main("--watch" in sys.argv[1:])
