# playback-lib

`lib.mjs` holds the browser test helpers that the `tests/playback-tabs` suites of yl-timeline and yl-trips share. It serves a built page on localhost, answers OpenStreetMap tile requests with flat tiles, records every Leaflet map, collects page errors, and prints PASS / FAIL / SKIP lines.

It lives here because this repo is public: both repos, and their CI, can download it without a token.

```js
import { open, reporter } from "./lib.mjs";
const { page, errors, close } = await open(dir, {
  width: 390,
  headers: { "Content-Security-Policy": "..." },
});
```

| Option of `open`  | Default      | Does                                                         |
| ----------------- | ------------ | ------------------------------------------------------------ |
| `width`, `height` | 1280, 900    | viewport                                                     |
| `latency`         | 120          | average ms before a tile answers                             |
| `leaflet`         | `LEAFLET_JS` | serve `leaflet.js` from this file instead of cdnjs           |
| `headers`         | none         | extra headers on every file served, e.g. the live site's CSP |

## Using it

A suite downloads `lib.mjs` at a pinned commit of this repo, checks its SHA-256 before running it, and copies it next to its own `node_modules` (it imports `playwright`). To update: change it here, merge, then in each repo set the new commit and hash together (`sha256sum playback-lib/lib.mjs`) and run its suite.

Keep `open` and `reporter` compatible: both repos call them.
