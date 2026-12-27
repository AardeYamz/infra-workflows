#!/usr/bin/env python3
r"""Run nektos/act on the repo (or worktree) you are in, with the syntax act does not know yet rewritten first.

    python ../infra-workflows/scripts/act/act_local.py -l
    python ../infra-workflows/scripts/act/act_local.py pull_request -W .github/workflows/ci.yml -j ci
    python ../infra-workflows/scripts/act/act_local.py --token pull_request -j ci

Every argument it does not know goes to act unchanged. What it does before that, all in a temporary folder (your files are
never changed):

- Copies the repo, uncommitted and untracked files included, into a plain clone with LF line endings. act needs a real
  `.git` folder, which a worktree does not have.
- Exports each commit of infra-workflows that the workflows pin (from the clone this script is in, fetched if missing) and
  hands it to act with --local-repository.
- In the copies of the workflows, `uses: $/path` ("this repo at this commit") becomes `owner/repo/path@<commit>`, and
  `concurrency: queue` is dropped. act 0.2.99 rejects both: https://github.com/nektos/act/issues/6189 and
  https://github.com/nektos/act/pull/6096.
- `uses: ./.github/workflows/x.yml` becomes a full reference as well: act looks for it in the repo you are in, even when
  it is a workflow of infra-workflows that calls it.
- There, too, `npm --prefix "$GITHUB_ACTION_PATH"` gets the resolved path: act puts actions under /var/run, a symlink to
  /run in its images, and npm finds no lockfile entries through a symlink ("Missing: prettier@ from lock file").

--token gives the jobs your `gh` login as GITHUB_TOKEN, through the environment, never on the command line. Leave it out
unless a job reads the GitHub API or a private repo: with it, a job can do on GitHub whatever you can. It also runs the
jobs in an image that has `gh` (Containerfile, built on first use), which act's own image lacks.
"""
import argparse
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

IMAGE = "localhost/act-gh:latest"
SHARED = "AardeYamz/infra-workflows"
SHARED_CLONE = Path(__file__).resolve().parents[2]

# LF whatever the machine's settings: with `* text=auto` in .gitattributes, autocrlf alone still gives CRLF on Windows.
LF = ("-c", "core.autocrlf=false", "-c", "core.eol=lf")

SELF_USES = re.compile(r"""^(\s*(?:-\s+)?uses:\s*["']?)\$/([^\s"'#]+)""", re.M)
LOCAL_WORKFLOW = re.compile(r"""^(\s*uses:\s*["']?)\./(\.github/workflows/[^\s"'#]+)""", re.M)
NPM_PREFIX = re.compile(r'(--prefix[ =]")\$\{?GITHUB_ACTION_PATH\}?')
QUEUE = re.compile(r"^[ \t]+queue:[ \t]*(?:max|single)[ \t]*(?:#.*)?\r?\n", re.M)
SHARED_USES = re.compile(r"""^\s*(?:-\s+)?uses:\s*["']?""" + re.escape(SHARED) + r"""(?:/[^\s"'@]+)?@([^\s"'#]+)""", re.M | re.I)


def git(cwd, *args, **kw):
    """stdout of a git command as bytes; stops the script with git's message if it fails."""
    r = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, **kw)
    if r.returncode:
        sys.exit(f"git {args[0]} failed in {cwd}: {r.stderr.decode('utf-8', 'replace').strip()}")
    return r.stdout


def rewrite(text, repo, ref):
    """The text of a workflow or action file of `repo` at `ref`, in syntax act knows."""
    text = SELF_USES.sub(rf"\g<1>{repo}/\g<2>@{ref}", text)
    text = LOCAL_WORKFLOW.sub(rf"\g<1>{repo}/\g<2>@{ref}", text)
    text = NPM_PREFIX.sub(r'\1$(realpath "$GITHUB_ACTION_PATH")', text)
    return QUEUE.sub("", text)


def yaml_files(root):
    """The workflows and action.yml files under root."""
    for p in sorted(root.rglob("*.y*ml")):
        rel = p.relative_to(root)
        if rel.parts[0] in (".git", "node_modules"):
            continue
        if rel.parts[:2] == (".github", "workflows") or p.stem == "action":
            yield p


def rewrite_tree(root, repo, ref):
    """Rewrites root's workflows and actions in place; returns the infra-workflows refs they pin."""
    refs = set()
    for p in yaml_files(root):
        old = p.read_bytes().decode("utf-8")
        new = rewrite(old, repo, ref)
        if new != old:
            p.write_bytes(new.encode("utf-8"))
        refs.update(SHARED_USES.findall(new))
    return refs


def export(clone, ref, dest):
    """The files of clone at ref, in dest, with the line endings they have in git."""
    known = subprocess.run(["git", "-C", str(clone), "cat-file", "-e", f"{ref}^{{commit}}"], capture_output=True)
    if known.returncode:
        git(clone, "fetch", "-q", "origin", ref)
        ref = "FETCH_HEAD"
    data = git(clone, *LF, "archive", "--format=tar", ref)
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        t.extractall(dest, filter="data")


def copy_repo(root, dest):
    """A plain clone of root at its HEAD, with its uncommitted and untracked files."""
    git(root, *LF, "clone", "-q", "--config", "core.autocrlf=false", "--config", "core.eol=lf", "--config", "core.longpaths=true",
        str(root), str(dest))
    git(dest, "fetch", "-q", str(root), "+refs/remotes/origin/*:refs/remotes/origin/*")
    url = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True, text=True).stdout.strip()
    if url:
        git(dest, "remote", "set-url", "origin", url)
    # What is not committed, staged in a copy of the index: git leaves out ignored files and normalizes the line endings.
    index = dest.parent / "index"
    # copy2 keeps its time: git compares that with a file's to spot an edit made right after the checkout.
    shutil.copy2(root / git(root, "rev-parse", "--git-path", "index").decode("utf-8").strip(), index)
    env = dict(os.environ, GIT_INDEX_FILE=str(index))
    git(root, "add", "-A", env=env)
    diff = git(root, "diff", "--binary", "--cached", "HEAD", env=env)
    if diff:
        git(dest, "apply", "--whitespace=nowarn", "-", input=diff)
    return url


def repo_name(url, root):
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?/?$", url)
    return m.group(1) if m else f"local/{root.name}"


def prepare(root, tmp):
    """Fills tmp; returns (folder to run act in, folder holding the rewritten repo, --local-repository values)."""
    work, own = tmp / "repo", tmp / "own"
    name = repo_name(copy_repo(root, work), root)
    head = git(work, "rev-parse", "HEAD").decode().strip()
    # The jobs see the repo as it is; only the copy act reads the workflows from is rewritten.
    shutil.copytree(work, own, ignore=shutil.ignore_patterns(".git"))
    todo, done, local = rewrite_tree(own, name, head), {head} if name.lower() == SHARED.lower() else set(), [f"{name}@{head}={own.as_posix()}"]
    while todo - done:
        ref = (todo - done).pop()
        done.add(ref)
        dest = tmp / f"shared-{len(done)}"
        dest.mkdir()
        export(SHARED_CLONE, ref, dest)
        todo |= rewrite_tree(dest, SHARED, ref)
        local.append(f"{SHARED}@{ref}={dest.as_posix()}")
    return work, own, local


def build_image():
    """act's Ubuntu image with gh added; quick when it is already built. Returns the act arguments that use it."""
    tool = shutil.which("podman") or shutil.which("docker")
    if not tool:
        sys.exit("--token needs podman or docker, to build an image that has gh")
    here = Path(__file__).resolve().parent
    if subprocess.run([tool, "build", "-q", "-t", IMAGE, "-f", str(here / "Containerfile"), str(here)]).returncode:
        sys.exit("could not build the image: is the podman machine running?")
    return ["--pull=false", *(a for label in ("ubuntu-latest", "ubuntu-26.04") for a in ("-P", f"{label}={IMAGE}"))]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("-W", "--workflows", default=".github/workflows", help="workflow file or folder, relative to the repo's root")
    ap.add_argument("--token", action="store_true", help="give the jobs your gh login as GITHUB_TOKEN")
    args, rest = ap.parse_known_args(argv)
    act = shutil.which("act")
    if not act:
        sys.exit("act is not installed: https://nektosact.com/installation/")
    root = Path(git(Path.cwd(), "rev-parse", "--show-toplevel").decode("utf-8").strip())
    env = dict(os.environ)
    if args.token:
        if not env.get("GITHUB_TOKEN"):
            r = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
            if r.returncode:
                sys.exit("gh is not logged in: gh auth login")
            env["GITHUB_TOKEN"] = r.stdout.strip()
        rest += ["-s", "GITHUB_TOKEN", *build_image()]
    with tempfile.TemporaryDirectory(prefix="act-", ignore_cleanup_errors=True) as tmp:
        work, own, local = prepare(root, Path(tmp).resolve())
        if not (own / args.workflows).exists():
            sys.exit(f"no {args.workflows} in {root}")
        cmd = [act, *rest, "-W", str(own / args.workflows)]
        for value in local:
            cmd += ["--local-repository", value]
        return subprocess.run(cmd, cwd=work, env=env).returncode


if __name__ == "__main__":
    sys.exit(main())
