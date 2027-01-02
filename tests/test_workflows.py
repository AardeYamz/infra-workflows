"""Runs the logic of the templates that change things (merge, comment, dispatch) against a stand-in `gh`.

selftest.yml cannot run them for real: they would merge PRs and start deploys. Each test takes a step's `if:` or `run:`
from the workflow file itself, so an edit there is what gets tested.
"""
import itertools
import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest

WORKFLOWS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".github", "workflows")
TOOLS = ("bash", "jq")
PATCH, MINOR, MAJOR = ("version-update:semver-" + p for p in ("patch", "minor", "major"))
PROD, DEV = "direct:production", "direct:development"

# Logs each call as one line of JSON, and answers from FAKE_* variables.
FAKE_GH = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- "$@" >> "$FAKE_LOG"
case "$1 $2" in
  "pr merge") exit "${FAKE_MERGE_EXIT:-0}" ;;
  "pr view")  # FAKE_HEADS: one answer per call, the last one repeated
    if [ -n "${FAKE_HEADS:-}" ]; then
      [ -f "$RUNNER_TEMP/heads" ] || printf '%s\n' "$FAKE_HEADS" > "$RUNNER_TEMP/heads"
      line=$(head -n1 "$RUNNER_TEMP/heads")
      # Drop the answer before printing it: a caller reading through <(...) goes on as soon as the line arrives.
      [ "$(wc -l < "$RUNNER_TEMP/heads")" -le 1 ] || sed -i 1d "$RUNNER_TEMP/heads"
      echo "$line"
    else echo "$FAKE_MERGED_BY"; fi ;;
  "pr checks") echo "$FAKE_CHECKS" ;;
  "pr comment") exit "${FAKE_COMMENT_EXIT:-0}" ;;
  "issue close"|"issue edit"|"issue create") ;;
  "api --paginate")
    case "$3" in */issues\?*) printf '%s' "$FAKE_ISSUES"; exit "${FAKE_LIST_EXIT:-0}" ;; esac
    printf '%s' "$FAKE_COMMENT_IDS"; exit "${FAKE_LIST_EXIT:-0}" ;;
  "api -X")  # FAKE_REFUSAL: the first merge is refused with this message
    if [ "$3" = PUT ] && [ -n "${FAKE_REFUSAL:-}" ] && [ ! -f "$RUNNER_TEMP/refused" ]; then
      touch "$RUNNER_TEMP/refused"; echo "gh: $FAKE_REFUSAL" >&2; exit 1
    fi
    exit "${FAKE_PATCH_EXIT:-0}" ;;
  "api repos/"*"/pulls/"*)  # the mergeable_state of the PR
    echo "${FAKE_MERGEABLE_STATE:-clean}" ;;
  "api repos/"*"/comments") exit "${FAKE_COMMENT_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*)  # FAKE_RUNS_BY_SHA: {"<sha>": {"workflow_runs": [...]}}
    if [ -n "${FAKE_RUNS_BY_SHA:-}" ]; then
      sha=${2#*head_sha=}; sha=${sha%%&*}
      jq -r "$4" <<< "$(jq -c --arg s "$sha" '.[$s] // {workflow_runs: []}' <<< "$FAKE_RUNS_BY_SHA")"
    else jq -r "$4" <<< "$FAKE_RUNS"; fi ;;
  "api repos/"*"/actions/workflows/"*"/runs?"*)
    [ -z "${FAKE_RUNS_EXIT:-}" ] || exit "$FAKE_RUNS_EXIT"
    jq -r "$4" <<< "$FAKE_RUNS" ;;
  "workflow run") [ "$3" != "$FAKE_BAD_WORKFLOW" ] ;;
  *) echo "unexpected: gh $*" >&2; exit 99 ;;
esac
"""


def step(workflow, name):
    """The text of one named step."""
    with open(os.path.join(WORKFLOWS, workflow), encoding="utf-8") as f:
        text = f.read()
    found = re.findall(rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |^  \S|\Z)", text, re.M | re.S)
    assert len(found) == 1, f"{workflow}: expected one step named {name!r}, found {len(found)}"
    return found[0]


def condition(workflow, name, context):
    """Evaluates a step's `if:` (only ==, !=, && and ||) with the given context values."""
    m = re.search(r"^        if: (?:>-\n((?:          .*\n)+)|(.*)\n)", step(workflow, name), re.M)
    expr = " ".join((m.group(1) or m.group(2)).split())
    expr = re.sub(r"\b(?:inputs|steps)\.[\w.-]+", lambda v: f"context[{v.group()!r}]", expr)
    return eval(expr.replace("&&", " and ").replace("||", " or "), {"__builtins__": {}}, {"context": context})


class AutoMergeRulesTest(unittest.TestCase):
    def test_which_updates_each_mode_merges(self):
        for update, kind, required in itertools.product((PATCH, MINOR, MAJOR), (PROD, DEV, "indirect"), ("", "CI")):
            context = {"inputs.required-workflow": required, "steps.metadata.outputs.update-type": update,
                       "steps.metadata.outputs.dependency-type": kind}
            safe = update != MAJOR or kind == DEV
            with self.subTest(update=update, kind=kind, required=required):
                got = [condition("dependabot-auto-merge.yml", name, context)
                       for name in ("Comment that the jobs passed", "Merge a safe update that passed CI", "Wait for CI, then merge safe updates")]
                self.assertEqual(got, [safe and not required, safe and not required, safe and bool(required)])

    def test_comment_only_after_a_merge_step_succeeded(self):
        for first, second in itertools.product(("success", "failure", "skipped"), repeat=2):
            context = {"steps.merge-after-ci.outcome": first, "steps.merge-polled.outcome": second}
            with self.subTest(first=first, second=second):
                self.assertEqual(condition("dependabot-auto-merge.yml", "Comment that the PR was auto-merged", context),
                                 "success" in (first, second))


# Answers HCP Terraform's workspace and run list calls, logging each command line.
FAKE_CURL = r"""#!/usr/bin/env bash
echo "$*" >> "$FAKE_CURL_LOG"
case "${@: -1}" in
  */organizations/*) echo '{"data":{"id":"ws-1"}}' ;;
  */runs\?*) printf '%s' "$FAKE_TF_RUNS" ;;
  *) exit 99 ;;
esac
"""


# Logs the arguments and the credentials in its environment.
FAKE_NPX = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- npx "$@" ${CLOUDFLARE_API_TOKEN:+"token=$CLOUDFLARE_API_TOKEN"} \
  ${CLOUDFLARE_ACCOUNT_ID:+"account=$CLOUDFLARE_ACCOUNT_ID"} ${VERCEL_TOKEN:+"vercel=$VERCEL_TOKEN"} >> "$FAKE_LOG"
[ -z "${FAKE_UPLOAD_EXIT:-}" ] || [ "$4" != upload ] || exit "$FAKE_UPLOAD_EXIT"
[ -z "${WRANGLER_OUTPUT_FILE_PATH:-}" ] || printf '%s' "${FAKE_WRANGLER_OUTPUT:-}" > "$WRANGLER_OUTPUT_FILE_PATH"
"""


def action_script(action):
    """The script of a composite action's one `run:` step."""
    with open(os.path.join(WORKFLOWS, "..", "..", action, "action.yml"), encoding="utf-8") as f:
        found = re.findall(r"^      run: \|(?: #.*)?\n((?:        .*\n)+)", f.read(), re.M)
    assert len(found) == 1, f"{action}: expected one run block, found {len(found)}"
    return textwrap.dedent(found[0])


class StepTest(unittest.TestCase):
    """Base class: runs one step's script the way the runner does, with `gh`, `curl`, `npx` and `sleep` replaced."""

    workflow = None

    @classmethod
    def setUpClass(cls):
        missing = [t for t in TOOLS if not shutil.which(t)]
        if missing and os.environ.get("CI"):
            raise AssertionError(f"CI must run these tests, but {missing} is not installed")
        if missing:
            raise unittest.SkipTest(f"not installed: {missing}")

    def run_step(self, name, **env):
        return self.run_script(textwrap.dedent(step(self.workflow, name).split("        run: |\n", 1)[1]), **env)

    def run_script(self, script, **env):
        with tempfile.TemporaryDirectory() as tmp:
            for tool, body in (("gh", FAKE_GH), ("npx", FAKE_NPX), ("curl", FAKE_CURL), ("sleep", "#!/usr/bin/env bash\n")):
                with open(os.path.join(tmp, tool), "w", encoding="utf-8") as f:
                    f.write(body)
                os.chmod(os.path.join(tmp, tool), 0o755)
            files = {n: os.path.join(tmp, n) for n in ("FAKE_LOG", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
            files["FAKE_CURL_LOG"] = os.path.join(tmp, "FAKE_CURL_LOG")
            for path in files.values():
                open(path, "w").close()
            full = dict(os.environ, RUNNER_TEMP=tmp, PATH=tmp + os.pathsep + os.environ["PATH"], **files, **env)
            r = subprocess.run(["bash", "-e", "-c", script], env=full, capture_output=True, text=True, timeout=60)
            with open(files["FAKE_LOG"], encoding="utf-8") as f:
                r.calls = [json.loads(line) for line in f]
            with open(files["GITHUB_OUTPUT"], encoding="utf-8") as f:
                r.outputs = f.read().split()
            with open(files["GITHUB_STEP_SUMMARY"], encoding="utf-8") as f:
                r.summary = f.read()
            with open(files["FAKE_CURL_LOG"], encoding="utf-8") as f:
                r.curls = f.read()
        self.assertNotIn("unexpected: gh", r.stderr)
        return r

    @staticmethod
    def made(result, *command):
        return [c for c in result.calls if c[:len(command)] == list(command)]


class MergeAfterCiTest(StepTest):
    workflow = "dependabot-auto-merge.yml"
    env = {"PR_URL": "url", "HEAD_SHA": "abc", "METHOD": "squash"}

    def test_merges_only_the_tested_commit(self):
        r = self.run_step("Merge a safe update that passed CI", **self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.calls, [["pr", "merge", "--squash", "--match-head-commit", "abc", "url"]])

    def test_a_refused_merge_fails_the_step(self):
        r = self.run_step("Merge a safe update that passed CI", **self.env, FAKE_MERGE_EXIT="1")
        self.assertNotEqual(r.returncode, 0)

    def test_an_unknown_merge_method_merges_nothing(self):
        r = self.run_step("Merge a safe update that passed CI", **dict(self.env, METHOD="admin"))
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.calls, [])


class MergePolledTest(StepTest):
    workflow = "dependabot-auto-merge.yml"

    def poll(self, *checks):
        rows = [{"workflow": w, "bucket": b, "name": "job"} for w, b in checks]
        return self.run_step("Wait for CI, then merge safe updates", PR_URL="url", REQUIRED="CI", METHOD="squash",
                             WAIT_MINUTES="1", GITHUB_WORKFLOW="Auto-merge", FAKE_CHECKS=json.dumps(rows),
                             FAKE_HEADS="abc")

    def test_merges_when_everything_else_passed(self):
        r = self.poll(("CI", "pass"), ("Other", "skipping"), ("Auto-merge", "pending"))
        self.assertEqual(r.returncode, 0, r.stderr)
        (merge,) = self.made(r, "pr", "merge")
        self.assertIn("--match-head-commit", merge)
        self.assertIn("abc", merge)

    def test_never_merges_otherwise(self):
        for checks in ([("CI", "fail")], [("CI", "cancel")], [("CI", "pass"), ("Other", "fail")],
                       [("CI", "pending")], [("CI", "pass"), ("Other", "pending")], [("Other", "pass")], []):
            with self.subTest(checks=checks):
                r = self.poll(*checks)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(self.made(r, "pr", "merge"), [])
                # A failed or cancelled check stops the wait at once instead of after the timeout.
                stopped = any(bucket in ("fail", "cancel") for _, bucket in checks)
                self.assertEqual(len(self.made(r, "pr", "checks")) == 1, stopped)


class MergeCommentTest(StepTest):
    workflow = "dependabot-auto-merge.yml"

    def report(self, **fake):
        env = {"PR_URL": "url", "PR_NUMBER": "1", "HEAD_SHA": "abc", "REQUIRED": "", "METHOD": "squash",
               "NAMES": "@types/node, vite", "UPDATE_TYPE": PATCH, "RUN_URL": "run-url", "GITHUB_REPOSITORY": "o/r",
               "GITHUB_WORKFLOW": "CI", "FAKE_MERGED_BY": "app/github-actions", "FAKE_COMMENT_IDS": ""}
        return self.run_step("Comment that the PR was auto-merged", **dict(env, **fake))

    def test_comments_what_was_merged_without_mentioning_anyone(self):
        r = self.report()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.outputs, ["merged=true"])
        (comment,) = self.made(r, "pr", "comment")
        for text in ("`@types/node`, `vite`", "abc", "run-url", "`CI` workflow"):
            self.assertIn(text, comment[-1])

    def test_claims_nothing_when_someone_else_merged(self):
        r = self.report(FAKE_MERGED_BY="someone")
        self.assertEqual((r.returncode, r.outputs, self.made(r, "pr", "comment")), (0, [], []))

    def test_updates_the_earlier_comment_instead_of_adding_one(self):
        r = self.report(FAKE_COMMENT_IDS="7\n9")
        self.assertEqual((r.returncode, r.outputs, self.made(r, "pr", "comment")), (0, ["merged=true"], []))
        (edit,) = self.made(r, "api", "-X", "PATCH")
        self.assertEqual(edit[3], "repos/o/r/issues/comments/7")
        self.assertIn("Auto-merged", " ".join(edit))

    def test_a_failed_comment_still_reports_the_merge(self):
        r = self.report(FAKE_COMMENT_EXIT="1")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.outputs, ["merged=true"])


class CommentBeforeMergeTest(StepTest):
    workflow = "dependabot-auto-merge.yml"

    def comment(self, **fake):
        env = {"PR_URL": "url", "PR_NUMBER": "1", "HEAD_SHA": "abc", "METHOD": "squash", "RUN_URL": "run-url",
               "GITHUB_REPOSITORY": "o/r", "GITHUB_WORKFLOW": "CI", "FAKE_COMMENT_IDS": ""}
        return self.run_step("Comment that the jobs passed", **dict(env, **fake))

    def test_comments_before_the_merge(self):
        r = self.comment()
        self.assertEqual(r.returncode, 0, r.stderr)
        (comment,) = self.made(r, "pr", "comment")
        for text in ("<!-- dependabot-auto-merge -->", "`CI` workflow passed", "abc", "run-url"):
            self.assertIn(text, comment[-1])
        with open(os.path.join(WORKFLOWS, self.workflow), encoding="utf-8") as f:
            text = f.read()
        self.assertLess(text.index("- name: Comment that the jobs passed"), text.index("- name: Merge a safe update"))

    def test_a_rerun_updates_its_comment(self):
        r = self.comment(FAKE_COMMENT_IDS="7")
        self.assertEqual((r.returncode, self.made(r, "pr", "comment")), (0, []), r.stderr)
        self.assertEqual(self.made(r, "api", "-X", "PATCH")[0][3], "repos/o/r/issues/comments/7")

    def test_a_failed_comment_does_not_stop_the_merge(self):
        self.assertIn("        continue-on-error: true\n", step(self.workflow, "Comment that the jobs passed"))


class BumpConsumersMergeTest(StepTest):
    """bump-consumers.yml carries its own copy of the wait loop."""
    workflow = "bump-consumers.yml"

    def merge(self, *conclusions, **fake):
        runs = [{"workflow_id": i, "event": "pull_request", "run_number": 1, "run_attempt": 3, "name": f"W{i}", "conclusion": c,
                 "html_url": f"https://run/{i}"} for i, c in enumerate(conclusions)]
        env = {"REPO": "o/r", "PR": "1", "BRANCH": "b", "METHOD": "squash", "WAIT_MINUTES": "1", "RUN_URL": "run-url",
               "FAKE_RUNS": json.dumps({"workflow_runs": runs}), "FAKE_MERGED_BY": "open abc", "FAKE_COMMENT_IDS": "",
               "MAX_ATTEMPTS": "3"}  # the step env: of bump-consumers.yml
        r = self.run_step("Wait for the PR's workflow runs, then merge", **dict(env, **fake))
        comments = self.made(r, "api", "repos/o/r/issues/1/comments")
        return r, comments, self.made(r, "pr", "merge")

    def test_comments_the_passed_runs_then_merges(self):
        r, comments, merges = self.merge("success", "skipped")
        self.assertEqual((r.returncode, len(comments), len(merges)), (0, 1, 1), r.stderr)
        self.assertLess(r.calls.index(comments[0]), r.calls.index(merges[0]))
        for text in ("<!-- bump-auto-merge:abc -->", "[W0](https://run/0) (pull_request): success", "W1", "run-url"):
            self.assertIn(text, " ".join(comments[0]))
        self.assertIn("abc", merges[0])

    def test_a_rerun_does_not_comment_twice(self):
        r, comments, merges = self.merge("success", FAKE_COMMENT_IDS="7")
        self.assertEqual((r.returncode, comments, len(merges)), (0, [], 1), r.stderr)

    def test_a_failed_comment_still_merges(self):
        for fake in ({"FAKE_COMMENT_EXIT": "1"}, {"FAKE_LIST_EXIT": "1"}):
            with self.subTest(fake=fake):
                r, _, merges = self.merge("success", **fake)
                self.assertEqual((r.returncode, len(merges)), (0, 1), r.stderr)
                self.assertIn("::warning::", r.stdout)

    def puts(self, r):
        return self.made(r, "api", "-X", "PUT")

    def test_a_merge_refused_for_a_check_not_reported_yet_is_retried(self):
        r, _, _ = self.merge("success", FAKE_MERGE_EXIT="1",
                             FAKE_REFUSAL='Required status check "ci / gate" is expected. (HTTP 405)')
        self.assertEqual((r.returncode, len(self.puts(r))), (0, 2), r.stderr + r.stdout)
        self.assertIn("have not reported", r.stdout)

    def test_several_checks_not_reported_yet_are_retried(self):
        r, _, _ = self.merge("success", FAKE_MERGE_EXIT="1", FAKE_MERGEABLE_STATE="unknown",
                             FAKE_REFUSAL="3 of 3 required status checks are expected. (HTTP 405)")
        self.assertEqual((r.returncode, len(self.puts(r))), (0, 2), r.stderr + r.stdout)

    def test_a_merge_refused_for_another_reason_fails(self):
        r, _, _ = self.merge("success", FAKE_MERGE_EXIT="1", FAKE_REFUSAL="Changes must be made through a queue")
        self.assertEqual((r.returncode, len(self.puts(r))), (1, 1), r.stderr + r.stdout)
        self.assertIn("::error::", r.stdout)

    def test_a_branch_behind_is_updated_then_merged(self):
        for refusal in ("3 of 3 required status checks are expected. (HTTP 405)",
                        'Required status check "ci / gate" is expected. (HTTP 405)'):
            with self.subTest(refusal=refusal):
                r, _, _ = self.merge("success", FAKE_MERGE_EXIT="1", FAKE_REFUSAL=refusal, FAKE_MERGEABLE_STATE="behind")
                self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
                update = ["api", "-X", "PUT", "repos/o/r/pulls/1/update-branch", "-f", "expected_head_sha=abc", "--silent"]
                self.assertIn(update, self.puts(r))
                # updated between the refused merge and the one that works
                self.assertEqual([c[3].rsplit("/", 1)[1] for c in self.puts(r)], ["merge", "update-branch", "merge"])

    def test_a_failed_run_neither_comments_nor_merges(self):
        r, comments, merges = self.merge("success", "failure")
        self.assertEqual((r.returncode, comments, merges), (1, [], []))

    def test_a_run_cancelled_by_a_newer_commit_waits_for_that_commit(self):
        def runs(c):
            return {"workflow_runs": [{"workflow_id": 0, "event": "pull_request", "run_number": 1, "run_attempt": 3, "name": "CI",
                                       "conclusion": c, "html_url": "https://run/0"}]}
        r, _, merges = self.merge(FAKE_HEADS="open abc\nopen def",
                                  FAKE_RUNS_BY_SHA=json.dumps({"abc": runs("cancelled"), "def": runs("success")}))
        self.assertEqual((r.returncode, len(merges)), (0, 1), r.stderr)
        self.assertIn("def", merges[0])
        self.assertIn("::warning::o/r#1: runs on abc did not pass, but def replaced it", r.stdout)

    def test_a_cancelled_run_on_the_current_commit_still_fails(self):
        r, comments, merges = self.merge("success", "cancelled")
        self.assertEqual((r.returncode, comments, merges), (1, [], []))
        self.assertIn("::error::", r.stdout)


class SyncClockTest(StepTest):
    workflow = "sync-clock.yml"

    def tick(self, *conclusions, **fake):
        runs = json.dumps({"workflow_runs": [{"conclusion": c} for c in conclusions]})
        r = self.run_step("Start the sync, unless one ran in the last 6 hours",
                          **dict({"OWNER": "o", "FAKE_RUNS": runs, "FAKE_BAD_WORKFLOW": ""}, **fake))
        return r, self.made(r, "workflow", "run")

    def test_starts_the_sync_when_none_ran(self):
        for runs in ((), ("failure", "cancelled")):  # one that did not work does not count
            with self.subTest(runs=runs):
                r, started = self.tick(*runs)
                self.assertEqual((r.returncode, len(started)), (0, 1), r.stderr)
                self.assertIn("task=sync-prs", started[0])

    def test_waits_while_a_run_is_recent_or_in_progress(self):
        for run in ("success", None):
            with self.subTest(run=run):
                r, started = self.tick("failure", run)
                self.assertEqual((r.returncode, started), (0, []), r.stderr)

    def test_a_failed_lookup_fails_the_step(self):
        r, started = self.tick(FAKE_RUNS_EXIT="1")
        self.assertEqual((r.returncode != 0, started), (True, []))


class DispatchAfterMergeTest(StepTest):
    workflow = "dispatch-after-merge.yml"

    def dispatch(self, workflows, bad=""):
        r = self.run_step("Dispatch the workflows on the default branch", WORKFLOWS=workflows, REF="main",
                          FAKE_BAD_WORKFLOW=bad)
        return r, [c[2] for c in self.made(r, "workflow", "run")]

    def test_starts_each_workflow_on_the_default_branch(self):
        r, started = self.dispatch("a.yml\nb.yml c.yml\n")
        self.assertEqual((r.returncode, started), (0, ["a.yml", "b.yml", "c.yml"]), r.stderr)
        self.assertTrue(all(c[3:] == ["--ref", "main"] for c in r.calls))

    def test_one_failure_fails_the_step_after_trying_the_rest(self):
        r, started = self.dispatch("a.yml b.yml", bad="a.yml")
        self.assertEqual((r.returncode, started), (1, ["a.yml", "b.yml"]))

    def test_nothing_to_start_is_an_error(self):
        r, started = self.dispatch(" ")
        self.assertEqual((r.returncode, started), (1, []))


class TerraformRunLinkTest(StepTest):
    workflow = "terraform-tag.yml"
    runs = "https://app.terraform.io/app/my-org/workspaces/my-ws/runs"
    main_tf = """terraform {
  cloud {
    organization = "my-org"
    workspaces {
      name = "my-ws"
    }
  }
}
"""

    @staticmethod
    def run_list(*runs):
        """The API's answer for (run id, commit, plan-only) runs."""
        data, included = [], []
        for run, sha, plan_only in runs:
            data.append({"id": run, "attributes": {"plan-only": plan_only},
                         "relationships": {"configuration-version": {"data": {"id": "cv-" + run}}}})
            included.append({"id": "cv-" + run, "type": "configuration-versions",
                             "relationships": {"ingress-attributes": {"data": {"id": "ia-" + run}}}})
            included.append({"id": "ia-" + run, "type": "ingress-attributes", "attributes": {"commit-sha": sha}})
        return json.dumps({"data": data, "included": included})

    def link(self, token="secret-token", runs="", tf=None):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, "main.tf"), "w", encoding="utf-8") as f:
                f.write(self.main_tf if tf is None else tf)
            r = self.run_step("Link the HCP Terraform run", TF_API_TOKEN=token, TF_DIR=root, SHA="abc", FAKE_TF_RUNS=runs)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def test_links_the_applyable_run_of_this_commit(self):
        r = self.link(runs=self.run_list(("run-other", "def", False), ("run-spec", "abc", True), ("run-mine", "abc", False)))
        self.assertIn(f"({self.runs}/run-mine)", r.summary)
        self.assertNotIn("secret-token", r.curls + r.stdout + r.summary)

    def test_links_the_run_list_when_no_run_matches(self):
        r = self.link(runs=self.run_list(("run-other", "def", False)))
        self.assertIn(f"({self.runs})", r.summary)
        self.assertIn("::warning::", r.stdout)

    def test_links_the_run_list_when_the_api_answers_nonsense(self):
        r = self.link(runs="<html>")
        self.assertIn(f"({self.runs})", r.summary)

    def test_without_a_token_calls_nothing(self):
        r = self.link(token="")
        self.assertIn(f"({self.runs})", r.summary)
        self.assertEqual(r.curls, "")
        self.assertNotIn("::warning::", r.stdout)

    def test_no_cloud_block_means_no_link(self):
        r = self.link(tf='terraform {}\n')
        self.assertEqual(r.summary, "")
        self.assertEqual(r.curls, "")


class PreviewDeploySettingsTest(StepTest):
    workflow = "preview-deploy.yml"

    def test_needs_exactly_one_known_way_to_deploy(self):
        for provider, command, ok in (("cloudflare", "", 0), ("vercel", "", 0), ("pages", "", 0), ("", "deploy", 0),
                                      ("", "", 1), ("cloudflare", "deploy", 1), ("netlify", "", 1)):
            r = self.run_step("Check the deploy settings", PROVIDER=provider, DEPLOY=command)
            self.assertEqual(r.returncode, ok, (provider, command, r.stdout))

    def test_each_provider_has_its_action(self):
        for provider in ("cloudflare", "vercel"):
            text = step(self.workflow, f"Deploy to {provider.title()}")
            self.assertIn(f"        if: inputs.provider == '{provider}'\n", text)
            self.assertIn(f"        uses: $/deploy-{provider}\n", text)
            self.assertTrue(action_script(f"deploy-{provider}"))

    def test_pages_uploads_an_artifact_named_by_attempt(self):
        self.assertIn('"name=github-pages-$GITHUB_RUN_ATTEMPT"', step(self.workflow, "Name the Pages artifact"))
        text = step(self.workflow, "Upload the Pages artifact")
        self.assertIn("        if: inputs.provider == 'pages'\n", text)
        self.assertIn("          name: ${{ steps.pages.outputs.name }}\n          path: site\n", text)


class PreviewDataOnlyTest(StepTest):
    workflow = "preview-deploy.yml"

    def check(self, **env):
        base = {"DATA": "", "BUILD": "", "OUTPUT": "", "BUILD_WORKFLOW": ""}
        return self.run_step("Check where the PR builds come from", **{**base, **env}).returncode

    def test_needs_builds_or_data(self):
        data = {"DATA": "src", "BUILD": "make", "OUTPUT": "dist"}
        self.assertEqual(self.check(BUILD_WORKFLOW="pr.yml"), 0)
        self.assertEqual(self.check(**data), 0)
        self.assertEqual(self.check(), 1)
        self.assertEqual(self.check(**{**data, "OUTPUT": ""}), 1)

    def test_builds_each_pr_from_its_data_with_the_default_branchs_code(self):
        text = step(self.workflow, "Build and stage site/ from PR data")
        script = textwrap.dedent(text.split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as root:
            repo, temp, bin_dir = (os.path.join(root, d) for d in ("repo", "temp", "bin"))
            for d in (repo, temp, bin_dir):
                os.mkdir(d)

            def git(*args):
                return subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                                      check=True, capture_output=True, text=True).stdout.strip()

            def write(name, content):
                path = os.path.join(repo, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)

            def commit():
                git("add", "-A")
                git("commit", "-qm", "c")
                return git("rev-parse", "HEAD")

            git("init", "-qb", "main")
            write("src/page", "main")
            write("build.sh", 'mkdir dist; cp src/page dist/index.html; echo "${GH_TOKEN:-none}" > dist/token; echo "${PREVIEW_PR:-main}" > dist/pr; cat node_modules/pkg/v > dist/pkg\n')
            write("node_modules/pkg/v", "shared")  # not committed: the default branch's installed packages
            with open(os.path.join(repo, ".git", "info", "exclude"), "a", encoding="utf-8") as f:
                f.write("node_modules\n")
            base = commit()
            git("checkout", "-qb", "good")
            write("src/page", "pr")
            write("build.sh", "exit 1\n")  # the PR's own build code must not run
            good = commit()
            git("checkout", "-qb", "link", base)
            os.symlink("/etc/hostname", os.path.join(repo, "src", "link"))
            link = commit()
            git("checkout", "-qb", "broken", base)
            git("rm", "-q", "src/page")
            broken = commit()
            git("checkout", "-q", "main")
            with open(os.path.join(bin_dir, "gh"), "w", encoding="utf-8") as f:
                f.write(f"#!/bin/sh\nprintf '1 {good}\\n2 {link}\\n3 {broken}\\n'\n")
            os.chmod(os.path.join(bin_dir, "gh"), 0o755)
            env = {**os.environ, "PATH": bin_dir + os.pathsep + os.environ["PATH"], "RUNNER_TEMP": temp,
                   "GH_TOKEN": "secret", "DATA": "src", "BUILD": "sh build.sh", "PR_PATH": "pull/{n}",
                   "MAIN_OUTPUT": "dist", "MAIN_DEST": "", "RUN_URL": "run"}
            r = subprocess.run(["bash", "-e", "-c", script], cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

            def read(path):
                with open(path, encoding="utf-8") as f:
                    return f.read().strip()

            site = os.path.join(repo, "site")
            self.assertEqual(read(os.path.join(site, "index.html")), "main")
            self.assertEqual(read(os.path.join(site, "pull", "1", "index.html")), "pr")
            self.assertEqual(read(os.path.join(site, "pull", "1", "token")), "none")
            self.assertEqual(read(os.path.join(site, "pull", "1", "pkg")), "shared")
            self.assertEqual((read(os.path.join(site, "pr")), read(os.path.join(site, "pull", "1", "pr"))), ("main", "1"))
            self.assertEqual(os.listdir(os.path.join(site, "pull")), ["1"])
            self.assertEqual(read(os.path.join(temp, "live.txt")), f"1 {good[:7]}")
            self.assertEqual(read(os.path.join(temp, "skipped.txt")), f"3 {broken[:7]} run")


class PreviewIndexTest(StepTest):
    def build(self, path, pr_path, previews, open_prs, theme='{"version": "v1"}', title="A & B", main_url=""):
        with tempfile.TemporaryDirectory() as root:
            temp, bin_dir, site = (os.path.join(root, d) for d in ("temp", "bin", "site"))
            for d in (temp, bin_dir, site):
                os.mkdir(d)
            for name, content in (("theme.json", theme), ("site/.previews", previews), ("open.json", json.dumps(open_prs))):
                with open(os.path.join(root, name), "w", encoding="utf-8") as f:
                    f.write(content)
            with open(os.path.join(bin_dir, "gh"), "w", encoding="utf-8") as f:
                f.write(f"#!/bin/sh\ncat {os.path.join(root, 'open.json')}\n")
            os.chmod(os.path.join(bin_dir, "gh"), 0o755)
            env = {**os.environ, "PATH": bin_dir + os.pathsep + os.environ["PATH"], "RUNNER_TEMP": temp, "INDEX": path,
                   "PR_PATH": pr_path, "TITLE": title, "MAIN_URL": main_url,
                   "SRC": os.path.join(WORKFLOWS, "..", "..", "preview-index")}
            r = subprocess.run(["bash", "-c", action_script("preview-index")], cwd=root, env=env, capture_output=True,
                               text=True)
            files = {}
            for name in ("index.html", "prs.json"):
                file = os.path.join(site, path, name)
                if os.path.exists(file):
                    with open(file, encoding="utf-8") as f:
                        files[name] = f.read()
            return r, files

    def pr(self, number, draft=False, review=None, requests=0, merge="CLEAN"):
        return {"number": number, "title": f"T{number}", "author": {"login": "me"}, "headRefName": "b", "isDraft": draft,
                "updatedAt": "2026-01-01T00:00:00Z", "url": "u", "reviewDecision": review,
                "reviewRequests": [{"login": f"r{i}"} for i in range(requests)], "mergeStateStatus": merge}

    def test_lists_only_open_prs_with_a_preview(self):
        r, files = self.build("a/pulls", "a/pull/{n}", "12 abc1234\n7 deadbee\n",
                              [self.pr(12, True, review="CHANGES_REQUESTED", requests=2, merge="DIRTY"), self.pr(13)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = json.loads(files["prs.json"])
        self.assertEqual([(x["number"], x["sha"], x["draft"], x["preview"], x["review"], x["requests"], x["merge"])
                          for x in rows],
                         [(12, "abc1234", True, "../pull/12/", "CHANGES_REQUESTED", 2, "DIRTY")])
        self.assertIn("<title>A & B</title>", files["index.html"])
        self.assertIn('<h1 class="yl-title">A & B</h1>', files["index.html"])
        self.assertIn("/v1/yl-theme.css", files["index.html"])
        self.assertNotIn("{{", files["index.html"])

    def test_main_url_links_the_title(self):
        r, files = self.build("a/pulls", "a/pull/{n}", "12 abc1234\n", [self.pr(12)],
                              main_url="https://example.test/app/?a=1&b=2")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("<title>A & B</title>", files["index.html"])
        self.assertIn('<h1 class="yl-title"><a href="https://example.test/app/?a=1&amp;b=2">A & B</a></h1>',
                      files["index.html"])
        self.assertNotIn("{{", files["index.html"])

    def test_refuses_an_unsafe_main_url(self):
        for url in ("javascript:alert(1)", "//example.test/", 'https://example.test/"x', "https://example.test/a b"):
            self.assertEqual(self.build(".", "pr-{n}", "", [], main_url=url)[0].returncode, 1, url)

    def test_page_at_the_site_root(self):
        r, files = self.build(".", "pr-{n}", "12 abc1234\n", [self.pr(12)])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(files["prs.json"])[0]["preview"], "pr-12/")

    def test_refuses_a_folder_outside_site_and_a_missing_theme(self):
        for path in ("../x", "/x", "a/../.."):
            self.assertEqual(self.build(path, "pr-{n}", "", [])[0].returncode, 1, path)
        self.assertEqual(self.build(".", "pr-{n}", "", [], theme="{}")[0].returncode, 1)


class CloudflareDeployTest(StepTest):
    def deploy(self, **env):
        base = {"CLOUDFLARE_API_TOKEN": "tok", "CLOUDFLARE_ACCOUNT_ID": "acc", "WRANGLER_VERSION": "1.2.3",
                "ACCESS_GATED": "false", "ACCESS_AUD": "", "KEEP_ROUTES": "false"}
        return self.run_script(action_script("deploy-cloudflare"), **{**base, **env})

    def test_public_site_deploys_with_the_given_wrangler(self):
        r = self.deploy(ACCESS_AUD="ignored")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.calls, [["npx", "--yes", "wrangler@1.2.3", "deploy", "token=tok", "account=acc"]])

    def test_gated_site_passes_the_audiences(self):
        r = self.deploy(ACCESS_GATED="true", ACCESS_AUD="a,b")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(r.calls[0][:6], ["npx", "--yes", "wrangler@1.2.3", "deploy", "--var", "ACCESS_AUD:a,b"])

    def test_keep_routes_uploads_a_version_then_makes_it_live(self):
        vid = "d393d329-80dc-4f08-a9a2-fe290553b615"
        out = '{"type":"wrangler-session","version":1}\n{"type":"version-upload","version_id":"%s"}\n' % vid
        r = self.deploy(KEEP_ROUTES="true", ACCESS_GATED="true", ACCESS_AUD="a,b", FAKE_WRANGLER_OUTPUT=out)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual([c[2:6] for c in r.calls], [["wrangler@1.2.3", "versions", "upload", "--var"],
                                                     ["wrangler@1.2.3", "versions", "deploy", vid + "@100%"]])
        self.assertIn("ACCESS_AUD:a,b", r.calls[0])
        self.assertIn("--yes", r.calls[1][6:])

    def test_keep_routes_makes_nothing_live_without_a_version(self):
        for env in ({"FAKE_WRANGLER_OUTPUT": ""}, {"FAKE_WRANGLER_OUTPUT": '{"type":"version-upload","version_id":null}'},
                    {"FAKE_WRANGLER_OUTPUT": '{"type":"version-upload","version_id":"x --name other"}'}, {"FAKE_UPLOAD_EXIT": "1"}):
            r = self.deploy(KEEP_ROUTES="true", **env)
            self.assertNotEqual(r.returncode, 0, env)
            self.assertEqual(len(r.calls), 1, env)

    def test_missing_settings_stop_the_deploy(self):
        for env in ({"ACCESS_GATED": "true"}, {"CLOUDFLARE_API_TOKEN": ""}, {"CLOUDFLARE_ACCOUNT_ID": ""}):
            r = self.deploy(**env)
            self.assertEqual((r.returncode, r.calls), (1, []), env)


class VercelDeployTest(StepTest):
    def deploy(self, **env):
        base = {"VERCEL_TOKEN": "tok", "VERCEL_ORG_ID": "org", "VERCEL_PROJECT_ID": "proj",
                "VERCEL_CLI_VERSION": "1.2.3", "CLOUDFLARE_API_TOKEN": "", "CLOUDFLARE_ACCOUNT_ID": ""}
        return self.run_script(action_script("deploy-vercel"), **{**base, **env})

    def test_deploys_site_with_the_given_cli(self):
        r = self.deploy()
        self.assertEqual(r.returncode, 0, r.stdout)
        # The token reaches the CLI through the environment: nothing in the arguments shows it.
        self.assertEqual(r.calls, [["npx", "--yes", "vercel@1.2.3", "deploy", "site", "--prod", "--yes", "vercel=tok"]])
        self.assertNotIn("--token", r.calls[0])

    def test_missing_settings_stop_the_deploy(self):
        for env in ({"VERCEL_TOKEN": ""}, {"VERCEL_ORG_ID": ""}, {"VERCEL_PROJECT_ID": ""}):
            r = self.deploy(**env)
            self.assertEqual((r.returncode, r.calls), (1, []), env)


class GitleaksRangeTest(StepTest):
    """ci.yml's gitleaks step scans only the commits a run adds, and the whole history when it cannot tell which."""

    workflow = "ci.yml"

    def setUp(self):
        self.repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo)
        git = lambda *a: subprocess.run(["git", "-C", self.repo, "-c", "user.name=t", "-c", "user.email=t@t", *a],
                                        check=True, capture_output=True, text=True).stdout.strip()
        git("init", "-q", "-b", "main")
        git("commit", "-q", "--allow-empty", "-m", "base")
        self.base = git("rev-parse", "HEAD")
        git("commit", "-q", "--allow-empty", "-m", "new")
        self.head = git("rev-parse", "HEAD")

    def range_for(self, event, base="", before=""):
        script = f"cd {self.repo}\n" + textwrap.dedent(step(self.workflow, "Which commits to scan").split("        run: |\n", 1)[1])
        r = self.run_script(script, EVENT=event, BASE=base, BEFORE=before, AFTER=self.head, DEFAULT_BRANCH="main")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.outputs

    def test_a_pull_request_scans_its_own_commits(self):
        self.assertEqual(self.range_for("pull_request", base=self.base), [f"log-opts={self.base}..HEAD"])

    def test_a_push_scans_the_pushed_commits(self):
        self.assertEqual(self.range_for("push", before=self.base), [f"log-opts={self.base}..{self.head}"])

    def test_unknown_or_missing_commits_scan_everything(self):
        for before in ("0" * 40, "deadbeef" * 5, ""):
            self.assertEqual(self.range_for("push", before=before), ["log-opts="], before)
        self.assertEqual(self.range_for("workflow_dispatch"), ["log-opts="])


class GateTest(StepTest):
    """ci.yml's gate fails when an enabled gitleaks scan did not succeed."""

    workflow = "ci.yml"
    JOBS = ("DIAGRAMS", "PRETTIER", "ACTIONLINT", "ZIZMOR", "GITLEAKS", "OSV_SCANNER", "SAST", "CODEQL", "DEPENDENCY_REVIEW", "BRANCH_LIMIT",
            "TEST", "TESTS")

    def gate(self, gitleaks_enabled, gitleaks_result):
        env = {f"ENABLED_{j}": "false" for j in self.JOBS}
        env.update({f"RESULT_{j}": "skipped" for j in self.JOBS}, RESULT_CHANGES="skipped", REQUIRED="", EVENT="pull_request",
                   CODE="", ENABLED_GITLEAKS=gitleaks_enabled, RESULT_GITLEAKS=gitleaks_result)
        return self.run_step("Every required job succeeded", **env).returncode

    def gate_with(self, **env):
        """The gate's exit code with every job off and skipped, then `env` applied on top."""
        base = {f"ENABLED_{j}": "false" for j in self.JOBS}
        base.update({f"RESULT_{j}": "skipped" for j in self.JOBS}, RESULT_CHANGES="skipped", REQUIRED="", EVENT="pull_request",
                    CODE="")
        base.update(env)
        return self.run_step("Every required job succeeded", **base).returncode

    def test_a_failed_branch_limit_blocks_even_when_not_required(self):
        self.assertEqual(self.gate_with(RESULT_BRANCH_LIMIT="failure"), 1)

    def test_an_enabled_branch_limit_must_pass_on_a_pull_request(self):
        self.assertEqual(self.gate_with(ENABLED_BRANCH_LIMIT="true", RESULT_BRANCH_LIMIT="skipped"), 1)
        self.assertEqual(self.gate_with(ENABLED_BRANCH_LIMIT="true", RESULT_BRANCH_LIMIT="success"), 0)

    def test_a_skipped_branch_limit_outside_a_pull_request_passes(self):
        self.assertEqual(self.gate_with(ENABLED_BRANCH_LIMIT="true", RESULT_BRANCH_LIMIT="skipped", EVENT="push"), 0)

    def test_required_can_name_branch_limit(self):
        self.assertEqual(self.gate_with(REQUIRED="branch-limit", RESULT_BRANCH_LIMIT="skipped"), 1)
        self.assertEqual(self.gate_with(REQUIRED="test", RESULT_TEST="success", RESULT_BRANCH_LIMIT="skipped"), 0)

    def test_require_private(self):
        # A shell function stands in for gh; `error` is a failed API call.
        script = 'gh() { [ "$PRIVATE" = error ] && return 1; echo "$PRIVATE"; }\n' + textwrap.dedent(
            step(self.workflow, "Every required job succeeded").split("        run: |\n", 1)[1])
        env = {f"ENABLED_{j}": "false" for j in self.JOBS}
        env.update({f"RESULT_{j}": "skipped" for j in self.JOBS}, RESULT_CHANGES="skipped", REQUIRED="", EVENT="pull_request",
                   CODE="", GITHUB_REPOSITORY="o/r", REQUIRE_PRIVATE="true")
        self.assertEqual(self.run_script(script, PRIVATE="true", **env).returncode, 0)
        self.assertEqual(self.run_script(script, PRIVATE="false", **env).returncode, 1)
        self.assertNotEqual(self.run_script(script, PRIVATE="error", **env).returncode, 0)
        self.assertEqual(self.run_script(script, PRIVATE="false", **{**env, "REQUIRE_PRIVATE": "false"}).returncode, 0)

    def test_a_finding_blocks(self):
        self.assertEqual(self.gate("true", "failure"), 1)

    def test_a_failed_scan_job_blocks_even_when_no_scanner_is_required(self):
        # e.g. its checkout failed, so every scanner step reports `skipped`
        self.assertEqual(self.gate_with(REQUIRED="test", RESULT_TEST="success", RESULT_SCAN="failure"), 1)
        self.assertEqual(self.gate_with(REQUIRED="test", RESULT_TEST="success", RESULT_SCAN="success"), 0)

    def test_a_skipped_scan_blocks_when_enabled(self):
        self.assertEqual(self.gate("true", "skipped"), 1)

    def test_a_clean_scan_passes(self):
        self.assertEqual(self.gate("true", "success"), 0)

    def test_off_in_private_repos_by_default(self):
        self.assertEqual(self.gate("false", "skipped"), 0)

    def test_an_added_vulnerability_blocks(self):
        env = {f"ENABLED_{j}": "false" for j in self.JOBS}
        env.update({f"RESULT_{j}": "skipped" for j in self.JOBS}, RESULT_CHANGES="skipped", REQUIRED="", EVENT="pull_request",
                   CODE="", ENABLED_OSV_SCANNER="true", RESULT_OSV_SCANNER="failure")
        self.assertEqual(self.run_step("Every required job succeeded", **env).returncode, 1)
        env["RESULT_OSV_SCANNER"] = "success"
        self.assertEqual(self.run_step("Every required job succeeded", **env).returncode, 0)


def workflow_jobs(workflow):
    """Each top-level job of a workflow file, name -> the text of its block. Plain text, so it needs no YAML library."""
    with open(os.path.join(WORKFLOWS, workflow), encoding="utf-8") as f:
        body = f.read().split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([a-z][\w-]*):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


class OptInJobsTest(unittest.TestCase):
    """ci.yml's opt-in branch-limit and sync-prs jobs: the grants stay on the job that needs them, and the gate counts the first."""

    def setUp(self):
        self.jobs = workflow_jobs("ci.yml")

    def test_every_job_sets_its_own_permissions(self):
        for name, block in self.jobs.items():
            with self.subTest(job=name):
                self.assertRegex(block, r"(?m)^    permissions:\n", f"{name} has no permissions of its own")

    def test_only_branch_limit_can_comment_and_only_sync_prs_gets_an_oidc_token(self):
        granted = {n: b for n, b in self.jobs.items() if re.search(r"(?m)^      pull-requests: write\b", b)}
        self.assertEqual(list(granted), ["branch-limit"])
        granted = {n: b for n, b in self.jobs.items() if re.search(r"(?m)^      id-token: write\b", b)}
        self.assertEqual(list(granted), ["sync-prs"])

    def test_branch_limit_is_a_pull_request_only_nested_call(self):
        block = self.jobs["branch-limit"]
        self.assertIn("uses: ./.github/workflows/branch-limit.yml", block)
        self.assertIn("if: inputs.branch-limit && github.event_name == 'pull_request'", block)

    def test_sync_prs_is_a_default_branch_push_with_no_needs(self):
        block = self.jobs["sync-prs"]
        self.assertIn("uses: ./.github/workflows/sync-prs-broker.yml", block)
        self.assertNotRegex(block, r"(?m)^    needs:", "sync-prs must not wait for lint or tests")
        self.assertIn("inputs.sync-prs && github.event_name == 'push' &&", block)
        self.assertIn("github.ref == format('refs/heads/{0}', github.event.repository.default_branch)", block)

    def test_the_gate_waits_for_branch_limit_and_not_for_sync_prs(self):
        gate = self.jobs["gate"]
        needs = re.findall(r"[\w-]+", re.search(r"(?m)^    needs:\s*\[([^\]]*)\]", gate).group(1))
        self.assertIn("branch-limit", needs)
        self.assertNotIn("sync-prs", needs)

    def test_selftest_calls_ci_with_branch_limit_on(self):
        ci_call = workflow_jobs("selftest.yml")["ci"]
        self.assertIn("branch-limit: true", ci_call)
        self.assertRegex(ci_call, r"(?m)^      pull-requests: write\b", "the caller must grant what branch-limit asks for")
        self.assertRegex(ci_call, r"(?m)^      id-token: write\b", "the caller must grant what sync-prs asks for, even with it off")


class ScanJobTest(unittest.TestCase):
    """ci.yml runs gitleaks, osv-scanner and sast as steps of one `scan` job, and the gate still sees each one's result."""

    SCANNERS = {"gitleaks": ("gitleaks-install", "range", "gitleaks"), "sast": ("sast-install", "sast"),
                "osv-scanner": ("osv-install", "osv-scanner")}

    def setUp(self):
        self.jobs = workflow_jobs("ci.yml")

    def test_the_scanners_are_no_jobs_of_their_own(self):
        for name in self.SCANNERS:
            self.assertNotIn(name, self.jobs)
        self.assertEqual(self.jobs["scan"].count("uses: actions/checkout@"), 1, "one clone for all three")

    def test_a_failed_scanner_does_not_stop_the_next(self):
        block = self.jobs["scan"]
        for name, ids in self.SCANNERS.items():
            first = re.search(rf"(?m)^        id: {re.escape(ids[0])}\n        if: (.*)$", block).group(1)
            self.assertIn("!cancelled() && steps.checkout.outcome == 'success'", first, name)
            for before, sid in zip(ids, ids[1:]):
                cond = re.search(rf"(?m)^        id: {re.escape(sid)}\n        if: (.*)$", block).group(1)
                self.assertEqual(cond, f"${{{{ !cancelled() && steps.{before}.outcome == 'success' }}}}", sid)

    def test_each_scanner_has_an_output_and_the_gate_reads_it(self):
        block, gate = self.jobs["scan"], self.jobs["gate"]
        for name, ids in self.SCANNERS.items():
            self.assertRegex(block, rf"(?m)^      {re.escape(name)}: .*steps\.{re.escape(ids[-1])}\.outcome }}}}$")
            env = "RESULT_" + name.upper().replace("-", "_")
            self.assertIn(f"{env}: ${{{{ needs.scan.outputs.{name} || needs.scan.result }}}}", gate)
        self.assertIn("RESULT_SCAN: ${{ needs.scan.result }}", gate)
        needs = re.findall(r"[\w-]+", re.search(r"(?m)^    needs:\s*\[([^\]]*)\]", gate).group(1))
        self.assertIn("scan", needs)


class BrokerMergeClaimTest(StepTest):
    """automerge-broker.yml claims a merge (and so starts a deploy) only when an App did it."""

    workflow = "automerge-broker.yml"

    def test_only_an_apps_merge_is_claimed(self):
        for by, claimed in (("app/aardeyamz-automation", ["merged=true"]), ("app/github-actions", ["merged=true"]),
                            ("someone", []), ("", [])):
            with self.subTest(by=by):
                r = self.run_step("Merge", METHOD="squash", NUMBER="1", HEAD_SHA="abc", NAMES="x", UPDATE_TYPE="", SOURCE="broker",
                                  CI_URL="u", RUN_URL="u", FAKE_MERGED_BY=by)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.outputs, claimed)
                self.assertEqual(bool(self.made(r, "pr", "comment")), bool(claimed))


class DriftIssueTest(StepTest):
    """terraform-drift.yml finds the issue it opened, so a clean plan closes it and more drift edits it."""

    workflow = "terraform-drift.yml"

    def report(self, status, issues):
        """Runs the report step of drift-issue, with each job's inputs."""
        with open(os.path.join(WORKFLOWS, "..", "..", "drift-issue", "action.yml"), encoding="utf-8") as f:
            script = textwrap.dedent(f.read().split("      run: |\n", 1)[1])
        with open(os.path.join(WORKFLOWS, self.workflow), encoding="utf-8") as f:
            tools = re.findall(r"uses: \$/drift-issue\n.*?tool: (\S+)", f.read(), re.S)
        self.assertEqual(tools, ["Terraform", "OpenTofu"])
        for tool in tools:
            # Two pages, as `gh api --paginate` may print them.
            r = self.run_script('echo plan > "$RUNNER_TEMP/plan.txt"\n' + script, STATUS=status, TF_DIR="terraform", TOOL=tool,
                                PLAN_COMMAND="x", WAITING="x", REMEDY="x",
                                RUN_URL="u", OWNER="me", GITHUB_REPOSITORY="o/r", FAKE_ISSUES="[]" + json.dumps(issues))
            self.assertEqual(r.returncode, 0, r.stderr)
            yield r

    def issues(self, **extra):
        return [{"number": n, "title": f"{tool} drift: terraform", **extra} for n, tool in ((7, "Terraform"), (7, "OpenTofu"))]

    def test_clean_plan_closes_the_open_issue(self):
        for r in self.report("0", self.issues()):
            self.assertEqual([c[2] for c in self.made(r, "issue", "close")], ["7"])

    def test_more_drift_edits_the_open_issue(self):
        for r in self.report("2", self.issues()):
            self.assertEqual([c[2] for c in self.made(r, "issue", "edit")], ["7"])
            self.assertFalse(self.made(r, "issue", "create"))

    def test_pull_request_with_the_same_title_is_ignored(self):
        for r in self.report("2", self.issues(pull_request={})):
            self.assertFalse(self.made(r, "issue", "edit"))
            self.assertTrue(self.made(r, "issue", "create"))


if __name__ == "__main__":
    unittest.main()
