#!/usr/bin/env python3
"""Copy the emulator's WebAssembly into the Pi server's static folder.

emulator/dist/index.html carries the compiled LedScreens wasm inline (base64).
The admin page's live viewer needs it as a file. emulator/build.py does this
step itself after a rebuild; this script does it without LLVM installed.

    python tools/extract_wasm.py
"""
import base64
import pathlib
import re

root = pathlib.Path(__file__).resolve().parent.parent
html = (root / "emulator" / "dist" / "index.html").read_text(encoding="utf-8")
m = re.search(r'const WASM_B64 = "([A-Za-z0-9+/=]+)"', html)
if not m:
    raise SystemExit("no inline wasm found in emulator/dist/index.html")
out = root / "pi" / "ledserver" / "static" / "screens.wasm"
out.write_bytes(base64.b64decode(m.group(1)))
print(f"wrote {out} ({out.stat().st_size} bytes)")
