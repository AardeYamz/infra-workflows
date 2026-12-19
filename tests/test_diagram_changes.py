"""diagram-changes: lint unless the compared changes hold no *.md or *.d2 file."""

import os
import subprocess
import tempfile
import unittest

from test_workflows import action_script


class DiagramChangesTest(unittest.TestCase):
    def lint(self, listing, changed_only="true", base="abc123"):
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh")
            with open(gh, "w", encoding="utf-8") as f:
                f.write(f"#!/bin/sh\nprintf '%s\\n' {listing}\n" if listing else "#!/bin/sh\nexit 1\n")
            os.chmod(gh, 0o755)
            out = os.path.join(tmp, "out")
            env = dict(os.environ, PATH=f"{tmp}:{os.environ['PATH']}", CHANGED_ONLY=changed_only, BASE=base,
                       HEAD="def456", GITHUB_REPOSITORY="o/r", GITHUB_OUTPUT=out)
            subprocess.run(["bash", "-eo", "pipefail", "-c", action_script("diagram-changes")], env=env, check=True,
                           capture_output=True)
            with open(out, encoding="utf-8") as f:
                return f.read().strip()

    def test_cases(self):
        self.assertEqual(self.lint("1 app.py"), "lint=false")
        self.assertEqual(self.lint("2 app.py docs/a.d2"), "lint=true")
        self.assertEqual(self.lint("1 README.md"), "lint=true")
        self.assertEqual(self.lint("1 app.py", changed_only="false"), "lint=true")
        self.assertEqual(self.lint("1 app.py", base="0" * 40), "lint=true")
        self.assertEqual(self.lint("300 app.py"), "lint=true")
        self.assertEqual(self.lint(""), "lint=true")


if __name__ == "__main__":
    unittest.main()
