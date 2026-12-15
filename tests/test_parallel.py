"""Regression checks for split layout, co-writing, backup and import."""
import base64
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from mm_next.editor import EditorController
from mm_next.formats_modern import parse_fountain
from mm_next.model import Block, ElementType as E, StyledRun
from mm_next.pagination import paginate
from mm_next.production import scene_report
from mm_next.room import Room, Conflict, replace_text
from mm_next.split import edit_split
from mm_next.storage import load_mmx
from mm_next.versions import Versions
from mm_next.web_server import create_server, _apply_action, serialize_state


def sample():
    return EditorController(parse_fountain(
        "INT. STATION - DAY\n\n!A bell rings.\n\n!The train rolls.\n\n"
        "@JO\n(quietly)\nWait.\n\nEXT. PLATFORM - DAY\n\n!Rain."
    ))


class SplitTests(unittest.TestCase):
    def setUp(self):
        self.c = sample()

    def test_pair_is_local_and_undoable(self):
        c = self.c
        original = c.doc.to_dict()
        _apply_action(c, {"action":"split_screen", "op":"pair", "index":1})
        b = c.doc.blocks
        self.assertEqual(len(b), 8)
        self.assertIsNone(b[3].split_group)
        self.assertEqual(c.layout.block_first_row[1], c.layout.block_first_row[2])
        self.assertEqual(serialize_state(c)["blocks"][2]["splitSide"], "right")
        self.assertTrue(c.undo())
        self.assertEqual(original, c.doc.to_dict())
        self.assertTrue(c.redo())
        self.assertEqual(c.doc.blocks[2].split_side, "right")

    def test_whole_script_preserves_headings_speeches_and_duals(self):
        c = self.c
        edit_split(c,"script",0)
        self.assertEqual(sum(b.split_side == "right" for b in c.doc.blocks), 4)
        self.assertFalse(any(b.split_group for b in c.doc.blocks if b.type == E.SCENE))
        self.assertEqual(len({b.split_group for b in c.doc.blocks[5:8]}), 1)
        n = len(c.doc.blocks)
        edit_split(c,"script",0)
        self.assertEqual(len(c.doc.blocks), n)
        dual = EditorController(parse_fountain("@ONE\nA.\n\n@TWO ^\nB.\n\n!After."))
        edit_split(dual,"script",0)
        self.assertTrue(all(b.dual_group and not b.split_group for b in dual.doc.blocks[:4]))

    def test_scene_stops_at_heading(self):
        edit_split(self.c,"scene",2)
        self.assertIsNone(self.c.doc.blocks[-1].split_group)
        self.assertEqual(self.c.doc.blocks[-1].text, "Rain.")

    def test_insert_switch_beat_flatten(self):
        c = self.c
        edit_split(c,"start",5)
        self.assertEqual(c.cursor.block,6)
        c.press_element_key(E.CHARACTER)
        for ch in "Lee":
            c.type_char(ch)
        c.press_enter()
        self.assertEqual(c.doc.blocks[7].split_side,"right")
        self.assertEqual(c.doc.blocks[7].type,E.DIALOGUE)
        edit_split(c,"swap",7)
        self.assertEqual(c.doc.blocks[3].text,"Lee")
        edit_split(c,"beat",3)
        idx = c.cursor.block
        self.assertEqual(c.doc.blocks[idx].split_side,"left")
        self.assertEqual(c.doc.blocks[idx+1].split_side,"right")
        edit_split(c,"end",idx)
        self.assertIsNone(c.doc.blocks[idx+2].split_group)
        edit_split(c,"flatten",idx)
        self.assertFalse(c.doc.blocks[idx].split_group)

    def test_terminal_right_side_cursor(self):
        from mm_next.tui import MovieMasterTUI
        c = self.c
        c.cursor.block = 1
        MovieMasterTUI(c).execute_action("split.pair")
        c.doc.blocks[2].text = "x" * 100
        c.relayout()
        c.cursor.offset = 49
        r = c.layout.rows[c.current_row_index()]
        self.assertEqual((r.right_block_idx, r.right_start), (2,28))
        c.move_cursor("down")
        self.assertEqual(c.cursor.block,2)
        self.assertGreaterEqual(c.cursor.offset,56)

    def test_locked_pages_and_scene_boundaries(self):
        c = self.c
        with self.assertRaises(ValueError):
            edit_split(c,"pair",3)
        c.doc.pages_locked = True
        with self.assertRaises(ValueError):
            edit_split(c,"script",0)
        self.assertEqual(len(c.doc.blocks),8)

    def test_right_overflow_repeats_caption_and_counts_once(self):
        c = self.c
        edit_split(c,"pair",1)
        c.doc.blocks[2].text = "x" * 280
        layout = paginate(c.doc,lines_per_page=5)
        right = [r for r in layout.rows if r.right_block_idx == 2]
        self.assertEqual(len(right),10)
        self.assertEqual([r.right_start for r in right],list(range(0,280,28)))
        self.assertGreater(len({r.page_label for r in right}),1)
        self.assertTrue(all(r.line < 5 for r in layout.rows))
        self.assertEqual(scene_report(c.doc,layout)[0].lines,14)

    def test_mmx_and_linear_exports(self):
        c = self.c
        edit_split(c,"pair",1)
        with tempfile.TemporaryDirectory() as d:
            for fmt in ("mmx","pdf","fountain","fdx","scr3","scr4","scr5"):
                p = Path(d)/("test."+fmt)
                _, warnings = c.export_file(p,fmt)
                if fmt=="mmx":
                    self.assertEqual(load_mmx(p).to_dict(),c.doc.to_dict())
                elif fmt=="pdf":
                    self.assertTrue(p.read_bytes().startswith(b"%PDF"))
                else:
                    self.assertIn("Split screen", warnings[0])
                    if fmt in ("fdx","fountain"):
                        self.assertIn("SPLIT SCREEN / LEFT",p.read_text())
                        self.assertIn("END SPLIT SCREEN",p.read_text())
                        self.assertNotIn("DualDialogue",p.read_text())

    def test_typing_preserves_styles_and_validates_first(self):
        b = self.c.doc.blocks[1]
        b.runs = [StyledRun("Old "),StyledRun("bell",bold=True)]
        replace_text(b,"New bell")
        self.assertEqual(b.text,"New bell")
        self.assertTrue(b.runs[-1].bold)
        self.assertFalse(b.runs[0].bold)
        with self.assertRaises(ValueError):
            _apply_action(self.c,{"action":"update_block","index":1,"type":"bad","text":"lost"})
        self.assertEqual(b.text,"New bell")


class VersionTests(unittest.TestCase):
    def test_corruption_and_path_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            v = Versions(Path(tmp)/"versions")
            self.assertEqual(v.entries(),[])
            name = v.save(sample().doc)
            self.assertEqual(v.read(name).blocks[1].text, "A bell rings.")
            with self.assertRaises(ValueError):
                v.read("../"+name)
            (v.directory/name).write_bytes(b"partial")
            with self.assertRaisesRegex(ValueError,"checksum"):
                v.read(name)

    def test_app_build_preserves_existing_directory(self):
        from build_macos_app import build_app
        with tempfile.TemporaryDirectory() as tmp:
            occupied = Path(tmp)/"Test.app"
            occupied.mkdir()
            marker = occupied/"existing"
            marker.write_text("unchanged")
            with self.assertRaises(ValueError):
                build_app(occupied, Path(tmp), "python3")
            self.assertEqual(marker.read_text(), "unchanged")

    def test_structure_conflict_and_unchanged_poll(self):
        room = Room(sample())
        data = room.state("1","A","")
        b = data["blocks"][1]
        room.apply({**b,"op":"text","text":"Changed"})
        with self.assertRaises(Conflict):
            room.apply({**data["blocks"][2],"op":"insert","type":"scene","revision":0})
        self.assertNotIn("blocks", room.state("2","B","","1"))
        self.assertEqual(room.state("1","A","")["writers"][0]["name"],"B")


class WebTests(unittest.TestCase):
    def start(self, room=False, interval=0):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ctrl = sample()
        self.server = create_server(self.ctrl,port=0,recovery_dir=Path(tmp.name),room=room,
                                    auto_recovery_interval=interval,backup_dir=Path(tmp.name)/"synced")
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:" + str(self.server.server_address[1])

    def call(self,path,data=None,auth=True,extra=None):
        headers = {"Content-Type":"application/json"}
        if self.server.room and auth:
            headers["Authorization"]="Bearer "+self.server.room.key
        headers.update(extra or {})
        req = Request(self.base+path, data=None if data is None else json.dumps(data).encode(),headers=headers)
        try:
            with urlopen(req,timeout=5) as res:
                return res.status,json.load(res)
        except HTTPError as e:
            with e:
                return e.code,json.load(e)

    def test_simultaneous_writers_and_stale_block(self):
        self.start(room=True)
        _, data = self.call("/api/room")
        writes = [{**data["blocks"][i],"op":"text","text":t} for i,t in [(1,"A"),(2,"B")]]
        with ThreadPoolExecutor(max_workers=2) as pool:
            codes = list(pool.map(lambda p:self.call("/api/room",p)[0],writes))
        self.assertEqual(codes,[200,200])
        self.assertEqual(self.call("/api/room",writes[0])[0],409)
        self.assertEqual([b.text for b in self.ctrl.doc.blocks[1:3]],["A","B"])

    def test_room_scope(self):
        self.start(room=True)
        for path in ("/api/state","/api/export?format=mmx","/api/room"):
            self.assertEqual(self.call(path,auth=False)[0],401)
        self.assertEqual(self.call("/api/versions")[0],403)
        self.assertEqual(self.call("/api/action",{"action":"undo"})[0],403)
        self.assertEqual(self.call("/api/versions/save",{})[0],200)

    def test_manual_backup_restore_protects_work(self):
        self.start()
        _, data = self.call("/api/versions/save",{})
        self.ctrl.doc.blocks[1].text = "Later"
        code, result = self.call("/api/versions/restore",data)
        self.assertEqual(code,200)
        self.assertEqual(result["state"]["blocks"][1]["text"],"A bell rings.")
        self.assertEqual(self.server.versions.read(result["safety"]).blocks[1].text,"Later")
        self.assertEqual(len(self.call("/api/versions")[1]["versions"]),2)
        self.assertTrue(self.ctrl.undo())
        self.assertEqual(self.ctrl.doc.blocks[1].text,"Later")

    def test_automatic_changed_only(self):
        self.start(room=True,interval=.03)
        self.ctrl.doc.blocks[1].text="Another draft"
        end = time.monotonic()+2
        while not self.server.versions.entries() and time.monotonic()<end:
            time.sleep(.02)
        time.sleep(.08)
        self.assertEqual(len(self.server.versions.entries()),1)

    def test_native_import_and_origin(self):
        self.start()
        body={"filename":"demo.fountain","contentBase64":base64.b64encode(b"!New draft").decode()}
        self.assertEqual(self.call("/api/import",body,extra={"Origin":"https://example.org"})[0],403)
        self.assertEqual(self.call("/api/import",body)[0],200)
        self.assertEqual(self.ctrl.doc.blocks[0].text,"New draft")
