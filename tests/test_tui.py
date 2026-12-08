"""Headless unit tests for Slugline's 10-menu curses TUI and interactive modals."""

from __future__ import annotations

import curses
import tempfile
import unittest
from pathlib import Path

from mm_next.editor import EditorController
from mm_next.model import BreakdownData, Cursor, Document, ElementType
from mm_next.tui import (
    APP_NAME,
    CRT_THEMES,
    EXPORT_FORMATS,
    MENU_BAR,
    MENU_SPEC,
    BreakdownState,
    FileBrowserState,
    FindReplaceState,
    MenuBarState,
    MovieMasterTUI,
    RevisionManagerState,
    SceneListState,
    SluglineTUI,
    TextModalState,
)


def _sample_controller() -> EditorController:
    doc = Document()
    doc.blocks.clear()
    doc.insert_block(0, ElementType.SCENE, "INT. DINER - NIGHT")
    doc.insert_block(1, ElementType.ACTION, "Rain streaks the neon window. MARA checks her watch.")
    doc.insert_block(2, ElementType.CHARACTER, "MARA")
    doc.insert_block(3, ElementType.DIALOGUE, "You are late, Viktor.")
    doc.insert_block(4, ElementType.SCENE, "EXT. ALLEY - CONTINUOUS")
    doc.insert_block(5, ElementType.ACTION, "A black sedan idles in the steam.")
    doc.insert_block(6, ElementType.CHARACTER, "VIKTOR")
    doc.insert_block(7, ElementType.DIALOGUE, "Check the trunk, Mara.")
    doc.insert_block(8, ElementType.SCENE, "INT. ROOFTOP - DAWN")
    doc.insert_block(9, ElementType.ACTION, "The city wakes beneath grey clouds.")
    doc.sync_roles()
    ctrl = EditorController(doc)
    ctrl.cursor = Cursor(1, 0)
    return ctrl


def _send_text(tui_or_modal: object, text: str) -> None:
    for ch in text:
        tui_or_modal.handle_key(ord(ch))  # type: ignore[attr-defined]


class TestMenuStructureAndNavigation(unittest.TestCase):
    def test_ten_dos_menus_and_unique_mnemonics(self) -> None:
        expected = [
            "File",
            "Edit",
            "eLement",
            "Column",
            "fInd",
            "Roles",
            "forMat",
            "Scenes",
            "Production",
            "Help",
        ]
        self.assertEqual(MENU_BAR, expected)
        self.assertEqual(len(MENU_SPEC), 10)
        mnemonics = [m.mnemonic for m in MENU_SPEC]
        self.assertEqual(len(set(mnemonics)), 10)
        for menu in MENU_SPEC:
            self.assertGreater(len(menu.items), 0)
            hotkeys = [it.hotkey for it in menu.items]
            self.assertEqual(len(hotkeys), len(set(hotkeys)), f"Duplicate hotkey in {menu.title}")

    def test_menu_keyboard_and_mnemonic_navigation(self) -> None:
        mb = MenuBarState()
        self.assertFalse(mb.active)

        mb.open()
        self.assertTrue(mb.active)
        self.assertFalse(mb.dropdown_open)
        self.assertEqual(mb.current_menu().title, "File")

        # Left/Right wraps around the 10 menus
        mb.handle_key(curses.KEY_LEFT)
        self.assertEqual(mb.current_menu().title, "Help")
        mb.handle_key(curses.KEY_RIGHT)
        self.assertEqual(mb.current_menu().title, "File")

        # Mnemonic 's' opens Scenes dropdown directly
        mb.handle_key(ord("s"))
        self.assertEqual(mb.current_menu().title, "Scenes")
        self.assertTrue(mb.dropdown_open)

        # Down/Up navigates items, Enter triggers selected action and closes menu
        mb.handle_key(curses.KEY_DOWN)
        self.assertEqual(mb.current_item().action, "scenes.move_up")
        mb.handle_key(curses.KEY_UP)
        self.assertEqual(mb.current_item().action, "scenes.list")
        act = mb.handle_key(10)
        self.assertEqual(act, "scenes.list")
        self.assertFalse(mb.active)

        # Esc from dropdown returns to bar, second Esc closes menu
        mb.open()
        mb.handle_key(ord("p"))
        self.assertTrue(mb.dropdown_open)
        mb.handle_key(27)
        self.assertTrue(mb.active)
        self.assertFalse(mb.dropdown_open)
        mb.handle_key(27)
        self.assertFalse(mb.active)

        # Item mnemonic inside open dropdown triggers action immediately
        mb.open()
        mb.handle_key(ord("h"))  # Help
        act2 = mb.handle_key(ord("a"))  # About Slugline
        self.assertEqual(act2, "help.about")
        self.assertFalse(mb.active)

    def test_slugline_branding_in_help_modals(self) -> None:
        self.assertEqual(APP_NAME, "Slugline")
        self.assertIs(SluglineTUI, MovieMasterTUI)
        tui = MovieMasterTUI(_sample_controller())
        tui.execute_action("help.about")
        self.assertIsInstance(tui.active_modal, TextModalState)
        assert isinstance(tui.active_modal, TextModalState)
        self.assertIn("Slugline", tui.active_modal.title)
        self.assertNotIn("Movie Master Next", tui.active_modal.title)
        self.assertTrue(any("Slugline" in ln for ln in tui.active_modal.lines))

        tui.execute_action("help.shortcuts")
        assert isinstance(tui.active_modal, TextModalState)
        self.assertIn("Slugline", tui.active_modal.title)


class TestFileBrowserModal(unittest.TestCase):
    def test_open_filtering_and_directory_traversal(self) -> None:
        ctrl = _sample_controller()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "drafts"
            sub.mkdir()
            for name in [
                "pilot.mmx",
                "LEGACY.SCR",
                "PROJECT.PPG",
                "script.FDX",
                "scene.fountain",
                "old.SEN",
                "notes.txt",
                "poster.png",
                ".hidden.mmx",
            ]:
                (root / name).write_text("INT. ROOM - DAY\n\nHello.\n", encoding="utf-8")

            fb = FileBrowserState(ctrl, mode="open", start_dir=root)
            names = [e.name for e in fb.entries if not e.is_dir]
            self.assertEqual(
                sorted(names),
                sorted(["pilot.mmx", "LEGACY.SCR", "PROJECT.PPG", "script.FDX", "scene.fountain", "old.SEN"]),
            )
            self.assertNotIn("notes.txt", names)
            self.assertNotIn("poster.png", names)
            self.assertNotIn(".hidden.mmx", names)
            dir_names = [e.name for e in fb.entries if e.is_dir]
            self.assertIn("drafts/", dir_names)

            # Toggle show_all ('A') reveals notes.txt, poster.png, and dotfiles
            fb.handle_key(ord("a"))
            all_names = [e.name for e in fb.entries if not e.is_dir]
            self.assertIn("notes.txt", all_names)
            self.assertIn(".hidden.mmx", all_names)

            # Enter subdirectory and return via Backspace
            drafts_idx = next(i for i, e in enumerate(fb.entries) if e.name == "drafts/")
            fb.selected = drafts_idx
            self.assertEqual(fb.handle_key(10), "stay")
            self.assertEqual(fb.current_dir, sub.resolve())
            fb.handle_key(curses.KEY_BACKSPACE)
            self.assertEqual(fb.current_dir, root.resolve())

            # Open scene.fountain directly
            fb.toggle_show_all()  # back to filtered
            ftn_idx = next(i for i, e in enumerate(fb.entries) if e.name == "scene.fountain")
            fb.selected = ftn_idx
            res = fb.handle_key(10)
            self.assertEqual(res, "done")
            self.assertIn("Opened scene.fountain", ctrl.status)

    def test_save_as_and_all_export_formats(self) -> None:
        ctrl = _sample_controller()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # Save As .mmx
            fb_save = FileBrowserState(ctrl, mode="save_as", start_dir=root)
            fb_save.filename = "my_feature"
            self.assertEqual(fb_save.handle_key(10), "done")
            saved_path = root / "my_feature.mmx"
            self.assertTrue(saved_path.exists())
            self.assertEqual(ctrl.file_path, saved_path.resolve())

            # Export every supported format through FileBrowserState
            for fmt, (_, ext) in EXPORT_FORMATS.items():
                fb_exp = FileBrowserState(ctrl, mode="export", start_dir=root, export_fmt=fmt)
                fb_exp.filename = f"out_{fmt}{ext}"
                res = fb_exp.handle_key(10)
                self.assertEqual(res, "done", f"Export failed for {fmt}: {fb_exp.error}")
                if fmt == "ppg":
                    ppgs = list(root.glob("*.PPG"))
                    self.assertTrue(ppgs, "Missing exported .PPG project file")
                    referenced = [ln.strip() for ln in ppgs[0].read_text(encoding="ascii").splitlines() if ln.strip()]
                    self.assertTrue(referenced and (root / referenced[0]).exists(), "Missing exported .SCR segment for .PPG")
                else:
                    out_file = root / f"out_{fmt}{ext}"
                    self.assertTrue(out_file.exists(), f"Missing exported file for {fmt}")


class TestSceneListAndShuffleModal(unittest.TestCase):
    def test_jump_shuffle_omit_and_lock(self) -> None:
        ctrl = _sample_controller()
        modal = SceneListState(ctrl)
        self.assertEqual(len(modal.entries), 3)
        self.assertEqual(modal.entries[0].slugline, "INT. DINER - NIGHT")
        self.assertEqual(modal.entries[1].slugline, "EXT. ALLEY - CONTINUOUS")
        self.assertEqual(modal.entries[2].slugline, "INT. ROOFTOP - DAWN")

        # Move to scene 2 and shuffle it UP to position 0
        modal.handle_key(curses.KEY_DOWN)
        self.assertEqual(modal.selected, 1)
        modal.handle_key(ord("u"))
        self.assertEqual(modal.selected, 0)
        self.assertEqual(modal.entries[0].slugline, "EXT. ALLEY - CONTINUOUS")
        self.assertEqual(modal.entries[1].slugline, "INT. DINER - NIGHT")

        # Shuffle it back DOWN to position 1
        modal.handle_key(ord("d"))
        self.assertEqual(modal.selected, 1)
        self.assertEqual(modal.entries[1].slugline, "EXT. ALLEY - CONTINUOUS")

        # Lock scene numbers ('L')
        modal.handle_key(ord("l"))
        self.assertTrue(ctrl.doc.scenes_locked)

        # Omit selected scene (scene 2) while locked -> becomes OMITTED placeholder
        modal.handle_key(ord("o"))
        self.assertTrue(modal.entries[1].omitted)
        self.assertEqual(modal.entries[1].slugline, "OMITTED")

        # Jump to scene 3 ('Down' + Enter)
        modal.handle_key(curses.KEY_DOWN)
        res = modal.handle_key(10)
        self.assertEqual(res, "jumped")
        self.assertEqual(ctrl.doc.blocks[ctrl.cursor.block].display_text(), "INT. ROOFTOP - DAWN")


class TestBreakdownModal(unittest.TestCase):
    def test_view_add_delete_clear_tags_and_notes(self) -> None:
        ctrl = _sample_controller()
        ctrl.cursor = Cursor(3, 0)  # Inside Scene 1 dialogue
        modal = BreakdownState(ctrl)
        self.assertEqual(modal.scene_block_idx, 0)
        self.assertEqual(modal.current_category(), "cast")

        # Navigate to 'props'
        props_idx = BreakdownData.CATEGORIES.index("props")
        for _ in range(props_idx):
            modal.handle_key(curses.KEY_DOWN)
        self.assertEqual(modal.current_category(), "props")

        # Add comma-separated tags interactively
        modal.handle_key(10)  # start editing
        self.assertTrue(modal.editing)
        _send_text(modal, "Coffee Mug, Trench Coat, coffee mug")
        modal.handle_key(10)  # commit
        self.assertFalse(modal.editing)
        self.assertEqual(modal.get_tags("props"), ["Coffee Mug", "Trench Coat"])

        # Delete last tag ('D')
        modal.handle_key(ord("d"))
        self.assertEqual(modal.get_tags("props"), ["Coffee Mug"])

        # Clear category ('C')
        modal.handle_key(ord("c"))
        self.assertEqual(modal.get_tags("props"), [])

        # Edit notes (last category)
        modal.cat_idx = len(modal.CATEGORIES) - 1
        self.assertEqual(modal.current_category(), "notes")
        modal.handle_key(ord("a"))
        _send_text(modal, "Shoot on 35mm anamorphic")
        modal.handle_key(10)
        self.assertEqual(ctrl.doc.blocks[0].breakdown.notes, "Shoot on 35mm anamorphic")


class TestRevisionManagerModal(unittest.TestCase):
    def test_create_switch_toggle_and_clear_marks(self) -> None:
        ctrl = _sample_controller()
        modal = RevisionManagerState(ctrl)
        self.assertEqual(len(modal.sets()), 1)
        self.assertFalse(ctrl.doc.revision_mode)

        # Create a new named revision set ('N' + name + Enter)
        modal.handle_key(ord("n"))
        self.assertTrue(modal.creating)
        _send_text(modal, "Blue Shooting Draft")
        modal.handle_key(10)
        self.assertFalse(modal.creating)
        self.assertEqual(len(modal.sets()), 2)
        self.assertTrue(ctrl.doc.revision_mode)
        blue_rev = modal.sets()[1]
        self.assertEqual(blue_rev.name, "Blue Shooting Draft")
        self.assertEqual(ctrl.doc.active_revision_id, blue_rev.id)

        # Type a character while revision mode is active -> block gets marked
        ctrl.type_char("!")
        self.assertEqual(ctrl.doc.blocks[ctrl.cursor.block].revision_id, blue_rev.id)

        # Switch back to Full White ('Up' + Enter)
        modal.handle_key(curses.KEY_UP)
        modal.handle_key(10)
        self.assertEqual(ctrl.doc.active_revision_id, modal.sets()[0].id)

        # Toggle revision mode OFF ('T')
        modal.handle_key(ord("t"))
        self.assertFalse(ctrl.doc.revision_mode)

        # Clear all revision marks ('C')
        modal.handle_key(ord("c"))
        self.assertTrue(all(b.revision_id is None for b in ctrl.doc.blocks))


class TestFindReplaceAndRitualMode(unittest.TestCase):
    def test_find_and_replace_all(self) -> None:
        ctrl = _sample_controller()
        fr = FindReplaceState(ctrl, mode="find")
        _send_text(fr, "Mara")
        res = fr.handle_key(10)
        self.assertEqual(res, "close")
        self.assertIsNotNone(ctrl.selection_range())

        # Replace All mode
        fr2 = FindReplaceState(ctrl, mode="replace")
        fr2.query = "Mara"
        fr2.handle_key(9)  # Tab to replacement field
        self.assertEqual(fr2.focus, "replacement")
        _send_text(fr2, "ELENA")
        fr2.handle_key(1)  # Ctrl+A: Replace All
        all_text = " ".join(b.text for b in ctrl.doc.blocks)
        self.assertNotIn("Mara", all_text)
        self.assertNotIn("MARA", all_text)
        self.assertIn("ELENA", all_text)

    def test_ritual_mode_crt_themes_and_new_act_segment_via_tui(self) -> None:
        ctrl = _sample_controller()
        tui = MovieMasterTUI(ctrl)

        # Open menu via F9 -> 'm' (forMat) -> 'r' (Toggle DOS Ritual Mode)
        tui.handle_key(curses.KEY_F9)
        tui.handle_key(ord("m"))
        tui.handle_key(ord("r"))
        self.assertTrue(ctrl.doc.meta.ritual_mode.enabled)

        # Switch CRT themes via menu mnemonics
        for hotkey, expected_theme in [("2", "crt-amber"), ("3", "crt-green"), ("1", "mono-white")]:
            tui.handle_key(curses.KEY_F9)
            tui.handle_key(ord("m"))
            tui.handle_key(ord(hotkey))
            self.assertEqual(ctrl.doc.meta.ritual_mode.theme, expected_theme)

        # Cycle CRT themes
        seen = []
        for _ in range(len(CRT_THEMES)):
            seen.append(tui.cycle_theme())
        self.assertEqual(set(seen), set(CRT_THEMES))

        # New Act Segment via forMat -> 'a'
        before_segs = len(ctrl.doc.segments)
        tui.handle_key(curses.KEY_F9)
        tui.handle_key(ord("m"))
        tui.handle_key(ord("a"))
        self.assertEqual(len(ctrl.doc.segments), before_segs + 1)
        self.assertTrue(ctrl.doc.blocks[ctrl.cursor.block].page_break_before)


if __name__ == "__main__":
    unittest.main()
