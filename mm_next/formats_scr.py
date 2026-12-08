"""Format detection and full round-trip codecs for DOS Movie Master v3/v4 .SCR (+ .PPG) and Windows v5 .SCR."""

from __future__ import annotations

import base64
import re
import struct
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .model import ActSegment, Block, Document, ElementType
from .pagination import paginate

TE_SENTINEL = b"~`!@#$%^&*()-+|=-TeCfMt\r\n"

# Standard DOS v3.x 12 x 3-byte SCREEN margin table: (left_col, right_col, line_spacing)
DEFAULT_V3_MARGINS: List[Tuple[int, int, int]] = [
    (0x2A, 0x42, 0x01),  # 0: Character
    (0x19, 0x3C, 0x01),  # 1: Dialogue
    (0x1E, 0x37, 0x01),  # 2: Parenthetical
    (0x1C, 0x2F, 0x01),  # 3: Dual-Left Character
    (0x14, 0x25, 0x01),  # 4: Dual-Left Dialogue
    (0x18, 0x24, 0x01),  # 5: Dual-Left Parenthetical
    (0x39, 0x4C, 0x01),  # 6: Dual-Right Character
    (0x31, 0x42, 0x01),  # 7: Dual-Right Dialogue
    (0x35, 0x41, 0x01),  # 8: Dual-Right Parenthetical
    (0x0A, 0x46, 0x01),  # 9: Slugline
    (0x0A, 0x46, 0x01),  # 10: Action
    (0x3D, 0x4B, 0x01),  # 11: Transition
]

# Additional 2 slots for DOS v4.x (14 x 4-byte records)
DEFAULT_V4_EXTRA_MARGINS: List[Tuple[int, int, int, int]] = [
    (0x0A, 0x18, 0x01, 0x00),  # 12: Shot
    (0x0A, 0x46, 0x01, 0x00),  # 13: General
]

SCENE_PREFIXES = ("INT.", "EXT.", "INT ", "EXT ", "INT./EXT", "EXT./INT", "INT/EXT", "EXT/INT", "EST.", "I/E")


class UnsupportedSCRFormat(ValueError):
    pass


def detect_format(data: bytes) -> str:
    """Content-based format detection per 02_file_format_spec.md."""
    if len(data) >= 5 and data[4] == 0x0A and data[1] == ord("."):
        ver_major = chr(data[0])
        if ver_major in ("3", "4") and chr(data[2]).isdigit() and chr(data[3]).isdigit():
            if 0xFF in data[:512]:
                return "scr-dos-v3" if ver_major == "3" else "scr-dos-v4"
    if TE_SENTINEL in data and data.startswith(b"\x11\r\n"):
        return "scr-win-v5"
    if b"Scriptware Script" in data[:128]:
        return "scr-scriptware"
    if data.startswith((b"MOVIEMASTER 1", b"MOVIEMASTER 2", b"WRITER 1", b"WRITER 2")):
        return "bubliska-sen"
    stripped = data.lstrip()
    if stripped.startswith(b"<?xml") or stripped.startswith(b"<FinalDraft"):
        if b"<FinalDraft" in stripped[:512]:
            return "fdx"
    if stripped.startswith(b"{") and b'"moviemaster-next"' in stripped[:256]:
        return "mmx"
    return "fountain"


def _transcode_to_cp(text: str, encoding: str = "cp437") -> Tuple[bytes, List[str]]:
    """Transcode UTF-8 text to DOS CP437 or Windows CP1252, normalizing smart punctuation."""
    replacements = {
        "\u2018": "'", "\u2019": "'", "\u201a": "'",
        "\u201c": '"', "\u201d": '"', "\u201e": '"',
        "\u2013": "-", "\u2014": "--", "\u2212": "-",
        "\u2026": "...", "\u00a0": " ",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    warnings: List[str] = []
    out = bytearray()
    for ch in text:
        try:
            out.extend(ch.encode(encoding))
        except UnicodeEncodeError:
            warnings.append(f"U+{ord(ch):04X} ({ch})")
            out.append(ord("?"))
    return bytes(out), warnings


def _infer_element_type(text: str, prev_type: Optional[ElementType], roles_upper: set[str]) -> ElementType:
    s = text.strip()
    if not s:
        return ElementType.ACTION
    up = s.upper()
    if any(up.startswith(p) for p in SCENE_PREFIXES):
        return ElementType.SCENE
    if s.startswith("(") and s.endswith(")") and prev_type in (ElementType.CHARACTER, ElementType.DIALOGUE):
        return ElementType.PAREN
    if (up.endswith("TO:") or up.startswith(("FADE IN", "FADE OUT", "DISSOLVE"))) and s == up and len(s) <= 30:
        return ElementType.TRANSITION
    if up in ("CONTINUED", "CONTINUED:", "(CONTINUED)", "(MORE)"):
        return ElementType.GENERAL
    if s == up and len(s) <= 36 and (s.split("(")[0].strip() in roles_upper or (prev_type != ElementType.CHARACTER and not s.endswith("."))):
        if any(c.isalpha() for c in s) and len(s.split()) <= 4:
            return ElementType.CHARACTER
    if prev_type in (ElementType.CHARACTER, ElementType.PAREN):
        return ElementType.DIALOGUE
    return ElementType.ACTION


# =====================================================================
# DOS Movie Master v3.x & v4.x .SCR Parser & Writer
# =====================================================================

def parse_dos_scr(data: bytes) -> Document:
    fmt = detect_format(data)
    if fmt not in ("scr-dos-v3", "scr-dos-v4"):
        if fmt == "scr-scriptware":
            raise UnsupportedSCRFormat("This .SCR file is a Scriptware script, not a Movie Master file.")
        raise ValueError(f"Expected DOS Movie Master v3/v4 .SCR, detected {fmt}.")

    is_v4 = fmt == "scr-dos-v4"
    version_str = data[0:4].decode("ascii")
    flags = struct.unpack_from("<H", data, 5)[0]
    seq_index = struct.unpack_from("<H", data, 7)[0]
    start_page = data[9:16].split(b"\x00", 1)[0].decode("ascii", errors="replace")
    if is_v4:
        start_scene = data[16:31].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        pos = 32
    else:
        start_scene = data[16:23].split(b"\x00", 1)[0].decode("ascii", errors="replace")
        pos = 24

    # Section 2: Inline Role Table (role_id: u8, name, 0x0A)* terminated by 0xFF
    roles: List[str] = []
    while pos < len(data) and data[pos] != 0xFF:
        _role_id = data[pos]
        pos += 1
        nl = data.find(b"\x0a", pos)
        if nl == -1:
            break
        role_name = data[pos:nl].decode("cp437", errors="replace").strip()
        if role_name and role_name != "NAME ?":
            roles.append(role_name)
        pos = nl + 1

    if pos < len(data) and data[pos] == 0xFF:
        pos += 1

    # Section 3: Format Name + Element Margin Table
    nl = data.find(b"\x0a", pos)
    format_name = ""
    if nl != -1:
        format_name = data[pos:nl].decode("ascii", errors="replace")
        pos = nl + 1

    margin_bytes_len = (14 * 4) if is_v4 else (12 * 3)
    raw_margins = data[pos : pos + margin_bytes_len]
    pos += margin_bytes_len

    # Section 4: Body Stream
    body = data[pos:]
    # Strip standard EOF trailer 0A 01 00 00 00 00 0A if present
    if body.endswith(b"\x0a\x01\x00\x00\x00\x00\x0a"):
        body = body[:-7]

    doc = Document()
    doc.blocks.clear()
    doc.roles = list(roles)
    roles_upper = {r.upper() for r in roles}

    # Parse element records from body
    cursor = 0
    prev_type: Optional[ElementType] = None
    while cursor < len(body):
        # Skip leading newlines or record markers
        if body[cursor] in (0x0A, 0x00):
            cursor += 1
            continue

        elem_type: Optional[ElementType] = None
        # Check for 3-byte record header (0x02 / 0x03 / 0x06)
        if body[cursor] in (0x02, 0x03, 0x06) and cursor + 2 < len(body):
            code, f1, f2 = body[cursor], body[cursor + 1], body[cursor + 2]
            if code == 0x02 and f1 == 0x01 and f2 == 0x01:
                # Numbered scene record: 02 01 01 <scene_num> 0A 03 00 <slugline>
                nl_s = body.find(b"\x0a", cursor + 3)
                if nl_s != -1:
                    cursor = nl_s + 1
                    if cursor + 2 <= len(body) and body[cursor] == 0x03:
                        cursor += 2
                    elem_type = ElementType.SCENE
            elif code == 0x06:
                cursor += 3
                elem_type = ElementType.GENERAL
            elif code == 0x02:
                cursor += 3
                elem_type = ElementType.ACTION
            elif code == 0x03:
                cursor += 2
                elem_type = ElementType.SCENE

        # Read text until next 0x0A or next control record
        text_buf = bytearray()
        while cursor < len(body):
            ch = body[cursor]
            if ch == 0x0A:
                cursor += 1
                # Look ahead for element transition marker (0x01/0x03)
                if cursor < len(body) and body[cursor] == 0x01:
                    cursor += 1
                    if cursor + 2 < len(body) and body[cursor] in (0x02, 0x03, 0x05):
                        cursor += 3
                break
            elif ch == 0x11:
                # Hard line break within block: flush current text if non-empty
                cursor += 1
                if text_buf:
                    s = text_buf.decode("cp437", errors="replace").strip()
                    if s:
                        inferred = elem_type or _infer_element_type(s, prev_type, roles_upper)
                        blk = Block(type=inferred)
                        blk.text = s
                        doc.blocks.append(blk)
                        prev_type = inferred
                        elem_type = None
                    text_buf.clear()
            elif ch >= 0x20:
                text_buf.append(ch)
                cursor += 1
            else:
                cursor += 1

        if text_buf:
            s = text_buf.decode("cp437", errors="replace").strip()
            if s:
                inferred = elem_type or _infer_element_type(s, prev_type, roles_upper)
                blk = Block(type=inferred)
                blk.text = s
                doc.blocks.append(blk)
                prev_type = inferred

    if not doc.blocks:
        doc.blocks.append(Block(type=ElementType.ACTION))

    doc.legacy_scr = {
        "variant": fmt,
        "version": version_str,
        "flags": flags,
        "seqIndex": seq_index,
        "startPage": start_page or "1",
        "startScene": start_scene or "1",
        "formatName": format_name or "SCREEN",
        "marginsB64": base64.b64encode(raw_margins).decode("ascii"),
    }
    doc.sync_roles()
    return doc


def serialize_dos_scr(
    doc: Document,
    version: str = "3.09",
    start_page: str = "1",
    start_scene: str = "1",
    seq_index: int = 0,
) -> Tuple[bytes, List[str]]:
    """Serialize a Document (or segment) to a valid DOS Movie Master v3.x or v4.x .SCR binary."""
    is_v4 = version.startswith("4.")
    warnings: List[str] = []
    out = bytearray()

    # Section 1: Header (24 bytes v3 / 32 bytes v4)
    ver_bytes = version[:4].ljust(4, "0").encode("ascii")
    out.extend(ver_bytes)
    out.append(0x0A)
    flags = 1 if seq_index > 0 else 0
    out.extend(struct.pack("<HH", flags, seq_index))

    pg_bytes = start_page.encode("ascii", errors="replace")[:6]
    out.extend(pg_bytes.ljust(7, b"\x00"))
    sc_len = 15 if is_v4 else 7
    sc_bytes = start_scene.encode("ascii", errors="replace")[: sc_len - 1]
    out.extend(sc_bytes.ljust(sc_len, b"\x00"))
    out.append(0x0A)

    # Section 2: Inline Role Table
    roles = list(doc.roles) if doc.roles else ["NAME ?"]
    for idx, role in enumerate(roles[:254]):
        r_bytes, w = _transcode_to_cp(role.upper(), "cp437")
        warnings.extend(w)
        out.append(idx)
        out.extend(r_bytes)
        out.append(0x0A)
    out.append(0xFF)

    # Section 3: Format Name + Element Margin Table
    legacy = doc.legacy_scr or {}
    fmt_name = str(legacy.get("formatName", "SCREEN"))
    out.extend(fmt_name.encode("ascii", errors="replace"))
    out.append(0x0A)

    expected_len = (14 * 4) if is_v4 else (12 * 3)
    raw_margins: Optional[bytes] = None
    if legacy.get("marginsB64"):
        candidate = base64.b64decode(legacy["marginsB64"])
        if len(candidate) == expected_len:
            raw_margins = candidate

    if raw_margins is not None:
        out.extend(raw_margins)
    else:
        for l_col, r_col, sp in DEFAULT_V3_MARGINS:
            out.extend(bytes([l_col, r_col, sp]))
            if is_v4:
                out.append(0x00)
        if is_v4:
            for l_col, r_col, sp, fl in DEFAULT_V4_EXTRA_MARGINS:
                out.extend(bytes([l_col, r_col, sp, fl]))

    # Section 4: Body Stream
    for b_idx, blk in enumerate(doc.blocks):
        txt = blk.display_text()
        encoded, w = _transcode_to_cp(txt, "cp437")
        warnings.extend(w)
        if blk.type == ElementType.SCENE:
            slabel = doc.scene_label(b_idx)
            out.extend(b"\x02\x01\x01")
            out.extend(slabel.encode("ascii", errors="replace"))
            out.append(0x0A)
            out.extend(b"\x03\x00")
            out.extend(encoded)
            out.append(0x0A)
        elif blk.type == ElementType.GENERAL:
            out.extend(b"\x06\x00\x00")
            out.extend(encoded)
            out.append(0x0A)
        else:
            out.extend(b"\x02\x00\x00")
            out.extend(encoded)
            out.append(0x0A)

    # Section 5: EOF Trailer
    out.extend(b"\x0a\x01\x00\x00\x00\x00\x0a")
    return bytes(out), warnings


def load_dos_ppg_project(ppg_path: Path) -> Document:
    """Load a DOS Movie Master .PPG manifest and merge its 1..16 .SCR segments into one Document."""
    lines = [ln.strip() for ln in ppg_path.read_text(encoding="cp437", errors="replace").splitlines() if ln.strip()]
    scr_files = [ln for ln in lines if ln.upper().endswith(".SCR")]
    if not scr_files:
        raise ValueError("No .SCR segment entries found in .PPG manifest.")

    merged = Document()
    merged.blocks.clear()
    merged.segments.clear()
    roles_seen: set[str] = set()

    for idx, rel_name in enumerate(scr_files[:16]):
        seg_path = ppg_path.parent / rel_name
        seg_doc = parse_dos_scr(seg_path.read_bytes())
        if seg_doc.blocks:
            merged.segments.append(
                ActSegment(id=f"seg-{idx+1}", title=Path(rel_name).stem, start_block_id=seg_doc.blocks[0].id)
            )
            merged.blocks.extend(seg_doc.blocks)
        for r in seg_doc.roles:
            if r.upper() not in roles_seen:
                roles_seen.add(r.upper())
                merged.roles.append(r)
        if idx == 0:
            merged.legacy_scr = seg_doc.legacy_scr

    if not merged.blocks:
        merged.blocks.append(Block(type=ElementType.ACTION))
    return merged


def export_dos_ppg_project(
    doc: Document,
    out_dir: Path,
    base_name: str = "SCRIPT",
    version: str = "3.09",
    max_pages_per_segment: int = 40,
) -> Tuple[Path, List[Path], List[str]]:
    """Export Document to 1..16 DOS 8.3 .SCR files + .PPG manifest (splitting by Ritual segments or page cap)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^A-Z0-9]", "", base_name.upper())[:6] or "SCRIPT"
    layout = paginate(doc)

    # Determine block ranges per segment
    ranges: List[Tuple[int, int, int]] = []  # (start_block, end_block, start_page)
    if doc.segments:
        id_to_idx = {b.id: idx for idx, b in enumerate(doc.blocks)}
        for s_i, seg in enumerate(doc.segments[:16]):
            sb = id_to_idx.get(seg.start_block_id, 0)
            eb = id_to_idx.get(doc.segments[s_i + 1].start_block_id, len(doc.blocks)) if s_i + 1 < len(doc.segments) else len(doc.blocks)
            first_row = layout.block_first_row.get(sb, 0)
            sp = layout.rows[first_row].page_index + 1 if layout.rows else 1
            ranges.append((sb, eb, sp))
    else:
        # Auto-split at max_pages_per_segment boundaries
        cur_start = 0
        cur_page_start = 1
        for bi in range(len(doc.blocks)):
            r_idx = layout.block_first_row.get(bi, 0)
            p_num = layout.rows[r_idx].page_index + 1 if layout.rows else 1
            if p_num - cur_page_start >= max_pages_per_segment and bi > cur_start and len(ranges) < 15:
                ranges.append((cur_start, bi, cur_page_start))
                cur_start = bi
                cur_page_start = p_num
        ranges.append((cur_start, len(doc.blocks), cur_page_start))

    written_scrs: List[Path] = []
    all_warnings: List[str] = []
    scene_counter = 1
    for idx, (sb, eb, sp) in enumerate(ranges[:16]):
        seg_doc = Document(
            meta=doc.meta,
            blocks=doc.blocks[sb:eb] or [Block(type=ElementType.ACTION)],
            roles=list(doc.roles),
            legacy_scr=doc.legacy_scr,
        )
        raw, w = serialize_dos_scr(
            seg_doc,
            version=version,
            start_page=str(sp),
            start_scene=str(scene_counter),
            seq_index=idx + 1,
        )
        all_warnings.extend(w)
        scene_counter += seg_doc.scene_count()
        scr_name = f"{stem}{idx+1:02d}.SCR"
        scr_path = out_dir / scr_name
        scr_path.write_bytes(raw)
        written_scrs.append(scr_path)

    ppg_path = out_dir / f"{stem}.PPG"
    ppg_path.write_text("\r\n".join(p.name for p in written_scrs) + "\r\n", encoding="ascii")
    return ppg_path, written_scrs, all_warnings


# =====================================================================
# Windows Movie Master v5.x .SCR (TE Edit Control) Parser & Writer
# =====================================================================

def parse_win_v5_scr(data: bytes) -> Document:
    idx = data.find(TE_SENTINEL)
    if idx == -1:
        raise ValueError("Missing Movie Master v5 TE Control sentinel (=-TeCfMt).")

    text_part = data[:idx]
    meta_part = data[idx + len(TE_SENTINEL) :]

    # Extract uppercase character roles embedded in TE metadata (heuristic: uppercase words near Courier/Normal)
    meta_strings = [m.group().decode("ascii") for m in re.finditer(rb"[A-Z][A-Z0-9 '.-]{1,24}", meta_part)]
    ignore_tokens = {"COURIER", "NORMAL", "MORE", "CONT'D", "SCREEN", "DEFAULT", "PARAGRAPH", "FONT", "TECFMT"}
    roles: List[str] = []
    for tok in meta_strings:
        t = tok.strip()
        if t and t not in ignore_tokens and t.isalpha() and len(t) >= 2 and t not in roles:
            roles.append(t)

    # Strip leading header/footer framing (between 0x11 ... 0x10 ... 0x10)
    body_bytes = text_part
    last_hdr = body_bytes.rfind(b"\x10\r\n", 0, min(len(body_bytes), 256))
    if last_hdr != -1:
        body_bytes = body_bytes[last_hdr + 3 :]

    # Split paragraphs on 0x15 0x0D 0x0A
    raw_paras = body_bytes.split(b"\x15\r\n")
    doc = Document()
    doc.blocks.clear()
    doc.roles = list(roles)
    roles_upper = {r.upper() for r in roles}

    prev_type: Optional[ElementType] = None
    for rp in raw_paras:
        page_break = b"\x0c" in rp
        cleaned = rp.replace(b"\x0c", b"").replace(b"\x11", b"").replace(b"\x10", b"")
        # Soft wraps (0x0D 0x0A without 0x15) join into single paragraph text
        cleaned = cleaned.replace(b"\r\n", b" ").strip()
        if not cleaned:
            continue
        text = re.sub(r" {2,}", " ", cleaned.decode("cp1252", errors="replace")).strip()
        etype = _infer_element_type(text, prev_type, roles_upper)
        blk = Block(type=etype, page_break_before=page_break)
        blk.text = text
        doc.blocks.append(blk)
        prev_type = etype

    if not doc.blocks:
        doc.blocks.append(Block(type=ElementType.ACTION))

    doc.legacy_scr = {
        "variant": "scr-win-v5",
        "version": "5.0",
        "teHeaderB64": base64.b64encode(text_part[: last_hdr + 3] if last_hdr != -1 else b"\x11\r\n1.    \x15\r\n\x11\r\n\x10\r\n\x10\r\n").decode("ascii"),
        "teMetaB64": base64.b64encode(meta_part).decode("ascii"),
    }
    doc.sync_roles()
    return doc


def serialize_win_v5_scr(doc: Document) -> Tuple[bytes, List[str]]:
    """Serialize Document to Windows Movie Master v5.x .SCR format (preserving TE metadata on round-trip)."""
    warnings: List[str] = []
    legacy = doc.legacy_scr if (doc.legacy_scr and doc.legacy_scr.get("variant") == "scr-win-v5") else {}

    out = bytearray()
    if legacy.get("teHeaderB64"):
        out.extend(base64.b64decode(legacy["teHeaderB64"]))
    else:
        out.extend(b"\x11\r\n1.    \x15\r\n\x15\r\n\x11\r\n\x10\r\n\x15\r\n\x10\r\n")

    for blk in doc.blocks:
        if blk.page_break_before:
            out.append(0x0C)
        encoded, w = _transcode_to_cp(blk.display_text(), "cp1252")
        warnings.extend(w)
        out.extend(encoded)
        out.extend(b"\x15\r\n")

    out.extend(TE_SENTINEL)
    if legacy.get("teMetaB64"):
        out.extend(base64.b64decode(legacy["teMetaB64"]))
    else:
        # Minimal valid TE Control metadata block with Courier font & CONT'D/MORE tokens
        out.extend(b"\x01\x00\x00\x07\x00\x02" + b"\x00" * 16)
        out.extend(b"Courier\x00Default Paragraph Font\x00Normal\x00")
        for r in doc.roles:
            rb, _ = _transcode_to_cp(r.upper(), "cp1252")
            out.extend(rb + b"\x00")
        out.extend(b"CONT'D\x00MORE\x00")
    return bytes(out), warnings
