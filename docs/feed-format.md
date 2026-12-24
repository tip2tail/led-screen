# Feed format

The Pi serves `GET /screen`, returning one JSON object: the screen to show now.
Examples: `samples/*.json`.

Both the firmware and the emulator flatten nested JSON into dotted keys
(`left.sub.0`, `grid.3.color`) and pass each one to `led::applyField()` in
`lib/LedScreens/src/ScreenData.cpp`. That function is the only place the
mapping is defined; unknown keys are ignored. Before applying a new body the
screen is reset to defaults, so omitted fields fall back to defaults.

Values are strings or numbers. Colours are `"#rrggbb"`, `"rrggbb"` or `"#rgb"`.
Text is **ASCII only**: anything else shows as `?`.

## Common fields

| Key | Values | Meaning |
|---|---|---|
| `layout` | `standard` (default), `split`, `grid` | which layout to draw |
| `mode` | `idle` (default), `f1`, `plane`, `train` | status bar icon |
| `label` | text, up to 23 chars | status bar label, e.g. `PLANE OVERHEAD`. Longer text is cut off, so the Pi builds variable labels with `fit_label()` |
| `clock` | `"18:42"` | optional; if absent the ESP32 shows its own NTP clock |
| `accent` | colour | status bar colour |

## standard layout

| Key | Meaning |
|---|---|
| `headline` | 14-dot font, about 21 chars still, longer scrolls (max 95) |
| `headline_color` | colour |
| `lines` | array of 2 strings, 7-dot font, 42 chars each |
| `line_colors` | array of 2 colours |
| `heading` | plane track in degrees for the direction arrow; omit or empty for none |

## split layout

`left` and `right` objects, each with:

| Key | Meaning |
|---|---|
| `title`, `title_color` | top line of the half |
| `big`, `big_color` | 14-dot font, about 10 chars |
| `sub` (array of 2), `sub_color` | 7-dot font, about 21 chars |

## grid layout

`grid`: array of up to 6 drivers, in two columns of three:

| Key | Meaning |
|---|---|
| `text` | big font, e.g. `"1 NOR"` (11 chars max) |
| `extra` | small font, e.g. `"+1.842"` (11 chars max) |
| `color` | team colour |

## device block (from the Pi server)

Not drawn: it tells the board how to behave. `applyField()` ignores it.

| Key | Meaning |
|---|---|
| `device.brightness` | 0 to 128. Night mode dims (or 0 = off); the board caps it at 128 |
| `device.fw_version` | the firmware the Pi offers; if it differs from the board's `FW_VERSION` the board updates |
| `device.fw_url` | path of the image, `/device/firmware.bin` |

The admin page's live viewer uses `device.brightness` to dim its picture the same way.

## Adding a field

1. Add it to `ScreenData` and `applyField()` in `lib/LedScreens`.
2. Draw it in `Renderer.cpp`.
3. Add it here and to a sample, rebuild the emulator ([emulator.md](emulator.md)) and reflash.

## Layout `bins` (bin day)

`"mode": "bin"` puts a small wheelie bin icon in the status bar. `"layout": "bins"`
draws up to four large wheelie bins side by side, each in its own colour with its
name underneath, and `lines.0` centred along the bottom:

```json
{"mode": "bin", "layout": "bins", "label": "BIN DAY TOMORROW", "accent": "#303030",
 "bins": [{"name": "Rubbish", "color": "#c0c0c0"}, {"name": "Food", "color": "#804040"}],
 "lines": ["Put the bins out tonight", ""]}
```

The Pi also sends `headline` (the names joined with " + ") so renderers older than
firmware 0.3.1 / the current `screens.wasm` still show something sensible.

## Status bar icon by name

`"icon"` overrides the mode's icon: `beach`, `ship`, `city`, `home`, `snow`, `tent`, `plane`, `train`, `flag`, `clock`, `bin` (firmware 0.3.2+).


## Train layout

`"layout": "train"`: the BR double arrow (white on BR red #FF4200, 34 x 21, traced from the real logo) at the left of the main area, the headline beside it, then the divider and the two lines as in the standard layout (firmware 0.3.5+; the traced logo from 0.3.6).
