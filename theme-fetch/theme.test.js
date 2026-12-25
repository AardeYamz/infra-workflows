// node --test theme-fetch/theme.test.js (no network: fetch is stubbed)
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("fs");
const os = require("os");
const path = require("path");
const crypto = require("crypto");
const { fetchPinned, bump } = require("./theme");

const sha = (s) => crypto.createHash("sha256").update(s).digest("hex");
const OLD = "v1",
  NEW = "v2";

function repo(t, pin = { version: OLD, files: { "a.css": sha("old") } }) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "theme-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  fs.writeFileSync(path.join(dir, "theme.json"), JSON.stringify(pin));
  return dir;
}
const pinOf = (dir) =>
  JSON.parse(fs.readFileSync(path.join(dir, "theme.json"), "utf8"));
const server = (routes) => async (url) => {
  const body = routes[new URL(url).pathname];
  return body === undefined
    ? new Response("", { status: 404 })
    : new Response(body);
};

test("fetches the pinned file once", async (t) => {
  const dir = repo(t);
  const fetchImpl = server({ "/v1/a.css": "old" });
  assert.deepStrictEqual((await fetchPinned({ dir, fetchImpl })).fetched, [
    "a.css",
  ]);
  assert.deepStrictEqual((await fetchPinned({ dir, fetchImpl })).fetched, []);
});

test("refuses a file that does not match the pin", async (t) => {
  const dir = repo(t);
  await assert.rejects(
    fetchPinned({ dir, fetchImpl: server({ "/v1/a.css": "tampered" }) }),
    /does not match/,
  );
  assert.ok(!fs.existsSync(path.join(dir, ".theme-cache")));
});

test("bump pins the newest version, only the files already listed", async (t) => {
  const dir = repo(t);
  const versions = JSON.stringify({
    [OLD]: {},
    [NEW]: { "a.css": sha("new"), "b.js": sha("b") },
  });
  assert.strictEqual(
    await bump({
      dir,
      fetchImpl: server({ "/versions.json": versions, "/v2/a.css": "new" }),
    }),
    NEW,
  );
  assert.deepStrictEqual(pinOf(dir), {
    version: NEW,
    files: { "a.css": sha("new") },
  });
});

test("bump leaves theme.json alone on a bad download or a missing hash", async (t) => {
  const dir = repo(t);
  const before = pinOf(dir);
  const good = JSON.stringify({ [NEW]: { "a.css": sha("new") } });
  await assert.rejects(
    bump({
      dir,
      fetchImpl: server({ "/versions.json": good, "/v2/a.css": "tampered" }),
    }),
    /does not match/,
  );
  await assert.rejects(
    bump({
      dir,
      fetchImpl: server({ "/versions.json": JSON.stringify({ [NEW]: {} }) }),
    }),
    /no hash/,
  );
  assert.deepStrictEqual(pinOf(dir), before);
});

test("refuses names and versions that would leave the cache folder", async (t) => {
  const fetchImpl = server({});
  await assert.rejects(
    fetchPinned({
      dir: repo(t, { version: OLD, files: { "../x": sha("") } }),
      fetchImpl,
    }),
    /unsafe/,
  );
  await assert.rejects(
    fetchPinned({ dir: repo(t, { version: "..", files: {} }), fetchImpl }),
    /unsafe/,
  );
});
