"""Runs the logic of the templates that change things (merge, comment, dispatch, push) against a stand-in `gh`.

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
  "pr view") echo "$FAKE_MERGED_BY" ;;
  "pr list") echo "$FAKE_PRS" ;;
  "pr checks") echo "$FAKE_CHECKS" ;;
  "pr comment") exit "${FAKE_COMMENT_EXIT:-0}" ;;
  "api --paginate") printf '%s' "$FAKE_COMMENT_IDS"; exit "${FAKE_LIST_EXIT:-0}" ;;
  "api -X") exit "${FAKE_PATCH_EXIT:-0}" ;;
  "api repos/"*"/comments") exit "${FAKE_COMMENT_EXIT:-0}" ;;
  "api repos/"*"/actions/runs?"*) jq -r "$4" <<< "$FAKE_RUNS" ;;
  "workflow run") [ "$3" != "$FAKE_BAD_WORKFLOW" ] ;;
  *) echo "unexpected: gh $*" >&2; exit 99 ;;
esac
"""


def step(workflow, name):
    """The text of one named step."""
    with open(os.path.join(WORKFLOWS, workflow), encoding="utf-8") as f:
        text = f.read()
    found = re.findall(rf"^      - name: {re.escape(name)}\n(.*?)(?=^      - |\Z)", text, re.M | re.S)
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


class StepTest(unittest.TestCase):
    """Base class: runs one step's script the way the runner does, with `gh` and `sleep` replaced."""

    workflow = None

    @classmethod
    def setUpClass(cls):
        missing = [t for t in TOOLS if not shutil.which(t)]
        if missing and os.environ.get("CI"):
            raise AssertionError(f"CI must run these tests, but {missing} is not installed")
        if missing:
            raise unittest.SkipTest(f"not installed: {missing}")

    def run_step(self, name, cwd=None, **env):
        script = textwrap.dedent(step(self.workflow, name).split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            for tool, body in (("gh", FAKE_GH), ("sleep", "#!/usr/bin/env bash\n")):
                with open(os.path.join(tmp, tool), "w", encoding="utf-8") as f:
                    f.write(body)
                os.chmod(os.path.join(tmp, tool), 0o755)
            files = {n: os.path.join(tmp, n) for n in ("FAKE_LOG", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY")}
            for path in files.values():
                open(path, "w").close()
            full = dict(os.environ, RUNNER_TEMP=tmp, PATH=tmp + os.pathsep + os.environ["PATH"], **files, **env)
            r = subprocess.run(["bash", "-e", "-c", script], cwd=cwd, env=full, capture_output=True, text=True, timeout=60)
            with open(files["FAKE_LOG"], encoding="utf-8") as f:
                r.calls = [json.loads(line) for line in f]
            with open(files["GITHUB_OUTPUT"], encoding="utf-8") as f:
                r.outputs = f.read().split()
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
                             WAIT_MINUTES="1", GITHUB_WORKFLOW="Auto-merge", FAKE_CHECKS=json.dumps(rows))

    def test_merges_when_everything_else_passed(self):
        r = self.poll(("CI", "pass"), ("Other", "skipping"), ("Auto-merge", "pending"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.made(r, "pr", "merge")), 1)

    def test_never_merges_otherwise(self):
        for checks in ([("CI", "fail")], [("CI", "cancel")], [("CI", "pass"), ("Other", "fail")],
                       [("CI", "pending")], [("CI", "pass"), ("Other", "pending")], [("Other", "pass")], []):
            with self.subTest(checks=checks):
                r = self.poll(*checks)
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(self.made(r, "pr", "merge"), [])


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


class BumpMergeTest(StepTest):
    workflow = "bump-repos.yml"

    def merge(self, *conclusions, **fake):
        runs = [{"workflow_id": i, "event": "pull_request", "run_number": 1, "name": f"W{i}", "conclusion": c,
                 "html_url": f"https://run/{i}"} for i, c in enumerate(conclusions)]
        env = {"REPO": "o/r", "PR": "1", "BRANCH": "b", "METHOD": "squash", "WAIT_MINUTES": "1", "RUN_URL": "run-url",
               "FAKE_RUNS": json.dumps({"workflow_runs": runs}), "FAKE_MERGED_BY": "open abc", "FAKE_COMMENT_IDS": ""}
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

    def test_a_failed_run_neither_comments_nor_merges(self):
        r, comments, merges = self.merge("success", "failure")
        self.assertEqual((r.returncode, comments, merges), (1, [], []))


class SyncPrsTest(StepTest):
    """The merge step against a local origin: one PR branch behind a base that changed a workflow file."""

    workflow = "sync-prs.yml"

    def sync(self, app_token):
        with tempfile.TemporaryDirectory() as repo_dir:
            origin, work = os.path.join(repo_dir, "origin.git"), os.path.join(repo_dir, "work")
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
                       GIT_COMMITTER_EMAIL="t@t", GIT_CONFIG_GLOBAL=os.devnull)

            def git(*args, cwd=work):
                return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout

            def commit(path):
                os.makedirs(os.path.dirname(os.path.join(work, path)), exist_ok=True)
                with open(os.path.join(work, path), "w", encoding="utf-8") as f:
                    f.write(path)
                git("add", "-A")
                git("commit", "-qm", path)

            git("init", "-q", "--bare", "-b", "main", origin, cwd=repo_dir)
            git("clone", "-q", origin, work, cwd=repo_dir)
            commit("a.txt")
            git("push", "-q", "origin", "HEAD:main", "HEAD:feat")
            commit(".github/workflows/ci.yml")
            git("push", "-q", "origin", "HEAD:main")
            r = self.run_step("Merge the base branch into each open PR", cwd=work, BASE="main", CI_OWNED="",
                              DISPATCH="ci.yml", DISPATCH_ON_BASE="", GH_TOKEN="job", APP_TOKEN=app_token,
                              FAKE_PRS="1 feat", GIT_CONFIG_GLOBAL=os.devnull)
            self.assertEqual(r.returncode, 0, r.stderr)
            r.updated = git("rev-list", "--count", "feat..main", cwd=origin).strip() == "0"
            return r

    def test_without_the_app_a_workflow_change_is_not_pushed(self):
        r = self.sync("")
        self.assertFalse(r.updated)
        self.assertIn("Workflow change", r.stdout)
        self.assertIn("updated=0", r.outputs)

    def test_the_app_pushes_a_workflow_change_and_dispatches_nothing(self):
        r = self.sync("app")
        self.assertTrue(r.updated, r.stdout)
        self.assertIn("updated=1", r.outputs)
        self.assertEqual(self.made(r, "workflow", "run"), [])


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


if __name__ == "__main__":
    unittest.main()
