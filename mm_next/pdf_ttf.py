"""Pure-Python zero-dependency TrueType (TTF) cmap + metrics reader and PDF CID/ToUnicode builder."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

FONTS_DIR = Path(__file__).resolve().parent / "fonts"
DEFAULT_TTF_PATH = FONTS_DIR / "CourierPrime-Regular.ttf"
DEFAULT_TTF_FACES: Dict[str, Path] = {
    "regular": FONTS_DIR / "CourierPrime-Regular.ttf",
    "bold": FONTS_DIR / "CourierPrime-Bold.ttf",
    "italic": FONTS_DIR / "CourierPrime-Italic.ttf",
    "bold_italic": FONTS_DIR / "CourierPrime-BoldItalic.ttf",
}

_FONT_CACHE: Dict[Tuple[str, int, int], "TrueTypeFont"] = {}


class TTFParseError(ValueError):
    """Raised when a TrueType font file is malformed or unsupported."""


@dataclass(frozen=True)
class TTFMetrics:
    font_name: str
    units_per_em: int
    bbox: Tuple[int, int, int, int]
    ascent: int
    descent: int
    cap_height: int
    italic_angle: float
    is_fixed_pitch: bool
    default_width: int
    flags: int
    stem_v: int = 80


def _scale_1000(val: int, units_per_em: int) -> int:
    if units_per_em <= 0:
        return val
    return int(round(val * 1000.0 / units_per_em))


def _sanitize_pdf_name(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_+.-]", "", name.strip())
    return cleaned or "EmbeddedTTF"


def _parse_cmap_format4(data: bytes, offset: int) -> Dict[int, int]:
    if offset + 14 > len(data):
        raise TTFParseError("Truncated cmap format 4 header.")
    fmt, length, _lang, seg_count_x2 = struct.unpack_from(">HHHH", data, offset)
    if fmt != 4:
        raise TTFParseError(f"Expected cmap format 4, got {fmt}.")
    seg_count = seg_count_x2 // 2
    if seg_count == 0:
        return {}

    end_codes_off = offset + 14
    start_codes_off = end_codes_off + 2 * seg_count + 2  # +2 for reservedPad
    id_delta_off = start_codes_off + 2 * seg_count
    id_ro_off = id_delta_off + 2 * seg_count
    if id_ro_off + 2 * seg_count > len(data):
        raise TTFParseError("Truncated cmap format 4 segment tables.")

    end_codes = struct.unpack_from(f">{seg_count}H", data, end_codes_off)
    start_codes = struct.unpack_from(f">{seg_count}H", data, start_codes_off)
    id_deltas = struct.unpack_from(f">{seg_count}h", data, id_delta_off)
    id_ros = struct.unpack_from(f">{seg_count}H", data, id_ro_off)

    mapping: Dict[int, int] = {}
    for seg in range(seg_count):
        sc = start_codes[seg]
        ec = end_codes[seg]
        delta = id_deltas[seg]
        ro = id_ros[seg]
        if sc == 0xFFFF and ec == 0xFFFF:
            break
        if sc > ec:
            continue
        for cp in range(sc, ec + 1):
            if ro == 0:
                gid = (cp + delta) & 0xFFFF
            else:
                glyph_addr = id_ro_off + seg * 2 + ro + (cp - sc) * 2
                if glyph_addr + 2 > len(data):
                    gid = 0
                else:
                    raw_gid = struct.unpack_from(">H", data, glyph_addr)[0]
                    gid = (raw_gid + delta) & 0xFFFF if raw_gid != 0 else 0
            if gid != 0:
                mapping[cp] = gid
    return mapping


def _parse_cmap_format12(data: bytes, offset: int) -> Dict[int, int]:
    if offset + 16 > len(data):
        raise TTFParseError("Truncated cmap format 12 header.")
    fmt, _reserved, _length, _lang, num_groups = struct.unpack_from(">HHIII", data, offset)
    if fmt != 12:
        raise TTFParseError(f"Expected cmap format 12, got {fmt}.")

    groups_off = offset + 16
    if groups_off + num_groups * 12 > len(data):
        raise TTFParseError("Truncated cmap format 12 groups.")

    mapping: Dict[int, int] = {}
    for i in range(num_groups):
        start_cp, end_cp, start_gid = struct.unpack_from(">III", data, groups_off + i * 12)
        if start_cp > end_cp or start_cp > 0x10FFFF:
            continue
        end_cp = min(end_cp, 0x10FFFF)
        for cp in range(start_cp, end_cp + 1):
            gid = start_gid + (cp - start_cp)
            if 0 < gid <= 0xFFFF:
                mapping[cp] = gid
    return mapping


def _parse_postscript_name(data: bytes, offset: int, length: int) -> Optional[str]:
    if offset + 6 > len(data):
        return None
    _fmt, count, string_offset = struct.unpack_from(">HHH", data, offset)
    str_base = offset + string_offset
    rec_base = offset + 6
    if rec_base + count * 12 > len(data):
        return None

    win_candidate: Optional[str] = None
    mac_candidate: Optional[str] = None
    for i in range(count):
        pid, eid, _lid, nid, nlen, noff = struct.unpack_from(">HHHHHH", data, rec_base + i * 12)
        if nid != 6:  # PostScript name
            continue
        s_start = str_base + noff
        s_end = s_start + nlen
        if s_end > len(data):
            continue
        raw = data[s_start:s_end]
        if pid == 3 and eid in (1, 10):
            try:
                win_candidate = raw.decode("utf-16-be")
                break
            except UnicodeDecodeError:
                pass
        elif pid == 1 and eid == 0 and mac_candidate is None:
            mac_candidate = raw.decode("latin-1", errors="ignore")
    return win_candidate or mac_candidate


class TrueTypeFont:
    """Zero-dependency TrueType font parser for PDF Type0/CIDFontType2 embedding."""

    def __init__(self, data: bytes) -> None:
        if len(data) < 12:
            raise TTFParseError("File too small to be a TrueType font.")
        sfnt_ver, num_tables = struct.unpack_from(">IH", data, 0)
        if sfnt_ver not in (0x00010000, 0x74727565):  # 1.0 or 'true'
            raise TTFParseError(f"Unsupported SFNT version: 0x{sfnt_ver:08X}")
        if 12 + num_tables * 16 > len(data):
            raise TTFParseError("Truncated SFNT table directory.")

        tables: Dict[str, Tuple[int, int]] = {}
        for i in range(num_tables):
            tag_b, _cksum, off, length = struct.unpack_from(">4sIII", data, 12 + i * 16)
            tag = tag_b.decode("latin-1")
            if off + length > len(data):
                raise TTFParseError(f"Table {tag!r} extends past EOF.")
            tables[tag] = (off, length)

        for req in ("head", "hhea", "maxp", "hmtx", "cmap"):
            if req not in tables:
                raise TTFParseError(f"Missing required TrueType table {req!r}.")

        self.raw_bytes: bytes = data
        self.tables: Dict[str, Tuple[int, int]] = tables

        # head
        hoff, _ = tables["head"]
        units_per_em = struct.unpack_from(">H", data, hoff + 18)[0]
        xmin, ymin, xmax, ymax = struct.unpack_from(">hhhh", data, hoff + 36)

        # hhea
        hhoff, _ = tables["hhea"]
        hhea_asc, hhea_desc, _line_gap = struct.unpack_from(">hhh", data, hhoff + 4)
        num_hmetrics = struct.unpack_from(">H", data, hhoff + 34)[0]

        # maxp
        moff, _ = tables["maxp"]
        self.num_glyphs: int = struct.unpack_from(">H", data, moff + 4)[0]

        # OS/2 (optional)
        ascent = hhea_asc
        descent = hhea_desc
        cap_height = int(round(ascent * 0.72))
        stem_v = 80
        if "OS/2" in tables:
            ooff, olen = tables["OS/2"]
            if olen >= 6:
                weight_class = struct.unpack_from(">H", data, ooff + 4)[0]
                if weight_class >= 600:
                    stem_v = 120
            if olen >= 72:
                os2_ver = struct.unpack_from(">H", data, ooff)[0]
                s_typo_asc, s_typo_desc = struct.unpack_from(">hh", data, ooff + 68)
                if s_typo_asc > 0:
                    ascent = s_typo_asc
                if s_typo_desc < 0:
                    descent = s_typo_desc
                if os2_ver >= 2 and olen >= 90:
                    s_cap = struct.unpack_from(">h", data, ooff + 88)[0]
                    if s_cap > 0:
                        cap_height = s_cap

        # post (optional)
        italic_angle = 0.0
        is_fixed_pitch = False
        if "post" in tables:
            poff, plen = tables["post"]
            if plen >= 16:
                raw_angle = struct.unpack_from(">i", data, poff + 4)[0]
                italic_angle = raw_angle / 65536.0
                is_fixed_pitch = struct.unpack_from(">I", data, poff + 12)[0] != 0

        # name (optional)
        ps_name = "CourierPrime-Regular"
        if "name" in tables:
            noff, nlen = tables["name"]
            parsed_name = _parse_postscript_name(data, noff, nlen)
            if parsed_name:
                ps_name = _sanitize_pdf_name(parsed_name)

        # hmtx
        hmtx_off, _ = tables["hmtx"]
        widths: List[int] = []
        last_adv = 0
        for g in range(min(num_hmetrics, self.num_glyphs)):
            adv = struct.unpack_from(">H", data, hmtx_off + g * 4)[0]
            widths.append(adv)
            last_adv = adv
        while len(widths) < self.num_glyphs:
            widths.append(last_adv)
        self.advance_widths: List[int] = widths

        # cmap (prefer format 12 full Unicode, then format 4 BMP Unicode)
        self.cmap: Dict[int, int] = self._parse_best_cmap(data, tables["cmap"][0])

        # Determine default width (prefer space U+0020 or 'M' U+004D)
        space_gid = self.cmap.get(0x20, self.cmap.get(0x4D, 1 if self.num_glyphs > 1 else 0))
        default_w = (
            _scale_1000(self.advance_widths[space_gid], units_per_em)
            if 0 <= space_gid < len(self.advance_widths)
            else 600
        )
        if default_w <= 0:
            default_w = 600

        flags = 32 | (1 if is_fixed_pitch else 0)
        if italic_angle != 0.0:
            flags |= 64

        self.metrics = TTFMetrics(
            font_name=ps_name,
            units_per_em=units_per_em,
            bbox=(
                _scale_1000(xmin, units_per_em),
                _scale_1000(ymin, units_per_em),
                _scale_1000(xmax, units_per_em),
                _scale_1000(ymax, units_per_em),
            ),
            ascent=_scale_1000(ascent, units_per_em),
            descent=_scale_1000(descent, units_per_em),
            cap_height=_scale_1000(cap_height, units_per_em),
            italic_angle=italic_angle,
            is_fixed_pitch=is_fixed_pitch,
            default_width=default_w,
            flags=flags,
            stem_v=stem_v,
        )

    @staticmethod
    def _parse_best_cmap(data: bytes, cmap_off: int) -> Dict[int, int]:
        if cmap_off + 4 > len(data):
            raise TTFParseError("Truncated cmap table header.")
        _ver, nsub = struct.unpack_from(">HH", data, cmap_off)
        if cmap_off + 4 + nsub * 8 > len(data):
            raise TTFParseError("Truncated cmap encoding records.")

        candidates: List[Tuple[int, int, int]] = []  # (priority, fmt, abs_offset)
        for i in range(nsub):
            pid, eid, sub_off = struct.unpack_from(">HHI", data, cmap_off + 4 + i * 8)
            abs_off = cmap_off + sub_off
            if abs_off + 2 > len(data):
                continue
            fmt = struct.unpack_from(">H", data, abs_off)[0]
            if fmt == 12:
                if (pid == 3 and eid == 10) or (pid == 0 and eid in (4, 6)):
                    candidates.append((100, 12, abs_off))
                elif pid in (0, 3):
                    candidates.append((90, 12, abs_off))
            elif fmt == 4:
                if (pid == 3 and eid == 1) or (pid == 0 and eid == 3):
                    candidates.append((50, 4, abs_off))
                elif pid in (0, 3):
                    candidates.append((40, 4, abs_off))

        if not candidates:
            raise TTFParseError("No supported Unicode cmap subtable (format 4 or 12) found.")

        candidates.sort(key=lambda item: item[0], reverse=True)
        _prio, fmt, abs_off = candidates[0]
        if fmt == 12:
            return _parse_cmap_format12(data, abs_off)
        return _parse_cmap_format4(data, abs_off)

    @classmethod
    def from_file(cls, path: Path) -> "TrueTypeFont":
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
        cached = _FONT_CACHE.get(key)
        if cached is not None:
            return cached
        ttf = cls(path.read_bytes())
        _FONT_CACHE[key] = ttf
        return ttf

    def gid_for_codepoint(self, codepoint: int) -> int:
        return self.cmap.get(codepoint, 0)

    def has_codepoint(self, codepoint: int) -> bool:
        return codepoint in self.cmap

    def glyph_width_1000(self, gid: int) -> int:
        if 0 <= gid < len(self.advance_widths):
            return _scale_1000(self.advance_widths[gid], self.metrics.units_per_em)
        return self.metrics.default_width


def _codepoint_to_utf16be_hex(cp: int) -> str:
    if cp <= 0xFFFF:
        return f"{cp:04X}"
    # UTF-16BE surrogate pair for supplementary plane (U+10000..U+10FFFF)
    v = cp - 0x10000
    high = 0xD800 + (v >> 10)
    low = 0xDC00 + (v & 0x3FF)
    return f"{high:04X}{low:04X}"


class PDFUnicodeFontEncoder:
    """Tracks used Unicode codepoints for a single PDF export and builds CID/ToUnicode tables.

    Assigns each distinct Unicode codepoint a compact 16-bit CID (1..N).
    - `/CIDToGIDMap` maps every CID to its exact TrueType GID (or 0 `.notdef` if absent in font).
    - `/ToUnicode` maps every CID back to its exact Unicode codepoint (BMP or UTF-16BE surrogate),
      ensuring full selectable/copyable Unicode text even for glyphs outside a font's coverage.
    """

    def __init__(self, font: TrueTypeFont) -> None:
        self.font = font
        self._cp_to_cid: Dict[int, int] = {}
        self._cid_to_cp: List[int] = [0]  # index 0 reserved for CID 0 (.notdef)

    def cid_for_codepoint(self, cp: int) -> int:
        cid = self._cp_to_cid.get(cp)
        if cid is not None:
            return cid
        cid = len(self._cid_to_cp)
        if cid > 0xFFFF:
            return 0
        self._cp_to_cid[cp] = cid
        self._cid_to_cp.append(cp)
        return cid

    def encode_hex(self, text: str) -> str:
        """Encode a Unicode string as a PDF Identity-H hex string `<XXXX...>`."""
        parts = [f"{self.cid_for_codepoint(ord(ch)):04X}" for ch in text]
        return "<" + "".join(parts) + ">"

    def build_cid_to_gid_map(self) -> bytes:
        """Build binary `/CIDToGIDMap` stream (big-endian uint16 GID per CID)."""
        out = bytearray(len(self._cid_to_cp) * 2)
        # CID 0 -> GID 0
        for cid in range(1, len(self._cid_to_cp)):
            gid = self.font.gid_for_codepoint(self._cid_to_cp[cid])
            struct.pack_into(">H", out, cid * 2, gid & 0xFFFF)
        return bytes(out)

    def build_to_unicode_cmap(self, cmap_name: str = "SluglineUnicode") -> bytes:
        """Build PDF `/ToUnicode` CMap stream mapping every used CID to UTF-16BE Unicode."""
        safe_name = _sanitize_pdf_name(cmap_name)
        lines: List[str] = [
            "/CIDInit /ProcSet findresource begin",
            "12 dict begin",
            "begincmap",
            "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
            f"/CMapName /{safe_name} def",
            "/CMapType 2 def",
            "1 begincodespacerange",
            "<0000> <FFFF>",
            "endcodespacerange",
        ]
        entries = [
            f"<{cid:04X}> <{_codepoint_to_utf16be_hex(self._cid_to_cp[cid])}>"
            for cid in range(1, len(self._cid_to_cp))
        ]
        # PDF spec: at most 100 entries per beginbfchar..endbfchar block
        chunk_size = 100
        for i in range(0, len(entries), chunk_size):
            chunk = entries[i : i + chunk_size]
            lines.append(f"{len(chunk)} beginbfchar")
            lines.extend(chunk)
            lines.append("endbfchar")

        lines.extend(
            [
                "endcmap",
                "CMapName currentdict /CMap defineresource pop",
                "end",
                "end",
            ]
        )
        return ("\n".join(lines) + "\n").encode("ascii")

    def build_widths_entry(self) -> str:
        """Return `/W [...]` entry for CIDs whose width differs from default_width, or empty string."""
        dw = self.font.metrics.default_width
        diffs: List[str] = []
        for cid in range(1, len(self._cid_to_cp)):
            gid = self.font.gid_for_codepoint(self._cid_to_cp[cid])
            w = self.font.glyph_width_1000(gid)
            if w != dw:
                diffs.append(f"{cid} [{w}]")
        if not diffs:
            return ""
        return " /W [" + " ".join(diffs) + "]"


@dataclass(frozen=True)
class TTFFontFamily:
    """Four-face TrueType font family (Regular, Bold, Italic, BoldItalic)."""

    regular: TrueTypeFont
    bold: Optional[TrueTypeFont] = None
    italic: Optional[TrueTypeFont] = None
    bold_italic: Optional[TrueTypeFont] = None

    @property
    def has_all_four(self) -> bool:
        return (
            self.bold is not None
            and self.italic is not None
            and self.bold_italic is not None
        )

    def as_four_faces(self) -> List[Tuple[str, TrueTypeFont]]:
        assert self.bold is not None and self.italic is not None and self.bold_italic is not None
        return [
            ("/F1", self.regular),
            ("/F2", self.bold),
            ("/F3", self.italic),
            ("/F4", self.bold_italic),
        ]


def load_ttf_font(font_path: Optional[Path] = None) -> Optional[TrueTypeFont]:
    """Load the specified TTF font, or bundled CourierPrime-Regular.ttf if omitted.

    Returns None if the font file is absent or unreadable so callers can cleanly
    fall back to Standard Type1 Courier.
    """
    target = font_path if font_path is not None else DEFAULT_TTF_PATH
    if not target.is_file():
        return None
    try:
        return TrueTypeFont.from_file(target)
    except (OSError, TTFParseError):
        return None


def _sibling_face_path(regular_path: Path, suffix: str) -> Path:
    stem = regular_path.stem
    if stem.endswith("-Regular"):
        prefix = stem[: -len("-Regular")]
    else:
        prefix = stem
    return regular_path.with_name(f"{prefix}-{suffix}{regular_path.suffix}")


def load_ttf_family(font_path: Optional[Path] = None) -> Optional[TTFFontFamily]:
    """Load the 4-face Courier Prime TrueType family (Regular, Bold, Italic, BoldItalic).

    - If `font_path` is None, loads the bundled Courier Prime faces from `mm_next/fonts/`.
    - If `font_path` is provided, loads it as Regular and looks for sibling `-Bold`,
      `-Italic`, and `-BoldItalic` files in the same directory.
    - Returns None if the Regular font is missing or unreadable (caller falls back to Type1).
    - If Regular loads but any other weight is missing, returns a partial `TTFFontFamily`
      (`has_all_four == False`) so callers can cleanly fall back to synthetic bold/oblique.
    """
    if font_path is None:
        regular = load_ttf_font(DEFAULT_TTF_FACES["regular"])
        if regular is None:
            return None
        return TTFFontFamily(
            regular=regular,
            bold=load_ttf_font(DEFAULT_TTF_FACES["bold"]),
            italic=load_ttf_font(DEFAULT_TTF_FACES["italic"]),
            bold_italic=load_ttf_font(DEFAULT_TTF_FACES["bold_italic"]),
        )

    regular = load_ttf_font(font_path)
    if regular is None:
        return None
    return TTFFontFamily(
        regular=regular,
        bold=load_ttf_font(_sibling_face_path(font_path, "Bold")),
        italic=load_ttf_font(_sibling_face_path(font_path, "Italic")),
        bold_italic=load_ttf_font(_sibling_face_path(font_path, "BoldItalic")),
    )
