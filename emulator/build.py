#!/usr/bin/env python3
"""Build the browser emulator: compile lib/LedScreens + wasm_main.cpp to
WebAssembly with clang, then inline the wasm and sample screens into
emulator/dist/index.html (one self-contained file, open it in any browser).

Needs clang with the wasm32 target and wasm-ld (LLVM 15+). On Windows:
  winget install LLVM.LLVM     then    python emulator\\build.py
"""
import base64, json, pathlib, shutil, subprocess, sys

root = pathlib.Path(__file__).resolve().parent.parent
lib = root / "lib" / "LedScreens" / "src"
out_dir = root / "emulator" / "dist"
out_dir.mkdir(parents=True, exist_ok=True)
wasm = out_dir / "screens.wasm"

clang = shutil.which("clang") or shutil.which("clang++")
if not clang:
    sys.exit("clang not found. Install LLVM (winget install LLVM.LLVM) and retry.")

cmd = [
    clang, "--target=wasm32", "-O2", "-std=c++17", "-ffreestanding", "-nostdlib",
    "-fno-exceptions", "-fno-rtti", "-fno-threadsafe-statics", "-x", "c++",
    "-I", str(lib),
    "-Wl,--no-entry", "-Wl,--strip-all",
    "-o", str(wasm),
    str(root / "emulator" / "wasm_main.cpp"),
    str(lib / "Renderer.cpp"), str(lib / "ScreenData.cpp"),
]
subprocess.run(cmd, check=True)

samples = {}
for f in sorted((root / "samples").glob("*.json")):
    samples[f.stem] = json.loads(f.read_text(encoding="utf-8"))

shell = (root / "emulator" / "shell.html").read_text(encoding="utf-8")
html = (shell
        .replace("/*__WASM_BASE64__*/", base64.b64encode(wasm.read_bytes()).decode())
        .replace("/*__SAMPLES__*/", json.dumps(samples, indent=1)))
(out_dir / "index.html").write_text(html, encoding="utf-8")
print(f"wrote {out_dir / 'index.html'} ({wasm.stat().st_size} byte wasm)")

# The Pi server's live viewer loads the same wasm as a file.
viewer_wasm = root / "pi" / "ledserver" / "static" / "screens.wasm"
shutil.copyfile(wasm, viewer_wasm)
print(f"copied the wasm to {viewer_wasm}")
