"""Automated HTTP tests for Slugline local web server & API (ephemeral port)."""

from __future__ import annotations

import base64
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mm_next.editor import EditorController
from mm_next.model import Block, BreakdownData, Document, ElementType
from mm_next.web_server import create_server


def _sample_doc() -> Document:
    doc = Document()
    doc.meta.title = ""  # verify default 'slugline' export filename when empty
    doc.blocks = [
        Block(type=ElementType.SCENE),
        Block(type=ElementType.ACTION),
        Block(type=ElementType.CHARACTER),
        Block(type=ElementType.DIALOGUE),
        Block(type=ElementType.CHARACTER),
        Block(type=ElementType.DIALOGUE),
        Block(type=ElementType.SCENE),
        Block(type=ElementType.ACTION),
    ]
    doc.blocks[0].text = "INT. DINER - NIGHT"
    doc.blocks[1].text = "Rain taps the neon-lit glass."
    doc.blocks[2].text = "MARA"
    doc.blocks[3].text = "Did you bring the reel?"
    doc.blocks[4].text = "DEVON"
    doc.blocks[5].text = "Right here in my coat."
    doc.blocks[6].text = "EXT. ALLEY - NIGHT"
    doc.blocks[7].text = "Footsteps echo down the wet pavement."
    doc.sync_roles()
    return doc


class WebServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="mm_next_web_test_")
        self.recovery_dir = Path(self._tmpdir.name)
        self.ctrl = EditorController(_sample_doc())
        self.server = create_server(
            self.ctrl,
            host="127.0.0.1",
            port=0,
            recovery_dir=self.recovery_dir,
            auto_recovery_interval=60.0,
        )
        self.host, self.port = self.server.server_address[:2]
        self.base_url = f"http://{self.host}:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self._tmpdir.cleanup()

    def _get(self, path: str) -> Tuple[int, Dict[str, str], bytes]:
        try:
            with urlopen(self.base_url + path, timeout=5) as resp:
                return resp.status, dict(resp.headers.items()), resp.read()
        except HTTPError as err:
            with err:
                return err.code, dict(err.headers.items()), err.read()

    def _post_json(self, path: str, payload: Dict[str, Any]) -> Tuple[int, Dict[str, Any]]:
        body = json.dumps(payload).encode("utf-8")
        req = Request(
            self.base_url + path,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as err:
            with err:
                return err.code, json.loads(err.read().decode("utf-8"))

    def test_root_serves_offline_slugline_spa(self) -> None:
        status, headers, raw = self._get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        html = raw.decode("utf-8")
        self.assertIn("<title>Slugline</title>", html)
        self.assertIn("DOS RITUAL", html)
        self.assertIn("Index Cards", html)
        self.assertIn("Breakdown Sheet", html)
        self.assertIn("Macros Manager", html)
        self.assertIn("recovery-banner", html)
        # Ensure 100% offline — no external CDN script/link tags
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)

    def test_crt_simulator_dos_fkey_strip_and_cmd_shortcuts(self) -> None:
        status, _headers, raw = self._get("/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")

        # 3-way CRT Simulator selector + CSS modes + localStorage key
        self.assertIn('id="ritual-crt-select"', html)
        self.assertIn("CRT: OFF", html)
        self.assertIn("CRT: SUBTLE", html)
        self.assertIn("CRT: 1988 VGA", html)
        self.assertIn("crt-subtle", html)
        self.assertIn("crt-vga", html)
        self.assertIn("slugline_crt_mode", html)

        # Clickable DOS Function Key Strip (1SLUG..10EXPORT)
        self.assertIn('id="dos-fkey-bar"', html)
        for num, label in (
            ("1", "SLUG"),
            ("2", "ACTN"),
            ("3", "CHAR"),
            ("4", "PARN"),
            ("5", "DIAL"),
            ("6", "TRNS"),
            ("7", "CARDS"),
            ("8", "MACROS"),
            ("9", "BRKDN"),
            ("10", "EXPORT"),
        ):
            self.assertIn(f'data-fkey="{num}"', html)
            self.assertIn(f'<span class="fk-lbl">{label}</span>', html)

        # Mac-friendly Cmd+1..Cmd+6 / Ctrl+1..Ctrl+6 element shortcuts + hint
        self.assertIn("F1-F6 / ⌘1-6", html)
        self.assertIn("ELEMENT_NUM_MAP", html)
        self.assertIn("triggerElementKey", html)

    def test_crt_v2_vga_text_mode_font_optics_and_dos_chrome(self) -> None:
        status, _headers, raw = self._get("/")
        self.assertEqual(status, 200)
        html = raw.decode("utf-8")

        # Embedded (offline) IBM VGA 9x16 bitmap-outline font with CC BY-SA attribution
        self.assertIn('font-family: "SluglineVGA"', html)
        self.assertIn("url(data:font/woff;base64,", html)
        self.assertIn("WebPlus IBM VGA 9x16", html)
        self.assertIn("Attribution-ShareAlike 4.0", html)
        font_licence = Path(__file__).resolve().parents[1] / "mm_next" / "fonts" / "LICENSE-OldschoolPCFontPack-CC-BY-SA-4.0.TXT"
        self.assertTrue(font_licence.is_file())

        # Phosphor tables: P4 white, P3 amber #FFB000, P39 green #33FF66
        self.assertIn("--ph-normal: #ffb000;", html)
        self.assertIn("--ph-normal: #33ff66;", html)
        for anim in ("vga-blink-p4", "vga-blink-p3", "vga-blink-p39"):
            self.assertIn(f"@keyframes {anim}", html)

        # Optical stack: separate sibling layers, all click-through
        for layer in ("fx-halation", "fx-scan", "fx-vignette", "fx-lip", "fx-glass", "fx-flicker", "fx-hum"):
            self.assertIn(f'class="crt-layer {layer}"', html)
        layer_rule = html.split(".crt-layer {", 1)[1].split("}", 1)[0]
        self.assertIn("pointer-events: none", layer_rule)
        housing_rule = html.split("#crt-housing { ", 1)[1].split("}", 1)[0]
        self.assertIn("pointer-events: none", housing_rule)
        self.assertIn("mix-blend-mode: multiply", html)
        self.assertIn("buildScanTile", html)
        self.assertIn("layoutCrt", html)

        # The old flat gradient overlays on body::before/::after are gone
        self.assertNotIn("body.ritual-on.crt-vga::after", html)
        self.assertNotIn("body.ritual-on.crt-subtle::after", html)

        # 80x25 DOS chrome: status line, block cursor, hum toggle (persisted)
        self.assertIn('id="dos-status"', html)
        self.assertIn("File:", html)
        self.assertIn("INS", html)
        self.assertIn("vga-cursor", html)
        self.assertIn("caret-color: transparent", html)
        self.assertIn('id="btn-crt-hum"', html)
        self.assertIn("slugline_crt_hum", html)
        self.assertIn("repeat(10, calc(8 * var(--ch)))", html)

    def test_get_state(self) -> None:
        status, _headers, raw = self._get("/api/state")
        self.assertEqual(status, 200)
        st = json.loads(raw.decode("utf-8"))
        self.assertEqual(len(st["blocks"]), 8)
        self.assertGreaterEqual(st["layout"]["pageCount"], 1)
        self.assertGreater(len(st["layout"]["rows"]), 0)
        self.assertIn("MARA", st["roles"])
        self.assertIn("DEVON", st["roles"])
        self.assertEqual(len(st["scenes"]), 2)
        self.assertIn("ritualMode", st)
        self.assertIn("revisionSets", st)
        self.assertIn("segments", st)

    def test_actions_crud_and_undo_redo(self) -> None:
        # Insert block
        status, res = self._post_json(
            "/api/action",
            {"action": "insert_block", "index": 2, "type": "action", "text": "Steam rises from coffee."},
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["state"]["blocks"]), 9)
        self.assertEqual(res["state"]["blocks"][2]["text"], "Steam rises from coffee.")

        # Update block
        status, res = self._post_json(
            "/api/action",
            {"action": "update_block", "index": 2, "text": "Coffee cools slowly.", "coalesce": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][2]["text"], "Coffee cools slowly.")

        # Set type
        status, res = self._post_json(
            "/api/action",
            {"action": "set_type", "index": 2, "type": "transition", "convert_only": True},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][2]["type"], "transition")

        # Undo restores type back to action
        status, res = self._post_json("/api/action", {"action": "undo"})
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][2]["type"], "action")

        # Redo reapplies transition
        status, res = self._post_json("/api/action", {"action": "redo"})
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][2]["type"], "transition")

        # Delete block
        status, res = self._post_json("/api/action", {"action": "delete_block", "index": 2})
        self.assertEqual(status, 200)
        self.assertEqual(len(res["state"]["blocks"]), 8)

    def test_dual_dialogue_locking_ritual_revisions_and_move_scene(self) -> None:
        # Toggle Dual Dialogue on DEVON (block 4)
        status, res = self._post_json("/api/action", {"action": "toggle_dual_dialogue", "index": 4})
        self.assertEqual(status, 200)
        self.assertTrue(res["result"]["applied"])
        self.assertEqual(res["state"]["blocks"][2]["dualSide"], "left")
        self.assertEqual(res["state"]["blocks"][4]["dualSide"], "right")
        self.assertTrue(any(r["rightBlockIdx"] >= 0 for r in res["state"]["layout"]["rows"]))

        # Lock & unlock scenes
        status, res = self._post_json("/api/action", {"action": "lock_scenes"})
        self.assertEqual(status, 200)
        self.assertTrue(res["state"]["scenesLocked"])
        self.assertTrue(res["state"]["numberingVisible"])
        self.assertEqual(res["state"]["blocks"][0]["sceneLabel"], "1")

        status, res = self._post_json("/api/action", {"action": "unlock_scenes"})
        self.assertEqual(status, 200)
        self.assertFalse(res["state"]["scenesLocked"])

        # Lock & unlock pages
        status, res = self._post_json("/api/action", {"action": "lock_pages"})
        self.assertEqual(status, 200)
        self.assertTrue(res["state"]["pagesLocked"])

        status, res = self._post_json("/api/action", {"action": "unlock_pages"})
        self.assertEqual(status, 200)
        self.assertFalse(res["state"]["pagesLocked"])

        # Toggle Ritual Mode + new act segment
        status, res = self._post_json(
            "/api/action",
            {"action": "toggle_ritual_mode", "theme": "crt-amber", "page_cap": 35},
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["state"]["ritualMode"]["enabled"])
        self.assertEqual(res["state"]["ritualMode"]["theme"], "crt-amber")
        self.assertEqual(res["state"]["ritualMode"]["segmentPageCap"], 35)

        status, res = self._post_json("/api/action", {"action": "new_act_segment", "title": "ACT II"})
        self.assertEqual(status, 200)
        self.assertEqual(len(res["state"]["segments"]), 2)
        self.assertEqual(res["state"]["segments"][-1]["title"], "ACT II")

        # Add & switch revision set, verify revision mark appears after editing
        status, res = self._post_json(
            "/api/action",
            {"action": "add_revision_set", "name": "Blue Draft", "date": "2026-12-08", "mark": "*"},
        )
        self.assertEqual(status, 200)
        rev_id = res["result"]["id"]
        self.assertTrue(res["state"]["revisionMode"])

        status, res = self._post_json(
            "/api/action",
            {"action": "update_block", "index": 1, "text": "Heavy rain hammers the neon glass.", "coalesce": False},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][1]["revisionId"], rev_id)
        self.assertTrue(any(r["revisionMark"] == "*" for r in res["state"]["layout"]["rows"]))

        status, res = self._post_json(
            "/api/action",
            {"action": "switch_revision_set", "revision_id": "rev-white", "revision_mode": False},
        )
        self.assertEqual(status, 200)
        self.assertFalse(res["state"]["revisionMode"])

        # Move scene 2 up above scene 1
        status, res = self._post_json("/api/action", {"action": "move_scene", "index": 6, "direction": -1})
        self.assertEqual(status, 200)
        self.assertTrue(res["result"]["applied"])
        self.assertEqual(res["state"]["blocks"][0]["text"], "EXT. ALLEY - NIGHT")

    def test_invalid_action_returns_400(self) -> None:
        status, res = self._post_json("/api/action", {"action": "does_not_exist"})
        self.assertEqual(status, 400)
        self.assertFalse(res["ok"])

    def test_export_all_formats_and_default_slugline_filename(self) -> None:
        expected = {
            "pdf": (b"%PDF", ".pdf"),
            "fdx": (b"FinalDraft", ".fdx"),
            "fountain": (b"INT. DINER - NIGHT", ".fountain"),
            "mmx": (b"moviemaster-next", ".mmx"),
            "scr3": (b"", ".SCR"),
            "scr4": (b"", ".SCR"),
            "scr5": (b"", ".SCR"),
        }
        for fmt, (needle, ext) in expected.items():
            status, headers, raw = self._get(f"/api/export?format={fmt}")
            self.assertEqual(status, 200, f"Export failed for {fmt}")
            self.assertGreater(len(raw), 0, f"Empty export for {fmt}")
            if needle:
                self.assertIn(needle, raw, f"Expected {needle!r} in {fmt} export")
            cd = headers.get("Content-Disposition", "")
            self.assertIn(f'filename="slugline{ext}"', cd)

        status, _h, raw = self._get("/api/export?format=bogus")
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_import_fountain_and_scr4_roundtrip(self) -> None:
        # 1. Import Fountain via base64
        fountain = "Title: Night Shift\n\nINT. STUDIO - DAY\n\nLights flicker.\n\nALEX\nRolling!\n"
        status, res = self._post_json(
            "/api/import",
            {
                "filename": "night_shift.fountain",
                "data": base64.b64encode(fountain.encode("utf-8")).decode("ascii"),
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["state"]["meta"]["title"], "Night Shift")
        self.assertTrue(any(b["text"] == "INT. STUDIO - DAY" for b in res["state"]["blocks"]))

        # 2. Export as DOS .SCR v4, then re-import via /api/import
        exp_status, _h, scr_bytes = self._get("/api/export?format=scr4")
        self.assertEqual(exp_status, 200)
        status, res = self._post_json(
            "/api/import",
            {
                "filename": "NIGHT.SCR",
                "data": base64.b64encode(scr_bytes).decode("ascii"),
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["ok"])
        self.assertEqual(res["format"], "scr-dos-v4")
        self.assertGreaterEqual(len(res["state"]["blocks"]), 2)

    def test_reports_all_kinds(self) -> None:
        for kind in ("scene", "character", "dood", "location", "revision"):
            status, _h, raw = self._get(f"/api/report?kind={kind}")
            self.assertEqual(status, 200, f"Report failed for {kind}")
            payload = json.loads(raw.decode("utf-8"))
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["kind"], kind)
            if kind == "scene":
                self.assertEqual(len(payload["data"]["rows"]), 2)
                self.assertIn("DINER", payload["data"]["text"])
            elif kind == "character":
                names = {r["character"] for r in payload["data"]["rows"]}
                self.assertEqual(names, {"MARA", "DEVON"})
            elif kind == "dood":
                self.assertEqual(len(payload["data"]["scenes"]), 2)
                self.assertEqual(len(payload["data"]["matrix"]), 2)
            elif kind == "location":
                locs = {r["location"] for r in payload["data"]["rows"]}
                self.assertIn("DINER", locs)
            elif kind == "revision":
                self.assertIn("totalPages", payload["data"])

        status, _h, raw = self._get("/api/report?kind=invalid")
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(raw.decode("utf-8"))["ok"])

    def test_reorder_scene(self) -> None:
        # Add a third scene at the end
        status, res = self._post_json(
            "/api/action",
            {"action": "insert_block", "index": 8, "type": "scene", "text": "INT. ROOFTOP - DAWN"},
        )
        self.assertEqual(status, 200)
        status, res = self._post_json(
            "/api/action",
            {"action": "insert_block", "index": 9, "type": "action", "text": "The city wakes up."},
        )
        self.assertEqual(status, 200)
        scenes = res["state"]["scenes"]
        self.assertEqual(len(scenes), 3)
        self.assertIn("eighths", scenes[0])
        self.assertEqual(scenes[0]["cast"], ["MARA", "DEVON"])

        # Reorder scene 2 (ROOFTOP) to index 0 (before DINER)
        status, res = self._post_json(
            "/api/action",
            {"action": "reorder_scene", "from_scene": 2, "to_scene": 0},
        )
        self.assertEqual(status, 200)
        self.assertTrue(res["result"]["applied"])
        slugs = [s["slugline"] for s in res["state"]["scenes"]]
        self.assertEqual(slugs, ["INT. ROOFTOP - DAWN", "INT. DINER - NIGHT", "EXT. ALLEY - NIGHT"])
        # Verify action block moved with ROOFTOP
        self.assertEqual(res["state"]["blocks"][1]["text"], "The city wakes up.")

        # Reorder back using from_block / to_block
        rooftop_blk = res["state"]["scenes"][0]["blockIdx"]
        alley_blk = res["state"]["scenes"][2]["blockIdx"]
        status, res = self._post_json(
            "/api/action",
            {"action": "reorder_scene", "from_block": rooftop_blk, "to_block": alley_blk},
        )
        self.assertEqual(status, 200)
        slugs = [s["slugline"] for s in res["state"]["scenes"]]
        self.assertEqual(slugs, ["INT. DINER - NIGHT", "EXT. ALLEY - NIGHT", "INT. ROOFTOP - DAWN"])

        # Undo restores previous order
        status, res = self._post_json("/api/action", {"action": "undo"})
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["scenes"][0]["slugline"], "INT. ROOFTOP - DAWN")

        # Out-of-range scene index returns 400
        status, res = self._post_json(
            "/api/action",
            {"action": "reorder_scene", "from_scene": 0, "to_scene": 99},
        )
        self.assertEqual(status, 400)
        self.assertFalse(res["ok"])

    def test_update_breakdown(self) -> None:
        # Add props & sfx tags via op="add" (resolves enclosing scene from block 1 -> scene 0)
        status, res = self._post_json(
            "/api/action",
            {"action": "update_breakdown", "index": 1, "op": "add", "category": "props", "item": "35mm Film Reel"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["result"]["blockIdx"], 0)
        self.assertEqual(res["state"]["scenes"][0]["breakdown"]["props"], ["35mm Film Reel"])

        # Duplicate add (case-insensitive) should not duplicate
        status, res = self._post_json(
            "/api/action",
            {"action": "update_breakdown", "index": 0, "op": "add", "category": "props", "item": "35mm film reel"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(res["state"]["scenes"][0]["breakdown"]["props"]), 1)

        # Update all 13 categories + notes via breakdown dict
        full_bd = {cat: [f"item-{cat}"] for cat in BreakdownData.CATEGORIES}
        full_bd["notes"] = "Rain tower on standby."
        status, res = self._post_json(
            "/api/action",
            {"action": "update_breakdown", "index": 0, "breakdown": full_bd},
        )
        self.assertEqual(status, 200)
        bd_out = res["state"]["scenes"][0]["breakdown"]
        for cat in BreakdownData.CATEGORIES:
            self.assertEqual(bd_out[cat], [f"item-{cat}"])
        self.assertEqual(bd_out["notes"], "Rain tower on standby.")

        # Remove tag via op="remove"
        status, res = self._post_json(
            "/api/action",
            {"action": "update_breakdown", "index": 0, "op": "remove", "category": "stunts", "item": "item-stunts"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["scenes"][0]["breakdown"]["stunts"], [])

        # Invalid category returns 400
        status, res = self._post_json(
            "/api/action",
            {"action": "update_breakdown", "index": 0, "op": "add", "category": "bogus_cat", "item": "X"},
        )
        self.assertEqual(status, 400)
        self.assertFalse(res["ok"])

    def test_macros_crud_and_insert(self) -> None:
        # Add macro
        status, res = self._post_json(
            "/api/action",
            {"action": "add_macro", "name": "RAIN", "text": " (drenched)"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["macros"]["RAIN"], " (drenched)")

        # Insert macro into block 1 at offset 4 ("Rain| taps...")
        status, res = self._post_json(
            "/api/action",
            {"action": "insert_macro", "name": "RAIN", "block": 1, "offset": 4},
        )
        self.assertEqual(status, 200)
        self.assertEqual(res["state"]["blocks"][1]["text"], "Rain (drenched) taps the neon-lit glass.")
        self.assertEqual(res["state"]["cursor"], {"block": 1, "offset": 15})

        # Delete macro
        status, res = self._post_json(
            "/api/action",
            {"action": "delete_macro", "name": "RAIN"},
        )
        self.assertEqual(status, 200)
        self.assertNotIn("RAIN", res["state"]["macros"])

        # Inserting deleted/unknown macro returns 400
        status, res = self._post_json(
            "/api/action",
            {"action": "insert_macro", "name": "RAIN"},
        )
        self.assertEqual(status, 400)
        self.assertFalse(res["ok"])

    def test_recovery_status_save_restore_discard(self) -> None:
        # 1. Initially no recovery snapshot exists
        status, _h, raw = self._get("/api/recovery/status")
        self.assertEqual(status, 200)
        info = json.loads(raw.decode("utf-8"))
        self.assertTrue(info["ok"])
        self.assertFalse(info["exists"])

        # 2. Mutate document and trigger save
        self._post_json("/api/action", {"action": "update_meta", "title": "Crash Safe Draft"})
        status, save_res = self._post_json("/api/recovery/save", {})
        self.assertEqual(status, 200)
        self.assertTrue(save_res["saved"])
        self.assertIsNotNone(save_res["savedAt"])

        # 3. Status now reports exists=True with title and blockCount
        status, _h, raw = self._get("/api/recovery/status")
        self.assertEqual(status, 200)
        info = json.loads(raw.decode("utf-8"))
        self.assertTrue(info["exists"])
        self.assertEqual(info["title"], "Crash Safe Draft")
        self.assertEqual(info["blockCount"], 8)

        # 4. Wipe document via new_document, then restore from recovery snapshot
        self._post_json("/api/action", {"action": "new_document"})
        status, rest_res = self._post_json("/api/recovery/restore", {})
        self.assertEqual(status, 200)
        self.assertTrue(rest_res["restored"])
        self.assertEqual(rest_res["state"]["meta"]["title"], "Crash Safe Draft")
        self.assertEqual(len(rest_res["state"]["blocks"]), 8)

        # Recovery file is cleared after restore
        status, _h, raw = self._get("/api/recovery/status")
        self.assertFalse(json.loads(raw.decode("utf-8"))["exists"])

        # 5. Save again and discard
        self._post_json("/api/recovery/save", {})
        status, disc_res = self._post_json("/api/recovery/discard", {})
        self.assertEqual(status, 200)
        self.assertTrue(disc_res["discarded"])

        # Restoring when no snapshot exists returns 404
        status, err_res = self._post_json("/api/recovery/restore", {})
        self.assertEqual(status, 404)
        self.assertFalse(err_res["ok"])

    def test_background_auto_recovery_thread(self) -> None:
        with tempfile.TemporaryDirectory(prefix="mm_next_bg_rec_") as td:
            ctrl = EditorController(_sample_doc())
            ctrl.doc.meta.title = "Auto Thread Test"  # marks ctrl.dirty = True
            srv = create_server(ctrl, host="127.0.0.1", port=0, recovery_dir=Path(td), auto_recovery_interval=0.05)
            try:
                deadline = time.monotonic() + 2.0
                rp = Path(td) / ".moviemaster_recovery.mmx"
                while not rp.exists() and time.monotonic() < deadline:
                    time.sleep(0.03)
                self.assertTrue(rp.exists(), "Background auto-recovery thread did not write snapshot")
                self.assertIsNotNone(srv.last_recovery_saved_at)
            finally:
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
