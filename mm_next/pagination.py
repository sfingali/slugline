"""Hollywood Pagination Engine: 54-line layout, (MORE)/(CONT'D), Dual Dialogue & Locked A/B Pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .model import Block, Document, ElementType, LockedPageAnchor

LINES_PER_PAGE = 54
ACTION_WIDTH = 60


@dataclass(frozen=True)
class ElementGeometry:
    indent: int
    width: int
    blank_before: int
    right_align: bool = False


FILM_GEOMETRY: Dict[ElementType, ElementGeometry] = {
    ElementType.SCENE: ElementGeometry(indent=0, width=60, blank_before=1),
    ElementType.ACTION: ElementGeometry(indent=0, width=60, blank_before=1),
    ElementType.CHARACTER: ElementGeometry(indent=22, width=38, blank_before=1),
    ElementType.PAREN: ElementGeometry(indent=16, width=25, blank_before=0),
    ElementType.DIALOGUE: ElementGeometry(indent=10, width=35, blank_before=0),
    ElementType.TRANSITION: ElementGeometry(indent=0, width=16, blank_before=1, right_align=True),
    ElementType.SHOT: ElementGeometry(indent=0, width=60, blank_before=1),
    ElementType.GENERAL: ElementGeometry(indent=0, width=60, blank_before=1),
}

DUAL_LEFT_GEOM: Dict[ElementType, ElementGeometry] = {
    ElementType.CHARACTER: ElementGeometry(indent=8, width=20, blank_before=1),
    ElementType.PAREN: ElementGeometry(indent=4, width=22, blank_before=0),
    ElementType.DIALOGUE: ElementGeometry(indent=0, width=28, blank_before=0),
}

DUAL_RIGHT_GEOM: Dict[ElementType, ElementGeometry] = {
    ElementType.CHARACTER: ElementGeometry(indent=40, width=20, blank_before=1),
    ElementType.PAREN: ElementGeometry(indent=36, width=22, blank_before=0),
    ElementType.DIALOGUE: ElementGeometry(indent=32, width=28, blank_before=0),
}


@dataclass
class LayoutRow:
    block_idx: int           # -1 for blank/synthetic rows
    start: int               # character offset in block text
    end: int
    indent: int
    page_label: str          # "1", "14", "14A", etc.
    page_index: int          # 0-based sequential page index
    line: int                # 0..53 within page
    synthetic_text: Optional[str] = None
    scene_label: str = ""
    revision_mark: str = ""
    revision_color: Optional[str] = None
    # Optional right-column overlay for Dual Dialogue on the same line
    right_block_idx: int = -1
    right_start: int = 0
    right_end: int = 0
    right_indent: int = 0
    right_text: Optional[str] = None


@dataclass
class PageInfo:
    index: int
    label: str
    start_row: int
    end_row: int
    revision_color: Optional[str] = None
    revision_name: str = ""
    revision_date: str = ""
    has_revisions: bool = False


@dataclass
class PaginatedLayout:
    rows: List[LayoutRow] = field(default_factory=list)
    pages: List[PageInfo] = field(default_factory=list)
    block_first_row: Dict[int, int] = field(default_factory=dict)

    @property
    def page_count(self) -> int:
        return len(self.pages)


def wrap_text(text: str, width: int) -> List[Tuple[int, int]]:
    """Word-wrap text into (start, end) slices of length <= width."""
    n = len(text)
    if n == 0:
        return [(0, 0)]
    slices: List[Tuple[int, int]] = []
    pos = 0
    while pos < n:
        end = min(pos + width, n)
        nxt = end
        if end < n:
            k = end
            while k > pos and text[k] != " ":
                k -= 1
            if k > pos:
                end = k
                nxt = k + 1
        slices.append((pos, end))
        pos = nxt
    return slices


def _ab_suffix(overflow_idx: int) -> str:
    """1 -> 'A', 2 -> 'B', 27 -> 'AA'."""
    if overflow_idx <= 0:
        return ""
    s = overflow_idx
    chars: List[str] = []
    while s > 0:
        s -= 1
        chars.append(chr(ord("A") + (s % 26)))
        s //= 26
    return "".join(reversed(chars))


def _format_page_label(base: int, overflow: int) -> str:
    return f"{base}{_ab_suffix(overflow)}"


def lock_current_pages(doc: Document, layout: Optional[PaginatedLayout] = None) -> None:
    """Snapshot current page boundaries into doc.locked_pages (enabling A/B pages)."""
    if layout is None:
        layout = paginate(doc)
    anchors: List[LockedPageAnchor] = []
    for p in layout.pages:
        first_bid = ""
        for r_idx in range(p.start_row, p.end_row):
            row = layout.rows[r_idx]
            bi = row.block_idx if row.block_idx >= 0 else row.right_block_idx
            if bi >= 0:
                first_bid = doc.blocks[bi].id
                break
        if first_bid:
            anchors.append(LockedPageAnchor(page_number=p.index + 1, start_block_id=first_bid))
    doc.locked_pages = anchors
    doc.pages_locked = True


def unlock_pages(doc: Document) -> None:
    doc.pages_locked = False
    doc.locked_pages.clear()


def paginate(doc: Document, lines_per_page: int = LINES_PER_PAGE) -> PaginatedLayout:
    """Paginate document with Hollywood rules: widow/orphan, (MORE)/(CONT'D), Dual Dialogue, A/B pages."""
    layout = PaginatedLayout()
    rows = layout.rows

    # Map locked page anchor block_id -> locked base page number
    anchor_map: Dict[str, int] = {}
    if doc.pages_locked and doc.locked_pages:
        for lp in doc.locked_pages:
            if not lp.omitted:
                anchor_map.setdefault(lp.start_block_id, lp.page_number)

    page_base = 1
    page_overflow = 0
    page_index = 0
    line = 0
    current_page_start = 0

    def cur_label() -> str:
        return _format_page_label(page_base, page_overflow)

    def flush_page(next_base: Optional[int] = None) -> None:
        nonlocal page_base, page_overflow, page_index, line, current_page_start
        # Record completed page metadata
        rev_color: Optional[str] = None
        rev_name = ""
        rev_date = ""
        has_rev = False
        for r in rows[current_page_start:]:
            if r.revision_mark:
                has_rev = True
                if r.revision_color:
                    rev_color = r.revision_color
        if has_rev and doc.active_revision_id:
            rs = doc.get_revision(doc.active_revision_id)
            if rs:
                rev_name = rs.name
                rev_date = rs.date
                rev_color = rs.color
        layout.pages.append(
            PageInfo(
                index=page_index,
                label=cur_label(),
                start_row=current_page_start,
                end_row=len(rows),
                revision_color=rev_color,
                revision_name=rev_name,
                revision_date=rev_date,
                has_revisions=has_rev,
            )
        )
        page_index += 1
        if next_base is not None:
            page_base = next_base
            page_overflow = 0
        elif doc.pages_locked:
            page_overflow += 1
        else:
            page_base += 1
            page_overflow = 0
        line = 0
        current_page_start = len(rows)

    def add_row(
        block_idx: int,
        start: int,
        end: int,
        indent: int,
        synthetic_text: Optional[str] = None,
        scene_label: str = "",
        rev_mark: str = "",
        rev_color: Optional[str] = None,
        right_block_idx: int = -1,
        right_start: int = 0,
        right_end: int = 0,
        right_indent: int = 0,
        right_text: Optional[str] = None,
    ) -> None:
        nonlocal line
        if line >= lines_per_page:
            flush_page()
        if block_idx >= 0 and block_idx not in layout.block_first_row:
            layout.block_first_row[block_idx] = len(rows)
        if right_block_idx >= 0 and right_block_idx not in layout.block_first_row:
            layout.block_first_row[right_block_idx] = len(rows)
        rows.append(
            LayoutRow(
                block_idx=block_idx,
                start=start,
                end=end,
                indent=indent,
                page_label=cur_label(),
                page_index=page_index,
                line=line,
                synthetic_text=synthetic_text,
                scene_label=scene_label,
                revision_mark=rev_mark,
                revision_color=rev_color,
                right_block_idx=right_block_idx,
                right_start=right_start,
                right_end=right_end,
                right_indent=right_indent,
                right_text=right_text,
            )
        )
        line += 1

    def block_rev(b: Block) -> Tuple[str, Optional[str]]:
        if not b.revision_id:
            return "", None
        rs = doc.get_revision(b.revision_id)
        if not rs:
            return "*", None
        return rs.mark, rs.color

    last_speaker_in_scene: Optional[str] = None
    saw_action_since_speaker = False
    active_character_name: Optional[str] = None

    i = 0
    n = len(doc.blocks)
    while i < n:
        b = doc.blocks[i]

        # Locked page anchor or explicit hard page break
        if i > 0 and b.id in anchor_map and anchor_map[b.id] > page_base:
            if line > 0:
                flush_page(next_base=anchor_map[b.id])
            else:
                page_base = anchor_map[b.id]
                page_overflow = 0
        elif i > 0 and b.page_break_before and line > 0:
            flush_page()

        # Track scene / speaker for automatic (CONT'D)
        if b.type == ElementType.SCENE:
            last_speaker_in_scene = None
            saw_action_since_speaker = False
            active_character_name = None
        elif b.type == ElementType.ACTION:
            saw_action_since_speaker = True
            active_character_name = None

        # --- Dual Dialogue Group ---
        if b.column_group:
            gid = b.column_group
            left_indices: List[int] = []
            right_indices: List[int] = []
            j = i
            while j < n and doc.blocks[j].column_group == gid:
                if (doc.blocks[j].split_side or doc.blocks[j].dual_side) == "right":
                    right_indices.append(j)
                else:
                    left_indices.append(j)
                j += 1

            def build_col_lines(indices: List[int], geom_map: Dict[ElementType, ElementGeometry]) -> List[Tuple[int, int, int, int]]:
                col: List[Tuple[int, int, int, int]] = []
                for idx in indices:
                    blk = doc.blocks[idx]
                    g = geom_map.get(blk.type, geom_map[ElementType.DIALOGUE])
                    for s, e in wrap_text(blk.display_text(), g.width):
                        col.append((idx, s, e, g.indent))
                return col

            left_lines = build_col_lines(left_indices, DUAL_LEFT_GEOM)
            right_lines = build_col_lines(right_indices, DUAL_RIGHT_GEOM)
            total_h = max(len(left_lines), len(right_lines), 1)
            gap = 1 if line > 0 else 0
            caption = bool(b.split_group and (
                i == 0 or not doc.blocks[i - 1].split_group or not line or line >= lines_per_page
            ))
            if line and line + gap + total_h + int(caption) > lines_per_page and (
                b.split_group or total_h <= lines_per_page
            ):
                flush_page()
                gap = 0
                caption = bool(b.split_group)
            if caption:
                if gap:
                    add_row(-1, 0, 0, 0)
                add_row(-1, 0, 0, 0, synthetic_text="SPLIT SCREEN / LEFT             RIGHT")
                gap = 0
            if gap:
                add_row(-1, 0, 0, 0)
            for row_i in range(total_h):
                if b.split_group and line >= lines_per_page and lines_per_page > 1:
                    flush_page()
                    add_row(-1, 0, 0, 0, synthetic_text="SPLIT SCREEN / LEFT             RIGHT")
                if row_i < len(left_lines):
                    l_idx, ls, le, li = left_lines[row_i]
                    rm, rc = block_rev(doc.blocks[l_idx])
                else:
                    l_idx, ls, le, li, rm, rc = -1, 0, 0, 0, "", None
                if row_i < len(right_lines):
                    r_idx, rs_off, re_off, ri = right_lines[row_i]
                    rrm, rrc = block_rev(doc.blocks[r_idx])
                    if not rm and rrm:
                        rm, rc = rrm, rrc
                else:
                    r_idx, rs_off, re_off, ri = -1, 0, 0, 0
                add_row(
                    block_idx=l_idx,
                    start=ls,
                    end=le,
                    indent=li,
                    rev_mark=rm,
                    rev_color=rc,
                    right_block_idx=r_idx,
                    right_start=rs_off,
                    right_end=re_off,
                    right_indent=ri,
                )
            if b.split_group and (j == n or not doc.blocks[j].split_group):
                if line < lines_per_page:
                    add_row(-1, 0, 0, 0, synthetic_text="END SPLIT SCREEN")
            i = j
            continue

        # --- Standard Single-Column Element ---
        geom = FILM_GEOMETRY[b.type]
        gap = geom.blank_before if line > 0 else 0
        rev_mark, rev_color = block_rev(b)
        disp = b.display_text()
        slices = wrap_text(disp, geom.width)

        # Widow / orphan rules
        if b.type == ElementType.SCENE and line + gap + len(slices) + 2 > lines_per_page and line > 0:
            if doc.meta.show_scene_contd:
                add_row(-1, 0, 0, 48, synthetic_text="(CONTINUED)")
            flush_page()
            gap = 0
            if doc.meta.show_scene_contd:
                add_row(-1, 0, 0, 0, synthetic_text="CONTINUED:")

        elif b.type == ElementType.CHARACTER:
            # Keep CHARACTER + optional PAREN + at least 2 dialogue lines together
            needed = len(slices)
            if i + 1 < n and doc.blocks[i + 1].type == ElementType.PAREN:
                needed += 1
            needed += 2  # at least 2 lines of dialogue
            if line + gap + needed > lines_per_page and line > 0:
                flush_page()
                gap = 0

            clean_name = disp.split("(")[0].strip()
            active_character_name = clean_name
            synth_char: Optional[str] = None
            if (
                doc.meta.show_char_contd
                and clean_name
                and clean_name == last_speaker_in_scene
                and saw_action_since_speaker
                and "(CONT'D)" not in disp
            ):
                synth_char = f"{disp} (CONT'D)"
            last_speaker_in_scene = clean_name
            saw_action_since_speaker = False

            if gap:
                add_row(-1, 0, 0, 0)
            for idx_s, (s, e) in enumerate(slices):
                add_row(
                    block_idx=i,
                    start=s,
                    end=e,
                    indent=geom.indent,
                    synthetic_text=synth_char if (idx_s == 0 and synth_char) else None,
                    rev_mark=rev_mark,
                    rev_color=rev_color,
                )
            i += 1
            continue

        # Dialogue page-split with (MORE) / <CHARACTER> (CONT'D)
        if b.type == ElementType.DIALOGUE and line + gap + len(slices) > lines_per_page:
            if gap:
                add_row(-1, 0, 0, 0)
            for idx_s, (s, e) in enumerate(slices):
                remaining_after = len(slices) - idx_s
                if line == lines_per_page - 1 and remaining_after > 1:
                    # Emit (MORE) on last line of page, flush, then emit CHARACTER (CONT'D)
                    add_row(-1, 0, 0, 24, synthetic_text="(MORE)")
                    flush_page()
                    if active_character_name:
                        add_row(-1, 0, 0, 22, synthetic_text=f"{active_character_name} (CONT'D)")
                add_row(
                    block_idx=i,
                    start=s,
                    end=e,
                    indent=geom.indent,
                    rev_mark=rev_mark,
                    rev_color=rev_color,
                )
            i += 1
            continue

        # Normal emission
        if gap:
            for _ in range(gap):
                if line < lines_per_page:
                    add_row(-1, 0, 0, 0)
        slabel = doc.scene_label(i) if (b.type == ElementType.SCENE and doc.numbering_visible) else ""
        for idx_s, (s, e) in enumerate(slices):
            indent = (ACTION_WIDTH - (e - s)) if geom.right_align else geom.indent
            if indent < 0:
                indent = 0
            add_row(
                block_idx=i,
                start=s,
                end=e,
                indent=indent,
                scene_label=slabel if idx_s == 0 else "",
                rev_mark=rev_mark,
                rev_color=rev_color,
            )
        i += 1

    # Flush final page
    if len(rows) > current_page_start or not layout.pages:
        flush_page()

    return layout


def segment_page_stats(doc: Document, layout: Optional[PaginatedLayout] = None) -> List[Dict[str, object]]:
    """Compute per-segment page counts for DOS Ritual Mode (30-40 page act cap)."""
    if layout is None:
        layout = paginate(doc)
    if not doc.segments:
        return [{"id": "seg-1", "title": "ACT I", "pages": layout.page_count, "cap": doc.meta.ritual_mode.segment_page_cap}]
    id_to_idx = {b.id: idx for idx, b in enumerate(doc.blocks)}
    stats: List[Dict[str, object]] = []
    for s_i, seg in enumerate(doc.segments):
        start_b = id_to_idx.get(seg.start_block_id, 0)
        end_b = (
            id_to_idx.get(doc.segments[s_i + 1].start_block_id, len(doc.blocks))
            if s_i + 1 < len(doc.segments)
            else len(doc.blocks)
        )
        pages_in_seg = {
            r.page_index for r in layout.rows if start_b <= r.block_idx < end_b or start_b <= r.right_block_idx < end_b
        }
        stats.append(
            {
                "id": seg.id,
                "title": seg.title,
                "pages": max(1, len(pages_in_seg)),
                "cap": doc.meta.ritual_mode.segment_page_cap,
            }
        )
    return stats
