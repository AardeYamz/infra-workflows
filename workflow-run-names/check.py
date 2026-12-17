"""Every `on.workflow_run.workflows` entry must name a workflow of this repo. Standard library only: no YAML parser."""
import fnmatch
import pathlib
import re
import sys


def scalar(text):
    """A YAML one-line scalar: quoted, or plain up to a comment."""
    text = text.strip()
    quoted = re.match(r"""(['"])(.*?)\1""", text)
    return quoted.group(2) if quoted else re.split(r"\s+#", text)[0].strip()


def listed(text):
    """(line number, name) for each entry under workflow_run.workflows: a flow list, a block list or one string."""
    lines = [(n, line) for n, line in enumerate(text.splitlines(), 1) if line.strip() and not line.lstrip().startswith("#")]
    run = keys = None  # the indentation of `workflow_run:` and of `workflows:` while inside them
    for n, line in lines:
        indent, body = len(line) - len(line.lstrip()), line.strip()
        if keys is not None:
            if body.startswith("- ") and indent >= keys:
                yield n, scalar(body[2:])
                continue
            keys = None
        if run is not None and indent <= run:
            run = None
        if run is None:
            if re.match(r"workflow_run:\s*(#.*)?$", body) and indent:
                run = indent
        elif body.startswith("workflows:"):
            value = body[len("workflows:"):].strip()
            if value.startswith("["):
                for item in re.findall(r"""'[^']*'|"[^"]*"|[^,\[\]]+""", value[1:value.rfind("]")]):
                    if item.strip():
                        yield n, scalar(item)
            elif value and not value.startswith("#"):
                yield n, scalar(value)
            else:
                keys = indent


def main(directory):
    files = sorted(p for p in pathlib.Path(directory).glob("*") if p.suffix in (".yml", ".yaml"))
    texts = {p: p.read_text(encoding="utf-8") for p in files}
    names = []
    for path, text in texts.items():
        name = re.search(r"^name:(.+)$", text, re.MULTILINE)
        # A workflow without a name goes by its path.
        names.append(scalar(name.group(1)) if name else f".github/workflows/{path.name}")
    bad = 0
    for path, text in texts.items():
        for line, wanted in listed(text):
            if wanted not in names and not fnmatch.filter(names, wanted):
                print(f"::error file={path.as_posix()},line={line}::workflow_run names '{wanted}', "
                      "but no workflow in this repo is called that.")
                bad = 1
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
