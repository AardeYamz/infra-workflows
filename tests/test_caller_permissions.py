"""Every documented caller of a reusable workflow grants what the workflow asks for.

A caller that grants less fails at startup (`startup_failure`, no log), and neither actionlint nor Self-test sees it,
because the workflow is not called here. Checked: the sample caller in the workflow's header comment, and the workflow's
row in README.md. Standard library only: no YAML parser.
"""
import glob
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LEVELS = {"none": 0, "read": 1, "write": 2}
ENTRY = re.compile(r"^\s*([a-z-]+): (read|write|none)\b")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def add(grants, scope, level):
    grants[scope] = max(level, grants.get(scope, "none"), key=LEVELS.get)


def blocks(lines):
    """(line number, indentation, grants) for each `permissions:` key."""
    for n, line in enumerate(lines):
        m = re.match(r"( *)permissions:\s*(\{\})?\s*(#.*)?$", line)
        if not m:
            continue
        indent, grants = len(m.group(1)), {}
        for child in lines[n + 1:] if not m.group(2) else []:
            entry = ENTRY.match(child)
            if child.strip().startswith("#"):
                continue
            if not entry or len(child) - len(child.lstrip()) <= indent:
                break
            add(grants, entry.group(1), entry.group(2))
        yield n, indent, grants


def asked(text):
    """All the workflow and its jobs ask for: what GitHub requires of the caller, whether or not a job runs."""
    wanted = {}
    for _, _, grants in blocks([x for x in text.splitlines() if not x.lstrip().startswith("#")]):
        for scope, level in grants.items():
            add(wanted, scope, level)
    return wanted


def samples(name, text):
    """The grants of each sample job in the header comment that calls the workflow; None when the sample states none."""
    lines = [re.sub(r"^# ?", "", x) if x.startswith("#") else "" for x in text.splitlines()]
    for n, line in enumerate(lines):
        m = re.match(rf"( *)uses: \S+/\.github/workflows/{re.escape(name)}@", line)
        if not m:
            continue
        indent = len(m.group(1))
        start = n
        while start > 0 and lines[start - 1].strip() and len(lines[start - 1]) - len(lines[start - 1].lstrip()) >= indent:
            start -= 1
        end = n
        while end + 1 < len(lines) and lines[end + 1].strip() and len(lines[end + 1]) - len(lines[end + 1].lstrip()) >= indent:
            end += 1
        own = [g for _, i, g in blocks(lines[start:end + 1]) if i == indent]
        top = [g for _, i, g in blocks(lines) if i == 0 and g]
        yield own[0] if own else (top[0] if top else None)


def missing(wanted, granted):
    return {s: v for s, v in wanted.items() if LEVELS[granted.get(s, "none")] < LEVELS[v]}


def reusable():
    for path in sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml"))):
        text = read(path)
        if re.search(r"^  workflow_call:", text, re.M):
            yield os.path.basename(path), text


class CallerPermissionsTest(unittest.TestCase):
    def test_header_samples(self):
        checked = 0
        for name, text in reusable():
            for granted in samples(name, text):
                checked += 1
                # A sample that states no permissions runs with the default read-only contents.
                with self.subTest(workflow=name):
                    self.assertEqual(missing(asked(text), {"contents": "read"} if granted is None else granted), {})
        self.assertGreater(checked, 25, "the samples are no longer found")

    def test_readme_rows(self):
        readme = read("README.md")
        checked = 0
        for name, text in reusable():
            for row in re.findall(rf"^\| \[`{re.escape(name)}`\].*$", readme, re.M):
                granted = {}
                for scope, level in re.findall(r"`([a-z-]+): (read|write)`", row):
                    add(granted, scope, level)
                if granted:
                    checked += 1
                    with self.subTest(workflow=name):
                        self.assertEqual(missing(asked(text), granted), {})
        self.assertGreater(checked, 25, "the rows are no longer found")


if __name__ == "__main__":
    unittest.main()
