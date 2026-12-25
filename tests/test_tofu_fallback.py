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

    def run_action(self, state_dir="/state", cwd=None, workspace=None, root=None):
        env = dict(os.environ, STATE_DIR=state_dir, GITHUB_REPOSITORY="owner/my-repo")
        env.pop("ROOT", None)
        env.pop("GITHUB_WORKSPACE", None)
        if root is not None:
            env["ROOT"] = root
        if workspace is not None:
            env["GITHUB_WORKSPACE"] = workspace
        return subprocess.run(["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", SCRIPT], cwd=cwd or self.root, env=env, capture_output=True, text=True)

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

    def test_the_repo_root_keeps_the_old_state_name(self):
        self.write("main.tf", CLOUD)
        r = self.run_action(workspace=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('path = "/state/my-repo.tfstate"', self.read("fallback_backend_override.tf"))

    def test_two_roots_of_one_repo_get_separate_state_files(self):
        self.write("one/main.tf", CLOUD)
        self.write("two/nested/main.tf", CLOUD)
        for root, expected in (("one", '/state/my-repo@one.tfstate'), ("two/nested", '/state/my-repo@two-nested.tfstate')):
            with self.subTest(root=root):
                d = os.path.join(self.root, root)
                r = self.run_action(cwd=d, workspace=self.root)
                self.assertEqual(r.returncode, 0, r.stderr)
                with open(os.path.join(d, "fallback_backend_override.tf"), encoding="utf-8") as f:
                    self.assertIn(f'path = "{expected}"', f.read())

    def test_the_root_input_names_a_copied_checkout_like_mirror_and_failback(self):
        self.write("fallback/terraform/main.tf", CLOUD)
        d = os.path.join(self.root, "fallback", "terraform")
        r = self.run_action(cwd=d, workspace=self.root, root="terraform")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, "fallback_backend_override.tf"), encoding="utf-8") as f:
            self.assertIn('path = "/state/my-repo@terraform.tfstate"', f.read())
        r = self.run_action(cwd=d, workspace=self.root, root=".")
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(os.path.join(d, "fallback_backend_override.tf"), encoding="utf-8") as f:
            self.assertIn('path = "/state/my-repo.tfstate"', f.read())

    def test_the_old_shared_state_moves_to_the_root_state_file(self):
        self.write("one/main.tf", CLOUD)
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        self.write_state = os.path.join(state, "my-repo.tfstate")
        with open(self.write_state, "w", encoding="utf-8") as f:
            f.write('{"serial": 4}')
        d = os.path.join(self.root, "one")
        r = self.run_action(state_dir=state, cwd=d, workspace=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(state, "my-repo.tfstate")))
        with open(os.path.join(state, "my-repo@one.tfstate"), encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"serial": 4}')
        self.assertIn("Moved the shared state", r.stdout)

    def test_an_unsafe_root_is_refused(self):
        self.write("main.tf", CLOUD)
        for bad in ("/etc", "../etc", 'a"b'):
            with self.subTest(bad=bad):
                r = self.run_action(root=bad)
                self.assertNotEqual(r.returncode, 0)
                self.assertFalse(os.path.exists(os.path.join(self.root, "fallback_backend_override.tf")))

    def make_state(self):
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        with open(os.path.join(state, "my-repo.tfstate"), "w", encoding="utf-8") as f:
            f.write('{"serial": 4}')
        return state

    def test_the_old_shared_state_is_not_moved_when_two_roots_exist(self):
        self.write("one/main.tf", CLOUD)
        self.write("two/main.tf", CLOUD)
        state = self.make_state()
        d = os.path.join(self.root, "one")
        r = self.run_action(state_dir=state, cwd=d, workspace=self.root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("more than one Terraform root", r.stdout)
        self.assertIn("Move it by hand", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(state, "my-repo.tfstate")), "the old shared file must stay")
        self.assertFalse(os.path.exists(os.path.join(state, "my-repo@one.tfstate")))
        self.assertFalse(os.path.exists(os.path.join(d, "fallback_backend_override.tf")))

    def test_the_old_shared_state_stays_with_the_repo_root_when_another_root_exists(self):
        self.write("main.tf", CLOUD)
        self.write("infra/main.tf", CLOUD)
        state = self.make_state()
        d = os.path.join(self.root, "infra")
        r = self.run_action(state_dir=state, cwd=d, workspace=self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("stays with the repo-root Terraform root", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(state, "my-repo@infra.tfstate")))
        with open(os.path.join(state, "my-repo.tfstate"), encoding="utf-8") as f:
            self.assertEqual(f.read(), '{"serial": 4}')
        with open(os.path.join(d, "fallback_backend_override.tf"), encoding="utf-8") as f:
            self.assertIn('path = "/state/my-repo@infra.tfstate"'.replace("/state", state), f.read())

    def test_mirror_and_failback_scan_the_hcp_copy_for_other_roots(self):
        self.write("hcp/terraform-a/main.tf", CLOUD)
        self.write("hcp/terraform-b/main.tf", CLOUD)
        self.write("fallback/terraform-a/main.tf", CLOUD)
        state = self.make_state()
        d = os.path.join(self.root, "fallback", "terraform-a")
        r = self.run_action(state_dir=state, cwd=d, workspace=self.root, root="terraform-a")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("more than one Terraform root", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(state, "my-repo.tfstate")))

    def test_a_single_root_mirror_copy_takes_the_old_shared_state(self):
        self.write("hcp/terraform/main.tf", CLOUD)
        self.write("fallback/terraform/main.tf", CLOUD)
        state = self.make_state()
        d = os.path.join(self.root, "fallback", "terraform")
        r = self.run_action(state_dir=state, cwd=d, workspace=self.root, root="terraform")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("Moved the shared state", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(state, "my-repo@terraform.tfstate")))
        self.assertFalse(os.path.exists(os.path.join(state, "my-repo.tfstate")))

    def test_the_old_shared_state_is_not_moved_when_the_roots_cannot_be_scanned(self):
        self.write("one/main.tf", CLOUD)
        state = self.make_state()
        r = self.run_action(state_dir=state, cwd=os.path.join(self.root, "one"), root="one")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("cannot be moved safely", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(state, "my-repo.tfstate")))


if __name__ == "__main__":
    unittest.main()
