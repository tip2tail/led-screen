# Emulator

`emulator/dist/index.html` is one self-contained page: the `lib/LedScreens`
C++ compiled to WebAssembly, inlined along with the sample screens. Open it in
any browser by double-clicking it; no server needed.

- Pick a sample screen, or edit the JSON: the display redraws as you type.
- Controls for brightness, the smoked acrylic look and scroll speed.
- **Hold the case button** shows the screen the board draws while the button is held.
- **Start polling** fetches the feed URL (default `http://localhost:8000/screen`)
  the same way the ESP32 does. Run `python pi\mock_feed.py` first (it sends
  `Access-Control-Allow-Origin: *` so the page can poll it).

## Rebuilding

After changing anything in `lib/LedScreens`, `emulator/` or `samples/`:

```powershell
winget install LLVM.LLVM     # once: clang + wasm-ld (LLVM 15+). Installed on the Surface 20 Dec 2026 (C:\Program Files\LLVM\bin; open a new terminal so it's on PATH).
python emulator\build.py
```

`build.py` compiles `emulator/wasm_main.cpp` + `Renderer.cpp` + `ScreenData.cpp`
freestanding for `wasm32`, then inlines the wasm and `samples/*.json` into
`dist/index.html`. `dist/screens.wasm` is a build by-product and git ignores it;
`dist/index.html` is committed so the emulator works without building.

That is why `lib/LedScreens` must stay freestanding: no Arduino, std or heap.

## Headless preview

`node tools/preview.mjs [out_dir] [timeMs]` renders every sample through
`dist/screens.wasm` to raw RGB for quick checks (needs Node and a built wasm).
