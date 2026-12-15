"""Canonical Document AST, Locking Registries, Revisions, Breakdowns & Patch Undo."""

from __future__ import annotations

import copy
import enum
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


class ElementType(str, enum.Enum):
    SCENE = "scene"
    ACTION = "action"
    CHARACTER = "character"
    PAREN = "paren"
    DIALOGUE = "dialogue"
    TRANSITION = "transition"
    SHOT = "shot"
    GENERAL = "general"


ELEMENT_ORDER: List[ElementType] = [
    ElementType.SCENE,
    ElementType.ACTION,
    ElementType.CHARACTER,
    ElementType.PAREN,
    ElementType.DIALOGUE,
    ElementType.TRANSITION,
    ElementType.SHOT,
    ElementType.GENERAL,
]

UPPERCASE_ELEMENTS = {
    ElementType.SCENE,
    ElementType.CHARACTER,
    ElementType.TRANSITION,
    ElementType.SHOT,
}

HOLLYWOOD_REVISION_COLORS: List[Tuple[str, str]] = [
    ("Full White", "#FFFFFF"),
    ("Blue", "#CCE5FF"),
    ("Pink", "#FFD6E7"),
    ("Yellow", "#FFF8C5"),
    ("Green", "#D4F4DD"),
    ("Goldenrod", "#F9E29C"),
    ("Buff", "#F3E5AB"),
    ("Salmon", "#FFCCBC"),
    ("Cherry", "#F8BBD0"),
    ("Tan", "#E6CCB2"),
]


def new_id(prefix: str = "b") -> str:
    return f"{prefix}-{uuid.uuid4().hex}"


@dataclass
class StyledRun:
    text: str
    bold: bool = False
    italic: bool = False
    underline: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "bold": self.bold,
            "italic": self.italic,
            "underline": self.underline,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StyledRun":
        return cls(
            text=str(d.get("text", "")),
            bold=bool(d.get("bold", False)),
            italic=bool(d.get("italic", False)),
            underline=bool(d.get("underline", False)),
        )


@dataclass
class BreakdownData:
    cast: List[str] = field(default_factory=list)
    extras: List[str] = field(default_factory=list)
    stunts: List[str] = field(default_factory=list)
    vehicles: List[str] = field(default_factory=list)
    props: List[str] = field(default_factory=list)
    wardrobe: List[str] = field(default_factory=list)
    makeup: List[str] = field(default_factory=list)
    sfx: List[str] = field(default_factory=list)
    vfx: List[str] = field(default_factory=list)
    sound: List[str] = field(default_factory=list)
    animals: List[str] = field(default_factory=list)
    set_dressing: List[str] = field(default_factory=list)
    equipment: List[str] = field(default_factory=list)
    notes: str = ""

    CATEGORIES = (
        "cast", "extras", "stunts", "vehicles", "props", "wardrobe",
        "makeup", "sfx", "vfx", "sound", "animals", "set_dressing", "equipment",
    )

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {c: list(getattr(self, c)) for c in self.CATEGORIES}
        d["notes"] = self.notes
        return d

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "BreakdownData":
        if not d:
            return cls()
        kwargs: Dict[str, Any] = {c: list(d.get(c, [])) for c in cls.CATEGORIES}
        kwargs["notes"] = str(d.get("notes", ""))
        return cls(**kwargs)


@dataclass
class Block:
    type: ElementType
    runs: List[StyledRun] = field(default_factory=list)
    id: str = field(default_factory=lambda: new_id("b"))
    scene_id: int = 0
    omitted: bool = False
    revision_id: Optional[str] = None
    dual_group: Optional[str] = None
    dual_side: Optional[str] = None  # "left" or "right"
    page_break_before: bool = False
    breakdown: BreakdownData = field(default_factory=BreakdownData)
    legacy_meta: Optional[Dict[str, Any]] = None

    split_group: Optional[str] = None
    split_side: Optional[str] = None

    @property
    def column_group(self) -> Optional[str]:
        return self.split_group or self.dual_group

    @property
    def text(self) -> str:
        return "".join(r.text for r in self.runs)

    @text.setter
    def text(self, value: str) -> None:
        self.runs = [StyledRun(text=value)] if value else []

    def display_text(self) -> str:
        """Case-preserving formatting: uppercase on render without mutating stored text."""
        raw = self.text
        if self.type in UPPERCASE_ELEMENTS:
            return raw.upper()
        return raw

    def normalize_runs(self) -> None:
        merged: List[StyledRun] = []
        for r in self.runs:
            if not r.text:
                continue
            if (
                merged
                and merged[-1].bold == r.bold
                and merged[-1].italic == r.italic
                and merged[-1].underline == r.underline
            ):
                merged[-1].text += r.text
            else:
                merged.append(StyledRun(r.text, r.bold, r.italic, r.underline))
        self.runs = merged

    def insert_str(self, offset: int, s: str) -> None:
        if not s:
            return
        if not self.runs:
            self.runs = [StyledRun(text=s)]
            return
        pos = 0
        for r in self.runs:
            end = pos + len(r.text)
            if offset <= end:
                rel = offset - pos
                r.text = r.text[:rel] + s + r.text[rel:]
                return
            pos = end
        self.runs[-1].text += s

    def delete_range(self, start: int, end: int) -> str:
        if start >= end:
            return ""
        deleted_parts: List[str] = []
        new_runs: List[StyledRun] = []
        pos = 0
        for r in self.runs:
            r_end = pos + len(r.text)
            if r_end <= start or pos >= end:
                new_runs.append(r)
            else:
                local_s = max(0, start - pos)
                local_e = min(len(r.text), end - pos)
                deleted_parts.append(r.text[local_s:local_e])
                remaining = r.text[:local_s] + r.text[local_e:]
                if remaining:
                    new_runs.append(StyledRun(remaining, r.bold, r.italic, r.underline))
            pos = r_end
        self.runs = new_runs
        self.normalize_runs()
        return "".join(deleted_parts)

    def toggle_style(self, start: int, end: int, attr: str) -> None:
        """Toggle bold/italic/underline across [start, end)."""
        if start >= end or attr not in ("bold", "italic", "underline"):
            return
        # Check if entire range already has attr True
        all_set = True
        pos = 0
        for r in self.runs:
            r_end = pos + len(r.text)
            if r_end > start and pos < end:
                if not getattr(r, attr):
                    all_set = False
                    break
            pos = r_end
        target_val = not all_set
        new_runs: List[StyledRun] = []
        pos = 0
        for r in self.runs:
            r_end = pos + len(r.text)
            if r_end <= start or pos >= end:
                new_runs.append(r)
            else:
                ls = max(0, start - pos)
                le = min(len(r.text), end - pos)
                if ls > 0:
                    new_runs.append(StyledRun(r.text[:ls], r.bold, r.italic, r.underline))
                mid = StyledRun(r.text[ls:le], r.bold, r.italic, r.underline)
                setattr(mid, attr, target_val)
                new_runs.append(mid)
                if le < len(r.text):
                    new_runs.append(StyledRun(r.text[le:], r.bold, r.italic, r.underline))
            pos = r_end
        self.runs = new_runs
        self.normalize_runs()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type.value,
            "sceneId": self.scene_id,
            "omitted": self.omitted,
            "revisionId": self.revision_id,
            "dualGroup": self.dual_group,
            "dualSide": self.dual_side,
            **({"splitGroup": self.split_group, "splitSide": self.split_side} if self.split_group else {}),
            "pageBreakBefore": self.page_break_before,
            "runs": [r.to_dict() for r in self.runs],
            "breakdown": self.breakdown.to_dict(),
            "legacyMeta": self.legacy_meta,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Block":
        return cls(
            id=str(d.get("id") or new_id("b")),
            type=ElementType(d.get("type", "action")),
            scene_id=int(d.get("sceneId", 0)),
            omitted=bool(d.get("omitted", False)),
            revision_id=d.get("revisionId"),
            dual_group=d.get("dualGroup"),
            dual_side=d.get("dualSide"),
            split_group=d.get("splitGroup"),
            split_side=d.get("splitSide"),
            page_break_before=bool(d.get("pageBreakBefore", False)),
            runs=[StyledRun.from_dict(r) for r in d.get("runs", [])],
            breakdown=BreakdownData.from_dict(d.get("breakdown")),
            legacy_meta=d.get("legacyMeta"),
        )


@dataclass
class SceneNumber:
    base: int
    suffix: int = 0  # 0 = none, 1 = 'A', 26 = 'Z', 27 = 'AA'
    deleted: bool = False

    def format(self) -> str:
        s = self.suffix
        chars: List[str] = []
        while s > 0:
            s -= 1
            chars.append(chr(ord("A") + (s % 26)))
            s //= 26
        return f"{self.base}{''.join(reversed(chars))}"

    @classmethod
    def parse(cls, label: str) -> Optional["SceneNumber"]:
        label = label.strip().upper()
        if not label or not label[0].isdigit():
            return None
        i = 0
        base = 0
        while i < len(label) and label[i].isdigit():
            base = base * 10 + (ord(label[i]) - ord("0"))
            if base > 1_000_000:
                return None
            i += 1
        suffix = 0
        while i < len(label) and "A" <= label[i] <= "Z":
            suffix = suffix * 26 + (ord(label[i]) - ord("A") + 1)
            if suffix > 1_000_000:
                return None
            i += 1
        if i != len(label) or (base == 0 and suffix == 0):
            return None
        return cls(base=base, suffix=suffix)

    def to_dict(self) -> Dict[str, Any]:
        return {"base": self.base, "suffix": self.suffix, "deleted": self.deleted}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SceneNumber":
        return cls(base=int(d["base"]), suffix=int(d.get("suffix", 0)), deleted=bool(d.get("deleted", False)))


@dataclass
class RevisionSet:
    id: str
    name: str
    color: str
    mark: str = "*"
    date: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "color": self.color, "mark": self.mark, "date": self.date}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RevisionSet":
        return cls(
            id=str(d["id"]),
            name=str(d["name"]),
            color=str(d.get("color", "#FFFFFF")),
            mark=str(d.get("mark", "*")),
            date=str(d.get("date", "")),
        )


@dataclass
class ActSegment:
    id: str
    title: str
    start_block_id: str

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title, "startBlockId": self.start_block_id}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ActSegment":
        return cls(id=str(d["id"]), title=str(d["title"]), start_block_id=str(d["startBlockId"]))


@dataclass
class RitualModeConfig:
    enabled: bool = False
    segment_page_cap: int = 40
    enforce_cap: str = "soft"  # "soft" or "hard"
    theme: str = "mono-white"  # "mono-white", "crt-amber", "crt-green"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "segmentPageCap": self.segment_page_cap,
            "enforceCap": self.enforce_cap,
            "theme": self.theme,
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "RitualModeConfig":
        if not d:
            return cls()
        return cls(
            enabled=bool(d.get("enabled", False)),
            segment_page_cap=int(d.get("segmentPageCap", 40)),
            enforce_cap=str(d.get("enforceCap", "soft")),
            theme=str(d.get("theme", "mono-white")),
        )


@dataclass
class DocumentMeta:
    title: str = ""
    credit: str = "Written by"
    authors: List[str] = field(default_factory=list)
    source: str = ""
    draft_date: str = ""
    contact: str = ""
    format_preset: str = "film-production"
    show_scene_contd: bool = False
    show_char_contd: bool = True
    ritual_mode: RitualModeConfig = field(default_factory=RitualModeConfig)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "title": self.title,
            "credit": self.credit,
            "authors": list(self.authors),
            "source": self.source,
            "draftDate": self.draft_date,
            "contact": self.contact,
            "formatPreset": self.format_preset,
            "showSceneContd": self.show_scene_contd,
            "showCharContd": self.show_char_contd,
            "ritualMode": self.ritual_mode.to_dict(),
        }

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "DocumentMeta":
        if not d:
            return cls()
        return cls(
            title=str(d.get("title", "")),
            credit=str(d.get("credit", "Written by")),
            authors=list(d.get("authors", [])),
            source=str(d.get("source", "")),
            draft_date=str(d.get("draftDate", "")),
            contact=str(d.get("contact", "")),
            format_preset=str(d.get("formatPreset", "film-production")),
            show_scene_contd=bool(d.get("showSceneContd", False)),
            show_char_contd=bool(d.get("showCharContd", True)),
            ritual_mode=RitualModeConfig.from_dict(d.get("ritualMode")),
        )


@dataclass
class LockedPageAnchor:
    page_number: int
    start_block_id: str
    omitted: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pageNumber": self.page_number,
            "startBlockId": self.start_block_id,
            "omitted": self.omitted,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "LockedPageAnchor":
        return cls(
            page_number=int(d["pageNumber"]),
            start_block_id=str(d["startBlockId"]),
            omitted=bool(d.get("omitted", False)),
        )


@dataclass
class Document:
    meta: DocumentMeta = field(default_factory=DocumentMeta)
    blocks: List[Block] = field(default_factory=list)
    numbering_visible: bool = False
    scenes_locked: bool = False
    scene_registry: List[SceneNumber] = field(default_factory=list)
    pages_locked: bool = False
    locked_pages: List[LockedPageAnchor] = field(default_factory=list)
    revision_mode: bool = False
    active_revision_id: Optional[str] = None
    revision_sets: List[RevisionSet] = field(default_factory=list)
    roles: List[str] = field(default_factory=list)
    macros: Dict[str, str] = field(default_factory=dict)
    segments: List[ActSegment] = field(default_factory=list)
    legacy_scr: Optional[Dict[str, Any]] = None

    def __post_init__(self) -> None:
        if not self.blocks:
            self.blocks.append(Block(type=ElementType.ACTION))
        if not self.revision_sets:
            self.revision_sets.append(
                RevisionSet(id="rev-white", name="Full White", color="#FFFFFF", mark="", date="")
            )

    # --- Scene Locking Registry (Hollywood 11A / 0A / AA rules; never reuses deleted numbers) ---

    def scene_count(self) -> int:
        return sum(1 for b in self.blocks if b.type == ElementType.SCENE and not b.omitted)

    def register_scene_number(self, base: int, suffix: int = 0) -> int:
        for idx, sn in enumerate(self.scene_registry):
            if sn.base == base and sn.suffix == suffix:
                return 0  # duplicate forbidden
        self.scene_registry.append(SceneNumber(base=base, suffix=suffix, deleted=False))
        return len(self.scene_registry)  # 1-based scene_id

    def assign_locked_scene_id(self, block_idx: int) -> int:
        b = self.blocks[block_idx]
        if b.type != ElementType.SCENE or b.scene_id > 0:
            return b.scene_id
        prev_base = 0
        for i in range(block_idx - 1, -1, -1):
            if self.blocks[i].type == ElementType.SCENE and self.blocks[i].scene_id > 0:
                prev_base = self.scene_registry[self.blocks[i].scene_id - 1].base
                break
        has_next = any(
            self.blocks[i].type == ElementType.SCENE and self.blocks[i].scene_id > 0
            for i in range(block_idx + 1, len(self.blocks))
        )
        if has_next:
            max_suffix = 0
            for sn in self.scene_registry:
                if sn.base == prev_base and sn.suffix > max_suffix:
                    max_suffix = sn.suffix
            sid = self.register_scene_number(prev_base, max_suffix + 1)
        else:
            max_base = prev_base
            for sn in self.scene_registry:
                if sn.base > max_base:
                    max_base = sn.base
            sid = self.register_scene_number(max_base + 1, 0)
        b.scene_id = sid
        return sid

    def lock_scenes(self, locked: bool) -> None:
        if self.scenes_locked == locked:
            return
        self.scene_registry.clear()
        n = 0
        for b in self.blocks:
            b.scene_id = 0
            if locked and b.type == ElementType.SCENE:
                n += 1
                self.scene_registry.append(SceneNumber(base=n, suffix=0, deleted=False))
                b.scene_id = n
        self.scenes_locked = locked
        if locked:
            self.numbering_visible = True

    def scene_label(self, block_idx: int) -> str:
        b = self.blocks[block_idx]
        if b.type != ElementType.SCENE:
            return ""
        if self.scenes_locked and 0 < b.scene_id <= len(self.scene_registry):
            return self.scene_registry[b.scene_id - 1].format()
        count = sum(1 for i in range(block_idx + 1) if self.blocks[i].type == ElementType.SCENE)
        return str(count)

    def omit_scene(self, block_idx: int) -> bool:
        """Delete or OMIT a scene, reserving its locked number permanently."""
        if not (0 <= block_idx < len(self.blocks)) or self.blocks[block_idx].type != ElementType.SCENE:
            return False
        end = self.scene_end(block_idx)
        b = self.blocks[block_idx]
        if self.scenes_locked and 0 < b.scene_id <= len(self.scene_registry):
            self.scene_registry[b.scene_id - 1].deleted = True
            b.omitted = True
            b.text = "OMITTED"
            del self.blocks[block_idx + 1 : end]
        else:
            del self.blocks[block_idx:end]
            if not self.blocks:
                self.blocks.append(Block(type=ElementType.ACTION))
        return True

    def scene_end(self, start_idx: int) -> int:
        for i in range(start_idx + 1, len(self.blocks)):
            if self.blocks[i].type == ElementType.SCENE:
                return i
        return len(self.blocks)

    def insert_block(self, index: int, btype: ElementType, text: str = "") -> Block:
        b = Block(type=btype)
        if text:
            b.text = text
        if self.revision_mode and self.active_revision_id:
            b.revision_id = self.active_revision_id
        if 0 < index <= len(self.blocks) and btype != ElementType.SCENE:
            prev = self.blocks[index - 1]
            b.split_group, b.split_side = prev.split_group, prev.split_side
        self.blocks.insert(index, b)
        if self.scenes_locked and btype == ElementType.SCENE:
            self.assign_locked_scene_id(index)
        return b

    def remove_block(self, index: int) -> None:
        b = self.blocks[index]
        if self.scenes_locked and b.type == ElementType.SCENE and 0 < b.scene_id <= len(self.scene_registry):
            self.scene_registry[b.scene_id - 1].deleted = True
        if b.split_group and not any(
            x is not b and x.split_group == b.split_group and x.split_side == b.split_side
            for x in self.blocks
        ):
            for x in self.blocks:
                if x.split_group == b.split_group and x is not b:
                    x.split_group = x.split_side = None
        del self.blocks[index]
        if not self.blocks:
            self.blocks.append(Block(type=ElementType.ACTION))

    # --- Revisions ---

    def add_revision_set(self, name: Optional[str] = None, date: str = "", mark: str = "*") -> RevisionSet:
        idx = len(self.revision_sets) % len(HOLLYWOOD_REVISION_COLORS)
        default_name, color = HOLLYWOOD_REVISION_COLORS[idx]
        rev = RevisionSet(
            id=new_id("rev"),
            name=name or default_name,
            color=color,
            mark=mark,
            date=date,
        )
        self.revision_sets.append(rev)
        self.active_revision_id = rev.id
        self.revision_mode = True
        return rev

    def get_revision(self, rev_id: Optional[str]) -> Optional[RevisionSet]:
        if not rev_id:
            return None
        for r in self.revision_sets:
            if r.id == rev_id:
                return r
        return None

    def clear_revision_marks(self, start_idx: int = 0, end_idx: Optional[int] = None) -> int:
        end = len(self.blocks) if end_idx is None else min(end_idx, len(self.blocks))
        cleared = 0
        for i in range(max(0, start_idx), end):
            if self.blocks[i].revision_id is not None:
                self.blocks[i].revision_id = None
                cleared += 1
        return cleared

    # --- Roles & Autocomplete ---

    def sync_roles(self) -> List[str]:
        seen = {r.upper() for r in self.roles}
        for b in self.blocks:
            if b.type == ElementType.CHARACTER:
                raw = b.text.strip().upper()
                # strip (V.O.), (O.S.), (CONT'D)
                clean = raw.split("(")[0].strip()
                if clean and clean not in seen:
                    seen.add(clean)
                    self.roles.append(clean)
        return self.roles

    # --- Serialization ---

    def to_dict(self) -> Dict[str, Any]:
        return {
            "format": "moviemaster-next",
            "schemaVersion": 1,
            "meta": self.meta.to_dict(),
            "sceneLock": {
                "numberingVisible": self.numbering_visible,
                "locked": self.scenes_locked,
                "registry": [sn.to_dict() for sn in self.scene_registry],
            },
            "pageLock": {
                "locked": self.pages_locked,
                "lockedPages": [lp.to_dict() for lp in self.locked_pages],
            },
            "revisions": {
                "revisionMode": self.revision_mode,
                "activeSetId": self.active_revision_id,
                "sets": [rs.to_dict() for rs in self.revision_sets],
            },
            "roles": list(self.roles),
            "macros": dict(self.macros),
            "segments": [s.to_dict() for s in self.segments],
            "blocks": [b.to_dict() for b in self.blocks],
            "legacySCR": self.legacy_scr,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Document":
        sl = d.get("sceneLock", {})
        pl = d.get("pageLock", {})
        rv = d.get("revisions", {})
        doc = cls(
            meta=DocumentMeta.from_dict(d.get("meta")),
            blocks=[Block.from_dict(b) for b in d.get("blocks", [])],
            numbering_visible=bool(sl.get("numberingVisible", False)),
            scenes_locked=bool(sl.get("locked", False)),
            scene_registry=[SceneNumber.from_dict(sn) for sn in sl.get("registry", [])],
            pages_locked=bool(pl.get("locked", False)),
            locked_pages=[LockedPageAnchor.from_dict(lp) for lp in pl.get("lockedPages", [])],
            revision_mode=bool(rv.get("revisionMode", False)),
            active_revision_id=rv.get("activeSetId"),
            revision_sets=[RevisionSet.from_dict(rs) for rs in rv.get("sets", [])],
            roles=list(d.get("roles", [])),
            macros=dict(d.get("macros", {})),
            segments=[ActSegment.from_dict(s) for s in d.get("segments", [])],
            legacy_scr=d.get("legacySCR"),
        )
        if len({b.id for b in doc.blocks}) != len(doc.blocks):
            raise ValueError("Block IDs must be unique.")
        for b in doc.blocks:
            if b.split_group is not None and (
                not isinstance(b.split_group, str) or not b.split_group
                or b.split_side not in ("left", "right") or b.dual_group or b.type == ElementType.SCENE
            ):
                raise ValueError("Invalid split screen block.")
        return doc


@dataclass
class Cursor:
    block: int = 0
    offset: int = 0


@dataclass
class UndoEntry:
    timestamp: float
    label: str
    doc_snapshot: Dict[str, Any]
    cursor: Cursor


class UndoHistory:
    """Coalescing undo/redo history with configurable depth."""

    def __init__(self, max_entries: int = 200, coalesce_seconds: float = 2.0) -> None:
        self._undo: List[UndoEntry] = []
        self._redo: List[UndoEntry] = []
        self.max_entries = max_entries
        self.coalesce_seconds = coalesce_seconds
        self._last_typing_ts: float = 0.0

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._last_typing_ts = 0.0

    def checkpoint(self, doc: Document, cursor: Cursor, label: str = "edit", typing: bool = False) -> None:
        now = time.monotonic()
        if typing and self._undo and (now - self._last_typing_ts) < self.coalesce_seconds and self._undo[-1].label == "typing":
            self._last_typing_ts = now
            return
        self._redo.clear()
        self._undo.append(UndoEntry(now, "typing" if typing else label, copy.deepcopy(doc.to_dict()), Cursor(cursor.block, cursor.offset)))
        if len(self._undo) > self.max_entries:
            self._undo.pop(0)
        self._last_typing_ts = now if typing else 0.0

    def undo(self, doc: Document, cursor: Cursor) -> Optional[Tuple[Document, Cursor]]:
        if not self._undo:
            return None
        entry = self._undo.pop()
        self._redo.append(UndoEntry(time.monotonic(), entry.label, copy.deepcopy(doc.to_dict()), Cursor(cursor.block, cursor.offset)))
        self._last_typing_ts = 0.0
        return Document.from_dict(entry.doc_snapshot), entry.cursor

    def redo(self, doc: Document, cursor: Cursor) -> Optional[Tuple[Document, Cursor]]:
        if not self._redo:
            return None
        entry = self._redo.pop()
        self._undo.append(UndoEntry(time.monotonic(), entry.label, copy.deepcopy(doc.to_dict()), Cursor(cursor.block, cursor.offset)))
        self._last_typing_ts = 0.0
        return Document.from_dict(entry.doc_snapshot), entry.cursor
