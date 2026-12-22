"""Runs ci.yml's docs-only check against a stand-in `gh` that applies the real --jq filter."""
import json
import os
import subprocess
import tempfile
import textwrap
import unittest

from test_workflows import StepTest, step

GH = """#!/usr/bin/env bash
jq -r "${@: -1}" <<< "$FILES"
"""
DOCS = ":(glob)**/*.md :(glob)docs/** LICENSE .gitignore"


class DocsOnlyTest(StepTest):
    def code(self, *files, docs=DOCS, present=()):
        script = textwrap.dedent(step("ci.yml", "Does it change more than docs?").split("        run: |\n", 1)[1])
        with tempfile.TemporaryDirectory() as tmp:
            gh = os.path.join(tmp, "gh")
            with open(gh, "w", encoding="utf-8") as f:
                f.write(GH)
            os.chmod(gh, 0o755)
            work = os.path.join(tmp, "work")
            for path in present:
                os.makedirs(os.path.dirname(os.path.join(work, path)), exist_ok=True)
                open(os.path.join(work, path), "w").close()
            os.makedirs(work, exist_ok=True)
            out = os.path.join(tmp, "out")
            rows = [f if isinstance(f, dict) else {"filename": f} for f in files]
            env = {**os.environ, "PATH": tmp + os.pathsep + os.environ["PATH"], "GITHUB_OUTPUT": out, "FILES": json.dumps(rows),
                   "GH_REPO": "o/r", "PR": "1", "DOCS_ONLY": docs, "PIN_ONLY": ""}
            r = subprocess.run(["bash", "-e", "-c", script], env=env, cwd=work, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(out, encoding="utf-8") as f:
                return f.read().strip()

    def test_docs_only(self):
        self.assertEqual(self.code("README.md", "a/b.md", "docs/x/y.svg", "LICENSE"), "code=false")

    def test_code(self):
        self.assertEqual(self.code("README.md", "src/app.py"), "code=true")

    def test_code_renamed_into_docs_is_code(self):
        self.assertEqual(self.code({"filename": "docs/app.py", "previous_filename": "src/app.py"}), "code=true")

    def test_files_in_the_working_directory_do_not_change_the_patterns(self):
        self.assertEqual(self.code("docs/new.txt", docs="docs/*", present=["docs/old.txt"]), "code=false")


if __name__ == "__main__":
    unittest.main()
