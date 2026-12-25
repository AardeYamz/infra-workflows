"""tofu-fallback rewrites an HCP Terraform root for OpenTofu; run its script over roots with and without a cloud block."""
import os
import shutil
import subprocess
import tempfile
import unittest

from test_workflows import action_script

SCRIPT = action_script("tofu-fallback")
CLOUD = 'terraform {\n  cloud {\n    organization = "o"\n  }\n}\n'
LOCK = 'provider "registry.terraform.io/hashicorp/random" {\n  version = "3.0.0"\n}\n'


@unittest.skipUnless(shutil.which("bash"), "bash not installed")
class TofuFallbackTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.root, name), encoding="utf-8") as f:
            return f.read()

    def run_action(self, state_dir="/state"):
        env = dict(os.environ, STATE_DIR=state_dir, GITHUB_REPOSITORY="owner/my-repo")
        return subprocess.run(["bash", "-e", "-c", SCRIPT], cwd=self.root, env=env, capture_output=True, text=True)

    def test_a_cloud_root_gets_a_local_backend_the_opentofu_registry_and_the_fallback_files(self):
        self.write("main.tf", CLOUD)
        self.write(".terraform.lock.hcl", LOCK)
        self.write("fallback/override.tf", "# override\n")
        self.write("fallback/imports.tf", "# imports\n")
        r = self.run_action()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('path = "/state/my-repo.tfstate"', self.read("fallback_backend_override.tf"))
        self.assertIn('provider "registry.opentofu.org/hashicorp/random"', self.read(".terraform.lock.hcl"))
        self.assertEqual(self.read("fallback_override.tf"), "# override\n")
        self.assertEqual(self.read("fallback_imports.tf"), "# imports\n")

    def test_without_fallback_files_or_lock_file_only_the_backend_is_added(self):
        self.write("main.tf", CLOUD)
        self.assertEqual(self.run_action().returncode, 0)
        self.assertEqual(sorted(os.listdir(self.root)), ["fallback_backend_override.tf", "main.tf"])

    def test_a_root_without_a_cloud_block_is_left_as_it_is(self):
        self.write("main.tf", 'terraform {\n  backend "local" {}\n}\n')
        self.write(".terraform.lock.hcl", LOCK)
        self.write("fallback/override.tf", "# override\n")
        self.assertEqual(self.run_action().returncode, 0)
        self.assertEqual(sorted(os.listdir(self.root)), [".terraform.lock.hcl", "fallback", "main.tf"])
        self.assertEqual(self.read(".terraform.lock.hcl"), LOCK)

    def test_an_unsafe_state_directory_is_refused(self):
        self.write("main.tf", CLOUD)
        for bad in ("relative/path", "/state/../etc", '/state"x'):
            with self.subTest(bad=bad):
                r = self.run_action(bad)
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(os.path.exists(os.path.join(self.root, "fallback_backend_override.tf")))


if __name__ == "__main__":
    unittest.main()
