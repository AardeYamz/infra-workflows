#!/usr/bin/env node
// The shared theme fetcher: gets the yl-theme files a repo pins in its theme.json, and moves that pin.
//
//   node theme.js [--dir DIR]          fetch what is missing or wrong into DIR/.theme-cache/<version>/
//   node theme.js --bump [--dir DIR]   pin the newest published version and rewrite DIR/theme.json
//
// DIR (default: the current folder) holds theme.json: {"version": "...", "files": {"<name>": "<sha256>"}}. The files it
// lists are the files fetched and re-pinned. A file that does not match its hash is refused. --bump checks every download
// against versions.json and writes theme.json only when all match. No dependencies, so one file is the whole tool.
"use strict";
const fs = require("fs");
const path = require("path");
const crypto = require("crypto");

const BASE = "https://theme.yannislam.org";
const sha256 = (buf) => crypto.createHash("sha256").update(buf).digest("hex");
// Names and versions become paths and URLs, so neither may contain a separator or start with a dot.
const SAFE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;

function safe(value, what) {
  if (typeof value !== "string" || !SAFE.test(value))
    throw new Error(`unsafe ${what}: ${JSON.stringify(value)}`);
  return value;
}

function readPin(dir) {
  const pin = JSON.parse(fs.readFileSync(path.join(dir, "theme.json"), "utf8"));
  safe(pin.version, "version in theme.json");
  Object.keys(pin.files).forEach((name) =>
    safe(name, "file name in theme.json"),
  );
  return pin;
}

const cachedFile = (dir, version, name) =>
  path.join(dir, ".theme-cache", version, name);
const matches = (file, hash) =>
  fs.existsSync(file) && sha256(fs.readFileSync(file)) === hash;

async function get(url, fetchImpl) {
  const res = await fetchImpl(url, { signal: AbortSignal.timeout(30000) });
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  return Buffer.from(await res.arrayBuffer());
}

async function verified(url, hash, source, fetchImpl) {
  const data = await get(url, fetchImpl);
  if (sha256(data) !== hash)
    throw new Error(
      `${url} does not match its hash in ${source}; refusing to use it`,
    );
  return data;
}

function store(file, data) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, data);
}

async function fetchPinned({ dir = ".", base = BASE, fetchImpl = fetch } = {}) {
  const { version, files } = readPin(dir);
  const fetched = [];
  for (const [name, hash] of Object.entries(files)) {
    const file = cachedFile(dir, version, name);
    if (matches(file, hash)) continue;
    store(
      file,
      await verified(
        `${base}/${version}/${name}`,
        hash,
        "theme.json",
        fetchImpl,
      ),
    );
    fetched.push(name);
  }
  return { version, fetched };
}

async function bump({ dir = ".", base = BASE, fetchImpl = fetch } = {}) {
  const names = Object.keys(readPin(dir).files);
  const versions = JSON.parse(
    (await get(`${base}/versions.json`, fetchImpl)).toString(),
  );
  const latest = safe(
    Object.keys(versions).sort().pop(),
    "version in versions.json",
  ); // v + UTC timestamp sorts as text
  const files = {},
    data = {};
  for (const name of names) {
    const hash = versions[latest][name];
    if (typeof hash !== "string")
      throw new Error(
        `versions.json has no hash for ${name} at ${latest}; theme.json not changed`,
      );
    data[name] = await verified(
      `${base}/${latest}/${name}`,
      hash,
      "versions.json",
      fetchImpl,
    );
    files[name] = hash;
  }
  for (const name of names) store(cachedFile(dir, latest, name), data[name]);
  fs.writeFileSync(
    path.join(dir, "theme.json"),
    JSON.stringify({ version: latest, files }, null, 2) + "\n",
  );
  return latest;
}

async function main(argv) {
  const { parseArgs } = require("util");
  const { values } = parseArgs({
    args: argv,
    options: {
      bump: { type: "boolean" },
      dir: { type: "string", default: "." },
    },
  });
  if (values.bump) return console.log(`pinned ${await bump(values)}`);
  const { version, fetched } = await fetchPinned(values);
  for (const name of fetched) console.log(`fetched ${name} (${version})`);
}

module.exports = { fetchPinned, bump };
if (require.main === module)
  main(process.argv.slice(2)).catch((e) => {
    console.error(e.message);
    process.exit(1);
  });
