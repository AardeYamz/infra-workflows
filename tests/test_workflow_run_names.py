import os
import subprocess
import sys
import tempfile
import unittest

CHECK = os.path.join(os.path.dirname(__file__), "..", "workflow-run-names", "check.py")


class WorkflowRunNamesTest(unittest.TestCase):
    def check(self, caller, **workflows):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in dict(workflows, caller=caller).items():
                with open(os.path.join(tmp, name + ".yml"), "w", encoding="utf-8") as f:
                    f.write(text)
            return subprocess.run([sys.executable, CHECK, tmp], capture_output=True, text=True, timeout=60)

    def caller(self, workflows):
        return f"name: Retry\non:\n  workflow_run:\n    types: [completed]\n    workflows:{workflows}\njobs: {{}}\n"

    def test_every_form_of_the_list(self):
        others = {"ci": "name: CI\n", "build": 'name: "Build & Test"  # x\n', "plain": "on: push\n"}
        for form in (" [CI, 'Build & Test']  # note", ' ["CI"]', " CI", "\n      - CI\n      # note\n      - Build & Test",
                     "\n    - CI", " [.github/workflows/plain.yml]", " ['Build*']"):
            with self.subTest(form=form):
                r = self.check(self.caller(form), **others)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_renamed_workflow_fails(self):
        for form in (" [CI, Old name]", "\n      - Old name"):
            with self.subTest(form=form):
                r = self.check(self.caller(form), ci="name: CI\n")
                self.assertEqual(r.returncode, 1)
                self.assertIn("'Old name'", r.stdout)

    def test_comments_and_other_workflows_keys_are_ignored(self):
        r = self.check("# on:\n#   workflow_run:\n#     workflows: [Gone]\non: push\njobs:\n  a:\n    with:\n"
                       "      workflows: deploy.yml\n")
        self.assertEqual(r.returncode, 0, r.stdout)


if __name__ == "__main__":
    unittest.main()
