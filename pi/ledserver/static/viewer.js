// Live viewer: draws the feed with the same LedScreens C++ the board runs
// (compiled to WebAssembly by emulator/build.py, copied to static/screens.wasm).
'use strict';
const LedViewer = (() => {
  const W = 256, H = 64;
  let ex = null, canvas, ctx, img, mask, D = 4, gain = 1, lastJson = '', lastClock = '';
  const enc = new TextEncoder();

  function writeStr(ptr, cap, s) {
    const b = enc.encode(String(s)).subarray(0, cap - 1);
    const v = new Uint8Array(ex.memory.buffer, ptr, cap);
    v.set(b); v[b.length] = 0;
  }
  function flatten(o, pre, out) {
    for (const [k, v] of Object.entries(o)) {
      const key = pre ? pre + '.' + k : k;
      if (v !== null && typeof v === 'object') flatten(v, key, out); else out.push([key, v ?? '']);
    }
    return out;
  }
  function setup() {
    D = Math.max(2, Math.round((canvas.clientWidth * (window.devicePixelRatio || 1)) / W));
    canvas.width = W * D; canvas.height = H * D;
    img = ctx.createImageData(W * D, H * D);
    mask = new Float32Array(D * D);
    const c = (D - 1) / 2, r = D * 0.42;
    for (let y = 0; y < D; y++) for (let x = 0; x < D; x++) {
      const d = Math.hypot(x - c, y - c);
      mask[y * D + x] = d <= r ? 1 : d <= r + 1 ? r + 1 - d : 0;
    }
  }
  function paint() {
    const fb = new Uint8Array(ex.memory.buffer, ex.emu_framebuffer(), W * H * 3);
    const px = img.data, rowLen = W * D * 4;
    for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
      const i = (y * W + x) * 3, base = y * D * rowLen + x * D * 4;
      const lit = fb[i] + fb[i + 1] + fb[i + 2] > 0;
      const r = lit ? fb[i] * gain : 14, g = lit ? fb[i + 1] * gain : 14, b = lit ? fb[i + 2] * gain : 14;
      for (let my = 0; my < D; my++) for (let mx = 0; mx < D; mx++) {
        const m = mask[my * D + mx], o = base + my * rowLen + mx * 4;
        px[o] = r * m; px[o + 1] = g * m; px[o + 2] = b * m; px[o + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
  }
  function loop(t) {
    const d = new Date();
    const s = String(d.getHours()).padStart(2, '0') + ':' + String(d.getMinutes()).padStart(2, '0');
    if (s !== lastClock) { lastClock = s; writeStr(ex.emu_value_buffer(), ex.emu_value_capacity(), s); ex.emu_set_clock(); }
    ex.emu_render(t >>> 0);
    paint();
    requestAnimationFrame(loop);
  }
  return {
    async start(el) {
      canvas = el; ctx = canvas.getContext('2d');
      const r = await fetch((canvas && canvas.dataset.wasm) || '/static/screens.wasm');
      const { instance } = await WebAssembly.instantiate(await r.arrayBuffer(), {});
      ex = instance.exports;
      setup(); new ResizeObserver(setup).observe(canvas);
      ex.emu_reset();
      requestAnimationFrame(loop);
    },
    // feed = the board's JSON. brightness 0-128 is shown relative to the daytime cap.
    show(feed, brightness) {
      if (!ex) return;
      gain = Math.max(0, Math.min(1, brightness / 128));
      const { device, ...screen } = feed;
      const json = JSON.stringify(screen);
      if (json === lastJson) return;  // unchanged: don't restart scrolling
      lastJson = json; lastClock = '';
      ex.emu_reset();
      const kp = ex.emu_key_buffer(), kc = ex.emu_key_capacity(), vp = ex.emu_value_buffer(), vc = ex.emu_value_capacity();
      for (const [k, v] of flatten(screen, '', [])) { writeStr(kp, kc, k); writeStr(vp, vc, v); ex.emu_apply(); }
    },
  };
})();
