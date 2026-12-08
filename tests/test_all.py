"""Complete 6-Suite Verification & Acceptance Test Matrix for Movie Master Next."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from mm_next.editor import EditorController
from mm_next.formats_modern import (
    export_pdf,
    parse_fdx,
    parse_fountain,
    serialize_fdx,
    serialize_fountain,
)
from mm_next.formats_scr import (
    UnsupportedSCRFormat,
    detect_format,
    export_dos_ppg_project,
    load_dos_ppg_project,
    parse_dos_scr,
    parse_win_v5_scr,
    serialize_dos_scr,
    serialize_win_v5_scr,
)
from mm_next.model import Document, ElementType
from mm_next.pagination import LINES_PER_PAGE, lock_current_pages, paginate
from mm_next.production import (
    cast_dood_matrix,
    character_dialogue_report,
    export_scene_report_csv,
    location_report,
    revision_report,
    scene_report,
)
from mm_next.storage import AtomicSaveError, check_recovery, load_mmx, save_mmx, write_recovery

SCR_SAMPLES = Path("/Users/m1pro/.gemini/antigravity/brain/032eb4d3-0100-4b08-b18a-84a5539315b4/scratch/scr_samples")


class Suite1LegacySCRRoundTrip(unittest.TestCase):
    def test_real_archived_scr_detection_and_parsing(self) -> None:
        if not SCR_SAMPLES.exists():
            self.skipTest("Archived SCR sample directory not present.")

        # DOS v3.09 samples
        for name in ("TEST3-1.SCR", "TEST3-2.SCR", "SEQ01.SCR", "SEQ02.SCR", "SEQ03.SCR", "SEQ04.SCR"):
            raw = (SCR_SAMPLES / name).read_bytes()
            self.assertEqual(detect_format(raw), "scr-dos-v3", name)
            doc = parse_dos_scr(raw)
            self.assertGreaterEqual(len(doc.blocks), 1, name)
            # Round-trip re-serialize to v3.09 and re-parse
            rt_bytes, warnings = serialize_dos_scr(doc, version="3.09")
            self.assertEqual(warnings, [])
            self.assertEqual(detect_format(rt_bytes), "scr-dos-v3")
            rt_doc = parse_dos_scr(rt_bytes)
            self.assertEqual([b.text for b in doc.blocks], [b.text for b in rt_doc.blocks])

        # Windows v5.0 samples (TE Edit Control)
        for name in ("Drac1-v5.scr", "MM5-s01.scr", "MM5-lorem.scr"):
            raw = (SCR_SAMPLES / name).read_bytes()
            self.assertEqual(detect_format(raw), "scr-win-v5", name)
            doc = parse_win_v5_scr(raw)
            self.assertGreaterEqual(len(doc.blocks), 1, name)
            if name == "Drac1-v5.scr":
                self.assertIn("BOB", [r.upper() for r in doc.roles])
                self.assertIn("TED", [r.upper() for r in doc.roles])
            rt_bytes, _ = serialize_win_v5_scr(doc)
            self.assertEqual(detect_format(rt_bytes), "scr-win-v5")
            rt_doc = parse_win_v5_scr(rt_bytes)
            self.assertEqual(len(rt_doc.blocks), len(doc.blocks))

        # Scriptware .SCR must be cleanly rejected
        sw_raw = (SCR_SAMPLES / "SW-SAMPLE.SCR").read_bytes()
        self.assertEqual(detect_format(sw_raw), "scr-scriptware")
        with self.assertRaises(UnsupportedSCRFormat):
            parse_dos_scr(sw_raw)

    def test_dos_v4_and_ppg_multi_file_roundtrip(self) -> None:
        doc = Document()
        doc.blocks.clear()
        doc.roles = ["PAUL", "CHANI"]
        doc.insert_block(0, ElementType.SCENE, "EXT. ARRAKIS DESERT - DAY")
        doc.insert_block(1, ElementType.ACTION, "Wind sweeps the dunes.")
        doc.insert_block(2, ElementType.CHARACTER, "PAUL")
        doc.insert_block(3, ElementType.DIALOGUE, "The sleeper must awaken.")

        raw_v4, w = serialize_dos_scr(doc, version="4.04", start_page="6", start_scene="5", seq_index=2)
        self.assertEqual(w, [])
        self.assertEqual(detect_format(raw_v4), "scr-dos-v4")
        parsed_v4 = parse_dos_scr(raw_v4)
        self.assertEqual(parsed_v4.legacy_scr["startPage"], "6")
        self.assertEqual(parsed_v4.roles, ["PAUL", "CHANI"])
        self.assertEqual(parsed_v4.blocks[0].type, ElementType.SCENE)

        with tempfile.TemporaryDirectory() as td:
            ppg, scrs, _ = export_dos_ppg_project(doc, Path(td), base_name="DUNE", version="3.09")
            self.assertTrue(ppg.exists())
            self.assertEqual(len(scrs), 1)
            reloaded = load_dos_ppg_project(ppg)
            self.assertEqual(len(reloaded.blocks), 4)
            self.assertEqual(len(reloaded.segments), 1)


class Suite2ModernInterop(unittest.TestCase):
    SAMPLE_FOUNTAIN = """Title: DUNE
Credit: Screenplay by
Author: Eric Roth
Draft date: 2026-12-08

# ACT I

INT. SIETCH TABR - NIGHT #1#

Paul studies a **glowing** *crysknife* with _focus_.

PAUL
We ride at dawn.

CHANI ^
Then we ride together.

INT. DESERT RIDGE - DAWN #1A#

> CUT TO:
"""

    def test_fountain_roundtrip(self) -> None:
        doc = parse_fountain(self.SAMPLE_FOUNTAIN)
        self.assertEqual(doc.meta.title, "DUNE")
        self.assertEqual(doc.meta.authors, ["Eric Roth"])
        self.assertTrue(doc.scenes_locked)
        self.assertEqual(doc.scene_label(0), "1")
        # Check inline styles preserved
        action_runs = doc.blocks[1].runs
        self.assertTrue(any(r.bold and r.text == "glowing" for r in action_runs))
        self.assertTrue(any(r.italic and r.text == "crysknife" for r in action_runs))
        self.assertTrue(any(r.underline and r.text == "focus" for r in action_runs))
        # Check Dual Dialogue paired
        self.assertIsNotNone(doc.blocks[2].dual_group)
        self.assertEqual(doc.blocks[2].dual_side, "left")
        self.assertEqual(doc.blocks[4].dual_side, "right")
        # Round-trip serialize -> re-parse
        out = serialize_fountain(doc)
        self.assertIn("**glowing**", out)
        self.assertIn("#1A#", out)
        self.assertIn("^", out)
        doc2 = parse_fountain(out)
        self.assertEqual(doc2.scene_count(), 2)

    def test_fdx_and_pdf_export_roundtrip(self) -> None:
        doc = parse_fountain(self.SAMPLE_FOUNTAIN)
        rev = doc.add_revision_set(name="Blue", date="2026-12-08", mark="*")
        doc.blocks[1].revision_id = rev.id

        xml_str = serialize_fdx(doc)
        self.assertIn("<DualDialogue>", xml_str)
        self.assertIn('Number="1A"', xml_str)
        doc_fdx = parse_fdx(xml_str)
        self.assertEqual(doc_fdx.meta.title, "DUNE")
        self.assertEqual(doc_fdx.scene_count(), 2)
        self.assertTrue(any(b.dual_side == "right" for b in doc_fdx.blocks))

        with tempfile.TemporaryDirectory() as td:
            pdf_path = Path(td) / "dune.pdf"
            pages = export_pdf(doc, pdf_path, tint_revised_pages=True)
            self.assertEqual(pages, 2)  # Title Page + 1 Script Page
            raw_pdf = pdf_path.read_bytes()
            self.assertTrue(raw_pdf.startswith(b"%PDF-1.4"))
            self.assertIn(b"%%EOF", raw_pdf)
            # Revised-only PDF omits title page and exports only revised script page
            rev_pdf = Path(td) / "dune_rev.pdf"
            rev_pages = export_pdf(doc, rev_pdf, revised_only=True, tint_revised_pages=True)
            self.assertEqual(rev_pages, 1)


class Suite3PaginationConformance(unittest.TestCase):
    def test_dialogue_more_contd_and_120_page_stress(self) -> None:
        doc = Document()
        doc.blocks.clear()
        doc.insert_block(0, ElementType.SCENE, "INT. COURTROOM - DAY")
        # Fill 46 lines of action so dialogue starts near bottom of page 1 and MUST split
        for i in range(1, 24):
            doc.insert_block(i, ElementType.ACTION, f"Action beat {i}: tension builds across the crowded courtroom.")
        doc.insert_block(len(doc.blocks), ElementType.CHARACTER, "ATTORNEY")
        long_speech = " ".join(["This testimony proves beyond a shadow of a doubt what happened that night."] * 10)
        doc.insert_block(len(doc.blocks), ElementType.DIALOGUE, long_speech)

        layout = paginate(doc)
        self.assertGreaterEqual(layout.page_count, 2)
        synthetics = [r.synthetic_text for r in layout.rows if r.synthetic_text]
        self.assertIn("(MORE)", synthetics)
        self.assertIn("ATTORNEY (CONT'D)", synthetics)
        # Verify every row respects 54-line page budget
        for r in layout.rows:
            self.assertLess(r.line, LINES_PER_PAGE)

        # 120-page stress test performance check
        big = Document()
        big.blocks.clear()
        for sc in range(1, 121):
            big.insert_block(len(big.blocks), ElementType.SCENE, f"INT. LOCATION {sc} - DAY")
            for p in range(10):
                big.insert_block(len(big.blocks), ElementType.ACTION, "A steady camera tracks across the room while rain drums softly on the glass windowpanes.")
                big.insert_block(len(big.blocks), ElementType.CHARACTER, "HERO")
                big.insert_block(len(big.blocks), ElementType.DIALOGUE, "We keep moving forward until the whole story is on the page.")
        t0 = time.perf_counter()
        big_layout = paginate(big)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertGreaterEqual(big_layout.page_count, 100)
        self.assertLess(elapsed_ms, 500.0, f"Pagination too slow: {elapsed_ms:.1f}ms")


class Suite4ProductionLockingAndReports(unittest.TestCase):
    def test_scene_locking_never_reuses_deleted_numbers(self) -> None:
        doc = Document()
        doc.blocks.clear()
        doc.insert_block(0, ElementType.SCENE, "INT. ROOM A - DAY")
        doc.insert_block(1, ElementType.SCENE, "INT. ROOM B - DAY")
        doc.lock_scenes(True)
        self.assertEqual([doc.scene_label(0), doc.scene_label(1)], ["1", "2"])

        # Insert between 1 and 2 -> 1A
        doc.insert_block(1, ElementType.SCENE, "INT. HALLWAY - DAY")
        self.assertEqual(doc.scene_label(1), "1A")

        # Insert before 1 -> 0A
        doc.insert_block(0, ElementType.SCENE, "EXT. STREET - DAWN")
        self.assertEqual(doc.scene_label(0), "0A")

        # Omit 1A -> marked OMITTED and permanently reserved
        doc.omit_scene(2)
        self.assertTrue(doc.blocks[2].omitted)
        self.assertEqual(doc.blocks[2].text, "OMITTED")

        # Insert again after 1 -> must get 1B (never reuses 1A!)
        doc.insert_block(2, ElementType.SCENE, "INT. NEW HALLWAY - DAY")
        self.assertEqual(doc.scene_label(2), "1B")

    def test_locked_ab_pages_and_all_five_reports(self) -> None:
        doc = Document()
        doc.blocks.clear()
        doc.insert_block(0, ElementType.SCENE, "INT. LAB - DAY")
        for _ in range(28):
            doc.insert_block(len(doc.blocks), ElementType.ACTION, "First page action line.")
        doc.insert_block(len(doc.blocks), ElementType.SCENE, "EXT. ROOF - NIGHT")
        doc.insert_block(len(doc.blocks), ElementType.CHARACTER, "ELENA")
        doc.insert_block(len(doc.blocks), ElementType.DIALOGUE, "Lock the pages now.")

        layout1 = paginate(doc)
        self.assertEqual(layout1.page_count, 2)
        lock_current_pages(doc, layout1)

        # Overflow Page 1 by adding 10 more action blocks -> must spawn "1A" while Page 2 stays "2"!
        for _ in range(10):
            doc.insert_block(2, ElementType.ACTION, "Extra revised page-1 overflow action.")
        rev = doc.add_revision_set(name="Blue", date="2026-12-08")
        doc.blocks[2].revision_id = rev.id

        layout2 = paginate(doc)
        labels = [p.label for p in layout2.pages]
        self.assertEqual(labels, ["1", "1A", "2"])

        # All 5 production reports
        s_rep = scene_report(doc, layout2)
        self.assertEqual(len(s_rep), 2)
        self.assertIn("/8", s_rep[0].eighths)
        csv_text = export_scene_report_csv(s_rep)
        self.assertIn("INT.", csv_text)
        c_rep = character_dialogue_report(doc)
        self.assertEqual(c_rep[0]["character"], "ELENA")
        sc_nums, matrix = cast_dood_matrix(doc)
        self.assertEqual(len(sc_nums), 2)
        self.assertEqual(matrix[0][0], "ELENA")
        l_rep = location_report(doc, layout2)
        self.assertEqual(len(l_rep), 2)
        r_rep = revision_report(doc, layout2)
        self.assertEqual(r_rep["activeSet"], "Blue")
        self.assertIn("1", r_rep["revisedPages"])


class Suite5CrashSafetyAndRitualMode(unittest.TestCase):
    def test_atomic_save_and_leftover_tmp_protection(self) -> None:
        doc = Document()
        doc.meta.title = "SAFE SCRIPT"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "script.mmx"
            save_mmx(doc, p)
            self.assertEqual(load_mmx(p).meta.title, "SAFE SCRIPT")

            # Second save creates .BAK
            doc.meta.title = "SAFE SCRIPT V2"
            save_mmx(doc, p)
            self.assertTrue(p.with_suffix(".BAK").exists())

            # Simulate crash leaving .TMP behind -> save MUST refuse to overwrite it
            p.with_suffix(".TMP").write_bytes(b"CRASHED")
            with self.assertRaises(AtomicSaveError):
                save_mmx(doc, p)

            # Recovery snapshot
            write_recovery(doc, Path(td))
            found, rpath = check_recovery(Path(td))
            self.assertTrue(found)
            self.assertEqual(load_mmx(rpath).meta.title, "SAFE SCRIPT V2")

    def test_dos_ritual_mode_hard_cap_and_segments(self) -> None:
        ctrl = EditorController()
        ctrl.toggle_ritual_mode(enforce_cap="hard", page_cap=1)
        # Fill 1 page, then verify hard cap blocks typing until a new act segment is started
        for _ in range(30):
            ctrl.doc.insert_block(len(ctrl.doc.blocks), ElementType.ACTION, "Filling segment one to its cap.")
        ctrl.relayout()
        blocked = ctrl.type_char("X")
        self.assertFalse(blocked)
        self.assertIn("Ritual Cap", ctrl.status)

        # Start Act 2 segment -> typing succeeds again!
        seg2 = ctrl.new_act_segment("ACT II")
        self.assertEqual(seg2.title, "ACT II")
        self.assertEqual(len(ctrl.doc.segments), 2)


class Suite6KeyboardErgonomicsReplay(unittest.TestCase):
    def test_full_mouse_free_workflow(self) -> None:
        ctrl = EditorController()
        # F1 Slugline -> type -> Easytype Enter -> Action
        ctrl.press_element_key(ElementType.SCENE)
        for ch in "int. diner - night":
            ctrl.type_char(ch)
        self.assertEqual(ctrl.doc.blocks[0].display_text(), "INT. DINER - NIGHT")
        self.assertEqual(ctrl.doc.blocks[0].text, "int. diner - night")  # case-preserved!

        ctrl.press_enter()
        self.assertEqual(ctrl.doc.blocks[1].type, ElementType.ACTION)
        for ch in "Rain batters the window.":
            ctrl.type_char(ch)

        # F3 Character -> type McClane -> Enter -> Dialogue
        ctrl.press_element_key(ElementType.CHARACTER)
        for ch in "McClane":
            ctrl.type_char(ch)
        ctrl.press_enter()
        self.assertEqual(ctrl.doc.blocks[3].type, ElementType.DIALOGUE)
        for ch in "Coffee, black.":
            ctrl.type_char(ch)

        # F3 Character -> type "mc" -> Tab autocompletes "McClane" preserving case!
        ctrl.press_element_key(ElementType.CHARACTER)
        ctrl.type_char("m")
        ctrl.type_char("c")
        self.assertEqual(ctrl.autocomplete_suggestion(), "Clane")
        ctrl.press_tab()
        self.assertEqual(ctrl.doc.blocks[4].text, "mcClane")
        self.assertEqual(ctrl.doc.blocks[4].display_text(), "MCCLANE")

        # Enter -> Dialogue -> Ctrl+D pairs Dual Dialogue with previous speech!
        ctrl.press_enter()
        for ch in "Make it two.":
            ctrl.type_char(ch)
        self.assertTrue(ctrl.toggle_dual_dialogue())
        self.assertEqual(ctrl.doc.blocks[2].dual_side, "left")
        self.assertEqual(ctrl.doc.blocks[4].dual_side, "right")

        # F8 Anchor Select + Bold + Undo
        ctrl.move_cursor("home")
        ctrl.toggle_f8_select()
        for _ in range(4):
            ctrl.move_cursor("right")
        self.assertTrue(ctrl.toggle_inline_style("bold"))
        self.assertTrue(ctrl.doc.blocks[ctrl.cursor.block].runs[0].bold)
        self.assertTrue(ctrl.undo())
        self.assertFalse(ctrl.doc.blocks[ctrl.cursor.block].runs[0].bold)


if __name__ == "__main__":
    unittest.main()
