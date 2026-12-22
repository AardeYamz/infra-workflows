"""tofu-env's TF_ENCRYPTION and its checks, and that every job using the fallback's state runs it."""

import os
import re
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

from test_workflows import action_script

SCRIPT = action_script("tofu-env")
WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def run(**env):
    """The exit code and what the script added to GITHUB_ENV, as {name: value}."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp, "env")
        out.touch()
        base = {name: "" for name in ("STATE_DIR", "BROKER_URL", "BROKER_SOURCE", "NAME", "AUDIENCE")}
        base |= {"PATH": os.environ["PATH"], "GITHUB_ENV": str(out), "PASSPHRASE": "p" * 32, "ENCRYPTION": "enforced",
                 "HAS_PAT": "false"}
        status = subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", SCRIPT], env=base | env,
                                capture_output=True).returncode
        found = re.findall(r"^(\w+)<<(\w+)\n(.*?)^\2\n", out.read_text(), re.M | re.S)
        return status, {name: value for name, _, value in found}


def encryption(mode):
    status, env = run(ENCRYPTION=mode)
    assert status == 0
    return re.sub(r"[ \t]+=", " =", env["TF_ENCRYPTION"])


HEAD = textwrap.dedent(f"""\
    key_provider "pbkdf2" "main" {{
      passphrase = "{"p" * 32}"
    }}
    method "aes_gcm" "main" {{
      keys = key_provider.pbkdf2.main
    }}
    """)
REMOTE = textwrap.dedent("""\
    remote_state_data_sources {
      default {
        method = method.aes_gcm.main
      }
    }
    """)


class TofuEnvTest(unittest.TestCase):
    def test_enforced_refuses_unencrypted_state_and_plans(self):
        block = "  method = method.aes_gcm.main\n  enforced = true\n}\n"
        self.assertEqual(encryption("enforced"), HEAD + "state {\n" + block + "plan {\n" + block + REMOTE)

    def test_migrate_also_reads_unencrypted_state(self):
        state = ('method "unencrypted" "plain" {}\nstate {\n  method = method.aes_gcm.main\n'
                 "  fallback {\n    method = method.unencrypted.plain\n  }\n}\n")
        self.assertEqual(encryption("migrate"), HEAD + state + REMOTE)

    def test_state_only(self):
        self.assertEqual(encryption("state"), HEAD + "state {\n  method = method.aes_gcm.main\n}\n" + REMOTE)

    def test_an_unknown_mode_fails(self):
        self.assertEqual(run(ENCRYPTION="none"), (1, {}))

    def test_a_broker_without_a_token_needs_a_pat(self):
        self.assertEqual(run(BROKER_URL="https://b", BROKER_SOURCE="fallback")[0], 1)
        self.assertEqual(run(BROKER_URL="https://b", BROKER_SOURCE="fallback", HAS_PAT="true")[0], 0)
        self.assertEqual(run(BROKER_URL="https://b", BROKER_SOURCE="broker")[0], 0)

    def test_a_state_folder_that_is_not_mounted_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(run(STATE_DIR=folder), (1, {}))

    def test_every_job_that_runs_on_the_fallback_state_prepares_it(self):
        jobs = 0
        for path in WORKFLOWS.glob("terraform-*.yml"):
            for job in re.split(r"(?m)^(?=  [a-z][\w-]*:\n)", path.read_text()):
                if "uses: $/tofu-fallback\n" in job and path.name != "terraform-lint.yml":
                    jobs += 1
                    with self.subTest(workflow=path.name):
                        self.assertIn("uses: $/tofu-env\n", job)
                        self.assertLess(job.index("$/tofu-env\n"), job.index("tofu init"))
        self.assertEqual(jobs, 6)


if __name__ == "__main__":
    unittest.main()
