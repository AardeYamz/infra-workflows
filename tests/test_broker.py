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
  *) [ -z "$FAIL_BROKER" ] || exit 22; printf '%s' "$BROKER" ;;
esac
"""
GH = r"""#!/usr/bin/env bash
jq -cn '$ARGS.positional' --args -- "token=$GH_TOKEN" "$@" >> "$LOG_ARGS"
case "$*" in
  *"--jq .run_attempt") echo "$CURRENT" ;;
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


if __name__ == "__main__":
    unittest.main()
