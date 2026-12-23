#!/usr/bin/env python3
"""Keeps bump-consumers.yml's table (repo, PR, hash, status) in one issue, filled in as each bump job finishes.

The issue is in the private TRACKER_REPO, so the table is not shown on this public repo.

Env: GH_TOKEN (reads the run), REPO (owner/name), TRACKER_REPO, TRACKER_TOKEN (writes the issue), RUN_ID, TAG, REPOS
(the matrix JSON), SERVER_URL. `--watch` polls until every bump job is done; without it the table is written once.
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
WATCH_MINUTES = 55  # the tracker token lives an hour; the summary job writes the final table with a new one


def api(path, *args, token=None):
    env = {**os.environ, "GH_TOKEN": token} if token else None
    out = subprocess.run(["gh", "api", path, *args], check=True, capture_output=True, text=True, encoding="utf-8",
                         env=env)
    return out.stdout


def lines(path, jq, token=None):
    return [json.loads(line) for line in api(path, "--paginate", "--jq", jq, token=token).splitlines() if line]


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


def publish(repo, body, run_id, token):
    """Writes the issue, unless a newer run has it. Only an issue a bot opened is used."""
    found = lines(f"repos/{repo}/issues?state=open&per_page=100",
                  f'.[] | select(.title == "{TITLE}" and .user.type == "Bot" and (.pull_request | not))'
                  ' | {number, body} | tojson', token=token)
    if not found:
        api(f"repos/{repo}/issues", "-f", f"title={TITLE}", "-f", f"body={body}", "--silent", token=token)
        return
    newer = re.match(r"<!-- run:(\d+) -->", found[0]["body"] or "")
    if (newer and int(newer[1]) > int(run_id)) or found[0]["body"] == body:
        return
    api(f"repos/{repo}/issues/{found[0]['number']}", "-X", "PATCH", "-f", f"body={body}", "--silent", token=token)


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
            publish(env["TRACKER_REPO"], body, run_id, env["TRACKER_TOKEN"])
            if not watch or all(status not in ("pending", "running") for _, status, _ in state):
                return
        except subprocess.CalledProcessError as error:
            print(f"::warning::{error.stderr.strip()}", flush=True)
            if not watch:
                raise
        if time.monotonic() > deadline:
            print("::notice::stopped watching; the summary job writes the final table", flush=True)
            return
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main("--watch" in sys.argv[1:])
