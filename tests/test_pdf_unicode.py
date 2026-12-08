"""Unit tests for embedded Courier Prime TrueType PDF export and full Unicode support."""

from __future__ import annotations

import re
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Dict, List, Tuple

from mm_next.formats_modern import export_pdf, parse_fountain
from mm_next.model import Document, ElementType
from mm_next.pagination import lock_current_pages, paginate
from mm_next.pdf_ttf import (
    DEFAULT_TTF_FACES,
    DEFAULT_TTF_PATH,
    PDFUnicodeFontEncoder,
    TrueTypeFont,
    _parse_cmap_format12,
    load_ttf_family,
    load_ttf_font,
)


def _parse_pdf_objects(pdf_bytes: bytes) -> Dict[int, bytes]:
    """Extract `{obj_num: raw_body}` map from a PDF 1.4 byte buffer."""
    objs: Dict[int, bytes] = {}
    for m in re.finditer(rb"(\d+)\s+0\s+obj\n(.*?)\nendobj\n", pdf_bytes, flags=re.S):
        objs[int(m.group(1))] = m.group(2)
    return objs


def _extract_font_tounicode_maps(pdf_bytes: bytes) -> Dict[str, Dict[int, str]]:
    """Parse per-font (`/F1`, `/F2`, ...) `/ToUnicode` CMaps from raw PDF bytes."""
    objs = _parse_pdf_objects(pdf_bytes)
    font_maps: Dict[str, Dict[int, str]] = {}

    # Locate /Resources << /Font << /F1 X 0 R ... >> >> from any page object
    text = pdf_bytes.decode("latin-1")
    res_match = re.search(r"/Resources\s*<<\s*/Font\s*<<([^>]+)>>", text)
    if not res_match:
        return font_maps

    for fm in re.finditer(r"(/F\d+)\s+(\d+)\s+0\s+R", res_match.group(1)):
        font_key = fm.group(1)
        type0_id = int(fm.group(2))
        type0_body = objs.get(type0_id, b"").decode("latin-1")
        tu_match = re.search(r"/ToUnicode\s+(\d+)\s+0\s+R", type0_body)
        if not tu_match:
            continue
        tu_id = int(tu_match.group(1))
        tu_body = objs.get(tu_id, b"").decode("latin-1")
        cmap_match = re.search(r"begincmap(.*?)endcmap", tu_body, flags=re.S)
        mapping: Dict[int, str] = {}
        if cmap_match:
            for cm in re.finditer(r"<([0-9A-Fa-f]{4})>\s+<([0-9A-Fa-f]+)>", cmap_match.group(1)):
                cid = int(cm.group(1), 16)
                raw_u16 = bytes.fromhex(cm.group(2))
                mapping[cid] = raw_u16.decode("utf-16-be")
        font_maps[font_key] = mapping
    return font_maps


def _decode_pdf_hex_runs(pdf_bytes: bytes, font_maps: Dict[str, Dict[int, str]]) -> List[Tuple[str, str]]:
    """Decode all `BT (/F\\d+) 12 Tf ... <HEX> Tj ET` runs into `(font_key, unicode_text)` pairs."""
    text = pdf_bytes.decode("latin-1")
    decoded: List[Tuple[str, str]] = []
    for m in re.finditer(r"BT\s+(/F\d+)\s+12\s+Tf[^<]*<([0-9A-Fa-f]+)>\s+Tj\s+ET", text):
        font_key = m.group(1)
        hx = m.group(2)
        tounicode = font_maps.get(font_key, {})
        chars: List[str] = []
        for i in range(0, len(hx), 4):
            cid = int(hx[i : i + 4], 16)
            chars.append(tounicode.get(cid, "\ufffd"))
        decoded.append((font_key, "".join(chars)))
    return decoded


def _decode_pdf_hex_strings(pdf_bytes: bytes, font_maps: Dict[str, Dict[int, str]]) -> List[str]:
    return [s for _fk, s in _decode_pdf_hex_runs(pdf_bytes, font_maps)]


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

    def test_bundled_four_face_courier_prime_family(self) -> None:
        for role, path in DEFAULT_TTF_FACES.items():
            self.assertTrue(path.is_file(), f"Missing bundled TTF face {role}: {path}")

        family = load_ttf_family()
        self.assertIsNotNone(family)
        assert family is not None
        self.assertTrue(family.has_all_four)
        assert family.bold is not None and family.italic is not None and family.bold_italic is not None

        self.assertEqual(family.regular.metrics.font_name, "CourierPrime-Regular")
        self.assertEqual(family.bold.metrics.font_name, "CourierPrime-Bold")
        self.assertEqual(family.italic.metrics.font_name, "CourierPrime-Italic")
        self.assertEqual(family.bold_italic.metrics.font_name, "CourierPrime-BoldItalic")

        self.assertEqual(family.regular.metrics.italic_angle, 0.0)
        self.assertEqual(family.bold.metrics.italic_angle, 0.0)
        self.assertLess(family.italic.metrics.italic_angle, 0.0)
        self.assertLess(family.bold_italic.metrics.italic_angle, 0.0)
        self.assertGreater(family.bold.metrics.stem_v, family.regular.metrics.stem_v)
        self.assertGreater(family.bold_italic.metrics.stem_v, family.italic.metrics.stem_v)

        for _fk, face in family.as_four_faces():
            self.assertEqual(face.metrics.units_per_em, 2048)
            self.assertEqual(face.metrics.default_width, 600)
            self.assertGreater(len(face.cmap), 300)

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

            # Embedded 4-face Type0 / CIDFontType2 / FontFile2 / ToUnicode / CIDToGIDMap checks
            self.assertEqual(raw.count(b"/Subtype /Type0"), 4)
            self.assertEqual(raw.count(b"/Subtype /CIDFontType2"), 4)
            self.assertEqual(raw.count(b"/Encoding /Identity-H"), 4)
            for face_name in (
                b"/CourierPrime-Regular",
                b"/CourierPrime-Bold",
                b"/CourierPrime-Italic",
                b"/CourierPrime-BoldItalic",
            ):
                self.assertIn(b"/BaseFont " + face_name, raw)

            # Verify each of the 4 faces (/F1../F4) has its own CIDToGIDMap, FontFile2, ToUnicode
            objs = _parse_pdf_objects(raw)
            expected_faces = [
                ("/F1", 3, "CourierPrime-Regular", DEFAULT_TTF_FACES["regular"]),
                ("/F2", 9, "CourierPrime-Bold", DEFAULT_TTF_FACES["bold"]),
                ("/F3", 15, "CourierPrime-Italic", DEFAULT_TTF_FACES["italic"]),
                ("/F4", 21, "CourierPrime-BoldItalic", DEFAULT_TTF_FACES["bold_italic"]),
            ]
            for fk, base_id, ps_name, ttf_path in expected_faces:
                self.assertIn(f"{fk} {base_id} 0 R".encode("ascii"), raw)
                self.assertIn(f"/BaseFont /{ps_name}".encode("ascii"), objs[base_id])
                self.assertIn(f"/DescendantFonts [{base_id + 1} 0 R]".encode("ascii"), objs[base_id])
                self.assertIn(f"/ToUnicode {base_id + 5} 0 R".encode("ascii"), objs[base_id])
                self.assertIn(f"/CIDToGIDMap {base_id + 3} 0 R".encode("ascii"), objs[base_id + 1])
                self.assertIn(f"/FontFile2 {base_id + 4} 0 R".encode("ascii"), objs[base_id + 2])

                ff2_body = objs[base_id + 4]
                m_ff2 = re.match(
                    rb"<< /Filter /FlateDecode /Length (\d+) /Length1 (\d+) >>\nstream\n",
                    ff2_body,
                )
                self.assertIsNotNone(m_ff2, f"Expected Flate-compressed FontFile2 for {ps_name}.")
                assert m_ff2 is not None
                comp_len = int(m_ff2.group(1))
                orig_len = int(m_ff2.group(2))
                stream_start = m_ff2.end()
                decompressed = zlib.decompress(ff2_body[stream_start : stream_start + comp_len])
                self.assertEqual(len(decompressed), orig_len)
                self.assertEqual(decompressed, ttf_path.read_bytes())

            # Verify full Unicode round-trip via per-face /ToUnicode CMaps
            font_maps = _extract_font_tounicode_maps(raw)
            self.assertEqual(set(font_maps.keys()), {"/F1", "/F2", "/F3", "/F4"})
            runs = _decode_pdf_hex_runs(raw, font_maps)
            decoded_joined = "\n".join(txt for _fk, txt in runs)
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

            # Verify real /F2 Bold, /F3 Italic, /F4 BoldItalic faces were used (no synthetic bold/oblique)
            self.assertTrue(any(fk == "/F2" and "bold" in txt for fk, txt in runs))
            self.assertTrue(any(fk == "/F3" and "italic" in txt for fk, txt in runs))
            self.assertTrue(any(fk == "/F4" and "bold-italic" in txt for fk, txt in runs))
            self.assertNotIn(b"2 Tr", raw)
            self.assertNotIn(b"0.4 w", raw)
            self.assertNotIn(b"1 0 0.21 1", raw)

            # Verify underline and colored revision tint still work
            self.assertIn(b"l S Q", raw)
            self.assertIn(b"0 0 612 792 re f", raw)

            # Verify revised_only omits Title Page and exports only revised script page
            rev_path = Path(td) / "unicode_rev.pdf"
            rev_pages = export_pdf(doc, rev_path, revised_only=True, tint_revised_pages=True)
            self.assertEqual(rev_pages, 1)

    def test_single_face_synthetic_fallback_when_weight_missing(self) -> None:
        doc = parse_fountain(self.UNICODE_FOUNTAIN)
        with tempfile.TemporaryDirectory() as td:
            only_reg = Path(td) / "CourierPrime-Regular.ttf"
            shutil.copy2(DEFAULT_TTF_PATH, only_reg)
            pdf_path = Path(td) / "synthetic_fallback.pdf"
            pages = export_pdf(doc, pdf_path, font_path=only_reg)
            self.assertEqual(pages, 2)
            raw = pdf_path.read_bytes()
            self.assertEqual(raw.count(b"/Subtype /Type0"), 1)
            self.assertIn(b"/BaseFont /CourierPrime-Regular", raw)
            self.assertIn(b"2 Tr", raw)
            self.assertIn(b"0.4 w", raw)
            self.assertIn(b"1 0 0.21 1", raw)
            font_maps = _extract_font_tounicode_maps(raw)
            self.assertEqual(set(font_maps.keys()), {"/F1"})
            decoded_joined = "\n".join(_decode_pdf_hex_strings(raw, font_maps))
            self.assertIn("CAFÉ İSTANBUL", decoded_joined)
            self.assertIn("Привіт", decoded_joined)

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
            tounicode1 = _extract_font_tounicode_maps(raw1)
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
            tounicode2 = _extract_font_tounicode_maps(raw2)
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
