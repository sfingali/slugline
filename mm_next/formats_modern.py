"""Fountain, Final Draft (.fdx) XML, and zero-dependency PDF 1.4 round-trip codecs."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .model import (
    ActSegment,
    Block,
    Document,
    ElementType,
    RevisionSet,
    SceneNumber,
    StyledRun,
    new_id,
)
from .pagination import PaginatedLayout, paginate
from .pdf_ttf import PDFUnicodeFontEncoder, TrueTypeFont, load_ttf_family

SCENE_PREFIXES = ("INT./EXT", "INT/EXT", "EXT./INT", "EXT/INT", "INT.", "EXT.", "INT ", "EXT ", "EST.", "I/E")


# =====================================================================
# Inline Fountain Emphasis Parser & Serializer
# =====================================================================

_INLINE_RE = re.compile(r"(\*\*\*[^*]+\*\*\*|\*\*[^*]+\*\*|\*[^*]+\*|_[^_]+_)")


def parse_fountain_runs(text: str) -> List[StyledRun]:
    runs: List[StyledRun] = []
    pos = 0
    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            runs.append(StyledRun(text=text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith("***") and tok.endswith("***"):
            runs.append(StyledRun(text=tok[3:-3], bold=True, italic=True))
        elif tok.startswith("**") and tok.endswith("**"):
            runs.append(StyledRun(text=tok[2:-2], bold=True))
        elif tok.startswith("*") and tok.endswith("*"):
            runs.append(StyledRun(text=tok[1:-1], italic=True))
        elif tok.startswith("_") and tok.endswith("_"):
            runs.append(StyledRun(text=tok[1:-1], underline=True))
        pos = m.end()
    if pos < len(text):
        runs.append(StyledRun(text=text[pos:]))
    return runs or [StyledRun(text="")]


def serialize_fountain_runs(runs: List[StyledRun]) -> str:
    parts: List[str] = []
    for r in runs:
        t = r.text
        if not t:
            continue
        if r.underline:
            t = f"_{t}_"
        if r.bold and r.italic:
            t = f"***{t}***"
        elif r.bold:
            t = f"**{t}**"
        elif r.italic:
            t = f"*{t}*"
        parts.append(t)
    return "".join(parts)


# =====================================================================
# Fountain Parser & Exporter
# =====================================================================

def _is_scene_heading(line: str) -> bool:
    up = line.upper()
    return any(up.startswith(p) for p in SCENE_PREFIXES)


def _is_uppercase_cue(line: str) -> bool:
    head = line.split("(")[0].strip()
    letters = [c for c in head if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def parse_fountain(text: str) -> Document:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    # Strip boneyards /* ... */ and notes [[ ... ]]
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"\[\[.*?\]\]", "", text, flags=re.S)

    lines = text.split("\n")
    doc = Document()
    doc.blocks.clear()

    # Title page key: value block at top
    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    title_keys = {"title", "credit", "author", "authors", "source", "draft date", "contact"}
    if i < len(lines) and ":" in lines[i]:
        k0 = lines[i].split(":", 1)[0].strip().lower()
        if k0 in title_keys:
            cur_key = ""
            while i < len(lines):
                ln = lines[i]
                i += 1
                if not ln.strip():
                    break
                if ":" in ln and not ln[0].isspace():
                    k, v = ln.split(":", 1)
                    cur_key = k.strip().lower()
                    val = v.strip()
                else:
                    val = ln.strip()
                if not val:
                    continue
                if cur_key == "title":
                    doc.meta.title = (doc.meta.title + " " + val).strip()
                elif cur_key == "credit":
                    doc.meta.credit = val
                elif cur_key in ("author", "authors"):
                    doc.meta.authors.append(val)
                elif cur_key == "source":
                    doc.meta.source = val
                elif cur_key == "draft date":
                    doc.meta.draft_date = val
                elif cur_key == "contact":
                    doc.meta.contact = val

    blank = True
    in_dialogue = False
    pending_segment_title: Optional[str] = None
    last_char_block_idx: Optional[int] = None

    while i < len(lines):
        raw = lines[i]
        i += 1
        s = raw.strip()
        if not s:
            blank = True
            in_dialogue = False
            continue
        if s == "===":
            # Hard page break applied to next block
            if doc.blocks:
                pass
            blank = True
            in_dialogue = False
            continue
        if s.startswith("#"):
            pending_segment_title = s.lstrip("#").strip() or "ACT"
            blank = True
            in_dialogue = False
            continue
        if s.startswith("="):
            blank = True
            continue

        btype = ElementType.ACTION
        dual_right = False
        scene_num_label: Optional[str] = None

        if s.startswith(".") and len(s) > 1 and s[1] != ".":
            btype = ElementType.SCENE
            s = s[1:].strip()
        elif s.startswith("@"):
            btype = ElementType.CHARACTER
            s = s[1:].strip()
        elif s.startswith("!"):
            btype = ElementType.ACTION
            s = s[1:].strip()
        elif s.startswith(">") and s.endswith("<") and len(s) > 2:
            btype = ElementType.GENERAL
            s = s[1:-1].strip()
        elif s.startswith(">"):
            btype = ElementType.TRANSITION
            s = s[1:].strip()
        elif s.startswith("~"):
            btype = ElementType.GENERAL
            s = s[1:].strip()
        elif _is_scene_heading(s):
            btype = ElementType.SCENE
        elif blank and s.endswith("TO:") and _is_uppercase_cue(s):
            btype = ElementType.TRANSITION
        elif blank and _is_uppercase_cue(s) and i < len(lines) and lines[i].strip():
            btype = ElementType.CHARACTER
        elif in_dialogue:
            btype = ElementType.PAREN if s.startswith("(") else ElementType.DIALOGUE

        if btype == ElementType.SCENE:
            m = re.search(r"\s*#([0-9A-Za-z]+)#\s*$", s)
            if m:
                scene_num_label = m.group(1).upper()
                s = s[: m.start()].strip()

        if btype == ElementType.CHARACTER:
            if s.endswith("^"):
                dual_right = True
                s = s[:-1].strip()
            in_dialogue = True
        elif btype not in (ElementType.DIALOGUE, ElementType.PAREN):
            in_dialogue = False

        blk = Block(type=btype, runs=parse_fountain_runs(s))
        blk.normalize_runs()

        if scene_num_label:
            parsed_sn = SceneNumber.parse(scene_num_label)
            if parsed_sn:
                sid = doc.register_scene_number(parsed_sn.base, parsed_sn.suffix)
                if sid:
                    blk.scene_id = sid

        # Wire Dual Dialogue pairing with preceding CHARACTER..DIALOGUE group
        if btype == ElementType.CHARACTER and dual_right and last_char_block_idx is not None:
            gid = new_id("dual")
            for k in range(last_char_block_idx, len(doc.blocks)):
                if doc.blocks[k].type in (ElementType.CHARACTER, ElementType.PAREN, ElementType.DIALOGUE):
                    doc.blocks[k].dual_group = gid
                    doc.blocks[k].dual_side = "left"
            blk.dual_group = gid
            blk.dual_side = "right"
        elif btype in (ElementType.PAREN, ElementType.DIALOGUE) and doc.blocks and doc.blocks[-1].dual_side == "right":
            blk.dual_group = doc.blocks[-1].dual_group
            blk.dual_side = "right"

        if btype == ElementType.CHARACTER and not dual_right:
            last_char_block_idx = len(doc.blocks)

        doc.blocks.append(blk)
        if pending_segment_title:
            doc.segments.append(
                ActSegment(id=f"seg-{len(doc.segments)+1}", title=pending_segment_title, start_block_id=blk.id)
            )
            pending_segment_title = None
        blank = False

    if not doc.blocks:
        doc.blocks.append(Block(type=ElementType.ACTION))
    if doc.scene_registry:
        doc.scenes_locked = True
        doc.numbering_visible = True
        for idx, b in enumerate(doc.blocks):
            if b.type == ElementType.SCENE and b.scene_id == 0:
                doc.assign_locked_scene_id(idx)
    doc.sync_roles()
    return doc


def serialize_fountain(doc: Document) -> str:
    out: List[str] = []
    if doc.meta.title:
        out.append(f"Title: {doc.meta.title}")
        if doc.meta.credit:
            out.append(f"Credit: {doc.meta.credit}")
        if doc.meta.authors:
            out.append(f"Author: {', '.join(doc.meta.authors)}")
        if doc.meta.source:
            out.append(f"Source: {doc.meta.source}")
        if doc.meta.draft_date:
            out.append(f"Draft date: {doc.meta.draft_date}")
        if doc.meta.contact:
            out.append(f"Contact: {doc.meta.contact}")
        out.append("")

    seg_by_block = {s.start_block_id: s.title for s in doc.segments}
    for idx, blk in enumerate(doc.blocks):
        if blk.id in seg_by_block:
            out.append(f"# {seg_by_block[blk.id]}")
            out.append("")
        if blk.page_break_before:
            out.append("===")
            out.append("")
        if idx > 0 and blk.type not in (ElementType.DIALOGUE, ElementType.PAREN):
            out.append("")
        txt = serialize_fountain_runs(blk.runs)
        if blk.type == ElementType.SCENE:
            prefix = "" if _is_scene_heading(txt) else "."
            suffix = f" #{doc.scene_label(idx)}#" if doc.numbering_visible else ""
            out.append(f"{prefix}{txt.upper()}{suffix}")
        elif blk.type == ElementType.CHARACTER:
            caret = " ^" if blk.dual_side == "right" else ""
            out.append(f"@{txt.upper()}{caret}")
        elif blk.type == ElementType.PAREN:
            if not txt.startswith("("):
                txt = f"({txt})"
            out.append(txt)
        elif blk.type == ElementType.DIALOGUE:
            out.append(txt)
        elif blk.type == ElementType.TRANSITION:
            out.append(f"> {txt.upper()}")
        elif blk.type == ElementType.SHOT:
            out.append(f"!{txt.upper()}")
        else:
            out.append(f"!{txt}")
    return "\n".join(out) + "\n"


# =====================================================================
# Final Draft (.fdx) XML Parser & Serializer
# =====================================================================

FDX_TO_ELEM: Dict[str, ElementType] = {
    "Scene Heading": ElementType.SCENE,
    "Action": ElementType.ACTION,
    "Character": ElementType.CHARACTER,
    "Parenthetical": ElementType.PAREN,
    "Dialogue": ElementType.DIALOGUE,
    "Transition": ElementType.TRANSITION,
    "Shot": ElementType.SHOT,
    "General": ElementType.GENERAL,
}
ELEM_TO_FDX: Dict[ElementType, str] = {v: k for k, v in FDX_TO_ELEM.items()}


def _parse_fdx_paragraph(p_el: ET.Element, dual_group: Optional[str] = None, dual_side: Optional[str] = None) -> Block:
    ptype = FDX_TO_ELEM.get(p_el.attrib.get("Type", "Action"), ElementType.ACTION)
    runs: List[StyledRun] = []
    for t_el in p_el.findall("Text"):
        txt = t_el.text or ""
        style = t_el.attrib.get("Style", "")
        runs.append(
            StyledRun(
                text=txt,
                bold="Bold" in style,
                italic="Italic" in style,
                underline="Underline" in style,
            )
        )
    blk = Block(
        type=ptype,
        runs=runs,
        dual_group=dual_group,
        dual_side=dual_side,
        revision_id=p_el.attrib.get("RevisionID"),
    )
    blk.normalize_runs()
    return blk


def parse_fdx(xml_text: str) -> Document:
    root = ET.fromstring(xml_text)
    if root.tag != "FinalDraft":
        raise ValueError("Root XML tag is not <FinalDraft>.")

    doc = Document()
    doc.blocks.clear()

    # Revisions
    revs_el = root.find("Revisions")
    if revs_el is not None:
        doc.revision_sets.clear()
        active_id = revs_el.attrib.get("ActiveSet")
        for r_el in revs_el.findall("Revision"):
            rid = r_el.attrib.get("ID", new_id("rev"))
            doc.revision_sets.append(
                RevisionSet(
                    id=rid,
                    name=r_el.attrib.get("Name", "Revision"),
                    color=r_el.attrib.get("Color", "#FFFFFF"),
                    mark=r_el.attrib.get("Mark", "*"),
                    date=r_el.attrib.get("Date", ""),
                )
            )
        doc.active_revision_id = active_id
        doc.revision_mode = bool(active_id)

    # Content
    content = root.find("Content")
    if content is not None:
        for p_el in content.findall("Paragraph"):
            dd_el = p_el.find("DualDialogue")
            if dd_el is not None:
                gid = new_id("dual")
                inner_ps = dd_el.findall("Paragraph")
                side = "left"
                saw_first_char = False
                for ip in inner_ps:
                    if ip.attrib.get("Type") == "Character":
                        if saw_first_char:
                            side = "right"
                        saw_first_char = True
                    doc.blocks.append(_parse_fdx_paragraph(ip, dual_group=gid, dual_side=side))
                continue

            blk = _parse_fdx_paragraph(p_el)
            num_attr = p_el.attrib.get("Number")
            if blk.type == ElementType.SCENE and num_attr:
                sn = SceneNumber.parse(num_attr)
                if sn:
                    sid = doc.register_scene_number(sn.base, sn.suffix)
                    if sid:
                        blk.scene_id = sid
            doc.blocks.append(blk)

    # Title Page (best-effort)
    tp = root.find("TitlePage/Content")
    if tp is not None:
        texts = ["".join(t.text or "" for t in p.findall("Text")).strip() for p in tp.findall("Paragraph")]
        non_empty = [t for t in texts if t]
        if non_empty:
            doc.meta.title = non_empty[0]
        if len(non_empty) >= 3:
            doc.meta.credit = non_empty[1]
            doc.meta.authors = [non_empty[2]]

    if not doc.blocks:
        doc.blocks.append(Block(type=ElementType.ACTION))
    if doc.scene_registry:
        doc.scenes_locked = True
        doc.numbering_visible = True
    doc.sync_roles()
    return doc


def _append_fdx_paragraph(parent: ET.Element, doc: Document, idx: int, blk: Block) -> None:
    attrib: Dict[str, str] = {"Type": ELEM_TO_FDX.get(blk.type, "Action")}
    if blk.type == ElementType.SCENE and doc.numbering_visible:
        attrib["Number"] = doc.scene_label(idx)
    if blk.revision_id:
        attrib["RevisionID"] = blk.revision_id
    p_el = ET.SubElement(parent, "Paragraph", attrib)
    runs = blk.runs if blk.runs else [StyledRun(text="")]
    for r in runs:
        styles: List[str] = []
        if r.bold:
            styles.append("Bold")
        if r.italic:
            styles.append("Italic")
        if r.underline:
            styles.append("Underline")
        t_attr = {"Style": "+".join(styles)} if styles else {}
        t_el = ET.SubElement(p_el, "Text", t_attr)
        t_el.text = r.text


def serialize_fdx(doc: Document) -> str:
    root = ET.Element("FinalDraft", {"DocumentType": "Script", "Template": "No", "Version": "5"})
    content = ET.SubElement(root, "Content")

    i = 0
    n = len(doc.blocks)
    while i < n:
        blk = doc.blocks[i]
        if blk.dual_group:
            gid = blk.dual_group
            wrap_p = ET.SubElement(content, "Paragraph")
            dd = ET.SubElement(wrap_p, "DualDialogue")
            while i < n and doc.blocks[i].dual_group == gid:
                _append_fdx_paragraph(dd, doc, i, doc.blocks[i])
                i += 1
        else:
            _append_fdx_paragraph(content, doc, i, blk)
            i += 1

    # Revisions
    revs = ET.SubElement(
        root,
        "Revisions",
        {"ActiveSet": doc.active_revision_id or "", "Location": "7.75", "RevisionMode": "Yes" if doc.revision_mode else "No"},
    )
    for rs in doc.revision_sets:
        ET.SubElement(revs, "Revision", {"ID": rs.id, "Name": rs.name, "Color": rs.color, "Mark": rs.mark, "Date": rs.date})

    # TitlePage
    if doc.meta.title:
        tp = ET.SubElement(root, "TitlePage")
        tp_c = ET.SubElement(tp, "Content")
        for line in [doc.meta.title, doc.meta.credit, ", ".join(doc.meta.authors), doc.meta.source, doc.meta.draft_date]:
            if line:
                p = ET.SubElement(tp_c, "Paragraph", {"Alignment": "Center"})
                t = ET.SubElement(p, "Text")
                t.text = line

    ET.indent(root, space="  ")
    return '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>\n' + ET.tostring(root, encoding="unicode") + "\n"


# =====================================================================
# Zero-Dependency Hollywood PDF 1.4 Generator
# =====================================================================

def _pdf_escape(text: str) -> str:
    # Latin-1 safe escaping for Standard Type1 Courier
    safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _hex_to_rgb(hex_color: str) -> Tuple[float, float, float]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (1.0, 1.0, 1.0)
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0)


def _font_for_run(bold: bool, italic: bool) -> str:
    if bold and italic:
        return "/F4"
    if bold:
        return "/F2"
    if italic:
        return "/F3"
    return "/F1"


def _append_ttf_face_objects(
    objects: List[bytes],
    ttf: TrueTypeFont,
    encoder: PDFUnicodeFontEncoder,
    cmap_name: str,
) -> int:
    """Append Type0/CIDFontType2/FontDescriptor/CIDToGIDMap/FontFile2/ToUnicode objects.

    Returns the 1-based PDF object number of the Type0 font dictionary.
    """
    base = len(objects) + 1
    m = ttf.metrics
    cid2gid = encoder.build_cid_to_gid_map()
    tounicode = encoder.build_to_unicode_cmap(cmap_name=cmap_name)
    w_entry = encoder.build_widths_entry()
    compressed_ttf = zlib.compress(ttf.raw_bytes, 6)

    # base + 0: Type0 Font
    objects.append(
        f"<< /Type /Font /Subtype /Type0 /BaseFont /{m.font_name} /Encoding /Identity-H "
        f"/DescendantFonts [{base + 1} 0 R] /ToUnicode {base + 5} 0 R >>".encode("ascii")
    )
    # base + 1: CIDFontType2
    objects.append(
        f"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /{m.font_name} "
        f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> "
        f"/FontDescriptor {base + 2} 0 R /DW {m.default_width}{w_entry} /CIDToGIDMap {base + 3} 0 R >>".encode("ascii")
    )
    # base + 2: FontDescriptor
    bx0, by0, bx1, by1 = m.bbox
    objects.append(
        f"<< /Type /FontDescriptor /FontName /{m.font_name} /Flags {m.flags} "
        f"/FontBBox [{bx0} {by0} {bx1} {by1}] /ItalicAngle {m.italic_angle:g} "
        f"/Ascent {m.ascent} /Descent {m.descent} /CapHeight {m.cap_height} "
        f"/StemV {m.stem_v} /FontFile2 {base + 4} 0 R >>".encode("ascii")
    )
    # base + 3: CIDToGIDMap stream
    objects.append(f"<< /Length {len(cid2gid)} >>\nstream\n".encode("ascii") + cid2gid + b"\nendstream")
    # base + 4: FontFile2 stream (FlateDecode)
    objects.append(
        f"<< /Filter /FlateDecode /Length {len(compressed_ttf)} /Length1 {len(ttf.raw_bytes)} >>\nstream\n".encode("ascii")
        + compressed_ttf
        + b"\nendstream"
    )
    # base + 5: ToUnicode CMap stream
    objects.append(f"<< /Length {len(tounicode)} >>\nstream\n".encode("ascii") + tounicode + b"endstream")
    return base


def export_pdf(
    doc: Document,
    path: Path,
    *,
    revised_only: bool = False,
    tint_revised_pages: bool = False,
    layout: Optional[PaginatedLayout] = None,
    font_path: Optional[Path] = None,
) -> int:
    """Export industry-standard 12pt Courier PDF 1.4 with embedded Courier Prime TTF (Unicode).

    When all 4 Courier Prime TTF weights (Regular, Bold, Italic, BoldItalic) are available,
    embeds all 4 as distinct Type0/CIDFontType2 faces (/F1../F4). If only Regular is present,
    falls back cleanly to single-face TTF with synthetic bold/oblique transforms. If no TTF
    is available, falls back cleanly to Standard Type1 Courier.
    Returns number of exported PDF pages.
    """
    if layout is None:
        layout = paginate(doc)

    selected_pages = [p for p in layout.pages if (not revised_only or p.has_revisions)]
    has_title = bool(doc.meta.title) and not revised_only
    total_pages = len(selected_pages) + (1 if has_title else 0)
    if total_pages == 0:
        selected_pages = layout.pages[:1]
        total_pages = len(selected_pages)

    family = load_ttf_family(font_path)
    ttf_faces: List[Tuple[str, TrueTypeFont, PDFUnicodeFontEncoder]] = []
    encoders: Dict[str, PDFUnicodeFontEncoder] = {}
    four_face_ttf = False
    if family is not None:
        if family.has_all_four:
            four_face_ttf = True
            for fk, face_ttf in family.as_four_faces():
                enc = PDFUnicodeFontEncoder(face_ttf)
                ttf_faces.append((fk, face_ttf, enc))
                encoders[fk] = enc
        else:
            enc = PDFUnicodeFontEncoder(family.regular)
            ttf_faces.append(("/F1", family.regular, enc))
            encoders["/F1"] = enc

    def pdf_text_cmd(
        x_pt: float,
        y_pt: float,
        txt: str,
        *,
        bold: bool = False,
        italic: bool = False,
        underline: bool = False,
    ) -> str:
        if not txt:
            return ""
        if four_face_ttf:
            font = _font_for_run(bold, italic)
            hex_str = encoders[font].encode_hex(txt)
            cmd = f"BT {font} 12 Tf 1 0 0 1 {x_pt:.1f} {y_pt:.1f} Tm {hex_str} Tj ET\n"
            if underline:
                w = len(txt) * 7.2
                cmd += f"q 0 0 0 RG 0.6 w {x_pt:.1f} {y_pt - 2.0:.1f} m {x_pt + w:.1f} {y_pt - 2.0:.1f} l S Q\n"
            return cmd

        if encoders:
            hex_str = encoders["/F1"].encode_hex(txt)
            shear = "0.21" if italic else "0"
            if bold:
                cmd = (
                    f"q 0 0 0 RG 0.4 w BT /F1 12 Tf 2 Tr "
                    f"1 0 {shear} 1 {x_pt:.1f} {y_pt:.1f} Tm {hex_str} Tj ET Q\n"
                )
            else:
                cmd = f"BT /F1 12 Tf 1 0 {shear} 1 {x_pt:.1f} {y_pt:.1f} Tm {hex_str} Tj ET\n"
            if underline:
                w = len(txt) * 7.2
                cmd += f"q 0 0 0 RG 0.6 w {x_pt:.1f} {y_pt - 2.0:.1f} m {x_pt + w:.1f} {y_pt - 2.0:.1f} l S Q\n"
            return cmd

        font = _font_for_run(bold, italic)
        cmd = f"BT {font} 12 Tf 1 0 0 1 {x_pt:.1f} {y_pt:.1f} Tm ({_pdf_escape(txt)}) Tj ET\n"
        if underline:
            w = len(txt) * 7.2
            cmd += f"0.6 w {x_pt:.1f} {y_pt - 2.0:.1f} m {x_pt + w:.1f} {y_pt - 2.0:.1f} l S\n"
        return cmd

    def emit_block_runs(blk: Block, start: int, end: int, x_start: float, y_pt: float) -> List[str]:
        out_cmds: List[str] = []
        x = x_start
        pos = 0
        is_upper = blk.type in (ElementType.SCENE, ElementType.CHARACTER, ElementType.TRANSITION, ElementType.SHOT)
        for run in blk.runs:
            r_end = pos + len(run.text)
            if r_end > start and pos < end:
                ls = max(0, start - pos)
                le = min(len(run.text), end - pos)
                seg = run.text[ls:le]
                if is_upper:
                    seg = seg.upper()
                out_cmds.append(
                    pdf_text_cmd(x, y_pt, seg, bold=run.bold, italic=run.italic, underline=run.underline)
                )
                x += len(seg) * 7.2
            pos = r_end
        return out_cmds

    stream_encoding = "ascii" if ttf_faces else "latin-1"
    page_streams: List[bytes] = []

    # Optional Title Page
    if has_title:
        cmds: List[str] = ["0 0 0 rg\n"]
        y = 480.0
        for line, bold_flag, italic_flag in [
            (doc.meta.title.upper(), True, False),
            ("", False, False),
            (doc.meta.credit, False, False),
            (", ".join(doc.meta.authors), False, False),
            ("", False, False),
            (doc.meta.source, False, True),
        ]:
            if line:
                x = max(72.0, 306.0 - len(line) * 3.6)
                cmds.append(pdf_text_cmd(x, y, line, bold=bold_flag, italic=italic_flag))
            y -= 18.0
        if doc.meta.draft_date:
            cmds.append(pdf_text_cmd(108.0, 108.0, doc.meta.draft_date))
        if doc.meta.contact:
            cmds.append(pdf_text_cmd(108.0, 90.0, doc.meta.contact))
        page_streams.append("".join(cmds).encode(stream_encoding))

    # Script Pages
    for pinfo in selected_pages:
        cmds = []
        if tint_revised_pages and pinfo.has_revisions and pinfo.revision_color and pinfo.revision_color.upper() != "#FFFFFF":
            r, g, b = _hex_to_rgb(pinfo.revision_color)
            cmds.append(f"{r:.3f} {g:.3f} {b:.3f} rg 0 0 612 792 re f\n")
        cmds.append("0 0 0 rg\n")

        # Running header: Revision info + Page number (skip page 1 unless revised)
        if pinfo.label != "1" or pinfo.has_revisions:
            hdr = f"{pinfo.revision_name} {pinfo.revision_date}".strip() if pinfo.has_revisions else ""
            if hdr:
                cmds.append(pdf_text_cmd(108.0, 756.0, hdr))
            pg_str = f"{pinfo.label}."
            cmds.append(pdf_text_cmd(540.0 - len(pg_str) * 7.2, 756.0, pg_str))

        for row in layout.rows[pinfo.start_row : pinfo.end_row]:
            y = 720.0 - row.line * 12.0
            # Left & right scene numbers
            if row.scene_label:
                cmds.append(pdf_text_cmd(100.8 - len(row.scene_label) * 7.2, y, row.scene_label, bold=True))
                cmds.append(pdf_text_cmd(547.2, y, row.scene_label, bold=True))

            # Main / left-column text
            if row.synthetic_text is not None:
                cmds.append(pdf_text_cmd(108.0 + row.indent * 7.2, y, row.synthetic_text))
            elif row.block_idx >= 0:
                blk = doc.blocks[row.block_idx]
                cmds.extend(emit_block_runs(blk, row.start, row.end, 108.0 + row.indent * 7.2, y))

            # Dual dialogue right column
            if row.right_block_idx >= 0:
                rblk = doc.blocks[row.right_block_idx]
                cmds.extend(emit_block_runs(rblk, row.right_start, row.right_end, 108.0 + row.right_indent * 7.2, y))

            # Right-margin revision mark (*)
            if row.revision_mark:
                cmds.append(pdf_text_cmd(568.0, y, row.revision_mark, bold=True))

        page_streams.append("".join(cmds).encode(stream_encoding))

    # Assemble PDF 1.4
    objects: List[bytes] = []
    if ttf_faces:
        # Objects:
        # 1: Catalog, 2: Pages
        # Per embedded face (6 objects each):
        #   Type0, CIDFontType2, FontDescriptor, CIDToGIDMap, FontFile2 (Flate), ToUnicode CMap
        # Remaining objects: Page + Content stream pairs
        first_page_id = 3 + 6 * len(ttf_faces)
        kids = " ".join(f"{first_page_id + p * 2} 0 R" for p in range(len(page_streams)))
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objects.append(f"<< /Type /Pages /Count {len(page_streams)} /Kids [{kids}] >>".encode("ascii"))

        font_obj_ids: List[Tuple[str, int]] = []
        for fk, face_ttf, face_enc in ttf_faces:
            cmap_name = f"SluglineUnicode{fk.lstrip('/')}"
            type0_id = _append_ttf_face_objects(objects, face_ttf, face_enc, cmap_name=cmap_name)
            font_obj_ids.append((fk, type0_id))

        font_res = " ".join(f"{fk} {obj_id} 0 R" for fk, obj_id in font_obj_ids)
        for p_idx, stream in enumerate(page_streams):
            content_id = first_page_id + 1 + p_idx * 2
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << {font_res} >> >> /Contents {content_id} 0 R >>".encode("ascii")
            )
            objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream")
    else:
        # Clean fallback to Standard Type1 Courier when TTF is absent
        kids = " ".join(f"{7 + p * 2} 0 R" for p in range(len(page_streams)))
        objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
        objects.append(f"<< /Type /Pages /Count {len(page_streams)} /Kids [{kids}] >>".encode("ascii"))
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Bold /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-Oblique /Encoding /WinAnsiEncoding >>")
        objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier-BoldOblique /Encoding /WinAnsiEncoding >>")

        for p_idx, stream in enumerate(page_streams):
            content_id = 8 + p_idx * 2
            objects.append(
                f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                f"/Resources << /Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R /F4 6 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
            )
            objects.append(f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream")

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: List[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(buf))
    return len(page_streams)
