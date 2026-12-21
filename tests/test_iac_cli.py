"""iac-cli uses the runner image's CLI only at the version asked for, and keeps the HCP token in the job's temp folder."""

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_workflows import action_script

SCRIPT = action_script("iac-cli")


def run(installed, **env):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for tool, version in ({"terraform": "none", "tofu": "none"} | installed).items():
            stub = tmp / tool
            stub.write_text(f"#!/bin/sh\necho '{{\"terraform_version\": \"{version}\"}}'\n")
            stub.chmod(0o755)
        for name in ("output", "env"):
            (tmp / name).touch()
        base = {"PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(tmp), "GITHUB_OUTPUT": str(tmp / "output"),
                "GITHUB_ENV": str(tmp / "env"), "TERRAFORM_VERSION": "", "TOFU_VERSION": "", "TF_API_TOKEN": ""}
        subprocess.run(["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", SCRIPT],
                       env=base | env, check=True, capture_output=True)
        rc = tmp / "terraformrc"
        credentials = (rc.read_text(), stat.S_IMODE(os.stat(rc).st_mode)) if rc.exists() else None
        return (tmp / "output").read_text().split(), (tmp / "env").read_text(), credentials


class IacCliTest(unittest.TestCase):
    def test_the_images_version_downloads_nothing(self):
        self.assertEqual(run({"terraform": "1.2.3", "tofu": "4.5.6"}, TERRAFORM_VERSION="1.2.3", TOFU_VERSION="4.5.6")[0], [])

    def test_another_version_or_none_downloads(self):
        self.assertEqual(run({"terraform": "1.2.3"}, TERRAFORM_VERSION="1.2.4", TOFU_VERSION="4.5.6")[0],
                         ["terraform=download", "tofu=download"])

    def test_a_tool_not_asked_for_is_not_downloaded(self):
        self.assertEqual(run({}, TOFU_VERSION="4.5.6")[0], ["tofu=download"])

    def test_the_token_goes_in_the_temp_folder_only(self):
        _, env, credentials = run({}, TF_API_TOKEN="abc.atlasv1.def")
        self.assertIn("TF_CLI_CONFIG_FILE=", env)
        self.assertNotIn("abc.atlasv1.def", env)
        self.assertEqual(credentials, ('credentials "app.terraform.io" {\n  token = "abc.atlasv1.def"\n}\n', 0o600))

    def test_no_token_writes_no_credentials(self):
        self.assertEqual(run({})[1:], ("", None))


if __name__ == "__main__":
    unittest.main()
