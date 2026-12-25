// Browser test helpers for the yl-timeline and yl-trips pages: serve a built page, answer OpenStreetMap tile requests
// with flat tiles (no network, comparable runs), record every Leaflet map as window.__maps (window.__m(<container id>)
// finds one, and map.__flies counts its flyTo calls), and collect page errors. LEAFLET_JS=<path to leaflet.js> serves
// Leaflet from disk instead of cdnjs. Each repo downloads this file at a pinned commit and checks its SHA-256 (see
// README.md here); it imports "playwright", so copy it into the folder whose node_modules has it.
import { chromium } from "playwright";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { deflateSync } from "node:zlib";
import { join, extname } from "node:path";

const types = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".json": "application/json",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".woff2": "font/woff2",
  ".jpg": "image/jpeg",
  ".webp": "image/webp",
};
const crcT = Array.from({ length: 256 }, (_, n) => {
  let c = n;
  for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
  return c >>> 0;
});
const crc = (b) => {
  let c = ~0;
  for (const x of b) c = crcT[(c ^ x) & 255] ^ (c >>> 8);
  return ~c >>> 0;
};
const chunk = (t, d) => {
  const l = Buffer.alloc(4);
  l.writeUInt32BE(d.length);
  const td = Buffer.concat([Buffer.from(t), d]);
  const c = Buffer.alloc(4);
  c.writeUInt32BE(crc(td));
  return Buffer.concat([l, td, c]);
};
const ihdr = Buffer.alloc(13);
ihdr.writeUInt32BE(256, 0);
ihdr.writeUInt32BE(256, 4);
ihdr[8] = 8;
ihdr[9] = 2;
const row = Buffer.concat([
  Buffer.from([0]),
  Buffer.from(Array(256).fill([200, 215, 190]).flat()),
]);
const png = Buffer.concat([
  Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
  chunk("IHDR", ihdr),
  chunk("IDAT", deflateSync(Buffer.concat(Array(256).fill(row)))),
  chunk("IEND", Buffer.alloc(0)),
]);

// headers: extra response headers for every file served, such as the live site's Content-Security-Policy, so a page
// that breaks it fails with a page error.
export async function open(
  dir,
  {
    width = 1280,
    height = 900,
    latency = 120,
    leaflet = process.env.LEAFLET_JS,
    headers = {},
  } = {},
) {
  const server = createServer(async (req, res) => {
    const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
    try {
      const f = join(dir, p.endsWith("/") ? p + "index.html" : p);
      const b = await readFile(f);
      res.writeHead(200, {
        ...headers,
        "content-type": types[extname(f)] || "application/octet-stream",
      });
      res.end(b);
    } catch {
      res.writeHead(404);
      res.end();
    }
  }).listen(0);
  const browser = await chromium.launch({
    headless: !process.argv.includes("--headed"),
  });
  const page = await (
    await browser.newContext({ viewport: { width, height } })
  ).newPage();
  await page.addInitScript(() => {
    window.__maps = [];
    let _L;
    Object.defineProperty(window, "L", {
      configurable: true,
      get: () => _L,
      set(v) {
        _L = v;
        if (v && v.Map && v.Map.addInitHook)
          v.Map.addInitHook(function () {
            window.__maps.push(this);
            const f = this.flyTo;
            this.__flies = 0;
            this.flyTo = function () {
              this.__flies++;
              return f.apply(this, arguments);
            };
          });
      },
    });
    window.__m = (id) => window.__maps.find((m) => m.getContainer().id === id);
  });
  await page.route("https://tile.openstreetmap.org/**", async (r) => {
    await new Promise((x) =>
      setTimeout(x, latency * (0.6 + Math.random() * 0.8)),
    );
    await r.fulfill({ status: 200, contentType: "image/png", body: png });
  });
  if (leaflet)
    await page.route("https://cdnjs.cloudflare.com/**/leaflet.js", async (r) =>
      r.fulfill({
        status: 200,
        contentType: "text/javascript",
        body: await readFile(leaflet),
      }),
    );
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push("console: " + m.text());
  });
  await page.goto(`http://localhost:${server.address().port}/`, {
    waitUntil: "load",
  });
  const close = async () => {
    await browser.close();
    server.close();
  };
  return { page, errors, close };
}

// PASS / FAIL / SKIP lines; the run fails if any check failed
export function reporter() {
  const rows = [];
  return {
    check(name, ok, detail = "") {
      rows.push({ name, ok, detail });
      console.log(
        `${ok ? "PASS" : "FAIL"}  ${name}${detail ? "  — " + detail : ""}`,
      );
    },
    skip(name, why) {
      console.log(`SKIP  ${name}  — ${why}`);
    },
    get failed() {
      return rows.filter((r) => !r.ok).length;
    },
  };
}
