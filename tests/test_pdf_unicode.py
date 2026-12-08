"""Unit tests for embedded Courier Prime TrueType PDF export and full Unicode support."""

from __future__ import annotations

import re
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Dict, List

from mm_next.formats_modern import export_pdf, parse_fountain
from mm_next.model import Document, ElementType
from mm_next.pagination import lock_current_pages, paginate
from mm_next.pdf_ttf import (
    DEFAULT_TTF_PATH,
    PDFUnicodeFontEncoder,
    TrueTypeFont,
    _parse_cmap_format12,
    load_ttf_font,
)


def _extract_tounicode_map(pdf_bytes: bytes) -> Dict[int, str]:
    """Parse `/ToUnicode` beginbfchar entries from raw PDF bytes into {cid: unicode_str}."""
    text = pdf_bytes.decode("latin-1")
    cmap_match = re.search(r"begincmap(.*?)endcmap", text, flags=re.S)
    if not cmap_match:
        return {}
    cmap_body = cmap_match.group(1)
    mapping: Dict[int, str] = {}
    for m in re.finditer(r"<([0-9A-Fa-f]{4})>\s+<([0-9A-Fa-f]+)>", cmap_body):
        cid = int(m.group(1), 16)
        raw_u16 = bytes.fromhex(m.group(2))
        mapping[cid] = raw_u16.decode("utf-16-be")
    return mapping


def _decode_pdf_hex_strings(pdf_bytes: bytes, tounicode: Dict[int, str]) -> List[str]:
    """Decode all `<HEX> Tj` text operations in raw PDF bytes using the parsed ToUnicode map."""
    text = pdf_bytes.decode("latin-1")
    decoded: List[str] = []
    for m in re.finditer(r"<([0-9A-Fa-f]+)>\s+Tj", text):
        hx = m.group(1)
        chars: List[str] = []
        for i in range(0, len(hx), 4):
            cid = int(hx[i : i + 4], 16)
            chars.append(tounicode.get(cid, "\ufffd"))
        decoded.append("".join(chars))
    return decoded


class TestTrueTypeParser(unittest.TestCase):
    def test_bundled_courier_prime_metrics_and_cmap(self) -> None:
        self.assertTrue(DEFAULT_TTF_PATH.is_file(), "CourierPrime-Regular.ttf must be bundled.")
        ttf = load_ttf_font()
        self.assertIsNotNone(ttf)
        assert ttf is not None
        self.assertEqual(ttf.metrics.font_name, "CourierPrime-Regular")
        self.assertEqual(ttf.metrics.units_per_em, 2048)
        self.assertEqual(ttf.metrics.default_width, 600)
        self.assertGreater(len(ttf.cmap), 300)

        # Verify exact non-zero GIDs for ASCII, accented Latin, Turkish, smart quotes, em-dash
        for ch in ("A", "é", "İ", "ı", "ğ", "ş", "—", "“", "”", "€"):
            gid = ttf.gid_for_codepoint(ord(ch))
            self.assertGreater(gid, 0, f"Expected non-zero GID for {ch!r} (U+{ord(ch):04X})")

    def test_cmap_format12_parser_bmp_and_supplementary(self) -> None:
        # Build a valid synthetic cmap format 12 subtable with 2 groups:
        # Group 1: U+0041..U+0043 -> GID 10..12
        # Group 2: U+1F3AC (clapperboard) -> GID 500
        header = struct.pack(">HHIII", 12, 0, 16 + 24, 0, 2)
        g1 = struct.pack(">III", 0x0041, 0x0043, 10)
        g2 = struct.pack(">III", 0x1F3AC, 0x1F3AC, 500)
        subtable = header + g1 + g2
        cmap = _parse_cmap_format12(subtable, 0)
        self.assertEqual(cmap[0x0041], 10)
        self.assertEqual(cmap[0x0042], 11)
        self.assertEqual(cmap[0x0043], 12)
        self.assertEqual(cmap[0x1F3AC], 500)

    def test_encoder_cid_to_gid_and_tounicode_chunking(self) -> None:
        ttf = TrueTypeFont.from_file(DEFAULT_TTF_PATH)
        enc = PDFUnicodeFontEncoder(ttf)
        # Encode > 120 distinct codepoints (including non-BMP U+1F3AC) to exercise bfchar chunking
        sample = "".join(chr(c) for c in range(0x20, 0x7F)) + "Café İstanbul ğşİı Привіт — 🎬"
        hx = enc.encode_hex(sample)
        self.assertTrue(hx.startswith("<") and hx.endswith(">"))
        self.assertEqual(len(hx) - 2, len(sample) * 4)

        cid2gid = enc.build_cid_to_gid_map()
        # CID 0 maps to GID 0
        self.assertEqual(struct.unpack_from(">H", cid2gid, 0)[0], 0)
        # Check 'é' CID maps to exact TTF GID for U+00E9
        e_cid = enc.cid_for_codepoint(ord("é"))
        self.assertEqual(struct.unpack_from(">H", cid2gid, e_cid * 2)[0], ttf.gid_for_codepoint(ord("é")))

        cmap_bytes = enc.build_to_unicode_cmap()
        cmap_text = cmap_bytes.decode("ascii")
        # Must chunk into >= 2 beginbfchar blocks (<= 100 entries each)
        self.assertGreaterEqual(cmap_text.count("beginbfchar"), 2)
        # Surrogate pair for U+1F3AC (🎬) is D83C DFAC
        self.assertIn("<D83CDFAC>", cmap_text)


class TestPDFUnicodeExport(unittest.TestCase):
    UNICODE_FOUNTAIN = """Title: CAFÉ İSTANBUL
Credit: Screenplay by
Author: Özgür Şahin
Source: Based on “Привіт” — A Story
Draft date: 2026-12-08
Contact: studio@slugline.example

INT. CAFÉ İSTANBUL - NIGHT #1#

Rain taps the glass — **bold** *italic* ***bold-italic*** _underlined_.
Turkish: İstanbul, ğ, ş, İ, ı. Cyrillic: Привіт. Quotes: “Hello”.

ÖZGÜR
Merhaba — welcome to Café İstanbul!

OLENA ^
Привіт! Good to see you.

INT. BOSPHORUS FERRY - DAWN #1A#

> CUT TO:
"""

    def test_embedded_ttf_unicode_pdf_and_all_features(self) -> None:
        doc = parse_fountain(self.UNICODE_FOUNTAIN)
        rev = doc.add_revision_set(name="Blue", date="2026-12-08", mark="*")
        doc.blocks[1].revision_id = rev.id

        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "unicode_script.pdf"
            pages = export_pdf(doc, pdf_path, tint_revised_pages=True)
            self.assertEqual(pages, 2)  # Title Page + 1 Script Page

            raw = pdf_path.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertTrue(raw.endswith(b"%%EOF\n"))

            # Embedded Type0 / CIDFontType2 / FontFile2 / ToUnicode / CIDToGIDMap checks
            self.assertIn(b"/Subtype /Type0", raw)
            self.assertIn(b"/Subtype /CIDFontType2", raw)
            self.assertIn(b"/Encoding /Identity-H", raw)
            self.assertIn(b"/BaseFont /CourierPrime-Regular", raw)
            self.assertIn(b"/FontFile2 7 0 R", raw)
            self.assertIn(b"/ToUnicode 8 0 R", raw)
            self.assertIn(b"/CIDToGIDMap 6 0 R", raw)

            # Verify embedded FontFile2 decompresses back to exact CourierPrime-Regular.ttf bytes
            m_ff2 = re.search(
                rb"7 0 obj\n<< /Filter /FlateDecode /Length (\d+) /Length1 (\d+) >>\nstream\n",
                raw,
            )
            self.assertIsNotNone(m_ff2, "Expected Flate-compressed FontFile2 object 7.")
            assert m_ff2 is not None
            comp_len = int(m_ff2.group(1))
            orig_len = int(m_ff2.group(2))
            stream_start = m_ff2.end()
            decompressed = zlib.decompress(raw[stream_start : stream_start + comp_len])
            self.assertEqual(len(decompressed), orig_len)
            self.assertEqual(decompressed, DEFAULT_TTF_PATH.read_bytes())

            # Verify full Unicode round-trip via /ToUnicode CMap
            tounicode = _extract_tounicode_map(raw)
            self.assertGreater(len(tounicode), 20)
            decoded_joined = "\n".join(_decode_pdf_hex_strings(raw, tounicode))
            for expected in (
                "CAFÉ İSTANBUL",
                "Özgür Şahin",
                "İstanbul, ğ, ş, İ, ı",
                "Привіт",
                "—",
                "“Hello”",
                "1A",
                "*",
                "Blue 2026-12-08",
            ):
                self.assertIn(expected, decoded_joined, f"Missing {expected!r} in decoded PDF text.")

            # Verify synthetic bold, synthetic italic oblique matrix, underline, and colored tint
            self.assertIn(b"2 Tr", raw)
            self.assertIn(b"0.4 w", raw)
            self.assertIn(b"1 0 0.21 1", raw)
            self.assertIn(b"l S Q", raw)
            self.assertIn(b"0 0 612 792 re f", raw)

            # Verify revised_only omits Title Page and exports only revised script page
            rev_path = Path(td) / "unicode_rev.pdf"
            rev_pages = export_pdf(doc, rev_path, revised_only=True, tint_revised_pages=True)
            self.assertEqual(rev_pages, 1)

    def test_ab_locked_pages_and_more_contd_with_ttf(self) -> None:
        doc = Document()
        doc.blocks.clear()
        doc.insert_block(0, ElementType.SCENE, "INT. COURTROOM — DAY")
        for i in range(1, 24):
            doc.insert_block(i, ElementType.ACTION, f"Beat {i}: Café tension builds.")
        doc.insert_block(len(doc.blocks), ElementType.CHARACTER, "ATTORNEY")
        long_speech = " ".join(["This testimony proves beyond a shadow of a doubt what happened."] * 10)
        doc.insert_block(len(doc.blocks), ElementType.DIALOGUE, long_speech)

        layout1 = paginate(doc)
        with tempfile.TemporaryDirectory() as td:
            # Verify (MORE) / (CONT'D) on dialogue split across pages
            more_pdf = Path(td) / "more_contd.pdf"
            pages1 = export_pdf(doc, more_pdf, layout=layout1)
            self.assertEqual(pages1, len(layout1.pages))
            raw1 = more_pdf.read_bytes()
            tounicode1 = _extract_tounicode_map(raw1)
            decoded1 = "\n".join(_decode_pdf_hex_strings(raw1, tounicode1))
            self.assertIn("(MORE)", decoded1)
            self.assertIn("ATTORNEY (CONT'D)", decoded1)

            # Lock pages and overflow page 1 to verify A/B page label "1A."
            lock_current_pages(doc, layout1)
            for _ in range(10):
                doc.insert_block(2, ElementType.ACTION, "Extra overflow line for 1A page.")
            layout2 = paginate(doc)
            self.assertIn("1A", [p.label for p in layout2.pages])

            ab_pdf = Path(td) / "ab_pages.pdf"
            pages2 = export_pdf(doc, ab_pdf, layout=layout2)
            self.assertEqual(pages2, len(layout2.pages))
            raw2 = ab_pdf.read_bytes()
            tounicode2 = _extract_tounicode_map(raw2)
            decoded2 = "\n".join(_decode_pdf_hex_strings(raw2, tounicode2))
            self.assertIn("1A.", decoded2)

    def test_type1_courier_fallback_when_ttf_absent(self) -> None:
        doc = parse_fountain(self.UNICODE_FOUNTAIN)
        with tempfile.TemporaryDirectory() as td:
            missing_font = Path(td) / "nonexistent.ttf"
            pdf_path = Path(td) / "fallback.pdf"
            pages = export_pdf(doc, pdf_path, font_path=missing_font)
            self.assertEqual(pages, 2)
            raw = pdf_path.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertIn(b"/Subtype /Type1", raw)
            self.assertIn(b"/BaseFont /Courier", raw)
            self.assertIn(b"/BaseFont /Courier-Bold", raw)
            self.assertIn(b"/BaseFont /Courier-Oblique", raw)
            self.assertIn(b"/BaseFont /Courier-BoldOblique", raw)
            self.assertNotIn(b"/FontFile2", raw)


if __name__ == "__main__":
    unittest.main()
