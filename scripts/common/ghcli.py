r"""The `gh` CLI wrapper the GitHub scripts share (scripts/github/repos.py, projects.py).

Output is read as UTF-8 with errors replaced: gh writes UTF-8, and the locale codec (cp1252) can
abort a whole run on a non-ASCII title, branch or author.
"""
import subprocess


def gh(*args, timeout=None):
    """(returncode, stdout, stderr-or-stdout) of gh args. timeout=None waits as long as gh takes."""
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)
    return r.returncode, r.stdout.strip(), (r.stderr.strip() or r.stdout.strip())


def first_line(text, default="error"):
    """The first line of an error text, or default when it is empty."""
    return text.splitlines()[0] if text else default
