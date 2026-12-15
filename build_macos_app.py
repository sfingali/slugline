#!/usr/bin/env python3
"""Reproducible pure-Python builder for Slugline.app on macOS.

Generates `/Users/m1pro/Documents/Movie Master Spec/Slugline.app` (or a custom
output path via `--output`) with:
  - Contents/Info.plist (bundle metadata + screenplay document type bindings)
  - Contents/PkgInfo
  - Contents/Resources/AppIcon.icns (retro-modern CRT + film-frame "SL_" icon)
  - Contents/MacOS/Slugline (executable launcher that binds a free localhost
    port, starts `slugline web`, waits for readiness, opens the browser, and
    logs to ~/Library/Logs/Slugline.log)

Zero external dependencies: uses only Python stdlib + macOS `sips`/`iconutil`.
"""

from __future__ import annotations

import argparse
import math
import os
import plistlib
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

APP_NAME = "Slugline"
BUNDLE_ID = "local.slugline.app"
APP_VERSION = "1.1.0"
BUNDLE_SIGNATURE = "SLGL"


# ---------------------------------------------------------------------------
# Pure-Python 1024x1024 RGBA PNG icon renderer (retro-modern CRT + "SL_")
# ---------------------------------------------------------------------------


def _write_png_rgba(path: Path, width: int, height: int, rgba: bytearray) -> None:
    """Encode an RGBA bytearray as a valid 8-bit PNG file."""
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter type 0 (None)
        start = y * stride
        raw.extend(rgba[start : start + stride])

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    compressed = zlib.compress(bytes(raw), level=6)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", compressed)
        + _chunk(b"IEND", b"")
    )
    path.write_bytes(png_bytes)


class _Canvas:
    """Fast pure-Python RGBA drawing surface using row-slice operations."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.buf = bytearray(size * size * 4)

    def _blend_span(
        self, y: int, x0: int, x1: int, r: int, g: int, b: int, a: int
    ) -> None:
        if y < 0 or y >= self.size:
            return
        x0 = max(0, x0)
        x1 = min(self.size, x1)
        if x0 >= x1 or a <= 0:
            return
        stride = self.size * 4
        if a == 255:
            pixel = bytes((r, g, b, 255))
            start = y * stride + x0 * 4
            self.buf[start : start + (x1 - x0) * 4] = pixel * (x1 - x0)
            return
        inv = 255 - a
        base = y * stride + x0 * 4
        buf = self.buf
        for _ in range(x1 - x0):
            da = buf[base + 3]
            if da == 0:
                buf[base] = r
                buf[base + 1] = g
                buf[base + 2] = b
                buf[base + 3] = a
            else:
                out_a = a + (da * inv) // 255
                if out_a > 0:
                    buf[base] = (r * a + buf[base] * da * inv // 255) // out_a
                    buf[base + 1] = (g * a + buf[base + 1] * da * inv // 255) // out_a
                    buf[base + 2] = (b * a + buf[base + 2] * da * inv // 255) // out_a
                    buf[base + 3] = out_a
            base += 4

    def fill_rect(
        self, x0: int, y0: int, x1: int, y1: int, color: tuple[int, int, int, int]
    ) -> None:
        r, g, b, a = color
        for y in range(max(0, y0), min(self.size, y1)):
            self._blend_span(y, x0, x1, r, g, b, a)

    def fill_rounded_rect(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        radius: int,
        color_top: tuple[int, int, int, int],
        color_bot: tuple[int, int, int, int] | None = None,
    ) -> None:
        if color_bot is None:
            color_bot = color_top
        h = max(1, y1 - y0 - 1)
        rad = min(radius, (x1 - x0) // 2, (y1 - y0) // 2)
        for y in range(max(0, y0), min(self.size, y1)):
            t = (y - y0) / h
            r = int(color_top[0] + (color_bot[0] - color_top[0]) * t)
            g = int(color_top[1] + (color_bot[1] - color_top[1]) * t)
            b = int(color_top[2] + (color_bot[2] - color_top[2]) * t)
            a = int(color_top[3] + (color_bot[3] - color_top[3]) * t)

            if y < y0 + rad:
                dy = (y0 + rad) - y - 0.5
                dx = math.sqrt(max(0.0, rad * rad - dy * dy))
                inset = rad - dx
            elif y >= y1 - rad:
                dy = y - (y1 - rad) + 0.5
                dx = math.sqrt(max(0.0, rad * rad - dy * dy))
                inset = rad - dx
            else:
                inset = 0.0

            ix = int(math.floor(inset))
            frac = 1.0 - (inset - ix)
            edge_a = int(a * max(0.0, min(1.0, frac)))
            lx = x0 + ix
            rx = x1 - ix
            if lx < rx:
                # Anti-aliased edge pixels on curved rows
                if inset > 0.0 and rx - lx >= 2:
                    self._blend_span(y, lx, lx + 1, r, g, b, edge_a)
                    self._blend_span(y, lx + 1, rx - 1, r, g, b, a)
                    self._blend_span(y, rx - 1, rx, r, g, b, edge_a)
                else:
                    self._blend_span(y, lx, rx, r, g, b, a)

    def draw_rounded_border(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        radius: int,
        thickness: int,
        color: tuple[int, int, int, int],
    ) -> None:
        """Draw a crisp rounded rectangle outline."""
        rad = min(radius, (x1 - x0) // 2, (y1 - y0) // 2)
        in_rad = max(0, rad - thickness)
        r, g, b, a = color
        for y in range(max(0, y0), min(self.size, y1)):
            if y < y0 + rad:
                dy = (y0 + rad) - y - 0.5
                outer_inset = rad - math.sqrt(max(0.0, rad * rad - dy * dy))
            elif y >= y1 - rad:
                dy = y - (y1 - rad) + 0.5
                outer_inset = rad - math.sqrt(max(0.0, rad * rad - dy * dy))
            else:
                outer_inset = 0.0

            olx = x0 + int(round(outer_inset))
            orx = x1 - int(round(outer_inset))

            if y < y0 + thickness or y >= y1 - thickness:
                self._blend_span(y, olx, orx, r, g, b, a)
            else:
                iy0 = y0 + thickness
                iy1 = y1 - thickness
                if y < iy0 + in_rad:
                    dy = (iy0 + in_rad) - y - 0.5
                    inner_inset = in_rad - math.sqrt(max(0.0, in_rad * in_rad - dy * dy))
                elif y >= iy1 - in_rad:
                    dy = y - (iy1 - in_rad) + 0.5
                    inner_inset = in_rad - math.sqrt(max(0.0, in_rad * in_rad - dy * dy))
                else:
                    inner_inset = 0.0
                ilx = (x0 + thickness) + int(round(inner_inset))
                irx = (x1 - thickness) - int(round(inner_inset))
                self._blend_span(y, olx, ilx, r, g, b, a)
                self._blend_span(y, irx, orx, r, g, b, a)


def _draw_glyph_grid(
    canvas: _Canvas,
    grid: list[str],
    ox: int,
    oy: int,
    cell: int,
    color: tuple[int, int, int, int],
    glow: tuple[int, int, int, int] | None = None,
) -> None:
    """Render a crisp geometric block-pixel glyph with optional phosphor bloom."""
    if glow is not None:
        gr, gg, gb, ga = glow
        pad = max(2, cell // 2)
        for gy, row in enumerate(grid):
            for gx, ch in enumerate(row):
                if ch == "#":
                    x0 = ox + gx * cell - pad
                    y0 = oy + gy * cell - pad
                    x1 = ox + (gx + 1) * cell + pad
                    y1 = oy + (gy + 1) * cell + pad
                    canvas.fill_rounded_rect(x0, y0, x1, y1, pad, (gr, gg, gb, ga))
    for gy, row in enumerate(grid):
        for gx, ch in enumerate(row):
            if ch == "#":
                x0 = ox + gx * cell
                y0 = oy + gy * cell
                canvas.fill_rect(x0, y0, x0 + cell, y0 + cell, color)


def generate_master_icon_png(png_path: Path, size: int = 1024) -> None:
    """Draw a 1024x1024 retro-modern Slugline icon (dark CRT bezel + film sprockets + SL_)."""
    c = _Canvas(size)

    # Outer macOS icon bounds (standard ~100px padding on 1024px canvas)
    pad = int(size * 0.095)  # ~97px
    x0, y0, x1, y1 = pad, pad, size - pad, size - pad
    radius = int((x1 - x0) * 0.225)  # macOS Big Sur+ squircle curvature

    # Soft drop shadow underneath bezel
    c.fill_rounded_rect(
        x0, y0 + 18, x1, y1 + 18, radius, (0, 0, 0, 85), (0, 0, 0, 110)
    )

    # Main dark anodized CRT housing (charcoal metallic vertical gradient)
    c.fill_rounded_rect(
        x0, y0, x1, y1, radius, (46, 50, 58, 255), (20, 22, 27, 255)
    )

    # Crisp metallic top/outer rim highlight
    c.draw_rounded_border(x0, y0, x1, y1, radius, 6, (96, 104, 118, 175))
    c.draw_rounded_border(
        x0 + 6, y0 + 6, x1 - 6, y1 - 6, radius - 6, 4, (12, 13, 16, 220)
    )

    # Left and right 35mm film-frame sprocket perforations along the dark bezel rails
    sprocket_w = 24
    sprocket_h = 44
    sprocket_r = 7
    rail_left_x = x0 + 34
    rail_right_x = x1 - 34 - sprocket_w
    num_sprockets = 7
    rail_top = y0 + 126
    rail_bot = y1 - 126 - sprocket_h
    for i in range(num_sprockets):
        sy = int(rail_top + (rail_bot - rail_top) * i / (num_sprockets - 1))
        # Subtle recessed sprocket hole with dim amber/graphite rim
        c.fill_rounded_rect(
            rail_left_x,
            sy,
            rail_left_x + sprocket_w,
            sy + sprocket_h,
            sprocket_r,
            (9, 10, 12, 255),
            (18, 20, 24, 255),
        )
        c.draw_rounded_border(
            rail_left_x,
            sy,
            rail_left_x + sprocket_w,
            sy + sprocket_h,
            sprocket_r,
            2,
            (72, 78, 90, 140),
        )
        c.fill_rounded_rect(
            rail_right_x,
            sy,
            rail_right_x + sprocket_w,
            sy + sprocket_h,
            sprocket_r,
            (9, 10, 12, 255),
            (18, 20, 24, 255),
        )
        c.draw_rounded_border(
            rail_right_x,
            sy,
            rail_right_x + sprocket_w,
            sy + sprocket_h,
            sprocket_r,
            2,
            (72, 78, 90, 140),
        )

    # Recessed inner CRT screen bezel
    bx0, by0, bx1, by1 = x0 + 82, y0 + 96, x1 - 82, y1 - 116
    brad = 64
    c.fill_rounded_rect(
        bx0 - 10,
        by0 - 10,
        bx1 + 10,
        by1 + 10,
        brad + 10,
        (10, 11, 14, 255),
        (56, 62, 72, 255),
    )

    # Deep phosphor CRT glass interior
    c.fill_rounded_rect(
        bx0, by0, bx1, by1, brad, (14, 20, 17, 255), (8, 12, 10, 255)
    )

    # Subtle central CRT phosphor glow (concentric soft bands)
    cx = (bx0 + bx1) // 2
    cy = (by0 + by1) // 2
    for step, alpha in [(240, 10), (190, 14), (140, 18), (90, 16)]:
        c.fill_rounded_rect(
            cx - step,
            cy - int(step * 0.78),
            cx + step,
            cy + int(step * 0.78),
            step // 2,
            (72, 235, 160, alpha),
        )

    # Subtle glass glare highlight along the top curve of the CRT
    c.fill_rounded_rect(
        bx0 + 28,
        by0 + 18,
        bx1 - 28,
        by0 + 84,
        28,
        (255, 255, 255, 20),
        (255, 255, 255, 0),
    )

    # Crisp retro CRT scanlines across the glass viewport
    for sy in range(by0 + 16, by1 - 16, 10):
        c.fill_rect(bx0 + 14, sy, bx1 - 14, sy + 3, (0, 0, 0, 58))

    # Minimalist film-frame / viewfinder corner brackets inside the CRT
    bracket_c = (120, 225, 175, 150)
    blen = 36
    bthk = 5
    m = 36
    # Top-left
    c.fill_rect(bx0 + m, by0 + m, bx0 + m + blen, by0 + m + bthk, bracket_c)
    c.fill_rect(bx0 + m, by0 + m, bx0 + m + bthk, by0 + m + blen, bracket_c)
    # Top-right
    c.fill_rect(bx1 - m - blen, by0 + m, bx1 - m, by0 + m + bthk, bracket_c)
    c.fill_rect(bx1 - m - bthk, by0 + m, bx1 - m, by0 + m + blen, bracket_c)
    # Bottom-left
    c.fill_rect(bx0 + m, by1 - m - bthk, bx0 + m + blen, by1 - m, bracket_c)
    c.fill_rect(bx0 + m, by1 - m - blen, bx0 + m + bthk, by1 - m, bracket_c)
    # Bottom-right
    c.fill_rect(bx1 - m - blen, by1 - m - bthk, bx1 - m, by1 - m, bracket_c)
    c.fill_rect(bx1 - m - bthk, by1 - m - blen, bx1 - m, by1 - m, bracket_c)

    # Bold monochrome "SL_" glyph centered on the CRT glass
    # Each letter is on an 8-row geometric grid; cell=28px -> height 224px
    glyph_s = [
        " ##### ",
        "##   ##",
        "##     ",
        " ##### ",
        "     ##",
        "##   ##",
        " ##### ",
    ]
    glyph_l = [
        "##     ",
        "##     ",
        "##     ",
        "##     ",
        "##     ",
        "##     ",
        "#######",
    ]
    glyph_cursor = [
        "       ",
        "       ",
        "       ",
        "       ",
        "       ",
        "###### ",
        "###### ",
    ]

    cell = 28
    gap = 24
    total_w = (7 * cell) + gap + (7 * cell) + gap + (6 * cell)
    total_h = 7 * cell
    gx0 = cx - total_w // 2
    gy0 = cy - total_h // 2 + 4

    monochrome_fg = (232, 250, 240, 255)
    monochrome_glow = (68, 240, 165, 36)
    cursor_fg = (88, 255, 178, 255)
    cursor_glow = (68, 245, 165, 52)

    _draw_glyph_grid(c, glyph_s, gx0, gy0, cell, monochrome_fg, monochrome_glow)
    _draw_glyph_grid(
        c, glyph_l, gx0 + 7 * cell + gap, gy0, cell, monochrome_fg, monochrome_glow
    )
    _draw_glyph_grid(
        c,
        glyph_cursor,
        gx0 + 14 * cell + 2 * gap,
        gy0,
        cell,
        cursor_fg,
        cursor_glow,
    )

    # Bottom bezel status detail: tiny glowing power LED + subtle "slugline" bar
    led_x = bx1 - 36
    led_y = y1 - 66
    c.fill_rounded_rect(
        led_x - 8, led_y - 8, led_x + 22, led_y + 22, 15, (64, 240, 150, 55)
    )
    c.fill_rounded_rect(
        led_x, led_y, led_x + 14, led_y + 14, 7, (110, 255, 185, 255)
    )
    # Engraved dark slot bar on bottom bezel
    c.fill_rounded_rect(
        bx0 + 14, y1 - 63, bx0 + 174, y1 - 53, 5, (10, 11, 14, 255)
    )

    _write_png_rgba(png_path, size, size, c.buf)


def build_icns(icns_path: Path) -> None:
    """Generate master 1024px PNG, resize via macOS `sips`, and pack with `iconutil`."""
    with tempfile.TemporaryDirectory(prefix="slugline_icon_") as tmpdir:
        tmp = Path(tmpdir)
        master_png = tmp / "master_1024.png"
        iconset_dir = tmp / "AppIcon.iconset"
        iconset_dir.mkdir(parents=True, exist_ok=True)

        generate_master_icon_png(master_png, size=1024)

        icon_specs = [
            ("icon_16x16.png", 16),
            ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32),
            ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128),
            ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256),
            ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
            ("icon_512x512@2x.png", 1024),
        ]

        for filename, px in icon_specs:
            target = iconset_dir / filename
            if px == 1024:
                shutil.copy2(master_png, target)
            else:
                subprocess.run(
                    [
                        "/usr/bin/sips",
                        "-z",
                        str(px),
                        str(px),
                        str(master_png),
                        "--out",
                        str(target),
                    ],
                    check=True,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )

        packed = subprocess.run(
            [
                "/usr/bin/iconutil",
                "-c",
                "icns",
                str(iconset_dir),
                "-o",
                str(icns_path),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        if packed.returncode:
            # Some headless macOS builds reject a valid iconset. ICNS can
            # contain the exact same PNGs as length-prefixed chunks.
            tags = (b"icp4", b"ic11", b"icp5", b"ic12", b"ic07",
                    b"ic13", b"ic08", b"ic14", b"ic09", b"ic10")
            chunks = bytearray()
            for tag, (name, px) in zip(tags, icon_specs):
                png = (iconset_dir / name).read_bytes()
                if not png.startswith(b"\x89PNG") or struct.unpack(">II", png[16:24]) != (px, px):
                    raise ValueError(f"Incorrect icon dimensions for {name}")
                chunks.extend(tag + struct.pack(">I", len(png) + 8) + png)
            icns_path.write_bytes(b"icns" + struct.pack(">I", len(chunks) + 8) + chunks)


# ---------------------------------------------------------------------------
# Info.plist + Launcher script builders
# ---------------------------------------------------------------------------


def build_info_plist() -> dict:
    """Construct the Info.plist dictionary for Slugline.app."""
    return {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleName": APP_NAME,
        "CFBundleDisplayName": APP_NAME,
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleVersion": APP_VERSION,
        "CFBundleShortVersionString": APP_VERSION,
        "CFBundlePackageType": "APPL",
        "CFBundleSignature": BUNDLE_SIGNATURE,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIconFile": "AppIcon",
        "CFBundleInfoDictionaryVersion": "6.0",
        "LSMinimumSystemVersion": "11.0",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "NSHighResolutionCapable": True,
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
        "CFBundleDocumentTypes": [
            {
                "CFBundleTypeName": "Slugline Screenplay",
                "CFBundleTypeExtensions": ["mmx"],
                "CFBundleTypeRole": "Editor",
                "CFBundleTypeIconFile": "AppIcon",
                "LSHandlerRank": "Owner",
            },
            {
                "CFBundleTypeName": "Movie Master Screenplay",
                "CFBundleTypeExtensions": ["scr"],
                "CFBundleTypeRole": "Editor",
                "CFBundleTypeIconFile": "AppIcon",
                "LSHandlerRank": "Alternate",
            },
            {
                "CFBundleTypeName": "Final Draft Screenplay",
                "CFBundleTypeExtensions": ["fdx"],
                "CFBundleTypeRole": "Editor",
                "CFBundleTypeIconFile": "AppIcon",
                "LSHandlerRank": "Alternate",
            },
            {
                "CFBundleTypeName": "Fountain Screenplay",
                "CFBundleTypeExtensions": ["fountain", "ftn"],
                "CFBundleTypeRole": "Editor",
                "CFBundleTypeIconFile": "AppIcon",
                "LSHandlerRank": "Alternate",
            },
            {
                "CFBundleTypeName": "Movie Master Sentence File",
                "CFBundleTypeExtensions": ["sen"],
                "CFBundleTypeRole": "Editor",
                "CFBundleTypeIconFile": "AppIcon",
                "LSHandlerRank": "Alternate",
            },
        ],
    }


def build_launcher_script(project_dir: Path, python_exe: str) -> str:
    """Return the Contents/MacOS/Slugline executable bash launcher."""
    # Safely single-quote paths for bash
    proj_q = str(project_dir).replace("'", "'\\''")
    py_q = str(python_exe).replace("'", "'\\''")
    return f"""#!/bin/bash
# Slugline macOS Application Launcher
# Generated by build_macos_app.py

set -euo pipefail

PROJECT_DIR='{proj_q}'
DEFAULT_PYTHON='{py_q}'
LOG_DIR="$HOME/Library/Logs"
LOG_FILE="$LOG_DIR/Slugline.log"
HOST="127.0.0.1"
START_PORT=8765

mkdir -p "$LOG_DIR"

log_msg() {{
    printf '[%s] %s\\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE"
}}

# Resolve Python 3 interpreter (Finder launches with a minimal PATH)
PYTHON_BIN=""
for candidate in \\
    "$DEFAULT_PYTHON" \\
    "/opt/homebrew/bin/python3" \\
    "/usr/local/bin/python3" \\
    "$(command -v python3 2>/dev/null || true)" \\
    "/usr/bin/python3"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ]; then
        PYTHON_BIN="$candidate"
        break
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    log_msg "ERROR: Could not locate a Python 3 interpreter."
    /usr/bin/osascript -e 'display alert "Slugline Error" message "Could not find Python 3 to launch Slugline. See ~/Library/Logs/Slugline.log." as critical' >/dev/null 2>&1 || true
    exit 1
fi

# Extract optional screenplay file path (ignore macOS LaunchServices -psn_* args)
TARGET_FILE=""
for arg in "$@"; do
    case "$arg" in
        -psn_*) continue ;;
        -*) continue ;;
        *)
            if [ -f "$arg" ]; then
                TARGET_FILE="$arg"
                break
            fi
            ;;
    esac
done

# Find an available localhost port starting at 8765
PORT="$("$PYTHON_BIN" - "$HOST" "$START_PORT" <<'PYEOF'
import socket, sys
host = sys.argv[1]
start = int(sys.argv[2])
for port in range(start, start + 100):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            print(port)
            sys.exit(0)
        except OSError:
            continue
sys.exit(1)
PYEOF
)"

if [ -z "$PORT" ]; then
    log_msg "ERROR: No available localhost port found starting at $START_PORT."
    exit 1
fi

export PYTHONPATH="$PROJECT_DIR${{PYTHONPATH:+:$PYTHONPATH}}"
URL="http://${{HOST}}:${{PORT}}/"

log_msg "Launching Slugline web server on $URL (python=$PYTHON_BIN, file=${{TARGET_FILE:-<new>}})"

# Start `slugline web` in the background, detached so the server keeps running smoothly
if [ -n "$TARGET_FILE" ]; then
    nohup "$PYTHON_BIN" -m mm_next.cli web "$TARGET_FILE" --host "$HOST" --port "$PORT" --no-browser >> "$LOG_FILE" 2>&1 </dev/null &
else
    nohup "$PYTHON_BIN" -m mm_next.cli web --host "$HOST" --port "$PORT" --no-browser >> "$LOG_FILE" 2>&1 </dev/null &
fi
SERVER_PID=$!
log_msg "Server PID=$SERVER_PID"

# Wait briefly for the server to bind and accept connections (up to 6s)
READY="$("$PYTHON_BIN" - "$HOST" "$PORT" "$SERVER_PID" <<'PYEOF'
import os, socket, sys, time
host = sys.argv[1]
port = int(sys.argv[2])
pid = int(sys.argv[3])
deadline = time.monotonic() + 6.0
while time.monotonic() < deadline:
    try:
        os.kill(pid, 0)
    except OSError:
        print("DEAD")
        sys.exit(0)
    try:
        with socket.create_connection((host, port), timeout=0.2):
            print("OK")
            sys.exit(0)
    except OSError:
        time.sleep(0.1)
print("TIMEOUT")
PYEOF
)"

if [ "$READY" != "OK" ]; then
    log_msg "ERROR: Slugline server failed to become ready (status=$READY, pid=$SERVER_PID)."
    /usr/bin/osascript -e 'display alert "Slugline Startup Failed" message "The local Slugline server did not start in time. Check ~/Library/Logs/Slugline.log for details." as critical' >/dev/null 2>&1 || true
    exit 1
fi

log_msg "Opening $URL in default browser."
/usr/bin/open "$URL"
exit 0
"""


# ---------------------------------------------------------------------------
# Main bundle builder
# ---------------------------------------------------------------------------


def build_app(output_path: Path, project_dir: Path, python_exe: str) -> Path:
    """Create the complete Slugline.app macOS application bundle."""
    if output_path.suffix.lower() != ".app" or output_path.is_symlink() or output_path.exists():
        raise ValueError("Choose a new, unused .app destination with --output. Existing files are preserved.")

    contents = output_path / "Contents"
    macos_dir = contents / "MacOS"
    resources_dir = contents / "Resources"
    output_path.mkdir(parents=True, exist_ok=False)
    macos_dir.mkdir(parents=True, exist_ok=True)
    resources_dir.mkdir(parents=True, exist_ok=True)

    # 1. Info.plist
    info_plist_path = contents / "Info.plist"
    with info_plist_path.open("wb") as fh:
        plistlib.dump(build_info_plist(), fh, fmt=plistlib.FMT_XML, sort_keys=False)

    # 2. PkgInfo
    (contents / "PkgInfo").write_text(f"APPL{BUNDLE_SIGNATURE}", encoding="ascii")

    # 3. AppIcon.icns
    icns_path = resources_dir / "AppIcon.icns"
    build_icns(icns_path)

    # 4. Bundle self-contained mm_next package (including web_ui.html & 4-face Courier Prime fonts)
    bundled_app_dir = resources_dir / "app" / "mm_next"
    shutil.copytree(
        project_dir / "mm_next",
        bundled_app_dir,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".DS_Store"),
    )

    # 5. Compile native Objective-C WKWebView desktop host -> Contents/MacOS/Slugline
    host_src = project_dir / "macos_host.m"
    binary_path = macos_dir / APP_NAME
    if host_src.exists() and Path("/usr/bin/clang").exists():
        subprocess.run(
            [
                "/usr/bin/clang",
                "-fobjc-arc",
                "-O2",
                "-Wall",
                "-framework",
                "Cocoa",
                "-framework",
                "WebKit",
                "-o",
                str(binary_path),
                str(host_src),
            ],
            check=True,
        )
    else:
        binary_path.write_text(
            build_launcher_script(project_dir, python_exe), encoding="utf-8"
        )
    binary_path.chmod(
        stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH
    )

    # 6. Ad-hoc codesign bundle for smooth local macOS launch
    if Path("/usr/bin/codesign").exists():
        subprocess.run(
            ["/usr/bin/codesign", "--force", "--deep", "--sign", "-", str(output_path)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    return output_path


def main(argv: list[str] | None = None) -> int:
    default_project = Path(__file__).resolve().parent
    default_output = default_project.parent / f"{APP_NAME}.app"

    parser = argparse.ArgumentParser(
        description="Build the double-clickable macOS Slugline.app bundle."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=default_output,
        help=f"Output .app bundle path (default: {default_output})",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python 3 interpreter path to embed in the launcher",
    )
    args = parser.parse_args(argv)

    app_path = build_app(args.output.absolute(), default_project, args.python)
    print(f"Built macOS application bundle: {app_path}")
    print(f"  Info.plist : {app_path / 'Contents' / 'Info.plist'}")
    print(f"  AppIcon    : {app_path / 'Contents' / 'Resources' / 'AppIcon.icns'}")
    print(f"  Executable : {app_path / 'Contents' / 'MacOS' / APP_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
