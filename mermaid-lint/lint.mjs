// Lints every ```mermaid block in the repo's tracked Markdown files with mermaid.parse.
// Usage: run it from inside the repo whose Markdown you want to check: node <path>/mermaid-lint/lint.mjs [file.md ...]
// Exits 1 if any block fails to parse. Under GitHub Actions it also writes ::error annotations.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import { JSDOM } from "jsdom";

// mermaid needs a DOM even to parse; install one before importing it.
const dom = new JSDOM("<!DOCTYPE html><body></body>");
globalThis.window = dom.window;
globalThis.document = dom.window.document;
const { default: mermaid } = await import("mermaid");
mermaid.initialize({ startOnLoad: false });

// The repo root, or null outside a git repository (then only file arguments can be linted).
function gitRoot() {
  try {
    return execFileSync("git", ["rev-parse", "--show-toplevel"], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return null;
  }
}

const root = gitRoot();
const args = process.argv.slice(2);
if (!args.length && root === null) {
  console.error(
    "mermaid-lint: not inside a git repository. Run it from a repo, or pass the Markdown files to lint as arguments.",
  );
  process.exit(2);
}
// File arguments are relative to the working directory; `git ls-files` paths are relative to the repo root.
const displayName = (abs) =>
  root === null ? abs : path.relative(root, abs).split(path.sep).join("/");
const files = args.length
  ? args.map((f) => ({
      abs: path.resolve(f),
      name: displayName(path.resolve(f)),
    }))
  : execFileSync("git", ["ls-files", "-z", "--", "*.md"], {
      cwd: root,
      encoding: "utf8",
    })
      .split("\0")
      .filter(Boolean)
      .map((f) => ({ abs: path.resolve(root, f), name: f }));

// A fence opens with ``` or ~~~ followed by "mermaid" and closes with the same character, at least as long.
function blocks(text) {
  const out = [];
  let open = null;
  text.split(/\r?\n/).forEach((line, i) => {
    if (!open) {
      const m = /^\s*(`{3,}|~{3,})\s*mermaid\b/.exec(line);
      if (m) open = { fence: m[1], start: i + 2, lines: [] };
    } else if (
      new RegExp(`^\\s*${open.fence[0]}{${open.fence.length},}\\s*$`).test(line)
    ) {
      out.push({ start: open.start, code: open.lines.join("\n") });
      open = null;
    } else {
      open.lines.push(line);
    }
  });
  if (open)
    out.push({
      start: open.start,
      code: open.lines.join("\n"),
      unclosed: true,
    });
  return out;
}

let checked = 0;
let failed = 0;
for (const { abs, name: rel } of files) {
  let text;
  try {
    text = readFileSync(abs, "utf8");
  } catch (e) {
    failed++;
    console.error(`${rel}: cannot read file (${e.code ?? e.message})`);
    continue;
  }
  for (const b of blocks(text)) {
    checked++;
    let message = null;
    if (b.unclosed) message = "mermaid block is never closed";
    else {
      try {
        await mermaid.parse(b.code);
      } catch (e) {
        message = String(e?.message ?? e)
          .split("\n")
          .slice(0, 5)
          .join("\n");
      }
    }
    if (message === null) continue;
    failed++;
    const rel_line = /line (\d+)/.exec(message);
    const line = b.start + (rel_line ? Number(rel_line[1]) - 1 : 0);
    console.error(`${rel}:${line}: ${message}`);
    if (process.env.GITHUB_ACTIONS)
      console.error(
        `::error file=${rel},line=${line}::${message.split("\n")[0]}`,
      );
  }
}
console.log(
  `${checked} mermaid block${checked === 1 ? "" : "s"} checked, ${failed} failed`,
);
process.exit(failed ? 1 : 0);
