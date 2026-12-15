"""Headless EditorController: Easytype™ flow, F1-F10 ergonomics, Dual Dialogue, Ritual Mode & Universal I/O."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from .formats_modern import export_pdf, parse_fdx, parse_fountain, serialize_fdx, serialize_fountain
from .formats_scr import (
    detect_format,
    export_dos_ppg_project,
    load_dos_ppg_project,
    parse_dos_scr,
    parse_win_v5_scr,
    serialize_dos_scr,
    serialize_win_v5_scr,
)
from .model import (
    ActSegment,
    Block,
    Cursor,
    Document,
    ELEMENT_ORDER,
    ElementType,
    UndoHistory,
    new_id,
)
from .pagination import PaginatedLayout, lock_current_pages, paginate, segment_page_stats, unlock_pages
from .storage import atomic_write_bytes, doc_digest, load_bubliska_sen, load_mmx, save_mmx

CORE_SIX_ELEMENTS: List[ElementType] = [
    ElementType.SCENE,
    ElementType.ACTION,
    ElementType.CHARACTER,
    ElementType.PAREN,
    ElementType.DIALOGUE,
    ElementType.TRANSITION,
]


@dataclass
class Selection:
    anchor: Cursor
    active: bool = False


class EditorController:
    """Platform-agnostic headless screenplay editor state machine."""

    def __init__(self, doc: Optional[Document] = None) -> None:
        self.doc: Document = doc or Document()
        self.cursor: Cursor = Cursor(0, 0)
        self.selection: Selection = Selection(Cursor(0, 0), active=False)
        self.overwrite: bool = False
        self.marking: bool = False
        self.history: UndoHistory = UndoHistory()
        self.layout: PaginatedLayout = paginate(self.doc)
        self.file_path: Optional[Path] = None
        self.saved_digest: str = doc_digest(self.doc)
        self.status: str = "F1-F6: Elements | F9/Esc: Menu | F10: Save | Ctrl+Shift+R: Ritual Mode"
        self.last_search: str = ""

    @property
    def dirty(self) -> bool:
        return doc_digest(self.doc) != self.saved_digest

    def relayout(self) -> None:
        self.layout = paginate(self.doc)
        if self.cursor.block >= len(self.doc.blocks):
            self.cursor.block = max(0, len(self.doc.blocks) - 1)
        b_len = len(self.doc.blocks[self.cursor.block].text)
        if self.cursor.offset > b_len:
            self.cursor.offset = b_len

    def _mark_revised(self, block_idx: int) -> None:
        if self.doc.revision_mode and self.doc.active_revision_id:
            self.doc.blocks[block_idx].revision_id = self.doc.active_revision_id

    def _ritual_hard_cap_blocked(self) -> bool:
        rm = self.doc.meta.ritual_mode
        if not rm.enabled or rm.enforce_cap != "hard":
            return False
        stats = segment_page_stats(self.doc, self.layout)
        if not stats:
            return False
        cur_seg = stats[-1]
        if int(cur_seg["pages"]) >= rm.segment_page_cap:
            self.status = f"Ritual Cap ({rm.segment_page_cap} pp) reached! Start a New Act Segment (Alt+N)."
            return True
        return False

    # --- Selection Helpers ---

    def selection_range(self) -> Optional[Tuple[Cursor, Cursor]]:
        if not self.selection.active:
            return None
        a, b = self.selection.anchor, self.cursor
        if (a.block, a.offset) == (b.block, b.offset):
            return None
        return (a, b) if (a.block, a.offset) < (b.block, b.offset) else (b, a)

    def clear_selection(self) -> None:
        self.selection.active = False
        self.marking = False

    def delete_selection(self) -> bool:
        rng = self.selection_range()
        if not rng:
            self.clear_selection()
            return False
        a, b = rng
        if a.block == b.block:
            self.doc.blocks[a.block].delete_range(a.offset, b.offset)
            self._mark_revised(a.block)
        else:
            head = self.doc.blocks[a.block]
            tail = self.doc.blocks[b.block]
            head.delete_range(a.offset, len(head.text))
            tail_rest = tail.text[b.offset :]
            head.insert_str(len(head.text), tail_rest)
            for _ in range(b.block - a.block):
                self.doc.remove_block(a.block + 1)
            self._mark_revised(a.block)
        self.cursor = Cursor(a.block, a.offset)
        self.clear_selection()
        return True

    # --- Autocomplete (Roles & Previous Sluglines) ---

    def autocomplete_suggestion(self) -> Optional[str]:
        blk = self.doc.blocks[self.cursor.block]
        if blk.type not in (ElementType.SCENE, ElementType.CHARACTER):
            return None
        txt = blk.text
        if not txt or self.cursor.offset != len(txt) or self.selection.active:
            return None
        prefix_up = txt.upper()
        # 1. Search backward through existing blocks of same type
        for i in range(self.cursor.block - 1, -1, -1):
            other = self.doc.blocks[i]
            if other.type == blk.type and len(other.text) > len(txt):
                if other.text.upper().startswith(prefix_up):
                    return other.text[len(txt) :]
        # 2. For CHARACTER, also check Roles registry
        if blk.type == ElementType.CHARACTER:
            for role in self.doc.roles:
                if len(role) > len(txt) and role.upper().startswith(prefix_up):
                    return role[len(txt) :]
        return None

    # --- Core Editing Actions ---

    def type_char(self, ch: str) -> bool:
        if not ch or len(ch) != 1:
            return False
        if self._ritual_hard_cap_blocked():
            return False
        self.history.checkpoint(self.doc, self.cursor, label="typing", typing=True)
        if self.selection.active:
            self.delete_selection()
        blk = self.doc.blocks[self.cursor.block]
        if self.overwrite and self.cursor.offset < len(blk.text):
            blk.delete_range(self.cursor.offset, self.cursor.offset + 1)
        blk.insert_str(self.cursor.offset, ch)
        self.cursor.offset += 1
        self._mark_revised(self.cursor.block)
        self.relayout()
        return True

    def press_backspace(self, forward: bool = False) -> bool:
        self.history.checkpoint(self.doc, self.cursor, label="delete")
        if self.selection_range():
            self.delete_selection()
            self.relayout()
            return True
        blk = self.doc.blocks[self.cursor.block]
        if forward:
            if self.cursor.offset < len(blk.text):
                blk.delete_range(self.cursor.offset, self.cursor.offset + 1)
                self._mark_revised(self.cursor.block)
            elif self.cursor.block + 1 < len(self.doc.blocks):
                nxt = self.doc.blocks[self.cursor.block + 1]
                blk.insert_str(len(blk.text), nxt.text)
                self.doc.remove_block(self.cursor.block + 1)
                self._mark_revised(self.cursor.block)
            else:
                return False
        else:
            if self.cursor.offset > 0:
                blk.delete_range(self.cursor.offset - 1, self.cursor.offset)
                self.cursor.offset -= 1
                self._mark_revised(self.cursor.block)
            elif self.cursor.block > 0:
                prev = self.doc.blocks[self.cursor.block - 1]
                join_off = len(prev.text)
                prev.insert_str(join_off, blk.text)
                self.doc.remove_block(self.cursor.block)
                self.cursor = Cursor(self.cursor.block - 1, join_off)
                self._mark_revised(self.cursor.block)
            else:
                return False
        self.relayout()
        return True

    def press_enter(self) -> bool:
        """Easytype™ Hollywood flow: SCENE->ACTION, CHAR->DIALOGUE, PAREN->DIALOGUE, DIALOGUE->ACTION, TRANS->SCENE."""
        if self._ritual_hard_cap_blocked():
            return False
        self.history.checkpoint(self.doc, self.cursor, label="enter")
        if self.selection_range():
            self.delete_selection()
        blk = self.doc.blocks[self.cursor.block]
        if not blk.text and blk.type != ElementType.ACTION:
            blk.type = ElementType.ACTION
            self.status = "Action"
            self.relayout()
            return True
        tail = blk.text[self.cursor.offset :]
        blk.delete_range(self.cursor.offset, len(blk.text))
        flow = {
            ElementType.SCENE: ElementType.ACTION,
            ElementType.CHARACTER: ElementType.DIALOGUE,
            ElementType.PAREN: ElementType.DIALOGUE,
            ElementType.DIALOGUE: ElementType.ACTION,
            ElementType.TRANSITION: ElementType.SCENE,
            ElementType.ACTION: ElementType.ACTION,
            ElementType.SHOT: ElementType.ACTION,
            ElementType.GENERAL: ElementType.ACTION,
        }
        next_type = flow.get(blk.type, ElementType.ACTION)
        if blk.split_group and next_type == ElementType.SCENE:
            next_type = ElementType.ACTION
        self.doc.insert_block(self.cursor.block + 1, next_type, tail)
        self.cursor = Cursor(self.cursor.block + 1, 0)
        self.doc.sync_roles()
        self.relayout()
        return True

    def press_element_key(self, etype: ElementType, convert_only: bool = False) -> bool:
        """DOS Movie Master F1-F6: convert empty block in-place, else split/add new element."""
        if etype == ElementType.SCENE and self.doc.blocks[self.cursor.block].split_group:
            self.status = "End split screen before adding a full-width scene."
            return False
        self.history.checkpoint(self.doc, self.cursor, label=f"element-{etype.value}")
        self.clear_selection()
        blk = self.doc.blocks[self.cursor.block]
        if convert_only or not blk.text:
            blk.type = etype
            if etype == ElementType.SCENE and self.doc.scenes_locked and blk.scene_id == 0:
                self.doc.assign_locked_scene_id(self.cursor.block)
            if etype == ElementType.PAREN and not blk.text:
                blk.text = "()"
                self.cursor.offset = 1
            self._mark_revised(self.cursor.block)
        else:
            if self._ritual_hard_cap_blocked():
                return False
            tail = blk.text[self.cursor.offset :]
            blk.delete_range(self.cursor.offset, len(blk.text))
            new_blk = self.doc.insert_block(self.cursor.block + 1, etype, tail)
            self.cursor = Cursor(self.cursor.block + 1, 0)
            if etype == ElementType.PAREN and not new_blk.text:
                new_blk.text = "()"
                self.cursor.offset = 1
        self.status = etype.value.capitalize()
        self.relayout()
        return True

    def press_tab(self, reverse: bool = False) -> bool:
        if not reverse:
            sug = self.autocomplete_suggestion()
            if sug:
                self.history.checkpoint(self.doc, self.cursor, label="autocomplete")
                blk = self.doc.blocks[self.cursor.block]
                blk.insert_str(self.cursor.offset, sug)
                self.cursor.offset += len(sug)
                self._mark_revised(self.cursor.block)
                self.relayout()
                return True
        self.history.checkpoint(self.doc, self.cursor, label="cycle-type")
        blk = self.doc.blocks[self.cursor.block]
        cycle = CORE_SIX_ELEMENTS[1:] if blk.split_group else CORE_SIX_ELEMENTS
        idx = cycle.index(blk.type) if blk.type in cycle else 0
        nxt = cycle[(idx + (-1 if reverse else 1)) % len(cycle)]
        blk.type = nxt
        if nxt == ElementType.SCENE and self.doc.scenes_locked and blk.scene_id == 0:
            self.doc.assign_locked_scene_id(self.cursor.block)
        self.status = nxt.value.capitalize()
        self.relayout()
        return True

    def toggle_f7_overwrite(self) -> None:
        self.overwrite = not self.overwrite
        self.status = "Overwrite mode (OT)" if self.overwrite else "Insert mode (INS)"

    def toggle_f8_select(self) -> None:
        self.marking = not self.marking
        self.selection.active = self.marking
        if self.marking:
            self.selection.anchor = Cursor(self.cursor.block, self.cursor.offset)
            self.status = "Selecting..."
        else:
            self.status = "Selection cleared"

    def toggle_inline_style(self, attr: str) -> bool:
        rng = self.selection_range()
        if not rng:
            return False
        a, b = rng
        if a.block != b.block:
            return False
        self.history.checkpoint(self.doc, self.cursor, label=f"style-{attr}")
        self.doc.blocks[a.block].toggle_style(a.offset, b.offset, attr)
        self._mark_revised(a.block)
        self.relayout()
        return True

    def toggle_dual_dialogue(self) -> bool:
        """Pair current CHARACTER..DIALOGUE block with preceding CHARACTER..DIALOGUE block."""
        cur = self.cursor.block
        # Walk back to start of current speech (CHARACTER)
        r_start = cur
        while r_start > 0 and self.doc.blocks[r_start].type in (ElementType.DIALOGUE, ElementType.PAREN):
            r_start -= 1
        if self.doc.blocks[r_start].type != ElementType.CHARACTER:
            self.status = "Place cursor inside a Character/Dialogue speech to toggle Dual Dialogue."
            return False

        # If already in a dual group, ungroup it
        if self.doc.blocks[r_start].dual_group:
            gid = self.doc.blocks[r_start].dual_group
            self.history.checkpoint(self.doc, self.cursor, label="ungroup-dual")
            for b in self.doc.blocks:
                if b.dual_group == gid:
                    b.dual_group = None
                    b.dual_side = None
            self.status = "Dual Dialogue split back to single column."
            self.relayout()
            return True

        # Find end of right speech
        r_end = r_start + 1
        while r_end < len(self.doc.blocks) and self.doc.blocks[r_end].type in (ElementType.PAREN, ElementType.DIALOGUE):
            r_end += 1

        # Find preceding speech (left)
        l_end = r_start
        l_start = l_end - 1
        while l_start >= 0 and self.doc.blocks[l_start].type in (ElementType.DIALOGUE, ElementType.PAREN):
            l_start -= 1
        if l_start < 0 or self.doc.blocks[l_start].type != ElementType.CHARACTER:
            self.status = "Dual Dialogue requires two consecutive Character/Dialogue speeches."
            return False

        if any(b.split_group for b in self.doc.blocks[l_start:r_end]):
            self.status = "Flatten split screen before pairing speeches."
            return False
        self.history.checkpoint(self.doc, self.cursor, label="dual-dialogue")
        gid = new_id("dual")
        for i in range(l_start, l_end):
            self.doc.blocks[i].dual_group = gid
            self.doc.blocks[i].dual_side = "left"
        for i in range(r_start, r_end):
            self.doc.blocks[i].dual_group = gid
            self.doc.blocks[i].dual_side = "right"
        self.status = "Dual Dialogue paired."
        self.relayout()
        return True

    # --- Navigation ---

    def move_cursor(self, direction: str, extend_selection: bool = False) -> None:
        before = Cursor(self.cursor.block, self.cursor.offset)
        blk = self.doc.blocks[self.cursor.block]
        if direction == "left":
            if self.cursor.offset > 0:
                self.cursor.offset -= 1
            elif self.cursor.block > 0:
                self.cursor.block -= 1
                self.cursor.offset = len(self.doc.blocks[self.cursor.block].text)
        elif direction == "right":
            if self.cursor.offset < len(blk.text):
                self.cursor.offset += 1
            elif self.cursor.block + 1 < len(self.doc.blocks):
                self.cursor.block += 1
                self.cursor.offset = 0
        elif direction == "home":
            self.cursor.offset = 0
        elif direction == "end":
            self.cursor.offset = len(blk.text)
        elif direction == "doc_home":
            self.cursor = Cursor(0, 0)
        elif direction == "doc_end":
            last = len(self.doc.blocks) - 1
            self.cursor = Cursor(last, len(self.doc.blocks[last].text))
        elif direction in ("up", "down", "pgup", "pgdn"):
            delta = -1 if direction == "up" else 1 if direction == "down" else -20 if direction == "pgup" else 20
            cur_row = self.current_row_index()
            target = max(0, min(len(self.layout.rows) - 1, cur_row + delta))
            step = 1 if delta > 0 else -1
            right = (blk.split_side or blk.dual_side) == "right"
            while 0 <= target < len(self.layout.rows):
                r = self.layout.rows[target]
                if r.right_block_idx >= 0 and (right or r.block_idx < 0):
                    self.cursor = Cursor(r.right_block_idx, min(r.right_end, max(r.right_start, self.cursor.offset)))
                    break
                if r.block_idx >= 0:
                    self.cursor = Cursor(r.block_idx, min(r.end, max(r.start, self.cursor.offset)))
                    break
                target += step

        if extend_selection or self.marking:
            if not self.selection.active:
                self.selection.anchor = before
            self.selection.active = True
        else:
            self.selection.active = False

    def current_row_index(self) -> int:
        found = 0
        for idx, r in enumerate(self.layout.rows):
            if r.right_block_idx == self.cursor.block and self.cursor.offset >= r.right_start:
                found = idx
                if self.cursor.offset <= r.right_end:
                    break
            if r.block_idx == self.cursor.block and self.cursor.offset >= r.start:
                found = idx
                if self.cursor.offset <= r.end:
                    break
        return found

    # --- Undo / Redo ---

    def undo(self) -> bool:
        res = self.history.undo(self.doc, self.cursor)
        if not res:
            return False
        self.doc, self.cursor = res
        self.clear_selection()
        self.relayout()
        self.status = "Undone."
        return True

    def redo(self) -> bool:
        res = self.history.redo(self.doc, self.cursor)
        if not res:
            return False
        self.doc, self.cursor = res
        self.clear_selection()
        self.relayout()
        self.status = "Redone."
        return True

    # --- Scene Operations & Production Controls ---

    def move_scene(self, direction: int) -> bool:
        start = self.cursor.block
        while start >= 0 and self.doc.blocks[start].type != ElementType.SCENE:
            start -= 1
        if start < 0:
            return False
        end = self.doc.scene_end(start)
        chunk = self.doc.blocks[start:end]
        if direction < 0:
            prev = start - 1
            while prev >= 0 and self.doc.blocks[prev].type != ElementType.SCENE:
                prev -= 1
            if prev < 0:
                return False
            self.history.checkpoint(self.doc, self.cursor, label="move-scene-up")
            del self.doc.blocks[start:end]
            self.doc.blocks[prev:prev] = chunk
            self.cursor = Cursor(prev, 0)
        else:
            if end >= len(self.doc.blocks):
                return False
            nxt_end = self.doc.scene_end(end)
            self.history.checkpoint(self.doc, self.cursor, label="move-scene-down")
            del self.doc.blocks[start:end]
            insert_at = nxt_end - len(chunk)
            self.doc.blocks[insert_at:insert_at] = chunk
            self.cursor = Cursor(insert_at, 0)
        self.relayout()
        return True

    def toggle_ritual_mode(self, enforce_cap: Optional[str] = None, page_cap: Optional[int] = None) -> None:
        rm = self.doc.meta.ritual_mode
        rm.enabled = not rm.enabled
        if enforce_cap is not None:
            rm.enforce_cap = enforce_cap
        if page_cap is not None:
            rm.segment_page_cap = page_cap
        if rm.enabled and not self.doc.segments and self.doc.blocks:
            self.doc.segments.append(ActSegment(id="seg-1", title="ACT I", start_block_id=self.doc.blocks[0].id))
        self.status = (
            f"DOS Ritual Mode ON ({rm.segment_page_cap}pp {rm.enforce_cap} cap)"
            if rm.enabled
            else "DOS Ritual Mode OFF"
        )

    def new_act_segment(self, title: Optional[str] = None) -> ActSegment:
        self.history.checkpoint(self.doc, self.cursor, label="new-segment")
        idx = len(self.doc.segments) + 1
        blk = self.doc.insert_block(len(self.doc.blocks), ElementType.SCENE, "")
        blk.page_break_before = True
        seg = ActSegment(id=f"seg-{idx}", title=title or f"ACT {idx}", start_block_id=blk.id)
        self.doc.segments.append(seg)
        self.cursor = Cursor(len(self.doc.blocks) - 1, 0)
        self.relayout()
        self.status = f"Started {seg.title} (Segment {idx}/16)"
        return seg

    def lock_pages(self) -> None:
        self.history.checkpoint(self.doc, self.cursor, label="lock-pages")
        lock_current_pages(self.doc, self.layout)
        self.relayout()
        self.status = "Pages locked (A/B page overflow active)."

    def unlock_pages(self) -> None:
        self.history.checkpoint(self.doc, self.cursor, label="unlock-pages")
        unlock_pages(self.doc)
        self.relayout()
        self.status = "Pages unlocked."

    # --- Find & Replace ---

    def find_next(self, query: str) -> bool:
        if not query:
            return False
        self.last_search = query
        q_low = query.lower()
        n = len(self.doc.blocks)
        for pass_i in range(2):
            start_b = self.cursor.block if pass_i == 0 else 0
            end_b = n if pass_i == 0 else self.cursor.block + 1
            for bi in range(start_b, end_b):
                txt = self.doc.blocks[bi].text
                start_o = self.cursor.offset if (pass_i == 0 and bi == self.cursor.block) else 0
                pos = txt.lower().find(q_low, start_o)
                if pos != -1:
                    self.selection.anchor = Cursor(bi, pos)
                    self.cursor = Cursor(bi, pos + len(query))
                    self.selection.active = True
                    self.status = f"Found '{query}'"
                    return True
        self.status = f"Not found: '{query}'"
        return False

    # --- Universal Open / Save / Export ---

    def open_file(self, path: Path) -> str:
        if path.suffix.upper() == ".PPG":
            doc = load_dos_ppg_project(path)
            fmt = "scr-dos-ppg"
        else:
            raw = path.read_bytes()
            fmt = detect_format(raw)
            if fmt in ("scr-dos-v3", "scr-dos-v4"):
                doc = parse_dos_scr(raw)
            elif fmt == "scr-win-v5":
                doc = parse_win_v5_scr(raw)
            elif fmt == "scr-scriptware":
                raise ValueError("Scriptware .SCR file detected (not a Movie Master file).")
            elif fmt == "bubliska-sen":
                doc = load_bubliska_sen(path)
            elif fmt == "fdx":
                doc = parse_fdx(raw.decode("utf-8"))
            elif fmt == "mmx":
                doc = load_mmx(path)
            else:
                doc = parse_fountain(raw.decode("utf-8"))

        self.doc = doc
        self.cursor = Cursor(0, 0)
        self.clear_selection()
        self.history.clear()
        self.file_path = path if fmt == "mmx" else None
        self.saved_digest = doc_digest(self.doc)
        self.relayout()
        self.status = f"Opened {path.name} ({fmt})"
        return fmt

    def save_native(self, path: Optional[Path] = None) -> str:
        target = path or self.file_path
        if target is None:
            raise ValueError("No target path specified.")
        msg = save_mmx(self.doc, target)
        self.file_path = target
        self.saved_digest = doc_digest(self.doc)
        self.status = msg
        return msg

    def export_file(
        self,
        path: Path,
        fmt: str,
        *,
        revised_only: bool = False,
        tint_revised_pages: bool = False,
    ) -> Tuple[str, List[str]]:
        fmt = fmt.lower()
        warnings: List[str] = []
        if fmt == "mmx":
            return save_mmx(self.doc, path), warnings
        from .split import linear_copy
        linear = self.doc if fmt == "pdf" else linear_copy(self.doc)
        if linear is not self.doc:
            warnings.append("Split screen exported as labelled sequential blocks. Keep MMX for editing.")
        if fmt == "fountain":
            data = serialize_fountain(linear).encode("utf-8")
            return atomic_write_bytes(path, data), warnings
        if fmt == "fdx":
            data = serialize_fdx(linear).encode("utf-8")
            return atomic_write_bytes(path, data), warnings
        if fmt == "pdf":
            pages = export_pdf(
                self.doc,
                path,
                revised_only=revised_only,
                tint_revised_pages=tint_revised_pages,
                layout=self.layout,
            )
            return f"Exported {pages} PDF page(s).", warnings
        if fmt in ("scr3", "scr4"):
            ver = "4.04" if fmt == "scr4" else "3.09"
            data, extra = serialize_dos_scr(linear, version=ver)
            return atomic_write_bytes(path, data), warnings + extra
        if fmt == "ppg":
            ppg, scrs, extra = export_dos_ppg_project(
                linear,
                path.parent,
                base_name=path.stem,
                max_pages_per_segment=self.doc.meta.ritual_mode.segment_page_cap,
            )
            return f"Exported {len(scrs)} DOS .SCR segment(s) + {ppg.name}.", warnings + extra
        if fmt == "scr5":
            data, extra = serialize_win_v5_scr(linear)
            return atomic_write_bytes(path, data), warnings + extra
        raise ValueError(f"Unknown export format: {fmt}")
