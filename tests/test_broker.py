"""Runs broker-token and the broker workflows' steps against a stand-in `curl` and `gh`."""
import json
import os
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import StepTest, action_script, step

# Answers the identity request (it has an audience) and the broker's, and logs arguments and stdin apart.
CURL = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- "$@" >> "$LOG_ARGS"
cat >> "$LOG_STDIN"
case "${@: -1}" in
  *audience=*) [ -z "$FAIL_OIDC" ] || exit 22; printf '%s' "$OIDC" ;;
  */logs)  # LOG_CODE: the HTTP status; JOB_LOG: the job's log
    while [ $# -gt 0 ]; do [ "$1" != -o ] || printf '%s' "${JOB_LOG:-}" > "$2"; shift; done
    printf '%s' "$LOG_CODE" ;;
  *) [ -z "$FAIL_BROKER" ] || exit 22; printf '%s' "$BROKER" ;;
esac
"""
GH = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- "token=$GH_TOKEN" "$@" >> "$LOG_ARGS"
case "$*" in
  *"--jq .run_attempt") echo "$CURRENT" ;;
  *"/attempts/"*"/jobs?"*) echo "${FAILED_JOBS:-}" ;;
  *"/annotations "*) [ -z "${NOTES_EXIT:-}" ] || exit "$NOTES_EXIT"; echo "${NOTES:-}" ;;
  *contents*) exit "${CONTENTS_EXIT:-0}" ;;
  *) exit "${POST_EXIT:-0}" ;;
esac
"""


class BrokerTest(StepTest):
    def run_fake(self, script, **env):
        with tempfile.TemporaryDirectory() as tmp:
            for tool, body in (("curl", CURL), ("gh", GH)):
                with open(os.path.join(tmp, tool), "w", encoding="utf-8") as f:
                    f.write(body)
                os.chmod(os.path.join(tmp, tool), 0o755)
            files = {n: os.path.join(tmp, n) for n in ("LOG_ARGS", "LOG_STDIN", "GITHUB_OUTPUT")}
            for path in files.values():
                open(path, "w").close()
            full = {**os.environ, "FAIL_OIDC": "", "FAIL_BROKER": "", **files, **env, "PATH": tmp + os.pathsep + os.environ["PATH"]}
            r = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script], env=full, capture_output=True, text=True, timeout=60)
            r.read = {}
            for name, path in files.items():
                with open(path, encoding="utf-8") as f:
                    r.read[name] = f.read()
            r.calls = [json.loads(line) for line in r.read["LOG_ARGS"].splitlines()]
        return r

    def run_named(self, workflow, name, **env):
        return self.run_fake(textwrap.dedent(step(workflow, name).split("        run: |\n", 1)[1]), **env)


class BrokerTokenTest(BrokerTest):
    def ask(self, **env):
        base = {"URL": "https://b.example/token", "GRANT": "retry", "AUDIENCE": "aud", "OIDC": '{"value":"id.en.tity"}',
                "ACTIONS_ID_TOKEN_REQUEST_URL": "https://oidc.example/?x=1", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "requesttoken",
                "BROKER": '{"token":"ghs_app"}'}
        return self.run_fake(action_script("broker-token"), **{**base, **env})

    def test_returns_the_token_masked_and_never_as_an_argument(self):
        r = self.ask()
        self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, "token=ghs_app\n"), r.stderr)
        self.assertEqual(len(r.calls), 2)
        self.assertEqual(r.calls[0][-1], "https://oidc.example/?x=1&audience=aud")
        self.assertEqual(r.calls[1][-1], "https://b.example/token")
        self.assertIn('{"grant":"retry"}', r.calls[1])
        for secret in ("requesttoken", "id.en.tity", "ghs_app"):
            self.assertNotIn(secret, r.read["LOG_ARGS"])
        self.assertIn("Bearer requesttoken", r.read["LOG_STDIN"])
        self.assertIn("Bearer id.en.tity", r.read["LOG_STDIN"])
        for secret in ("id.en.tity", "ghs_app"):
            shown = [line for line in r.stdout.splitlines() if secret in line]
            self.assertEqual(shown, [f"::add-mask::{secret}"])

    def test_falls_back_on_any_problem(self):
        for env in ({"FAIL_OIDC": "1"}, {"OIDC": "{}"}, {"OIDC": "not json"}, {"OIDC": '{"value":"a\\nb"}'}, {"FAIL_BROKER": "1"},
                    {"BROKER": "{}"}, {"BROKER": "<html>"}, {"BROKER": '{"token":"a\\nother=1"}'}, {"BROKER": ""},
                    {"ACTIONS_ID_TOKEN_REQUEST_URL": ""}, {"URL": ""}, {"URL": "http://b.example/token"},
                    {"URL": "https://u:p@b.example/token"}):
            with self.subTest(env=env):
                r = self.ask(**env)
                self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, ""), r.stderr)

    def test_asks_nobody_without_a_valid_address(self):
        for url in ("", "http://b.example/token", "https://b.example/token --x"):
            self.assertEqual(self.ask(URL=url).calls, [])


class RetryBrokerTest(BrokerTest):
    def rerun(self, current):
        return self.run_named("retry-broker.yml", "Re-run the failed jobs", GH_TOKEN="app", GH_REPO="o/r", RUN_ID="7", ATTEMPT="1", CURRENT=current)

    def test_reruns_with_the_token(self):
        r = self.rerun("1")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.calls[-1], ["token=app", "api", "-X", "POST", "repos/o/r/actions/runs/7/rerun-failed-jobs", "--silent"])

    def test_leaves_a_newer_attempt_alone(self):
        self.assertEqual(len(self.rerun("2").calls), 1)


class RetryCheckTest(BrokerTest):
    """retry-check, the wait-and-decide action that retry-failed.yml and retry-broker.yml share."""

    def check(self, current=None, only_infra="true", attempt="1", **env):
        return self.run_fake(action_script("retry-check"), GH_TOKEN="own", GH_REPO="o/r", RUN_ID="7", ATTEMPT=attempt, NAME="CI",
                             MAX="3", DELAY="0", MAX_DELAY="0", ONLY_INFRA=only_infra, CURRENT=current or attempt, **env)

    def test_leaves_a_newer_attempt_alone(self):
        r = self.check(current="2")
        self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, "rerun=false\n"), r.stderr)

    def test_stops_when_the_last_attempt_failed(self):
        # The check alone enforces max-attempts: only-infra false would otherwise re-run any failure.
        for attempt, rerun in (("2", "true"), ("3", "false"), ("4", "false")):
            with self.subTest(attempt=attempt):
                r = self.check(only_infra="false", attempt=attempt)
                self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, f"rerun={rerun}\n"), r.stderr)
        self.assertEqual(self.check(only_infra="false", attempt="3").calls, [], "no API call once the limit is reached")

    def test_reruns_every_failure_without_only_infra(self):
        r = self.check(only_infra="false")
        self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, "rerun=true\n"), r.stderr)

    def test_a_real_failure_is_not_rerun(self):
        # No failed job carries a lost-runner sign (the stand-in gh lists none), so nothing is re-run.
        r = self.check()
        self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, "rerun=false\n"), r.stderr)
        self.assertTrue(all(c[0] == "token=own" for c in r.calls))

    def test_which_failed_jobs_count_as_lost(self):
        shutdown = "step 1\nThe runner has received a shutdown signal.\n"
        contact = "The self-hosted runner lost communication with the server."
        denied = {"NOTES_EXIT": "1"}  # a private repo: annotations answer 403
        for name, env, lost in (
                ("no log", {"LOG_CODE": "404", **denied}, True),
                ("expired log", {"LOG_CODE": "410", **denied}, True),
                ("shut down mid-job", {"LOG_CODE": "200", "JOB_LOG": shutdown, **denied}, True),
                ("annotation only", {"LOG_CODE": "500", "NOTES": contact}, True),
                ("a real failure", {"LOG_CODE": "200", "JOB_LOG": "\x1b[31mtests failed\n", **denied}, False),
                ("a real failure, public repo", {"LOG_CODE": "200", "NOTES": "Process completed with exit code 1."}, False),
                ("unreadable log", {"LOG_CODE": "502", **denied}, False)):
            with self.subTest(name):
                r = self.check(FAILED_JOBS="11", **env)
                self.assertEqual((r.returncode, r.read["GITHUB_OUTPUT"]), (0, f"rerun={str(lost).lower()}\n"), r.stderr)
                self.assertEqual("::warning::" in r.stdout, env["LOG_CODE"].startswith("5"))
                self.assertNotIn("own", r.read["LOG_ARGS"].replace("token=own", ""))

    def test_one_lost_job_among_several_is_enough(self):
        r = self.check(FAILED_JOBS="11\n12", LOG_CODE="404", NOTES_EXIT="1")
        self.assertEqual(r.read["GITHUB_OUTPUT"], "rerun=true\n")
        self.assertIn("2 job(s)", r.stdout)


class PreviewDispatchBrokerTest(BrokerTest):
    def dispatch(self, **env):
        return self.run_named("preview-dispatch-broker.yml", "Dispatch the deploy on the default branch", GH_TOKEN="own",
                              DISPATCH_TOKEN="app", GH_REPO="o/r", DEPLOY="d.yml", BRANCH="main", **env)

    def test_checks_with_its_own_token_and_dispatches_with_the_brokers(self):
        r = self.dispatch()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([c[0] for c in r.calls], ["token=own", "token=app"])
        self.assertIn("repos/o/r/actions/workflows/d.yml/dispatches", r.calls[1])

    def test_nothing_to_dispatch(self):
        r = self.dispatch(CONTENTS_EXIT="1")
        self.assertEqual((r.returncode, len(r.calls)), (0, 1))

    def test_a_failed_dispatch_fails_the_job(self):
        self.assertNotEqual(self.dispatch(POST_EXIT="1").returncode, 0)


# Logs git and python3 calls with the environment that matters, and copies the list file the action writes.
SYNC_FAKES = {
    "git": r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- git "$@" "header=${GIT_CONFIG_VALUE_0:-}" >> "$LOG_ARGS"
[ "$1" != clone ] || mkdir -p "${@: -1}"
""",
    "python3": r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- python3 "$@" >> "$LOG_ARGS"
for ((i=1; i<=$#; i++)); do [ "${!i}" = --list ] && { j=$((i+1)); cp "${!j}" "$LOG_STDIN"; }; done; true
""",
}


class PrSyncTest(BrokerTest):
    def sync(self, **env):
        base = {"GH_TOKEN": "ghs_app", "REPO": "AardeYamz/site", "CI_OWNED": "", "SCRIPT": "/x/repos.py"}
        with tempfile.TemporaryDirectory() as tmp:
            for tool, body in SYNC_FAKES.items():
                with open(os.path.join(tmp, tool), "w", encoding="utf-8") as f:
                    f.write(body)
                os.chmod(os.path.join(tmp, tool), 0o755)
            r = self.run_fake(action_script("pr-sync"), RUNNER_TEMP=tmp, EXTRA_PATH=tmp, **{**base, **env})
        return r

    def run_fake(self, script, **env):
        extra = env.pop("EXTRA_PATH", None)
        if extra:
            script = f'export PATH="{extra}:$PATH"\n' + script
        return super().run_fake(script, **env)

    def test_runs_the_sync_for_this_repo_only_with_the_token_in_a_header(self):
        r = self.sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        clone, run = r.calls
        self.assertEqual(clone[:4], ["git", "clone", "--quiet", "https://github.com/AardeYamz/site.git"])
        self.assertNotIn("ghs_app", " ".join(clone[:-1]))
        self.assertTrue(clone[-1].startswith("header=AUTHORIZATION: basic "))
        self.assertEqual(run[:3], ["python3", "/x/repos.py", "sync-prs"])
        for flag in ("--apply", "--comment", "--no-fetch"):
            self.assertIn(flag, run)
        self.assertEqual(run[run.index("--repo") + 1], "site")
        self.assertEqual(run[run.index("--owner") + 1], "AardeYamz")
        self.assertEqual(json.loads(r.read["LOG_STDIN"]), [{"repo": "site"}])

    def test_passes_ci_owned_paths(self):
        r = self.sync(CI_OWNED=" src/version.txt  dist ")
        self.assertEqual(json.loads(r.read["LOG_STDIN"]), [{"repo": "site", "ci-owned-paths": ["src/version.txt", "dist"]}])

    def test_no_token_fails(self):
        self.assertNotEqual(self.sync(GH_TOKEN="").returncode, 0)


# Answers the PR lookups of automerge-broker.yml's check, applying --jq like gh does.
CHECK_GH = r"""#!/usr/bin/env bash
args=("$@"); path=""; q=""
for ((i=0; i<${#args[@]}; i++)); do
  case "${args[$i]}" in --jq) q="${args[$((i+1))]}" ;; repos/*) path="${args[$i]}" ;; esac
done
case "$path" in
  */commits/*/pulls) out="$PULLS" ;;
  */pulls/*/commits*) out="$COMMITS" ;;
  */pulls/*) out="$PR" ;;
  *) echo "unexpected: gh $*" >&2; exit 99 ;;
esac
if [ -n "$q" ]; then jq -r "$q" <<< "$out"; else printf '%s' "$out"; fi
"""

DEP = "dependabot[bot]"


def msg(*entries):
    lines = ["Bump things", "", "---", "updated-dependencies:"]
    for name, dep, upd in entries:
        lines += [f"- dependency-name: {name}", f"  dependency-type: {dep}"] + ([f"  update-type: {upd}"] if upd else [])
    return "\n".join(lines + ["...", "", "Signed-off-by: dependabot[bot] <support@github.com>"])


class AutomergeCheckTest(BrokerTest):
    def check(self, pr=None, commits=None, pulls=None, review=""):
        pr = {"user": {"login": DEP}, "base": {"ref": "main"}, "head": {"repo": {"full_name": "o/r"}, "sha": "abc"}, **(pr or {})}
        if commits is None:
            commits = [{"author": {"login": DEP}, "commit": {"verification": {"verified": True},
                        "message": msg(("lodash", "direct:production", "version-update:semver-patch"))}}]
        pulls = [{"number": 5, "state": "open"}] if pulls is None else pulls
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "gh"), "w", encoding="utf-8") as f:
                f.write(CHECK_GH)
            os.chmod(os.path.join(tmp, "gh"), 0o755)
            script = f'export PATH="{tmp}:$PATH"\n' + textwrap.dedent(step("automerge-broker.yml", "Check the PR").split("        run: |\n", 1)[1])
            return self.run_fake(script, GH_REPO="o/r", HEAD_SHA="abc", BASE="main",
                                 PR=json.dumps(pr), COMMITS=json.dumps(commits), PULLS=json.dumps(pulls),
                                 REVIEW=review)

    def outputs(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        return dict(line.split("=", 1) for line in r.read["GITHUB_OUTPUT"].splitlines())

    def commit(self, *entries, author=DEP, verified=True):
        return {"author": {"login": author}, "commit": {"verification": {"verified": verified}, "message": msg(*entries)}}

    def test_a_safe_update_is_merged(self):
        out = self.outputs(self.check())
        self.assertEqual(out, {"number": "5", "names": "lodash", "update-type": "version-update:semver-patch", "safe": "true"})

    def test_grouped_updates_take_the_highest_type(self):
        c = self.commit(("a", "direct:production", "version-update:semver-patch"), ("b", "direct:production", "version-update:semver-minor"))
        out = self.outputs(self.check(commits=[c]))
        self.assertEqual((out["names"], out["update-type"]), ("a, b", "version-update:semver-minor"))

    def test_a_major_bump_is_safe_only_for_a_dev_dependency(self):
        dev = self.commit(("jest", "direct:development", "version-update:semver-major"))
        self.assertEqual(self.outputs(self.check(commits=[dev]))["safe"], "true")
        for dep in ("direct:production", "indirect"):
            prod = self.commit(("a", "direct:production", "version-update:semver-patch"), ("react", dep, "version-update:semver-major"))
            self.assertEqual(self.outputs(self.check(commits=[prod])), {})

    def test_an_update_without_a_type_counts_as_safe(self):
        self.assertEqual(self.outputs(self.check(commits=[self.commit(("x", "direct:production", ""))]))["safe"], "true")

    def test_review_branches_are_left_alone(self):
        def pr(ref):
            return {"head": {"repo": {"full_name": "o/r"}, "sha": "abc", "ref": ref}}
        review = " dependabot/terraform/  dependabot/docker/ "
        for ref in ("dependabot/terraform/x", "dependabot/docker/y"):
            self.assertEqual(self.outputs(self.check(pr=pr(ref), review=review)), {})
        self.assertEqual(self.outputs(self.check(pr=pr("dependabot/npm_and_yarn/z"), review=review))["safe"], "true")

    def test_leaves_anything_else_alone(self):
        cases = [
            {"pr": {"user": {"login": "someone"}}},
            {"pr": {"base": {"ref": "dev"}}},
            {"pr": {"head": {"repo": {"full_name": "fork/r"}, "sha": "abc"}}},
            {"pr": {"head": {"repo": {"full_name": "o/r"}, "sha": "newer"}}},
            {"commits": [self.commit(("a", "direct:production", "version-update:semver-patch"), author="someone")]},
            {"commits": [self.commit(("a", "direct:production", "version-update:semver-patch"), verified=False)]},
            {"commits": [{"author": {"login": DEP}, "commit": {"verification": {"verified": True}, "message": "no list"}}]},
            {"commits": []},
            {"pulls": []},
            {"pulls": [{"number": 5, "state": "closed"}]},
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.outputs(self.check(**case)), {})


if __name__ == "__main__":
    unittest.main()
