"""Full Shooting-Script Production Reports & Breakdown Engine (with Current/Forward/Global scopes)."""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .model import Document, ElementType
from .pagination import LINES_PER_PAGE, PaginatedLayout, paginate


def format_eighths(lines: int, lines_per_page: int = LINES_PER_PAGE) -> str:
    """Convert line count into Hollywood 1/8th-page notation (e.g., '2 3/8' or '4/8')."""
    eighths = max(1, math.ceil((lines / lines_per_page) * 8))
    whole, rem = divmod(eighths, 8)
    if whole and rem:
        return f"{whole} {rem}/8"
    if whole:
        return f"{whole}"
    return f"{rem}/8"


def _parse_slugline(text: str) -> Tuple[str, str, str]:
    """Split 'INT. DINER - NIGHT' into ('INT.', 'DINER', 'NIGHT')."""
    up = text.strip().upper()
    ie = ""
    rest = up
    for prefix in ("INT./EXT.", "EXT./INT.", "INT/EXT", "EXT/INT", "INT.", "EXT.", "INT ", "EXT ", "I/E", "EST."):
        if up.startswith(prefix):
            ie = prefix.strip()
            rest = up[len(prefix) :].strip()
            break
    if " - " in rest:
        loc, tod = rest.rsplit(" - ", 1)
    else:
        loc, tod = rest, ""
    return ie, loc.strip(), tod.strip()


def _scope_block_range(doc: Document, scope: str = "global", current_block: int = 0) -> Tuple[int, int]:
    """Resolve DOS-style 3-tier scope: 'current', 'forward', or 'global'."""
    if scope == "global" or not doc.segments:
        return 0, len(doc.blocks)
    id_to_idx = {b.id: idx for idx, b in enumerate(doc.blocks)}
    starts = [id_to_idx.get(s.start_block_id, 0) for s in doc.segments]
    seg_idx = 0
    for i, st in enumerate(starts):
        if st <= current_block:
            seg_idx = i
    start_b = starts[seg_idx]
    if scope == "forward":
        return start_b, len(doc.blocks)
    end_b = starts[seg_idx + 1] if seg_idx + 1 < len(starts) else len(doc.blocks)
    return start_b, end_b


@dataclass
class SceneReportRow:
    scene_number: str
    int_ext: str
    location: str
    time_of_day: str
    page_label: str
    eighths: str
    lines: int
    cast: List[str]
    omitted: bool


def scene_report(
    doc: Document,
    layout: Optional[PaginatedLayout] = None,
    scope: str = "global",
    current_block: int = 0,
) -> List[SceneReportRow]:
    if layout is None:
        layout = paginate(doc)
    start_b, end_b = _scope_block_range(doc, scope, current_block)
    rows_out: List[SceneReportRow] = []

    scene_indices = [i for i in range(start_b, end_b) if doc.blocks[i].type == ElementType.SCENE]
    # Charge each physical row once, including right-only overflow.
    counts = [0] * (len(doc.blocks) + 1)
    for row in layout.rows:
        idx = row.block_idx if row.block_idx >= 0 else row.right_block_idx
        if idx >= 0:
            counts[idx] += 1
    for s_pos, b_idx in enumerate(scene_indices):
        b = doc.blocks[b_idx]
        next_b = scene_indices[s_pos + 1] if s_pos + 1 < len(scene_indices) else end_b
        ie, loc, tod = _parse_slugline(b.display_text())
        first_row = layout.block_first_row.get(b_idx, 0)
        page_label = layout.rows[first_row].page_label if layout.rows else "1"
        line_count = sum(counts[b_idx:next_b])

        # Auto-collect speaking cast + manually tagged breakdown cast
        cast: List[str] = []
        seen: set[str] = set()
        for k in range(b_idx + 1, next_b):
            if doc.blocks[k].type == ElementType.CHARACTER:
                name = doc.blocks[k].display_text().split("(")[0].strip()
                if name and name not in seen:
                    seen.add(name)
                    cast.append(name)
        for tagged in b.breakdown.cast:
            t = tagged.strip().upper()
            if t and t not in seen:
                seen.add(t)
                cast.append(t)

        rows_out.append(
            SceneReportRow(
                scene_number=doc.scene_label(b_idx),
                int_ext=ie,
                location=loc,
                time_of_day=tod,
                page_label=page_label,
                eighths=format_eighths(line_count),
                lines=line_count,
                cast=cast,
                omitted=b.omitted,
            )
        )
    return rows_out


def character_dialogue_report(
    doc: Document,
    scope: str = "global",
    current_block: int = 0,
) -> List[Dict[str, object]]:
    start_b, end_b = _scope_block_range(doc, scope, current_block)
    stats: Dict[str, Dict[str, object]] = {}
    cur_scene = "0"
    cur_char: Optional[str] = None

    for i in range(start_b, end_b):
        b = doc.blocks[i]
        if b.type == ElementType.SCENE:
            cur_scene = doc.scene_label(i)
            cur_char = None
        elif b.type == ElementType.CHARACTER:
            name = b.display_text().split("(")[0].strip()
            cur_char = name
            if name not in stats:
                stats[name] = {"character": name, "speeches": 0, "words": 0, "scenes": []}
            stats[name]["speeches"] = int(stats[name]["speeches"]) + 1
            sc_list = stats[name]["scenes"]
            assert isinstance(sc_list, list)
            if cur_scene not in sc_list:
                sc_list.append(cur_scene)
        elif b.type == ElementType.DIALOGUE and cur_char and cur_char in stats:
            stats[cur_char]["words"] = int(stats[cur_char]["words"]) + len(b.text.split())
        elif b.type not in (ElementType.PAREN,):
            cur_char = None

    return sorted(stats.values(), key=lambda x: (-int(x["speeches"]), -int(x["words"]), str(x["character"])))


def cast_dood_matrix(
    doc: Document,
    scope: str = "global",
    current_block: int = 0,
) -> Tuple[List[str], List[Tuple[str, List[bool]]]]:
    """Return (scene_numbers, [(character, [present_in_scene...])]) for Day-Out-of-Days grid."""
    s_rows = scene_report(doc, scope=scope, current_block=current_block)
    scene_nums = [r.scene_number for r in s_rows]
    all_cast: List[str] = []
    for r in s_rows:
        for c in r.cast:
            if c not in all_cast:
                all_cast.append(c)
    matrix = [(c, [c in r.cast for r in s_rows]) for c in sorted(all_cast)]
    return scene_nums, matrix


def location_report(
    doc: Document,
    layout: Optional[PaginatedLayout] = None,
    scope: str = "global",
    current_block: int = 0,
) -> List[Dict[str, object]]:
    s_rows = scene_report(doc, layout=layout, scope=scope, current_block=current_block)
    grouped: Dict[Tuple[str, str], Dict[str, object]] = {}
    for r in s_rows:
        if r.omitted:
            continue
        key = (r.int_ext, r.location)
        if key not in grouped:
            grouped[key] = {"int_ext": r.int_ext, "location": r.location, "scenes": [], "lines": 0}
        sc_list = grouped[key]["scenes"]
        assert isinstance(sc_list, list)
        sc_list.append(r.scene_number)
        grouped[key]["lines"] = int(grouped[key]["lines"]) + r.lines
    result = []
    for item in grouped.values():
        item["eighths"] = format_eighths(int(item["lines"]))
        result.append(item)
    return sorted(result, key=lambda x: (-int(x["lines"]), str(x["location"])))


def revision_report(doc: Document, layout: Optional[PaginatedLayout] = None) -> Dict[str, object]:
    if layout is None:
        layout = paginate(doc)
    revised_pages = [p.label for p in layout.pages if p.has_revisions]
    active = doc.get_revision(doc.active_revision_id)
    return {
        "activeSet": active.name if active else "None",
        "activeColor": active.color if active else "#FFFFFF",
        "activeDate": active.date if active else "",
        "revisedPages": revised_pages,
        "revisedPageCount": len(revised_pages),
        "totalPages": layout.page_count,
    }


def format_scene_report_text(rows: List[SceneReportRow]) -> str:
    lines = ["SCENE  PG    8THS   I/E   LOCATION                         TIME       CAST"]
    lines.append("-" * 78)
    for r in rows:
        lines.append(
            f"{r.scene_number:<6} {r.page_label:<5} {r.eighths:<6} {r.int_ext:<5} {r.location[:32]:<32} {r.time_of_day[:10]:<10} {', '.join(r.cast[:4])}"
        )
    return "\n".join(lines)


def export_scene_report_csv(rows: List[SceneReportRow]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Scene", "Page", "Eighths", "INT/EXT", "Location", "TimeOfDay", "Cast", "Omitted"])
    for r in rows:
        w.writerow([r.scene_number, r.page_label, r.eighths, r.int_ext, r.location, r.time_of_day, "; ".join(r.cast), r.omitted])
    return buf.getvalue()
