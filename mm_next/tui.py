"""Slugline — Faithful 5-Zone Curses TUI with 10-Menu DOS Parity & Production Modals."""

from __future__ import annotations

import curses
import datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .editor import CORE_SIX_ELEMENTS, EditorController
from .model import BreakdownData, Cursor, Document, ElementType, RevisionSet
from .pagination import segment_page_stats
from .production import (
    cast_dood_matrix,
    character_dialogue_report,
    export_scene_report_csv,
    format_eighths,
    format_scene_report_text,
    location_report,
    revision_report,
    scene_report,
)
from .storage import atomic_write_bytes, doc_digest

APP_NAME = "Slugline"
CRT_THEMES: Tuple[str, ...] = ("mono-white", "crt-amber", "crt-green")
OPEN_EXTENSIONS: Tuple[str, ...] = (".mmx", ".scr", ".ppg", ".fdx", ".fountain", ".ftn", ".sen")

EXPORT_FORMATS: Dict[str, Tuple[str, str]] = {
    "pdf": ("Export PDF", ".pdf"),
    "fdx": ("Export Final Draft (.FDX)", ".fdx"),
    "fountain": ("Export Fountain", ".fountain"),
    "scr3": ("Export DOS SCR 3.09", ".SCR"),
    "scr4": ("Export DOS SCR 4.04", ".SCR"),
    "scr5": ("Export Win SCR 5.x", ".SCR"),
    "ppg": ("Export DOS PPG Project", ".PPG"),
    "csv": ("Export Scene Report CSV", ".csv"),
}

FKEY_LABELS = ["1SLUG", "2ACTN", "3CHAR", "4PARN", "5DIAL", "6TRNS", "7INS/OT", "8SEL", "9MENU", "10SAVE"]


@dataclass(frozen=True)
class MenuItem:
    label: str
    action: str
    hotkey: str
    shortcut: str = ""
    separator_before: bool = False


@dataclass(frozen=True)
class TopMenu:
    title: str
    mnemonic: str
    items: Tuple[MenuItem, ...]


MENU_SPEC: Tuple[TopMenu, ...] = (
    TopMenu(
        title="File",
        mnemonic="f",
        items=(
            MenuItem("New Script", "file.new", "n"),
            MenuItem("Open File...", "file.open", "o", "Ctrl+O"),
            MenuItem("Save", "file.save", "s", "F10"),
            MenuItem("Save As...", "file.save_as", "a"),
            MenuItem("Export PDF...", "file.export_pdf", "p", separator_before=True),
            MenuItem("Export FDX...", "file.export_fdx", "x"),
            MenuItem("Export Fountain...", "file.export_fountain", "f"),
            MenuItem("Export DOS SCR 3.09...", "file.export_scr3", "3"),
            MenuItem("Export DOS SCR 4.04...", "file.export_scr4", "4"),
            MenuItem("Export Win SCR 5.x...", "file.export_scr5", "5"),
            MenuItem("Export DOS PPG...", "file.export_ppg", "g"),
            MenuItem("Quit", "file.quit", "q", "Ctrl+Q", separator_before=True),
        ),
    ),
    TopMenu(
        title="Edit",
        mnemonic="e",
        items=(
            MenuItem("Undo", "edit.undo", "u", "Ctrl+Z"),
            MenuItem("Redo", "edit.redo", "r", "Ctrl+Y"),
            MenuItem("Toggle Select", "edit.select", "s", "F8", separator_before=True),
            MenuItem("Delete Selection", "edit.delete_selection", "d"),
            MenuItem("Toggle Overwrite", "edit.overwrite", "o", "F7"),
            MenuItem("Bold Selection", "edit.bold", "b", separator_before=True),
            MenuItem("Italic Selection", "edit.italic", "i"),
            MenuItem("Underline Selection", "edit.underline", "l"),
            MenuItem("Toggle Page Break", "edit.page_break", "p", separator_before=True),
        ),
    ),
    TopMenu(
        title="eLement",
        mnemonic="l",
        items=(
            MenuItem("Scene Heading", "element.scene", "s", "F1"),
            MenuItem("Action", "element.action", "a", "F2"),
            MenuItem("Character", "element.character", "c", "F3"),
            MenuItem("Parenthetical", "element.paren", "p", "F4"),
            MenuItem("Dialogue", "element.dialogue", "d", "F5"),
            MenuItem("Transition", "element.transition", "t", "F6"),
            MenuItem("Shot", "element.shot", "h", separator_before=True),
            MenuItem("General", "element.general", "g"),
            MenuItem("Cycle Next Element", "element.cycle", "n", "Tab", separator_before=True),
        ),
    ),
    TopMenu(
        title="Column",
        mnemonic="c",
        items=(
            MenuItem("Toggle Dual Dialogue", "column.dual_toggle", "d", "Ctrl+D"),
            MenuItem("Split Dual Dialogue", "column.dual_split", "s"),
            MenuItem("Split Screen: Add Right Side", "split.start", "a", separator_before=True),
            MenuItem("Pair With Next", "split.pair", "p"),
            MenuItem("New Sync Beat", "split.beat", "b"),
            MenuItem("Swap Sides", "split.swap", "w"),
            MenuItem("Resume Full Width", "split.end", "r"),
            MenuItem("Flatten Beat", "split.flatten", "f"),
            MenuItem("Split Entire Scene", "split.scene", "e"),
            MenuItem("Split Whole Screenplay", "split.script", "h"),
        ),
    ),
    TopMenu(
        title="fInd",
        mnemonic="i",
        items=(
            MenuItem("Find...", "find.open", "f", "Ctrl+F"),
            MenuItem("Find Next", "find.next", "n", "Ctrl+G"),
            MenuItem("Find & Replace...", "find.replace", "r", "Ctrl+H"),
            MenuItem("Go to Top", "find.top", "t", separator_before=True),
            MenuItem("Go to Bottom", "find.bottom", "b"),
        ),
    ),
    TopMenu(
        title="Roles",
        mnemonic="r",
        items=(
            MenuItem("Sync Roles from Script", "roles.sync", "s"),
            MenuItem("View Cast / Roles", "roles.view", "v"),
            MenuItem("Character Dialogue Report", "roles.dialogue_report", "d", separator_before=True),
            MenuItem("Cast DOOD Matrix", "roles.dood_matrix", "m"),
        ),
    ),
    TopMenu(
        title="forMat",
        mnemonic="m",
        items=(
            MenuItem("Toggle Scene Numbers", "format.scene_numbers", "n"),
            MenuItem("Toggle Scene CONT'D", "format.scene_contd", "s"),
            MenuItem("Toggle Char (CONT'D)", "format.char_contd", "c"),
            MenuItem("Toggle DOS Ritual Mode", "format.ritual_toggle", "r", "Ctrl+R", separator_before=True),
            MenuItem("Theme: Mono White", "format.theme_white", "1"),
            MenuItem("Theme: CRT Amber", "format.theme_amber", "2"),
            MenuItem("Theme: CRT Green", "format.theme_green", "3"),
            MenuItem("Cycle CRT Theme", "format.theme_cycle", "t"),
            MenuItem("Toggle Ritual Cap (Soft/Hard)", "format.ritual_cap", "k"),
            MenuItem("New Act Segment", "format.new_segment", "a", separator_before=True),
        ),
    ),
    TopMenu(
        title="Scenes",
        mnemonic="s",
        items=(
            MenuItem("Scene List & Shuffle...", "scenes.list", "l"),
            MenuItem("Move Scene Up", "scenes.move_up", "u", separator_before=True),
            MenuItem("Move Scene Down", "scenes.move_down", "d"),
            MenuItem("Omit Current Scene", "scenes.omit", "o"),
            MenuItem("Lock/Unlock Scene Numbers", "scenes.lock", "k", "Ctrl+L", separator_before=True),
            MenuItem("Lock Pages", "scenes.lock_pages", "p"),
            MenuItem("Unlock Pages", "scenes.unlock_pages", "w"),
        ),
    ),
    TopMenu(
        title="Production",
        mnemonic="p",
        items=(
            MenuItem("Breakdown Sheet Editor...", "production.breakdown", "b"),
            MenuItem("Revision Set Manager...", "production.revisions", "r"),
            MenuItem("Scene Report", "production.scene_report", "s", "Ctrl+P", separator_before=True),
            MenuItem("Location Report", "production.location_report", "l"),
            MenuItem("Revision Report", "production.revision_report", "v"),
            MenuItem("Export Scene Report CSV...", "production.export_csv", "c", separator_before=True),
        ),
    ),
    TopMenu(
        title="Help",
        mnemonic="h",
        items=(
            MenuItem("Keyboard Shortcuts", "help.shortcuts", "k"),
            MenuItem("About Slugline", "help.about", "a"),
        ),
    ),
)

MENU_BAR: List[str] = [m.title for m in MENU_SPEC]


# ---------------------------------------------------------------------------
# Headless Menu Bar & Modal State Machines (testable without a live TTY)
# ---------------------------------------------------------------------------


@dataclass
class MenuBarState:
    menus: Tuple[TopMenu, ...] = MENU_SPEC
    active: bool = False
    dropdown_open: bool = False
    menu_idx: int = 0
    item_idx: int = 0

    def open(self, menu_idx: Optional[int] = None, open_dropdown: bool = False) -> None:
        self.active = True
        self.dropdown_open = open_dropdown
        if menu_idx is not None:
            self.menu_idx = menu_idx % len(self.menus)
        self.item_idx = 0

    def close(self) -> None:
        self.active = False
        self.dropdown_open = False

    def current_menu(self) -> TopMenu:
        return self.menus[self.menu_idx]

    def current_item(self) -> MenuItem:
        items = self.current_menu().items
        return items[self.item_idx % len(items)]

    def handle_key(self, ch: int) -> Optional[str]:
        if not self.active:
            return None
        if ch == curses.KEY_F9:
            self.close()
            return None
        if ch == 27:  # Esc
            if self.dropdown_open:
                self.dropdown_open = False
            else:
                self.close()
            return None
        if ch == curses.KEY_LEFT:
            self.menu_idx = (self.menu_idx - 1) % len(self.menus)
            self.item_idx = 0
            return None
        if ch == curses.KEY_RIGHT:
            self.menu_idx = (self.menu_idx + 1) % len(self.menus)
            self.item_idx = 0
            return None
        if ch == curses.KEY_DOWN:
            if not self.dropdown_open:
                self.dropdown_open = True
                self.item_idx = 0
            else:
                self.item_idx = (self.item_idx + 1) % len(self.current_menu().items)
            return None
        if ch == curses.KEY_UP:
            if not self.dropdown_open:
                self.dropdown_open = True
                self.item_idx = len(self.current_menu().items) - 1
            else:
                self.item_idx = (self.item_idx - 1) % len(self.current_menu().items)
            return None
        if ch in (10, 13, curses.KEY_ENTER):
            if not self.dropdown_open:
                self.dropdown_open = True
                self.item_idx = 0
                return None
            action = self.current_item().action
            self.close()
            return action
        if 32 <= ch <= 126:
            key = chr(ch).lower()
            if not self.dropdown_open:
                for idx, menu in enumerate(self.menus):
                    if menu.mnemonic == key:
                        self.menu_idx = idx
                        self.item_idx = 0
                        self.dropdown_open = True
                        return None
            else:
                for item in self.current_menu().items:
                    if item.hotkey == key:
                        self.close()
                        return item.action
        return None


@dataclass
class TextModalState:
    title: str
    lines: List[str]
    scroll: int = 0

    def handle_key(self, ch: int) -> str:
        if ch in (10, 13, 27, curses.KEY_F9, ord("q"), ord("Q")):
            return "close"
        if ch in (curses.KEY_DOWN, ord("j")):
            if self.scroll + 1 < len(self.lines):
                self.scroll += 1
        elif ch in (curses.KEY_UP, ord("k")):
            self.scroll = max(0, self.scroll - 1)
        elif ch == curses.KEY_NPAGE:
            self.scroll = min(max(0, len(self.lines) - 1), self.scroll + 10)
        elif ch == curses.KEY_PPAGE:
            self.scroll = max(0, self.scroll - 10)
        return "stay"


@dataclass
class SceneEntry:
    block_idx: int
    scene_number: str
    slugline: str
    page_label: str
    eighths: str
    omitted: bool


class SceneListState:
    """Interactive Scene List & Index-Card Shuffle modal state."""

    def __init__(self, ctrl: EditorController) -> None:
        self.ctrl = ctrl
        self.entries: List[SceneEntry] = []
        self.selected: int = 0
        self.refresh()
        # Pre-select the scene containing the current cursor
        cur_b = ctrl.cursor.block
        for i, entry in enumerate(self.entries):
            if entry.block_idx <= cur_b:
                self.selected = i

    def refresh(self) -> None:
        doc = self.ctrl.doc
        layout = self.ctrl.layout
        scene_indices = [i for i, b in enumerate(doc.blocks) if b.type == ElementType.SCENE]
        entries: List[SceneEntry] = []
        for s_pos, b_idx in enumerate(scene_indices):
            b = doc.blocks[b_idx]
            next_b = scene_indices[s_pos + 1] if s_pos + 1 < len(scene_indices) else len(doc.blocks)
            first_row = layout.block_first_row.get(b_idx, 0)
            page_label = layout.rows[first_row].page_label if layout.rows else "1"
            line_count = sum(1 for r in layout.rows if b_idx <= r.block_idx < next_b)
            entries.append(
                SceneEntry(
                    block_idx=b_idx,
                    scene_number=doc.scene_label(b_idx),
                    slugline=b.display_text() or "(UNTITLED SCENE)",
                    page_label=page_label,
                    eighths=format_eighths(line_count),
                    omitted=b.omitted,
                )
            )
        self.entries = entries
        if self.entries:
            self.selected = max(0, min(self.selected, len(self.entries) - 1))
        else:
            self.selected = 0

    def jump_to_selected(self) -> bool:
        if not self.entries:
            return False
        entry = self.entries[self.selected]
        self.ctrl.cursor = Cursor(entry.block_idx, 0)
        self.ctrl.clear_selection()
        self.ctrl.status = f"Jumped to Scene {entry.scene_number}: {entry.slugline[:36]}"
        return True

    def move_selected(self, direction: int) -> bool:
        if not self.entries:
            return False
        entry = self.entries[self.selected]
        self.ctrl.cursor = Cursor(entry.block_idx, 0)
        moved = self.ctrl.move_scene(direction)
        if moved:
            target_sel = self.selected + (-1 if direction < 0 else 1)
            self.refresh()
            self.selected = max(0, min(target_sel, len(self.entries) - 1))
            self.ctrl.status = f"Moved scene {'up' if direction < 0 else 'down'}."
        return moved

    def omit_selected(self) -> bool:
        if not self.entries:
            return False
        entry = self.entries[self.selected]
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="omit-scene")
        ok = self.ctrl.doc.omit_scene(entry.block_idx)
        if ok:
            self.ctrl.relayout()
            self.refresh()
            self.ctrl.status = f"Omitted scene {entry.scene_number}."
        return ok

    def toggle_lock_scenes(self) -> bool:
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="lock-scenes")
        self.ctrl.doc.lock_scenes(not self.ctrl.doc.scenes_locked)
        self.ctrl.relayout()
        self.refresh()
        self.ctrl.status = (
            "Scene numbers locked." if self.ctrl.doc.scenes_locked else "Scene numbers unlocked."
        )
        return self.ctrl.doc.scenes_locked

    def handle_key(self, ch: int) -> str:
        if ch in (27, curses.KEY_F9, ord("q"), ord("Q")):
            return "close"
        if ch in (curses.KEY_UP, ord("k")):
            if self.entries:
                self.selected = max(0, self.selected - 1)
        elif ch in (curses.KEY_DOWN, ord("j")):
            if self.entries:
                self.selected = min(len(self.entries) - 1, self.selected + 1)
        elif ch in (10, 13, curses.KEY_ENTER):
            if self.jump_to_selected():
                return "jumped"
            return "close"
        elif ch in (ord("u"), ord("U"), ord("["), curses.KEY_SR):
            self.move_selected(-1)
        elif ch in (ord("d"), ord("D"), ord("]"), curses.KEY_SF):
            self.move_selected(1)
        elif ch in (ord("o"), ord("O")):
            self.omit_selected()
        elif ch in (ord("l"), ord("L")):
            self.toggle_lock_scenes()
        return "stay"


@dataclass
class BrowserEntry:
    name: str
    path: Path
    is_dir: bool
    size: int = 0


class FileBrowserState:
    """Interactive File Browser for Open, Save As, and Export."""

    def __init__(
        self,
        ctrl: EditorController,
        mode: str = "open",
        start_dir: Optional[Path] = None,
        export_fmt: Optional[str] = None,
    ) -> None:
        self.ctrl = ctrl
        self.mode = mode  # "open", "save_as", "export"
        self.export_fmt = export_fmt
        if start_dir is not None:
            base_dir = Path(start_dir)
        elif ctrl.file_path is not None and ctrl.file_path.parent.exists():
            base_dir = ctrl.file_path.parent
        else:
            base_dir = Path.cwd()
        self.current_dir: Path = base_dir.resolve()
        self.show_all: bool = False
        self.entries: List[BrowserEntry] = []
        self.selected: int = 0
        self.focus: str = "list" if mode == "open" else "filename"
        self.error: str = ""

        stem = ctrl.file_path.stem if ctrl.file_path else "UNTITLED"
        if mode == "save_as":
            self.filename = f"{stem}.mmx"
        elif mode == "export" and export_fmt in EXPORT_FORMATS:
            _, ext = EXPORT_FORMATS[export_fmt]
            self.filename = f"{stem}{ext}"
        else:
            self.filename = ""
        self.refresh()

    @property
    def title(self) -> str:
        if self.mode == "open":
            return f"{APP_NAME} — Open File"
        if self.mode == "save_as":
            return f"{APP_NAME} — Save As (.mmx)"
        if self.mode == "export" and self.export_fmt in EXPORT_FORMATS:
            lbl, _ = EXPORT_FORMATS[self.export_fmt]
            return f"{APP_NAME} — {lbl}"
        return f"{APP_NAME} — File Browser"

    def _matches_filter(self, path: Path) -> bool:
        if self.show_all:
            return True
        suffix = path.suffix.lower()
        if self.mode == "open":
            return suffix in OPEN_EXTENSIONS
        if self.mode == "save_as":
            return suffix == ".mmx"
        if self.mode == "export" and self.export_fmt in EXPORT_FORMATS:
            _, ext = EXPORT_FORMATS[self.export_fmt]
            return suffix == ext.lower()
        return True

    def refresh(self) -> None:
        entries: List[BrowserEntry] = []
        parent = self.current_dir.parent
        if parent != self.current_dir:
            entries.append(BrowserEntry(name="..", path=parent, is_dir=True))
        try:
            children = list(self.current_dir.iterdir())
        except OSError as exc:
            self.error = str(exc)
            self.entries = entries
            self.selected = 0
            return

        dirs: List[BrowserEntry] = []
        files: List[BrowserEntry] = []
        for child in children:
            if child.name.startswith(".") and not self.show_all:
                continue
            try:
                if child.is_dir():
                    dirs.append(BrowserEntry(name=child.name + "/", path=child, is_dir=True))
                elif child.is_file() and self._matches_filter(child):
                    size = child.stat().st_size
                    files.append(BrowserEntry(name=child.name, path=child, is_dir=False, size=size))
            except OSError:
                continue
        dirs.sort(key=lambda e: e.name.lower())
        files.sort(key=lambda e: e.name.lower())
        self.entries = entries + dirs + files
        self.selected = max(0, min(self.selected, max(0, len(self.entries) - 1)))

    def toggle_show_all(self) -> bool:
        self.show_all = not self.show_all
        self.refresh()
        return self.show_all

    def activate_selected(self) -> Optional[str]:
        if not self.entries:
            return None
        entry = self.entries[self.selected]
        if entry.is_dir:
            self.current_dir = entry.path.resolve()
            self.selected = 0
            self.error = ""
            self.refresh()
            return None
        if self.mode == "open":
            try:
                fmt = self.ctrl.open_file(entry.path)
                return f"Opened {entry.path.name} ({fmt})"
            except Exception as exc:
                self.error = str(exc)
                return None
        self.filename = entry.name
        self.focus = "filename"
        return None

    def confirm_filename(self) -> Optional[str]:
        fname = self.filename.strip()
        if not fname:
            self.error = "Filename cannot be empty."
            return None
        target = (self.current_dir / fname).resolve()
        if self.mode == "save_as":
            if not target.suffix:
                target = target.with_suffix(".mmx")
            try:
                msg = self.ctrl.save_native(target)
                return msg
            except Exception as exc:
                self.error = str(exc)
                return None
        if self.mode == "export" and self.export_fmt:
            fmt = self.export_fmt
            if not target.suffix and fmt in EXPORT_FORMATS:
                _, ext = EXPORT_FORMATS[fmt]
                target = target.with_suffix(ext)
            try:
                if fmt == "csv":
                    csv_data = export_scene_report_csv(scene_report(self.ctrl.doc, self.ctrl.layout))
                    msg = atomic_write_bytes(target, csv_data.encode("utf-8"))
                    self.ctrl.status = f"Exported CSV: {target.name}"
                    return msg
                msg, warnings = self.ctrl.export_file(target, fmt)
                if warnings:
                    msg = f"{msg} ({len(warnings)} warning(s))"
                self.ctrl.status = msg
                return msg
            except Exception as exc:
                self.error = str(exc)
                return None
        return None

    def handle_key(self, ch: int) -> str:
        if ch in (27, curses.KEY_F9):
            return "close"
        if ch == 9 and self.mode in ("save_as", "export"):  # Tab toggles focus
            self.focus = "list" if self.focus == "filename" else "filename"
            return "stay"

        if self.focus == "filename":
            if ch in (10, 13, curses.KEY_ENTER):
                res = self.confirm_filename()
                return "done" if res is not None else "stay"
            if ch in (curses.KEY_BACKSPACE, 127, 8):
                self.filename = self.filename[:-1]
            elif ch == curses.KEY_UP:
                self.focus = "list"
            elif 32 <= ch <= 126:
                self.filename += chr(ch)
            return "stay"

        # List focus
        if ch in (curses.KEY_UP, ord("k")):
            if self.entries:
                self.selected = max(0, self.selected - 1)
        elif ch in (curses.KEY_DOWN, ord("j")):
            if self.entries:
                self.selected = min(len(self.entries) - 1, self.selected + 1)
        elif ch in (curses.KEY_BACKSPACE, 127, 8):
            if self.current_dir.parent != self.current_dir:
                self.current_dir = self.current_dir.parent
                self.selected = 0
                self.refresh()
        elif ch in (ord("a"), ord("A")):
            self.toggle_show_all()
        elif ch in (10, 13, curses.KEY_ENTER):
            res = self.activate_selected()
            if res is not None:
                return "done"
        return "stay"


class BreakdownState:
    """Interactive Breakdown Sheet Editor modal state for the current scene."""

    CATEGORIES: Tuple[str, ...] = BreakdownData.CATEGORIES + ("notes",)

    def __init__(self, ctrl: EditorController, scene_block_idx: Optional[int] = None) -> None:
        self.ctrl = ctrl
        if scene_block_idx is None:
            idx = ctrl.cursor.block
            while idx >= 0 and ctrl.doc.blocks[idx].type != ElementType.SCENE:
                idx -= 1
            scene_block_idx = idx if idx >= 0 else None
        self.scene_block_idx: Optional[int] = scene_block_idx
        self.cat_idx: int = 0
        self.editing: bool = False
        self.input_buf: str = ""

    @property
    def scene_title(self) -> str:
        if self.scene_block_idx is None:
            return "(No Scene Selected)"
        b = self.ctrl.doc.blocks[self.scene_block_idx]
        lbl = self.ctrl.doc.scene_label(self.scene_block_idx)
        return f"Scene {lbl}: {b.display_text() or '(UNTITLED)'}"

    def current_category(self) -> str:
        return self.CATEGORIES[self.cat_idx]

    def get_tags(self, category: Optional[str] = None) -> List[str]:
        if self.scene_block_idx is None:
            return []
        cat = category or self.current_category()
        bd = self.ctrl.doc.blocks[self.scene_block_idx].breakdown
        if cat == "notes":
            return [bd.notes] if bd.notes else []
        return list(getattr(bd, cat))

    def add_tags(self, raw_text: str, category: Optional[str] = None) -> int:
        if self.scene_block_idx is None:
            return 0
        cat = category or self.current_category()
        bd = self.ctrl.doc.blocks[self.scene_block_idx].breakdown
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label=f"breakdown-{cat}")
        if cat == "notes":
            bd.notes = raw_text.strip()
            self.ctrl.status = "Updated breakdown notes."
            return 1 if bd.notes else 0
        items = [part.strip() for part in raw_text.split(",") if part.strip()]
        target: List[str] = getattr(bd, cat)
        existing_low = {t.lower() for t in target}
        added = 0
        for item in items:
            if item.lower() not in existing_low:
                target.append(item)
                existing_low.add(item.lower())
                added += 1
        if added:
            self.ctrl.status = f"Added {added} tag(s) to {cat}."
        return added

    def remove_last_tag(self, category: Optional[str] = None) -> Optional[str]:
        if self.scene_block_idx is None:
            return None
        cat = category or self.current_category()
        bd = self.ctrl.doc.blocks[self.scene_block_idx].breakdown
        if cat == "notes":
            if not bd.notes:
                return None
            self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="breakdown-clear-notes")
            old = bd.notes
            bd.notes = ""
            self.ctrl.status = "Cleared breakdown notes."
            return old
        target: List[str] = getattr(bd, cat)
        if not target:
            return None
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label=f"breakdown-del-{cat}")
        removed = target.pop()
        self.ctrl.status = f"Removed '{removed}' from {cat}."
        return removed

    def clear_category(self, category: Optional[str] = None) -> int:
        if self.scene_block_idx is None:
            return 0
        cat = category or self.current_category()
        bd = self.ctrl.doc.blocks[self.scene_block_idx].breakdown
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label=f"breakdown-clear-{cat}")
        if cat == "notes":
            had = 1 if bd.notes else 0
            bd.notes = ""
            return had
        target: List[str] = getattr(bd, cat)
        n = len(target)
        target.clear()
        self.ctrl.status = f"Cleared {cat}."
        return n

    def handle_key(self, ch: int) -> str:
        if self.editing:
            if ch == 27:
                self.editing = False
                self.input_buf = ""
                return "stay"
            if ch in (10, 13, curses.KEY_ENTER):
                self.add_tags(self.input_buf)
                self.editing = False
                self.input_buf = ""
                return "stay"
            if ch in (curses.KEY_BACKSPACE, 127, 8):
                self.input_buf = self.input_buf[:-1]
            elif 32 <= ch <= 126:
                self.input_buf += chr(ch)
            return "stay"

        if ch in (27, curses.KEY_F9, ord("q"), ord("Q")):
            return "close"
        if ch in (curses.KEY_UP, ord("k")):
            self.cat_idx = max(0, self.cat_idx - 1)
        elif ch in (curses.KEY_DOWN, ord("j")):
            self.cat_idx = min(len(self.CATEGORIES) - 1, self.cat_idx + 1)
        elif ch in (10, 13, curses.KEY_ENTER, ord("a"), ord("A")):
            if self.scene_block_idx is not None:
                self.editing = True
                if self.current_category() == "notes":
                    self.input_buf = self.ctrl.doc.blocks[self.scene_block_idx].breakdown.notes
                else:
                    self.input_buf = ""
        elif ch in (ord("d"), ord("D"), curses.KEY_DC, curses.KEY_BACKSPACE, 127, 8):
            self.remove_last_tag()
        elif ch in (ord("c"), ord("C")):
            self.clear_category()
        return "stay"


class RevisionManagerState:
    """Interactive Revision Set Manager modal state."""

    def __init__(self, ctrl: EditorController) -> None:
        self.ctrl = ctrl
        self.selected: int = 0
        for idx, rs in enumerate(ctrl.doc.revision_sets):
            if rs.id == ctrl.doc.active_revision_id:
                self.selected = idx
                break
        self.creating: bool = False
        self.name_buf: str = ""

    def sets(self) -> List[RevisionSet]:
        return self.ctrl.doc.revision_sets

    def switch_to_selected(self) -> Optional[RevisionSet]:
        sets = self.sets()
        if not sets:
            return None
        rev = sets[self.selected]
        self.ctrl.doc.active_revision_id = rev.id
        self.ctrl.relayout()
        self.ctrl.status = f"Active revision set: {rev.name}"
        return rev

    def create_revision_set(self, name: Optional[str] = None, date: Optional[str] = None) -> RevisionSet:
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="new-revision-set")
        rev_date = date if date is not None else datetime.date.today().isoformat()
        rev = self.ctrl.doc.add_revision_set(name=name or None, date=rev_date)
        self.selected = len(self.ctrl.doc.revision_sets) - 1
        self.ctrl.relayout()
        self.ctrl.status = f"Created revision set: {rev.name} ({rev.color})"
        return rev

    def toggle_revision_mode(self) -> bool:
        doc = self.ctrl.doc
        doc.revision_mode = not doc.revision_mode
        if doc.revision_mode and not doc.active_revision_id and doc.revision_sets:
            doc.active_revision_id = doc.revision_sets[self.selected].id
        self.ctrl.relayout()
        self.ctrl.status = "Revision Mode ON" if doc.revision_mode else "Revision Mode OFF"
        return doc.revision_mode

    def clear_marks(self) -> int:
        self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="clear-rev-marks")
        cleared = self.ctrl.doc.clear_revision_marks()
        self.ctrl.relayout()
        self.ctrl.status = f"Cleared {cleared} revision mark(s)."
        return cleared

    def handle_key(self, ch: int) -> str:
        if self.creating:
            if ch == 27:
                self.creating = False
                self.name_buf = ""
                return "stay"
            if ch in (10, 13, curses.KEY_ENTER):
                self.create_revision_set(name=self.name_buf.strip() or None)
                self.creating = False
                self.name_buf = ""
                return "stay"
            if ch in (curses.KEY_BACKSPACE, 127, 8):
                self.name_buf = self.name_buf[:-1]
            elif 32 <= ch <= 126:
                self.name_buf += chr(ch)
            return "stay"

        if ch in (27, curses.KEY_F9, ord("q"), ord("Q")):
            return "close"
        sets = self.sets()
        if ch in (curses.KEY_UP, ord("k")):
            if sets:
                self.selected = max(0, self.selected - 1)
        elif ch in (curses.KEY_DOWN, ord("j")):
            if sets:
                self.selected = min(len(sets) - 1, self.selected + 1)
        elif ch in (10, 13, curses.KEY_ENTER, ord("s"), ord("S")):
            self.switch_to_selected()
        elif ch in (ord("n"), ord("N")):
            self.creating = True
            self.name_buf = ""
        elif ch in (ord("t"), ord("T"), ord(" ")):
            self.toggle_revision_mode()
        elif ch in (ord("c"), ord("C")):
            self.clear_marks()
        return "stay"


class FindReplaceState:
    """Interactive Find & Replace prompt modal state."""

    def __init__(self, ctrl: EditorController, mode: str = "find") -> None:
        self.ctrl = ctrl
        self.mode = mode  # "find" or "replace"
        self.query: str = ctrl.last_search
        self.replacement: str = ""
        self.focus: str = "query"  # "query" or "replacement"
        self.message: str = ""

    def find_next(self) -> bool:
        if not self.query:
            self.message = "Enter text to find."
            return False
        found = self.ctrl.find_next(self.query)
        self.message = self.ctrl.status
        return found

    def replace_current(self) -> bool:
        if not self.query:
            self.message = "Enter text to find."
            return False
        rng = self.ctrl.selection_range()
        if rng:
            a, b = rng
            if a.block == b.block:
                selected_txt = self.ctrl.doc.blocks[a.block].text[a.offset : b.offset]
                if selected_txt.lower() == self.query.lower():
                    self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="replace")
                    blk = self.ctrl.doc.blocks[a.block]
                    blk.delete_range(a.offset, b.offset)
                    blk.insert_str(a.offset, self.replacement)
                    self.ctrl.cursor = Cursor(a.block, a.offset + len(self.replacement))
                    self.ctrl.clear_selection()
                    if self.ctrl.doc.revision_mode and self.ctrl.doc.active_revision_id:
                        blk.revision_id = self.ctrl.doc.active_revision_id
                    self.ctrl.relayout()
                    self.ctrl.find_next(self.query)
                    self.message = f"Replaced '{self.query}' with '{self.replacement}'."
                    self.ctrl.status = self.message
                    return True
        return self.find_next()

    def replace_all(self) -> int:
        if not self.query:
            self.message = "Enter text to find."
            return 0
        q_low = self.query.lower()
        q_len = len(self.query)
        r_len = len(self.replacement)
        total = 0
        checkpointed = False
        for blk in self.ctrl.doc.blocks:
            pos = 0
            while True:
                idx = blk.text.lower().find(q_low, pos)
                if idx == -1:
                    break
                if not checkpointed:
                    self.ctrl.history.checkpoint(self.ctrl.doc, self.ctrl.cursor, label="replace-all")
                    checkpointed = True
                blk.delete_range(idx, idx + q_len)
                blk.insert_str(idx, self.replacement)
                if self.ctrl.doc.revision_mode and self.ctrl.doc.active_revision_id:
                    blk.revision_id = self.ctrl.doc.active_revision_id
                pos = idx + r_len
                total += 1
        if total > 0:
            self.ctrl.clear_selection()
            self.ctrl.relayout()
        self.message = f"Replaced {total} occurrence(s)."
        self.ctrl.status = self.message
        return total

    def handle_key(self, ch: int) -> str:
        if ch in (27, curses.KEY_F9):
            return "close"
        if ch == 9 and self.mode == "replace":  # Tab switches field
            self.focus = "replacement" if self.focus == "query" else "query"
            return "stay"
        if ch == 1 and self.mode == "replace":  # Ctrl+A: Replace All
            self.replace_all()
            return "stay"
        if ch == 6:  # Ctrl+F: Find Next
            self.find_next()
            return "stay"
        if ch in (10, 13, curses.KEY_ENTER):
            if self.mode == "find":
                found = self.find_next()
                return "close" if found else "stay"
            self.replace_current()
            return "stay"
        if ch in (curses.KEY_BACKSPACE, 127, 8):
            if self.focus == "query":
                self.query = self.query[:-1]
            else:
                self.replacement = self.replacement[:-1]
        elif 32 <= ch <= 126:
            if self.focus == "query":
                self.query += chr(ch)
            else:
                self.replacement += chr(ch)
        return "stay"


# ---------------------------------------------------------------------------
# Main Curses TUI Controller
# ---------------------------------------------------------------------------


class MovieMasterTUI:
    """Slugline 5-Zone Curses TUI (class name retained for compatibility)."""

    def __init__(self, ctrl: EditorController) -> None:
        self.ctrl = ctrl
        self.top_row: int = 0
        self.running: bool = True
        self.menu_bar: MenuBarState = MenuBarState()
        self.active_modal: Optional[object] = None

    def run(self) -> None:
        curses.wrapper(self._main)

    def _init_colors(self) -> None:
        curses.start_color()
        curses.use_default_colors()
        # 1: Normal white on black, 2: Inverse black on white, 3: Blue modal,
        # 4: Cyan border/highlight, 5: Amber CRT, 6: Green CRT
        curses.init_pair(1, curses.COLOR_WHITE, curses.COLOR_BLACK)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_WHITE)
        curses.init_pair(3, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(4, curses.COLOR_CYAN, curses.COLOR_BLACK)
        curses.init_pair(5, curses.COLOR_YELLOW, curses.COLOR_BLACK)
        curses.init_pair(6, curses.COLOR_GREEN, curses.COLOR_BLACK)

    def set_theme(self, theme: str) -> str:
        if theme not in CRT_THEMES:
            raise ValueError(f"Unsupported theme: {theme}")
        self.ctrl.doc.meta.ritual_mode.theme = theme
        self.ctrl.status = f"Theme set to {theme}"
        return theme

    def cycle_theme(self) -> str:
        cur = self.ctrl.doc.meta.ritual_mode.theme
        idx = CRT_THEMES.index(cur) if cur in CRT_THEMES else 0
        nxt = CRT_THEMES[(idx + 1) % len(CRT_THEMES)]
        return self.set_theme(nxt)

    def _base_attr(self) -> int:
        theme = self.ctrl.doc.meta.ritual_mode.theme
        if theme == "crt-amber":
            return curses.color_pair(5)
        if theme == "crt-green":
            return curses.color_pair(6)
        return curses.color_pair(1)

    def _main(self, stdscr: "curses._CursesWindow") -> None:
        self._init_colors()
        curses.curs_set(1)
        stdscr.keypad(True)
        stdscr.timeout(100)

        while self.running:
            self._draw(stdscr)
            ch = stdscr.getch()
            if ch == -1:
                continue
            self.handle_key(ch)

    def _safe_add(self, win: "curses._CursesWindow", y: int, x: int, text: str, attr: int = 0) -> None:
        h, w = win.getmaxyx()
        if y < 0 or y >= h or x >= w:
            return
        max_len = w - x - (1 if y == h - 1 else 0)
        if max_len <= 0:
            return
        try:
            win.addnstr(y, x, text, max_len, attr)
        except curses.error:
            pass

    def _menu_x_positions(self) -> List[int]:
        xs: List[int] = []
        x = 1
        for menu in self.menu_bar.menus:
            xs.append(x)
            x += len(menu.title) + 2
        return xs

    # --- Action Dispatcher (headless-safe) ---

    def execute_action(self, action: str) -> None:
        doc = self.ctrl.doc
        if action == "file.new":
            self.ctrl.doc = Document()
            self.ctrl.cursor = Cursor(0, 0)
            self.ctrl.clear_selection()
            self.ctrl.history.clear()
            self.ctrl.file_path = None
            self.ctrl.saved_digest = doc_digest(self.ctrl.doc)
            self.ctrl.relayout()
            self.ctrl.status = "New script created."
        elif action == "file.open":
            self.active_modal = FileBrowserState(self.ctrl, mode="open")
        elif action == "file.save":
            if self.ctrl.file_path is not None:
                try:
                    self.ctrl.save_native(self.ctrl.file_path)
                except Exception as exc:
                    self.ctrl.status = str(exc)
            else:
                self.active_modal = FileBrowserState(self.ctrl, mode="save_as")
        elif action == "file.save_as":
            self.active_modal = FileBrowserState(self.ctrl, mode="save_as")
        elif action.startswith("file.export_"):
            fmt = action.split("file.export_", 1)[1]
            self.active_modal = FileBrowserState(self.ctrl, mode="export", export_fmt=fmt)
        elif action == "file.quit":
            self.running = False

        # Edit
        elif action == "edit.undo":
            self.ctrl.undo()
        elif action == "edit.redo":
            self.ctrl.redo()
        elif action == "edit.select":
            self.ctrl.toggle_f8_select()
        elif action == "edit.delete_selection":
            if self.ctrl.selection_range():
                self.ctrl.history.checkpoint(doc, self.ctrl.cursor, label="delete-sel")
                self.ctrl.delete_selection()
                self.ctrl.relayout()
                self.ctrl.status = "Selection deleted."
            else:
                self.ctrl.status = "No active selection."
        elif action == "edit.overwrite":
            self.ctrl.toggle_f7_overwrite()
        elif action == "edit.bold":
            self.ctrl.toggle_inline_style("bold")
        elif action == "edit.italic":
            self.ctrl.toggle_inline_style("italic")
        elif action == "edit.underline":
            self.ctrl.toggle_inline_style("underline")
        elif action == "edit.page_break":
            self.ctrl.history.checkpoint(doc, self.ctrl.cursor, label="page-break")
            blk = doc.blocks[self.ctrl.cursor.block]
            blk.page_break_before = not blk.page_break_before
            self.ctrl.relayout()
            self.ctrl.status = "Page break inserted." if blk.page_break_before else "Page break removed."

        # Element
        elif action == "element.scene":
            self.ctrl.press_element_key(ElementType.SCENE)
        elif action == "element.action":
            self.ctrl.press_element_key(ElementType.ACTION)
        elif action == "element.character":
            self.ctrl.press_element_key(ElementType.CHARACTER)
        elif action == "element.paren":
            self.ctrl.press_element_key(ElementType.PAREN)
        elif action == "element.dialogue":
            self.ctrl.press_element_key(ElementType.DIALOGUE)
        elif action == "element.transition":
            self.ctrl.press_element_key(ElementType.TRANSITION)
        elif action == "element.shot":
            self.ctrl.press_element_key(ElementType.SHOT)
        elif action == "element.general":
            self.ctrl.press_element_key(ElementType.GENERAL)
        elif action == "element.cycle":
            self.ctrl.press_tab(reverse=False)

        # Column
        elif action.startswith("split."):
            from .split import edit_split
            try:
                edit_split(self.ctrl, action.split(".")[1], self.ctrl.cursor.block)
            except ValueError as exc:
                self.ctrl.status = str(exc)
        elif action in ("column.dual_toggle", "column.dual_split"):
            self.ctrl.toggle_dual_dialogue()

        # Find
        elif action == "find.open":
            self.active_modal = FindReplaceState(self.ctrl, mode="find")
        elif action == "find.next":
            if self.ctrl.last_search:
                self.ctrl.find_next(self.ctrl.last_search)
            else:
                self.active_modal = FindReplaceState(self.ctrl, mode="find")
        elif action == "find.replace":
            self.active_modal = FindReplaceState(self.ctrl, mode="replace")
        elif action == "find.top":
            self.ctrl.move_cursor("doc_home")
        elif action == "find.bottom":
            self.ctrl.move_cursor("doc_end")

        # Roles
        elif action == "roles.sync":
            roles = doc.sync_roles()
            self.ctrl.status = f"Synced {len(roles)} role(s)."
        elif action == "roles.view":
            roles = doc.sync_roles()
            lines = [f"  {i + 1:>2}. {r}" for i, r in enumerate(roles)] or ["  (No character roles yet)"]
            self.active_modal = TextModalState(f"{APP_NAME} — Cast / Roles ({len(roles)})", lines)
        elif action == "roles.dialogue_report":
            rows = character_dialogue_report(doc)
            lines = ["CHARACTER                  SPEECHES   WORDS   SCENES", "-" * 68]
            for r in rows:
                sc = ", ".join(str(x) for x in r["scenes"][:6])
                lines.append(f"{str(r['character'])[:26]:<26} {int(r['speeches']):>8} {int(r['words']):>7}   {sc}")
            if not rows:
                lines.append("  (No dialogue found)")
            self.active_modal = TextModalState(f"{APP_NAME} — Character Dialogue Report", lines)
        elif action == "roles.dood_matrix":
            scenes, matrix = cast_dood_matrix(doc)
            header = "CHARACTER       " + " ".join(f"{s:>3}" for s in scenes[:14])
            lines = [header, "-" * max(40, len(header))]
            for name, flags in matrix:
                lines.append(f"{name[:15]:<15} " + " ".join("  X" if f else "  ." for f in flags[:14]))
            if not matrix:
                lines.append("  (No cast data)")
            self.active_modal = TextModalState(f"{APP_NAME} — Cast Day-Out-of-Days", lines)

        # Format
        elif action == "format.scene_numbers":
            doc.numbering_visible = not doc.numbering_visible
            self.ctrl.relayout()
            self.ctrl.status = "Scene numbers shown." if doc.numbering_visible else "Scene numbers hidden."
        elif action == "format.scene_contd":
            doc.meta.show_scene_contd = not doc.meta.show_scene_contd
            self.ctrl.relayout()
            self.ctrl.status = f"Scene CONT'D {'ON' if doc.meta.show_scene_contd else 'OFF'}."
        elif action == "format.char_contd":
            doc.meta.show_char_contd = not doc.meta.show_char_contd
            self.ctrl.relayout()
            self.ctrl.status = f"Character (CONT'D) {'ON' if doc.meta.show_char_contd else 'OFF'}."
        elif action == "format.ritual_toggle":
            self.ctrl.toggle_ritual_mode()
        elif action == "format.theme_white":
            self.set_theme("mono-white")
        elif action == "format.theme_amber":
            self.set_theme("crt-amber")
        elif action == "format.theme_green":
            self.set_theme("crt-green")
        elif action == "format.theme_cycle":
            self.cycle_theme()
        elif action == "format.ritual_cap":
            rm = doc.meta.ritual_mode
            rm.enforce_cap = "hard" if rm.enforce_cap == "soft" else "soft"
            self.ctrl.status = f"Ritual cap mode: {rm.enforce_cap.upper()} ({rm.segment_page_cap}pp)"
        elif action == "format.new_segment":
            self.ctrl.new_act_segment()

        # Scenes
        elif action == "scenes.list":
            self.active_modal = SceneListState(self.ctrl)
        elif action == "scenes.move_up":
            self.ctrl.move_scene(-1)
        elif action == "scenes.move_down":
            self.ctrl.move_scene(1)
        elif action == "scenes.omit":
            idx = self.ctrl.cursor.block
            while idx >= 0 and doc.blocks[idx].type != ElementType.SCENE:
                idx -= 1
            if idx >= 0:
                self.ctrl.history.checkpoint(doc, self.ctrl.cursor, label="omit-scene")
                lbl = doc.scene_label(idx)
                doc.omit_scene(idx)
                self.ctrl.relayout()
                self.ctrl.status = f"Omitted scene {lbl}."
            else:
                self.ctrl.status = "No scene at cursor."
        elif action == "scenes.lock":
            self.ctrl.history.checkpoint(doc, self.ctrl.cursor, label="lock-scenes")
            doc.lock_scenes(not doc.scenes_locked)
            self.ctrl.relayout()
            self.ctrl.status = "Scene numbers locked." if doc.scenes_locked else "Scene numbers unlocked."
        elif action == "scenes.lock_pages":
            self.ctrl.lock_pages()
        elif action == "scenes.unlock_pages":
            self.ctrl.unlock_pages()

        # Production
        elif action == "production.breakdown":
            self.active_modal = BreakdownState(self.ctrl)
        elif action == "production.revisions":
            self.active_modal = RevisionManagerState(self.ctrl)
        elif action == "production.scene_report":
            rep = format_scene_report_text(scene_report(doc, self.ctrl.layout))
            rev = revision_report(doc, self.ctrl.layout)
            self.active_modal = TextModalState(
                f"{APP_NAME} — Scene Report (Active Rev: {rev['activeSet']})",
                rep.splitlines(),
            )
        elif action == "production.location_report":
            locs = location_report(doc, self.ctrl.layout)
            lines = ["I/E   LOCATION                         8THS    SCENES", "-" * 68]
            for loc in locs:
                sc = ", ".join(str(x) for x in loc["scenes"][:8])
                lines.append(
                    f"{str(loc['int_ext']):<5} {str(loc['location'])[:32]:<32} {str(loc['eighths']):<7} {sc}"
                )
            if not locs:
                lines.append("  (No locations found)")
            self.active_modal = TextModalState(f"{APP_NAME} — Location Report", lines)
        elif action == "production.revision_report":
            rev = revision_report(doc, self.ctrl.layout)
            lines = [
                f"Revision Mode   : {'ON' if doc.revision_mode else 'OFF'}",
                f"Active Set      : {rev['activeSet']} ({rev['activeColor']})",
                f"Date            : {rev['activeDate'] or '(unset)'}",
                f"Revised Pages   : {rev['revisedPageCount']} / {rev['totalPages']}",
                f"Pages List      : {', '.join(rev['revisedPages']) or 'None'}",
            ]
            self.active_modal = TextModalState(f"{APP_NAME} — Revision Report", lines)
        elif action == "production.export_csv":
            self.active_modal = FileBrowserState(self.ctrl, mode="export", export_fmt="csv")

        # Help
        elif action == "help.shortcuts":
            self.active_modal = TextModalState(
                f"{APP_NAME} — Keyboard Shortcuts",
                [
                    "F1 Slug  F2 Action  F3 Char  F4 Paren  F5 Dialog  F6 Trans",
                    "F7 Ins/OT  F8 Select  F9/Esc Top Menu  F10/Ctrl+S Save",
                    "Ctrl+O Open  Ctrl+F Find  Ctrl+H Replace  Ctrl+G Find Next",
                    "Tab: Autocomplete / Cycle Element   Shift+Tab: Prev Element",
                    "Ctrl+D: Toggle Dual Dialogue   Ctrl+Z/Y: Undo/Redo",
                    "Ctrl+R: Toggle DOS Ritual Mode (40pp Act Cap + CRT)",
                    "Ctrl+L: Lock/Unlock Scene Numbers   Ctrl+P: Scene Report",
                    "Ctrl+Q: Quit Slugline",
                ],
            )
        elif action == "help.about":
            self.active_modal = TextModalState(
                f"About {APP_NAME}",
                [
                    f"{APP_NAME} — Modern Screenwriting Engine & DOS-Faithful TUI",
                    "Full 10-menu keyboard-first workflow with Easytype(TM) flow,",
                    "Hollywood scene/page locking, revisions, breakdowns, and",
                    "universal .mmx / .SCR / .PPG / .FDX / Fountain / PDF I/O.",
                    "",
                    "Zero external dependencies (Python 3 stdlib curses).",
                ],
            )

    # --- Unified Key Dispatch (used by both curses loop and headless tests) ---

    def handle_key(self, ch: int) -> None:
        if self.active_modal is not None:
            result = self.active_modal.handle_key(ch)  # type: ignore[attr-defined]
            if result in ("close", "done", "jumped"):
                self.active_modal = None
            return

        if self.menu_bar.active:
            action = self.menu_bar.handle_key(ch)
            if action is not None:
                self.execute_action(action)
            return

        if ch == curses.KEY_F1:
            self.ctrl.press_element_key(ElementType.SCENE)
        elif ch == curses.KEY_F2:
            self.ctrl.press_element_key(ElementType.ACTION)
        elif ch == curses.KEY_F3:
            self.ctrl.press_element_key(ElementType.CHARACTER)
        elif ch == curses.KEY_F4:
            self.ctrl.press_element_key(ElementType.PAREN)
        elif ch == curses.KEY_F5:
            self.ctrl.press_element_key(ElementType.DIALOGUE)
        elif ch == curses.KEY_F6:
            self.ctrl.press_element_key(ElementType.TRANSITION)
        elif ch == curses.KEY_F7:
            self.ctrl.toggle_f7_overwrite()
        elif ch == curses.KEY_F8:
            self.ctrl.toggle_f8_select()
        elif ch in (curses.KEY_F9, 27):
            self.menu_bar.open(open_dropdown=False)
        elif ch in (curses.KEY_F10, 19):  # F10 or Ctrl+S
            self.execute_action("file.save")
        elif ch == 15:  # Ctrl+O
            self.execute_action("file.open")
        elif ch == 6:  # Ctrl+F
            self.execute_action("find.open")
        elif ch == 7:  # Ctrl+G
            self.execute_action("find.next")
        elif ch == 8 and self.ctrl.cursor.offset == 0 and self.ctrl.cursor.block == 0:
            # Keep Backspace on Ctrl+H if editing text; menu/modal handles replace
            self.ctrl.press_backspace(forward=False)
        elif ch == 17:  # Ctrl+Q
            self.running = False
        elif ch == 4:  # Ctrl+D
            self.ctrl.toggle_dual_dialogue()
        elif ch == 18:  # Ctrl+R
            self.ctrl.toggle_ritual_mode()
        elif ch == 12:  # Ctrl+L
            self.execute_action("scenes.lock")
        elif ch == 16:  # Ctrl+P
            self.execute_action("production.scene_report")
        elif ch == 26:  # Ctrl+Z
            self.ctrl.undo()
        elif ch == 25:  # Ctrl+Y
            self.ctrl.redo()
        elif ch == 9:  # Tab
            self.ctrl.press_tab(reverse=False)
        elif ch == curses.KEY_BTAB:
            self.ctrl.press_tab(reverse=True)
        elif ch in (10, 13, curses.KEY_ENTER):
            self.ctrl.press_enter()
        elif ch in (curses.KEY_BACKSPACE, 127, 8):
            self.ctrl.press_backspace(forward=False)
        elif ch == curses.KEY_DC:
            self.ctrl.press_backspace(forward=True)
        elif ch == curses.KEY_LEFT:
            self.ctrl.move_cursor("left")
        elif ch == curses.KEY_RIGHT:
            self.ctrl.move_cursor("right")
        elif ch == curses.KEY_UP:
            self.ctrl.move_cursor("up")
        elif ch == curses.KEY_DOWN:
            self.ctrl.move_cursor("down")
        elif ch == curses.KEY_HOME:
            self.ctrl.move_cursor("home")
        elif ch == curses.KEY_END:
            self.ctrl.move_cursor("end")
        elif ch == curses.KEY_PPAGE:
            self.ctrl.move_cursor("pgup")
        elif ch == curses.KEY_NPAGE:
            self.ctrl.move_cursor("pgdn")
        elif 32 <= ch <= 126:
            self.ctrl.type_char(chr(ch))

    # --- Curses Rendering ---

    def _draw(self, stdscr: "curses._CursesWindow") -> None:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        base = self._base_attr()
        inv = curses.color_pair(2)

        # Zone 1: Top Menu Bar (Row 0) + Double Separator (Row 1)
        menu_xs = self._menu_x_positions()
        for idx, menu in enumerate(self.menu_bar.menus):
            is_sel = self.menu_bar.active and idx == self.menu_bar.menu_idx
            attr = inv | curses.A_BOLD if is_sel else base
            self._safe_add(stdscr, 0, menu_xs[idx], menu.title, attr)
        self._safe_add(stdscr, 1, 0, "=" * max(1, w - 1), base)

        # Zone 2: Script Viewport (Rows 2 .. h-3)
        view_h = max(1, h - 4)
        cur_row = self.ctrl.current_row_index()
        if cur_row < self.top_row:
            self.top_row = cur_row
        elif cur_row >= self.top_row + view_h:
            self.top_row = cur_row - view_h + 1

        left_pad = max(2, (w - 60) // 2) if w >= 72 else 2
        rows = self.ctrl.layout.rows
        for vi in range(view_h):
            ri = self.top_row + vi
            if ri >= len(rows):
                break
            r = rows[ri]
            y = 2 + vi
            if r.scene_label:
                self._safe_add(stdscr, y, max(0, left_pad - 6), f"{r.scene_label:>4}", base | curses.A_BOLD)
                self._safe_add(stdscr, y, left_pad + 62, r.scene_label, base | curses.A_BOLD)
            if r.synthetic_text is not None:
                self._safe_add(stdscr, y, left_pad + r.indent, r.synthetic_text, base | curses.A_DIM)
            elif r.block_idx >= 0:
                blk = self.ctrl.doc.blocks[r.block_idx]
                seg = blk.display_text()[r.start : r.end]
                self._safe_add(stdscr, y, left_pad + r.indent, seg, base)
            if r.right_block_idx >= 0:
                rblk = self.ctrl.doc.blocks[r.right_block_idx]
                rseg = rblk.display_text()[r.right_start : r.right_end]
                self._safe_add(stdscr, y, left_pad + r.right_indent, rseg, base)
            if r.revision_mark:
                self._safe_add(stdscr, y, min(w - 2, left_pad + 67), r.revision_mark, base | curses.A_BOLD)

        # Zone 3: Function Key Strip (Row h-2)
        cur_type = self.ctrl.doc.blocks[self.ctrl.cursor.block].type
        slot_w = max(7, w // 10)
        for i, lbl in enumerate(FKEY_LABELS):
            active = i < 6 and CORE_SIX_ELEMENTS[i] == cur_type
            self._safe_add(stdscr, h - 2, i * slot_w, lbl.ljust(slot_w - 1), base if active else inv)

        # Zone 4: Status Bar (Row h-1)
        fname = self.ctrl.file_path.name if self.ctrl.file_path else "NEW.MMX"
        dirty_s = "*" if self.ctrl.dirty else ""
        pg_lbl = rows[cur_row].page_label if rows else "1"
        sc_str = f"Sc:{self.ctrl.doc.scene_count()}{'L' if self.ctrl.doc.scenes_locked else ''}"
        rm = self.ctrl.doc.meta.ritual_mode
        seg_str = ""
        if rm.enabled:
            st = segment_page_stats(self.ctrl.doc, self.ctrl.layout)
            seg_str = f" RITUAL({st[-1]['pages']}/{rm.segment_page_cap})"
        theme_str = f" [{rm.theme}]" if rm.theme != "mono-white" else ""
        rev = self.ctrl.doc.get_revision(self.ctrl.doc.active_revision_id) if self.ctrl.doc.revision_mode else None
        rev_str = f" Rev:{rev.name}" if rev else ""
        if self.menu_bar.active:
            hint = "MENU: Left/Right/F-E-L-C-I-R-M-S-P-H | Down/Enter: Open | Esc: Close"
        else:
            sug = self.ctrl.autocomplete_suggestion()
            hint = f"Tab:+{sug[:12]}" if sug else self.ctrl.status
        status_line = (
            f"{APP_NAME} | File:{fname}{dirty_s} Pg:{pg_lbl}/{self.ctrl.layout.page_count} "
            f"{sc_str}{seg_str}{theme_str}{rev_str} {'OT' if self.ctrl.overwrite else 'INS'} {hint}"
        )
        self._safe_add(stdscr, h - 1, 0, status_line, base)

        # Overlays
        if self.menu_bar.active and self.menu_bar.dropdown_open:
            self._draw_dropdown(stdscr, menu_xs[self.menu_bar.menu_idx])
        if self.active_modal is not None:
            self._draw_modal(stdscr, self.active_modal)
        elif not self.menu_bar.active and rows:
            cr = rows[cur_row]
            cy = 2 + (cur_row - self.top_row)
            right = cr.right_block_idx == self.ctrl.cursor.block
            indent, start = (cr.right_indent, cr.right_start) if right else (cr.indent, cr.start)
            cx = min(w - 1, left_pad + indent + max(0, self.ctrl.cursor.offset - start))
            try:
                stdscr.move(cy, cx)
            except curses.error:
                pass
        stdscr.refresh()

    def _draw_dropdown(self, stdscr: "curses._CursesWindow", anchor_x: int) -> None:
        h, w = stdscr.getmaxyx()
        menu = self.menu_bar.current_menu()
        modal_attr = curses.color_pair(3)
        sel_attr = curses.color_pair(2) | curses.A_BOLD
        box_w = max(len(it.label) + len(it.shortcut) + 8 for it in menu.items)
        box_w = min(box_w, max(20, w - 2))
        bx = min(anchor_x, max(0, w - box_w - 1))
        by = 1
        self._safe_add(stdscr, by, bx, "+" + "-" * (box_w - 2) + "+", modal_attr)
        y = by + 1
        for idx, item in enumerate(menu.items):
            if item.separator_before and y < h - 2:
                self._safe_add(stdscr, y, bx, "|" + "-" * (box_w - 2) + "|", modal_attr)
                y += 1
            if y >= h - 2:
                break
            inner_w = box_w - 2
            left = f" [{item.hotkey.upper()}] {item.label}"
            right = f"{item.shortcut} " if item.shortcut else ""
            pad = max(1, inner_w - len(left) - len(right))
            line = (left + (" " * pad) + right)[:inner_w]
            attr = sel_attr if idx == self.menu_bar.item_idx else modal_attr
            self._safe_add(stdscr, y, bx, "|", modal_attr)
            self._safe_add(stdscr, y, bx + 1, line, attr)
            self._safe_add(stdscr, y, bx + box_w - 1, "|", modal_attr)
            y += 1
        if y < h - 1:
            self._safe_add(stdscr, y, bx, "+" + "-" * (box_w - 2) + "+", modal_attr)

    def _draw_box(self, stdscr: "curses._CursesWindow", title: str, bh: int, bw: int) -> Tuple[int, int, int, int]:
        h, w = stdscr.getmaxyx()
        bw = min(bw, max(24, w - 4))
        bh = min(bh, max(8, h - 3))
        bx = max(1, (w - bw) // 2)
        by = max(1, (h - bh) // 2)
        modal_attr = curses.color_pair(3)
        for row in range(bh):
            self._safe_add(stdscr, by + row, bx, " " * bw, modal_attr)
        self._safe_add(stdscr, by, bx, "+" + "-" * (bw - 2) + "+", modal_attr)
        self._safe_add(stdscr, by + bh - 1, bx, "+" + "-" * (bw - 2) + "+", modal_attr)
        for row in range(1, bh - 1):
            self._safe_add(stdscr, by + row, bx, "|", modal_attr)
            self._safe_add(stdscr, by + row, bx + bw - 1, "|", modal_attr)
        self._safe_add(stdscr, by, bx + 2, f"[ {title[: bw - 6]} ]", modal_attr | curses.A_BOLD)
        return by, bx, bh, bw

    def _draw_modal(self, stdscr: "curses._CursesWindow", modal: object) -> None:
        modal_attr = curses.color_pair(3)
        sel_attr = curses.color_pair(2) | curses.A_BOLD

        if isinstance(modal, TextModalState):
            by, bx, bh, bw = self._draw_box(stdscr, modal.title, len(modal.lines) + 5, 76)
            visible = modal.lines[modal.scroll : modal.scroll + bh - 4]
            for i, ln in enumerate(visible):
                self._safe_add(stdscr, by + 2 + i, bx + 2, ln[: bw - 4], modal_attr)
            self._safe_add(stdscr, by + bh - 2, bx + 2, "Up/Down: Scroll | Enter/Esc: Close", modal_attr | curses.A_DIM)

        elif isinstance(modal, SceneListState):
            lock_tag = "LOCKED" if self.ctrl.doc.scenes_locked else "UNLOCKED"
            by, bx, bh, bw = self._draw_box(stdscr, f"{APP_NAME} — Scene List & Shuffle [{lock_tag}]", 18, 76)
            list_h = bh - 5
            start = max(0, modal.selected - list_h + 1)
            if not modal.entries:
                self._safe_add(stdscr, by + 2, bx + 2, "(No scenes in script)", modal_attr)
            for i, entry in enumerate(modal.entries[start : start + list_h]):
                idx = start + i
                omit_s = " [OMIT]" if entry.omitted else ""
                row_txt = f" {entry.scene_number:<5} Pg:{entry.page_label:<4} {entry.eighths:<6} {entry.slugline[: bw - 32]}{omit_s}"
                attr = sel_attr if idx == modal.selected else modal_attr
                self._safe_add(stdscr, by + 2 + i, bx + 2, row_txt.ljust(bw - 4)[: bw - 4], attr)
            footer = "Enter:Jump | U/D:Shuffle | O:Omit | L:Lock/Unlock | Esc:Close"
            self._safe_add(stdscr, by + bh - 2, bx + 2, footer[: bw - 4], modal_attr | curses.A_DIM)

        elif isinstance(modal, FileBrowserState):
            by, bx, bh, bw = self._draw_box(stdscr, modal.title, 20, 76)
            self._safe_add(stdscr, by + 1, bx + 2, f"Dir: {str(modal.current_dir)[: bw - 9]}", modal_attr | curses.A_BOLD)
            list_h = bh - 7 if modal.mode in ("save_as", "export") else bh - 5
            start = max(0, modal.selected - list_h + 1)
            for i, entry in enumerate(modal.entries[start : start + list_h]):
                idx = start + i
                tag = "<DIR>" if entry.is_dir else f"{entry.size:>6}B"
                line = f" {entry.name[: bw - 16]:<{bw - 16}} {tag}"
                attr = sel_attr if (modal.focus == "list" and idx == modal.selected) else modal_attr
                self._safe_add(stdscr, by + 2 + i, bx + 2, line[: bw - 4], attr)
            if modal.mode in ("save_as", "export"):
                f_attr = sel_attr if modal.focus == "filename" else modal_attr
                self._safe_add(stdscr, by + bh - 4, bx + 2, f"File: {modal.filename[: bw - 12]}".ljust(bw - 4), f_attr)
            if modal.error:
                self._safe_add(stdscr, by + bh - 3, bx + 2, f"Err: {modal.error[: bw - 10]}", modal_attr | curses.A_BOLD)
            flt = "ALL" if modal.show_all else "FILTERED"
            footer = f"Enter:Open/Save | Tab:Focus | A:Filter({flt}) | Esc:Cancel"
            self._safe_add(stdscr, by + bh - 2, bx + 2, footer[: bw - 4], modal_attr | curses.A_DIM)

        elif isinstance(modal, BreakdownState):
            by, bx, bh, bw = self._draw_box(stdscr, f"{APP_NAME} — Breakdown Sheet ({modal.scene_title})", 20, 76)
            list_h = bh - 6
            start = max(0, modal.cat_idx - list_h + 1)
            for i, cat in enumerate(modal.CATEGORIES[start : start + list_h]):
                idx = start + i
                tags = ", ".join(modal.get_tags(cat)) or "-"
                line = f" {cat.upper():<13}: {tags}"
                attr = sel_attr if idx == modal.cat_idx else modal_attr
                self._safe_add(stdscr, by + 2 + i, bx + 2, line.ljust(bw - 4)[: bw - 4], attr)
            if modal.editing:
                prompt = f"Add to {modal.current_category()}: {modal.input_buf}_"
                self._safe_add(stdscr, by + bh - 3, bx + 2, prompt[: bw - 4], sel_attr)
            footer = "Enter/A:Add Tag(s) | D:Del Last | C:Clear Cat | Esc:Close"
            self._safe_add(stdscr, by + bh - 2, bx + 2, footer[: bw - 4], modal_attr | curses.A_DIM)

        elif isinstance(modal, RevisionManagerState):
            doc = self.ctrl.doc
            mode_s = "ON" if doc.revision_mode else "OFF"
            by, bx, bh, bw = self._draw_box(stdscr, f"{APP_NAME} — Revision Set Manager [Mode: {mode_s}]", 18, 74)
            list_h = bh - 6
            start = max(0, modal.selected - list_h + 1)
            for i, rs in enumerate(modal.sets()[start : start + list_h]):
                idx = start + i
                active_m = "*" if rs.id == doc.active_revision_id else " "
                line = f" {active_m} {rs.name:<18} {rs.color:<10} Mark:{rs.mark or '-':<2} {rs.date}"
                attr = sel_attr if idx == modal.selected else modal_attr
                self._safe_add(stdscr, by + 2 + i, bx + 2, line.ljust(bw - 4)[: bw - 4], attr)
            if modal.creating:
                self._safe_add(stdscr, by + bh - 3, bx + 2, f"New Set Name (blank=auto): {modal.name_buf}_"[: bw - 4], sel_attr)
            footer = "Enter:Switch | N:New Set | T:Toggle Mode | C:Clear Marks | Esc:Close"
            self._safe_add(stdscr, by + bh - 2, bx + 2, footer[: bw - 4], modal_attr | curses.A_DIM)

        elif isinstance(modal, FindReplaceState):
            title = f"{APP_NAME} — Find & Replace" if modal.mode == "replace" else f"{APP_NAME} — Find"
            by, bx, bh, bw = self._draw_box(stdscr, title, 10, 66)
            q_attr = sel_attr if modal.focus == "query" else modal_attr
            self._safe_add(stdscr, by + 2, bx + 2, f"Find   : {modal.query[: bw - 14]}".ljust(bw - 4), q_attr)
            if modal.mode == "replace":
                r_attr = sel_attr if modal.focus == "replacement" else modal_attr
                self._safe_add(stdscr, by + 4, bx + 2, f"Replace: {modal.replacement[: bw - 14]}".ljust(bw - 4), r_attr)
            if modal.message:
                self._safe_add(stdscr, by + bh - 3, bx + 2, modal.message[: bw - 4], modal_attr | curses.A_BOLD)
            footer = "Enter:Find/Replace | Tab:Field | Ctrl+A:Replace All | Esc:Close" if modal.mode == "replace" else "Enter:Find Next | Esc:Close"
            self._safe_add(stdscr, by + bh - 2, bx + 2, footer[: bw - 4], modal_attr | curses.A_DIM)


SluglineTUI = MovieMasterTUI
