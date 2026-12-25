"""The README lists every input of the big reusable workflows, and the versions it quotes match the files that pin them."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text()


class ReadmeTest(unittest.TestCase):
    def test_workflow_rows_list_every_input(self):
        for name in ("ci", "preview-build", "preview-deploy"):
            text = (ROOT / f".github/workflows/{name}.yml").read_text().split("  workflow_call:\n", 1)[1]
            block = re.split(r"^(?:    secrets:|    outputs:|\S|  \S)", text, flags=re.M)[0]
            row = next(line for line in README.splitlines() if line.startswith(f"| [`{name}.yml`]"))
            for field in re.findall(r"^      ([a-z][\w-]*):\n", block, re.M):
                if field != "runs-on":  # said once, above the table
                    with self.subTest(workflow=name, input=field):
                        self.assertIn(f"`{field}`", row)

    def test_pinned_versions_match_the_files(self):
        table = README.split("## Pinned tool versions", 1)[1].split("\n## ", 1)[0]
        rows = re.findall(r"^\| [^|]+ \| `\^?([^`]+)` +\| \[`[^`]+`\]\(([^)]+)\)", table, re.M)
        self.assertGreater(len(rows), 10)
        for version, link in rows:
            path = ROOT / link
            if link == ".github/workflows":
                files = sorted(path.glob("terraform-*.yml"))
            elif path.is_dir():
                files = [p for p in (path / "action.yml", path / "package.json") if p.exists()]
            else:
                files = [path]
            with self.subTest(version=version, file=link):
                self.assertTrue(any(version in f.read_text() for f in files))


if __name__ == "__main__":
    unittest.main()
