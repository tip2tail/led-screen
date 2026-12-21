"""Draws the admin's app icon (an LED dot-matrix sign) as SVG and PNG.

Pure Python (zlib + struct), no image libraries. Run from the repo root:
    python tools/make_icons.py
Writes pi/ledserver/static/icons/*.
"""
import math
import pathlib
import struct
import zlib

OUT = pathlib.Path(__file__).resolve().parent.parent / "pi" / "ledserver" / "static" / "icons"

N = 14  # dots per side
BG, PANEL, OFF = (16, 18, 22), (6, 7, 9), (34, 37, 43)
RED, WHITE, AMBER = (225, 6, 0), (245, 245, 245), (255, 176, 0)

LETTERS = {  # 7 rows tall
    "L": ["#..", "#..", "#..", "#..", "#..", "#..", "###"],
    "E": ["###", "#..", "#..", "###", "#..", "#..", "###"],
    "D": ["##.", "#.#", "#.#", "#.#", "#.#", "#.#", "##."],
}


def grid() -> list[list[tuple | None]]:
    g = [[None] * N for _ in range(N)]
    for c in range(N):  # status bar
        g[0][c] = RED
        g[1][c] = RED
    x = 1
    for ch in "LED":
        rows = LETTERS[ch]
        for r, line in enumerate(rows):
            for i, px in enumerate(line):
                if px == "#":
                    g[3 + r][x + i + (1 if ch == "D" else 0)] = WHITE
        x += 4
    for c in range(1, 9):  # a progress bar
        g[12][c] = AMBER
    return g


def layout(size: float, inset: float):
    """Dot centres and radius for a panel inset by `inset` of the size on each side."""
    area = size * (1 - 2 * inset)
    pitch = area / N
    x0 = size * inset + pitch / 2
    return pitch, x0, pitch * 0.36


def svg(maskable: bool) -> str:
    S = 512
    inset = 0.17 if maskable else 0.1
    pitch, x0, r = layout(S, inset)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}">',
           '<defs><filter id="g" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="5"/></filter></defs>']
    if maskable:
        out.append(f'<rect width="{S}" height="{S}" fill="rgb{BG}"/>')
    else:
        out.append(f'<rect width="{S}" height="{S}" rx="{S * 0.22:.0f}" fill="rgb{BG}"/>')
    pad = pitch * 0.35
    out.append(f'<rect x="{x0 - pitch / 2 - pad:.1f}" y="{x0 - pitch / 2 - pad:.1f}" width="{pitch * N + 2 * pad:.1f}" '
               f'height="{pitch * N + 2 * pad:.1f}" rx="{pitch * 0.6:.1f}" fill="rgb{PANEL}"/>')
    g = grid()
    glow = []
    for rr in range(N):
        for c in range(N):
            col = g[rr][c]
            cx, cy = x0 + c * pitch, x0 + rr * pitch
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="rgb{col or OFF}"/>')
            if col:
                glow.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r * 1.25:.1f}" fill="rgb{col}"/>')
    out.insert(-N * N, f'<g filter="url(#g)" opacity=".55">{"".join(glow)}</g>')
    out.append("</svg>")
    return "\n".join(out)


def png(size: int, maskable: bool) -> bytes:
    """Rasterise the same design with 4x4 supersampling."""
    ss = 4
    inset = 0.17 if maskable else 0.1
    pitch, x0, r = layout(size, inset)
    rad = size * 0.22
    pad = pitch * 0.35
    p0, p1 = x0 - pitch / 2 - pad, x0 - pitch / 2 - pad + pitch * N + 2 * pad
    g = grid()

    def in_round_rect(x, y, a0, a1, rr):
        cx = min(max(x, a0 + rr), a1 - rr)
        cy = min(max(y, a0 + rr), a1 - rr)
        return (x - cx) ** 2 + (y - cy) ** 2 <= rr * rr

    rows = []
    for py in range(size):
        line = bytearray([0])
        for px in range(size):
            acc = [0.0, 0.0, 0.0, 0.0]
            # glow: nearest lit dot within reach adds a soft halo
            c = min(N - 1, max(0, round((px + .5 - x0) / pitch)))
            rr_ = min(N - 1, max(0, round((py + .5 - x0) / pitch)))
            for sy in range(ss):
                for sx in range(ss):
                    x, y = px + (sx + .5) / ss, py + (sy + .5) / ss
                    if not maskable and not in_round_rect(x, y, 0, size, rad):
                        continue
                    colr = BG
                    if in_round_rect(x, y, p0, p1, pitch * 0.6):
                        colr = PANEL
                        d = math.hypot(x - (x0 + c * pitch), y - (x0 + rr_ * pitch))
                        lit = g[rr_][c]
                        if d <= r:
                            colr = lit or OFF
                        elif lit and d <= r * 1.6:
                            t = (1 - (d - r) / (r * 0.6)) * 0.45
                            colr = tuple(int(PANEL[i] + (lit[i] - PANEL[i]) * t) for i in range(3))
                    for i in range(3):
                        acc[i] += colr[i]
                    acc[3] += 255
            n = ss * ss
            a = acc[3] / n
            if a:
                line += bytes([int(acc[0] / n * 255 / a + .5) if a else 0, int(acc[1] / n * 255 / a + .5),
                               int(acc[2] / n * 255 / a + .5), int(a + .5)])
            else:
                line += b"\0\0\0\0"
        rows.append(bytes(line))

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(svg(False), encoding="utf-8")
    (OUT / "icon-maskable.svg").write_text(svg(True), encoding="utf-8")
    for s in (16, 32, 180, 192, 512):
        (OUT / f"icon-{s}.png").write_bytes(png(s, False))
    for s in (192, 512):
        (OUT / f"icon-maskable-{s}.png").write_bytes(png(s, True))
    # iOS wants a full square (it rounds the corners itself)
    (OUT / "apple-touch-icon.png").write_bytes(png(180, True))
    print("wrote", sorted(p.name for p in OUT.iterdir()))


if __name__ == "__main__":
    main()
