// Renders every tracked *.d2 file in the repository to a sibling *.svg,
// using D2.js (the official WASM build of d2, so no binary is needed).
// Layout and padding come from each diagram's own `vars` block; set the
// LAYOUT and PAD environment variables to override them for every diagram.
import { execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { D2 } from '@terrastruct/d2';

const root = execFileSync('git', ['rev-parse', '--show-toplevel'], { encoding: 'utf8' }).trim();
const files = execFileSync('git', ['ls-files', '-z', '*.d2'], { cwd: root, encoding: 'utf8' })
  .split('\0').filter(Boolean);

const layout = process.env.LAYOUT || undefined;
const pad = process.env.PAD ? Number(process.env.PAD) : undefined;

let failed = 0;
for (const rel of files) {
  const full = path.join(root, rel);
  const source = readFileSync(full, 'utf8');
  const outRel = rel.replace(/\.d2$/, '.svg');
  const outFull = path.join(root, outRel);
  const d2 = new D2();
  try {
    await d2.ready;
    const compileOpts = {};
    if (layout) compileOpts.layout = layout;
    const compiled = await d2.compile(source, compileOpts);
    if (compiled.error) throw new Error(compiled.error.message || compiled.error);
    const renderOpts = { ...(compiled.renderOptions || {}) };
    if (pad !== undefined && !Number.isNaN(pad)) renderOpts.pad = pad;
    const svg = await d2.render(compiled.diagram, renderOpts);
    writeFileSync(outFull, svg);
    console.log(`rendered ${rel} -> ${outRel} (${svg.length} bytes)`);
  } catch (e) {
    failed++;
    console.error(`${rel}: ${e?.message ?? e}`);
  }
}
console.log(`${files.length} d2 diagram(s) processed, ${failed} failed.`);
process.exit(failed ? 1 : 0);
