"""A single live draft. All reads and writes run under the server's lock."""
from __future__ import annotations

import hashlib
import json
import secrets
import time

from .editor import EditorController
from .model import Block, ElementType, StyledRun
from .split import edit_split


class Conflict(ValueError):
    pass


def signature(block: Block) -> str:
    return hashlib.sha256(json.dumps(block.to_dict(), sort_keys=True).encode()).hexdigest()


def replace_text(block: Block, text: str) -> None:
    """Preserve styled runs outside the changed span of a native textarea."""
    old = block.text
    if text == old:
        return
    i = 0
    while i < min(len(text), len(old)) and old[i] == text[i]:
        i += 1
    j = 0
    while j < min(len(text), len(old)) - i and old[-1-j] == text[-1-j]:
        j += 1
    # Slice the two unchanged ends separately. Deleting a complete run
    # before inserting would otherwise inherit the following run's style.
    runs = []
    pos = 0
    inserted = False
    for run in block.runs:
        end = pos + len(run.text)
        if pos < i:
            runs.append(StyledRun(run.text[:i-pos], run.bold, run.italic, run.underline))
        if not inserted and end >= i:
            runs.append(StyledRun(text[i:len(text)-j], run.bold, run.italic, run.underline))
            inserted = True
        if end > len(old)-j:
            runs.append(StyledRun(run.text[max(0,len(old)-j-pos):], run.bold, run.italic, run.underline))
        pos = end
    block.runs = runs if inserted else [StyledRun(text)]
    block.normalize_runs()


class Room:
    def __init__(self, ctrl: EditorController):
        self.ctrl = ctrl
        self.key = secrets.token_urlsafe(32)
        self.revision = 0
        self.writers: dict[str, tuple[float, str, str]] = {}
        self.cached = None

    def state(self, client: str, name: str, focus: str, since: str = "") -> dict:
        now = time.monotonic()
        self.writers = {k: v for k, v in self.writers.items() if now - v[0] < 12}
        if client:
            self.writers[client[:64]] = now, name[:32] or "Writer", focus[:100]
        result = {"revision": self.revision, "title": self.ctrl.doc.meta.title,
                  "writers": [{"name": n, "focus": f} for k, (_, n, f) in self.writers.items() if k != client]}
        if since != str(self.revision):
            if self.cached is None:
                self.cached = [
                    {"id": b.id, "text": b.text, "type": b.type.value, "base": signature(b),
                     "group": b.column_group, "side": b.split_side or b.dual_side, "split": bool(b.split_group)}
                    for b in self.ctrl.doc.blocks
                ]
            result["blocks"] = self.cached
        return result

    def apply(self, body: dict) -> dict:
        blocks = self.ctrl.doc.blocks
        index = next((i for i, b in enumerate(blocks) if b.id == body.get("id")), None)
        if index is None or signature(blocks[index]) != body.get("base"):
            raise Conflict("Another writer changed or removed this paragraph.")
        block = blocks[index]
        op = body.get("op")
        target = block
        if op == "text":
            text = body.get("text")
            if not isinstance(text, str) or len(text) > 100000:
                raise ValueError("Invalid paragraph or over 100,000 characters.")
            text.encode("utf-8")
            replace_text(block, text)
            self.ctrl._mark_revised(index)
        else:
            if body.get("revision") != self.revision:
                raise Conflict("The draft moved. Check the latest version and repeat the command.")
            if op == "insert":
                typ = ElementType(body["type"])
                if block.column_group and (not block.split_group or typ == ElementType.SCENE):
                    raise ValueError("Add a full-width beat outside these columns first.")
                target = self.ctrl.doc.insert_block(index + 1, typ)
            elif op in ("beat", "end", "start"):
                edit_split(self.ctrl, op, index)
                target = self.ctrl.doc.blocks[self.ctrl.cursor.block]
            else:
                raise ValueError("Unknown room operation.")
        self.ctrl.doc.sync_roles()
        self.ctrl.relayout()
        self.ctrl.history.clear()
        self.revision += 1
        self.cached = None
        return {"revision": self.revision, "id": target.id, "base": signature(target)}
