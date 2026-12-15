"""Simultaneous pictures. Each beat starts both lanes on the same row."""
from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .model import Block, Cursor, Document, ElementType as E, new_id

if TYPE_CHECKING:
    from .editor import EditorController


def _speech_end(blocks: list[Block], start: int) -> int:
    end = start + 1
    if blocks[start].type == E.CHARACTER:
        while end < len(blocks):
            b = blocks[end]
            if b.type not in (E.PAREN, E.DIALOGUE) or b.column_group or b.page_break_before:
                break
            end += 1
    return end


def edit_split(ctrl: EditorController, op: str, index: int) -> None:
    doc = ctrl.doc
    blocks = doc.blocks
    if not 0 <= index < len(blocks):
        raise ValueError("Choose a block in the screenplay.")
    if doc.pages_locked:
        raise ValueError("Unlock pages before changing split screen layout.")
    current = blocks[index]
    gid = current.split_group
    if op in ("beat", "end", "flatten", "swap"):
        if not gid:
            raise ValueError("Select a split beat first.")
        start = end = index
        while start and blocks[start - 1].split_group == gid:
            start -= 1
        while end < len(blocks) and blocks[end].split_group == gid:
            end += 1
        ctrl.history.checkpoint(doc, ctrl.cursor, label="split-" + op)
        if op == "flatten":
            for b in blocks[start:end]:
                b.split_group = b.split_side = None
        elif op == "swap":
            hard_break = blocks[start].page_break_before
            blocks[start].page_break_before = False
            for b in blocks[start:end]:
                b.split_side = "right" if b.split_side == "left" else "left"
            blocks[start:end] = sorted(blocks[start:end], key=lambda b: b.split_side)
            blocks[start].page_break_before = hard_break
            index = next(i for i in range(start, end) if blocks[i] is current)
        else:
            index = end
            left = doc.insert_block(end, E.ACTION)
            left.split_group = left.split_side = None
            if op == "beat":
                left.split_group, left.split_side = new_id("split"), "left"
                doc.insert_block(end + 1, E.ACTION).split_side = "right"
    elif op in ("start", "scene", "script", "pair"):
        if op in ("start", "pair") and (current.column_group or current.type == E.SCENE):
            raise ValueError("Choose an ungrouped action or speech below a scene heading.")
        if op in ("start", "pair"):
            while index and blocks[index].type in (E.PAREN, E.DIALOGUE) and not blocks[index].page_break_before:
                if blocks[index-1].column_group or blocks[index-1].type not in (E.CHARACTER, E.PAREN, E.DIALOGUE):
                    break
                index -= 1
        if op == "script":
            first, limit = 0, len(blocks)
        elif op == "scene":
            first = index
            while first and blocks[first].type != E.SCENE:
                first -= 1
            limit = doc.scene_end(first)
        else:
            first, limit = index, _speech_end(blocks, index)
        if op == "pair" and (limit >= len(blocks) or blocks[limit].column_group
                             or blocks[limit].type == E.SCENE or blocks[limit].page_break_before):
            raise ValueError("Pair requires another free paragraph in this scene.")
        ctrl.history.checkpoint(doc, ctrl.cursor, label="split-" + op)
        out = blocks[:first]
        focus = None
        i = first
        while i < limit:
            b = blocks[i]
            if b.column_group or b.type == E.SCENE:
                out.append(b)
                i += 1
                continue
            gid = new_id("split")
            j = _speech_end(blocks, i)
            for left in blocks[i:j]:
                left.split_group, left.split_side = gid, "left"
                out.append(left)
            if focus is None or i <= index < j:
                focus = len(out)
            if op == "pair":
                limit = _speech_end(blocks, j)
                right_lane = blocks[j:limit]
            else:
                right_lane = [Block(E.ACTION, revision_id=doc.active_revision_id if doc.revision_mode else None)]
            for right in right_lane:
                right.split_group, right.split_side = gid, "right"
                out.append(right)
            i = limit if op == "pair" else j
        if focus is None:
            focus = next((k for k in range(first, len(out)) if out[k].split_group), None)
        if focus is None:
            # Empty scene or a script consisting entirely of headings / dual dialogue.
            gid = new_id("split")
            out.extend(Block(E.ACTION, split_group=gid, split_side=s) for s in ("left", "right"))
            focus = len(out) - 2
        doc.blocks = out + blocks[limit:]
        index = focus
    else:
        raise ValueError("Unknown split screen operation.")
    ctrl.cursor = Cursor(index, 0)
    ctrl.clear_selection()
    ctrl.relayout()
    ctrl.status = "Split screen · " + op


def linear_copy(doc: Document) -> Document:
    """Give single-column readers explicit screen directions, never fake dual speech."""
    if not any(b.split_group for b in doc.blocks):
        return doc
    out: list[Block] = []
    previous = (None, None)
    for b in doc.blocks:
        key = (b.split_group, b.split_side)
        if key != previous:
            if previous[0] and not key[0]:
                out.append(_cue("END SPLIT SCREEN"))
            if key[0]:
                prefix = "SPLIT SCREEN / " if key[0] != previous[0] else ""
                out.append(_cue(prefix + str(key[1]).upper()))
        out.append(replace(b, split_group=None, split_side=None) if key[0] else b)
        previous = key
    if previous[0]:
        out.append(_cue("END SPLIT SCREEN"))
    return replace(doc, blocks=out)


def _cue(text: str) -> Block:
    b = Block(E.ACTION)
    b.text = text
    return b
