"""Crash-safe atomic storage (.TMP -> .OLD -> .BAK), .mmx native JSON, and Bubliska .SEN loader."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Tuple

from .model import Block, Document, ElementType, SceneNumber


class AtomicSaveError(RuntimeError):
    pass


def doc_digest(doc: Document) -> str:
    payload = json.dumps(doc.to_dict(), sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _side_path(path: Path, ext: str) -> Path:
    return path.with_suffix(f".{ext}")


def atomic_write_bytes(path: Path, data: bytes) -> str:
    """Crash-safe transaction: write .TMP -> fsync -> rename target->.OLD -> .TMP->target -> .OLD->.BAK."""
    tmp = _side_path(path, "TMP")
    old = _side_path(path, "OLD")
    bak = _side_path(path, "BAK")

    if path in (tmp, old, bak):
        raise AtomicSaveError("Cannot save directly to a .TMP/.OLD/.BAK transaction file.")
    if tmp.exists():
        raise AtomicSaveError(f"Leftover recovery file exists: {tmp}. Preserve or remove it before saving.")
    if old.exists():
        raise AtomicSaveError(f"Leftover backup transaction exists: {old}. Preserve or remove it before saving.")

    path.parent.mkdir(parents=True, exist_ok=True)
    existed = path.exists()

    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except OSError as exc:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise AtomicSaveError(f"Write failed; original file preserved: {exc}") from exc

    if existed:
        try:
            os.replace(path, old)
        except OSError as exc:
            tmp.unlink(missing_ok=True)
            raise AtomicSaveError(f"Could not back up original file: {exc}") from exc

    try:
        os.replace(tmp, path)
    except OSError as exc:
        if existed and old.exists():
            try:
                os.replace(old, path)
            except OSError:
                pass
        raise AtomicSaveError(f"Atomic commit failed; keep TMP/OLD for recovery: {exc}") from exc

    if existed and old.exists():
        try:
            if bak.exists():
                bak.unlink()
            os.replace(old, bak)
        except OSError:
            return "Saved; previous version preserved in .OLD."

    return "Saved."


def save_mmx(doc: Document, path: Path) -> str:
    data = (json.dumps(doc.to_dict(), indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    return atomic_write_bytes(path, data)


def load_mmx(path: Path) -> Document:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if raw.get("format") != "moviemaster-next":
        raise ValueError("Not a valid Movie Master Next (.mmx) file.")
    return Document.from_dict(raw)


def load_bubliska_sen(path: Path) -> Document:
    """Import Bubliska/movie-master .SEN v1/v2 TSV format."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError("Empty .SEN file.")
    header = lines[0].strip()
    if header in ("MOVIEMASTER 2", "WRITER 2"):
        v2 = True
    elif header in ("MOVIEMASTER 1", "WRITER 1"):
        v2 = False
    else:
        raise ValueError(f"Unrecognized .SEN header: {header!r}")

    type_map = {
        0: ElementType.SCENE,
        1: ElementType.ACTION,
        2: ElementType.CHARACTER,
        3: ElementType.DIALOGUE,
        4: ElementType.PAREN,
        5: ElementType.TRANSITION,
    }

    doc = Document()
    doc.blocks.clear()
    idx = 1
    if idx < len(lines) and lines[idx].startswith("T\t"):
        doc.meta.title = lines[idx][2:].replace("\\\\", "\\")
        idx += 1
    if idx < len(lines) and lines[idx].startswith("Y\t"):
        author = lines[idx][2:].replace("\\\\", "\\").strip()
        if author:
            doc.meta.authors = [author]
        idx += 1

    expected_scenes = 0
    if v2 and idx < len(lines) and lines[idx].startswith("N\t"):
        parts = lines[idx].split("\t")
        doc.numbering_visible = bool(int(parts[1]))
        doc.scenes_locked = bool(int(parts[2]))
        expected_scenes = int(parts[3])
        idx += 1
        for _ in range(expected_scenes):
            if idx < len(lines) and lines[idx].startswith("S\t"):
                sp = lines[idx].split("\t")
                doc.scene_registry.append(SceneNumber(base=int(sp[1]), suffix=int(sp[2])))
                idx += 1

    while idx < len(lines):
        line = lines[idx]
        idx += 1
        if not line:
            continue
        if v2:
            parts = line.split("\t", 2)
            if len(parts) < 3:
                continue
            t_code, sid, text = int(parts[0]), int(parts[1]), parts[2]
        else:
            parts = line.split("\t", 1)
            if len(parts) < 2:
                continue
            t_code, sid, text = int(parts[0]), 0, parts[1]
        text = text.replace("\\\\", "\\")
        b = Block(type=type_map.get(t_code, ElementType.ACTION), scene_id=sid)
        b.text = text
        doc.blocks.append(b)

    if not doc.blocks:
        doc.blocks.append(Block(type=ElementType.ACTION))
    doc.sync_roles()
    return doc


def recovery_path(base_dir: Path) -> Path:
    return base_dir / ".moviemaster_recovery.mmx"


def write_recovery(doc: Document, base_dir: Path) -> Path:
    rp = recovery_path(base_dir)
    tmp = rp.with_suffix(".TMP")
    data = (json.dumps(doc.to_dict(), ensure_ascii=False) + "\n").encode("utf-8")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, rp)
    return rp


def check_recovery(base_dir: Path) -> Tuple[bool, Path]:
    rp = recovery_path(base_dir)
    return rp.exists(), rp
