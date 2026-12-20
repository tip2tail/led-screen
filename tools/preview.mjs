// Render every sample screen through the compiled wasm to PNG-ready raw RGB.
// Usage: node tools/preview.mjs <out_dir> [timeMs]
import fs from 'node:fs';
import path from 'node:path';
const root = path.resolve(path.dirname(new URL(import.meta.url).pathname), '..');
const out = process.argv[2] || path.join(root, 'emulator', 'dist', 'preview');
const tMs = +(process.argv[3] || 0);
fs.mkdirSync(out, { recursive: true });
const { instance } = await WebAssembly.instantiate(fs.readFileSync(path.join(root, 'emulator/dist/screens.wasm')), {});
const ex = instance.exports, enc = new TextEncoder();
const w = (p, c, s) => { const b = enc.encode(String(s)).subarray(0, c - 1); const v = new Uint8Array(ex.memory.buffer, p, c); v.set(b); v[b.length] = 0; };
const flat = (o, pre = '', acc = []) => { for (const [k, v] of Object.entries(o)) { const key = pre ? pre + '.' + k : k; if (v && typeof v === 'object') flat(v, key, acc); else acc.push([key, String(v)]); } return acc; };
for (const f of fs.readdirSync(path.join(root, 'samples')).filter(f => f.endsWith('.json')).sort()) {
  const obj = JSON.parse(fs.readFileSync(path.join(root, 'samples', f), 'utf8'));
  if (!obj.clock) obj.clock = '18:40';
  ex.emu_reset();
  for (const [k, v] of flat(obj)) { w(ex.emu_key_buffer(), ex.emu_key_capacity(), k); w(ex.emu_value_buffer(), ex.emu_value_capacity(), v); ex.emu_apply(); }
  ex.emu_render(1000); ex.emu_render(1000 + tMs);
  const fb = new Uint8Array(ex.memory.buffer, ex.emu_framebuffer(), 256 * 64 * 3);
  fs.writeFileSync(path.join(out, f.replace('.json', '.rgb')), fb);
}
console.log('rendered to', out);
