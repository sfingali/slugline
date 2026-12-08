"""Automated HTTP tests for Slugline local web server & API (ephemeral port)."""

from __future__ import annotations

import base64
import json
import threading
import unittest
from typing import Any, Dict, Tuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mm_next.editor import EditorController
from mm_next.model import Block, Document, ElementType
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
        self.ctrl = EditorController(_sample_doc())
        self.server = create_server(self.ctrl, host="127.0.0.1", port=0)
        self.host, self.port = self.server.server_address[:2]
        self.base_url = f"http://{self.host}:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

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
        # Ensure 100% offline — no external CDN script/link tags
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)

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


if __name__ == "__main__":
    unittest.main()
