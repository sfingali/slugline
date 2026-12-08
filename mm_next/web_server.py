"""Offline Local Web / Desktop GUI server for Slugline (Python stdlib only)."""

from __future__ import annotations

import base64
import json
import re
import tempfile
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from .editor import EditorController
from .model import Document, ElementType
from .pagination import LINES_PER_PAGE, segment_page_stats
from .production import (
    cast_dood_matrix,
    character_dialogue_report,
    export_scene_report_csv,
    format_scene_report_text,
    location_report,
    revision_report,
    scene_report,
)

UI_HTML_PATH = Path(__file__).with_name("web_ui.html")

EXPORT_META: Dict[str, Tuple[str, str]] = {
    "pdf": (".pdf", "application/pdf"),
    "fdx": (".fdx", "application/xml; charset=utf-8"),
    "fountain": (".fountain", "text/plain; charset=utf-8"),
    "mmx": (".mmx", "application/json; charset=utf-8"),
    "scr3": (".SCR", "application/octet-stream"),
    "scr4": (".SCR", "application/octet-stream"),
    "scr5": (".SCR", "application/octet-stream"),
}


def _safe_filename_stem(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "").strip()).strip("._-")
    return cleaned or "slugline"


def serialize_state(ctrl: EditorController) -> Dict[str, Any]:
    """Serialize full editor, document, and pagination state for the SPA."""
    doc = ctrl.doc
    layout = ctrl.layout

    blocks_out: List[Dict[str, Any]] = []
    scenes_out: List[Dict[str, Any]] = []

    for idx, b in enumerate(doc.blocks):
        slabel = doc.scene_label(idx) if b.type == ElementType.SCENE else ""
        blocks_out.append(
            {
                "index": idx,
                "id": b.id,
                "type": b.type.value,
                "text": b.text,
                "displayText": b.display_text(),
                "runs": [r.to_dict() for r in b.runs],
                "sceneId": b.scene_id,
                "sceneLabel": slabel,
                "omitted": b.omitted,
                "revisionId": b.revision_id,
                "dualGroup": b.dual_group,
                "dualSide": b.dual_side,
                "pageBreakBefore": b.page_break_before,
            }
        )
        if b.type == ElementType.SCENE:
            first_row = layout.block_first_row.get(idx, 0)
            pg = layout.rows[first_row].page_label if layout.rows else "1"
            scenes_out.append(
                {
                    "blockIdx": idx,
                    "sceneNumber": slabel,
                    "slugline": b.display_text() or "(UNTITLED SCENE)",
                    "pageLabel": pg,
                    "omitted": b.omitted,
                }
            )

    rows_out: List[Dict[str, Any]] = []
    for r in layout.rows:
        if r.synthetic_text is not None:
            left_text = r.synthetic_text
        elif r.block_idx >= 0:
            left_text = doc.blocks[r.block_idx].display_text()[r.start : r.end]
        else:
            left_text = ""

        if r.right_text is not None:
            right_text = r.right_text
        elif r.right_block_idx >= 0:
            right_text = doc.blocks[r.right_block_idx].display_text()[r.right_start : r.right_end]
        else:
            right_text = ""

        rows_out.append(
            {
                "blockIdx": r.block_idx,
                "start": r.start,
                "end": r.end,
                "indent": r.indent,
                "pageLabel": r.page_label,
                "pageIndex": r.page_index,
                "line": r.line,
                "syntheticText": r.synthetic_text,
                "text": left_text,
                "sceneLabel": r.scene_label,
                "revisionMark": r.revision_mark,
                "revisionColor": r.revision_color,
                "rightBlockIdx": r.right_block_idx,
                "rightStart": r.right_start,
                "rightEnd": r.right_end,
                "rightIndent": r.right_indent,
                "rightText": right_text,
            }
        )

    pages_out = [
        {
            "index": p.index,
            "label": p.label,
            "startRow": p.start_row,
            "endRow": p.end_row,
            "revisionColor": p.revision_color,
            "revisionName": p.revision_name,
            "revisionDate": p.revision_date,
            "hasRevisions": p.has_revisions,
        }
        for p in layout.pages
    ]

    return {
        "meta": doc.meta.to_dict(),
        "numberingVisible": doc.numbering_visible,
        "scenesLocked": doc.scenes_locked,
        "pagesLocked": doc.pages_locked,
        "revisionMode": doc.revision_mode,
        "activeRevisionId": doc.active_revision_id,
        "revisionSets": [rs.to_dict() for rs in doc.revision_sets],
        "roles": list(doc.roles),
        "segments": [s.to_dict() for s in doc.segments],
        "segmentStats": segment_page_stats(doc, layout),
        "ritualMode": doc.meta.ritual_mode.to_dict(),
        "cursor": {"block": ctrl.cursor.block, "offset": ctrl.cursor.offset},
        "autocomplete": ctrl.autocomplete_suggestion(),
        "status": ctrl.status,
        "dirty": ctrl.dirty,
        "fileName": ctrl.file_path.name if ctrl.file_path else "",
        "canUndo": bool(ctrl.history._undo),
        "canRedo": bool(ctrl.history._redo),
        "blocks": blocks_out,
        "scenes": scenes_out,
        "layout": {
            "pageCount": layout.page_count,
            "linesPerPage": LINES_PER_PAGE,
            "pages": pages_out,
            "rows": rows_out,
        },
    }


def _parse_element_type(raw: Any) -> ElementType:
    if not isinstance(raw, str):
        raise ValueError("Element type must be a string.")
    try:
        return ElementType(raw.strip().lower())
    except ValueError as exc:
        raise ValueError(f"Unknown element type: {raw!r}") from exc


def _apply_action(ctrl: EditorController, payload: Dict[str, Any]) -> Any:
    action = str(payload.get("action", "")).strip().lower()
    if not action:
        raise ValueError("Missing 'action' field.")

    if action == "insert_block":
        idx = payload.get("index")
        if idx is None:
            idx = ctrl.cursor.block + 1
        idx = max(0, min(len(ctrl.doc.blocks), int(idx)))
        etype = _parse_element_type(payload.get("type", "action"))
        text = str(payload.get("text", ""))
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="insert-block")
        blk = ctrl.doc.insert_block(idx, etype, text)
        ctrl.cursor.block = idx
        ctrl.cursor.offset = len(blk.text)
        ctrl.doc.sync_roles()
        ctrl.relayout()
        ctrl.status = f"Inserted {etype.value} block."
        return {"blockId": blk.id, "index": idx}

    if action == "update_block":
        idx = int(payload.get("index", payload.get("block", ctrl.cursor.block)))
        if not (0 <= idx < len(ctrl.doc.blocks)):
            raise ValueError(f"Block index out of range: {idx}")
        text = str(payload.get("text", ""))
        coalesce = bool(payload.get("coalesce", True))
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="typing", typing=coalesce)
        blk = ctrl.doc.blocks[idx]
        changed = blk.text != text
        blk.text = text
        if "type" in payload and payload["type"] is not None:
            blk.type = _parse_element_type(payload["type"])
        if changed:
            ctrl._mark_revised(idx)
        ctrl.cursor.block = idx
        if "offset" in payload and payload["offset"] is not None:
            ctrl.cursor.offset = max(0, min(len(text), int(payload["offset"])))
        else:
            ctrl.cursor.offset = len(text)
        ctrl.doc.sync_roles()
        ctrl.relayout()
        return {"index": idx}

    if action == "delete_block":
        idx = int(payload.get("index", payload.get("block", ctrl.cursor.block)))
        if not (0 <= idx < len(ctrl.doc.blocks)):
            raise ValueError(f"Block index out of range: {idx}")
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="delete-block")
        ctrl.doc.remove_block(idx)
        ctrl.cursor.block = max(0, min(idx, len(ctrl.doc.blocks) - 1))
        ctrl.cursor.offset = min(ctrl.cursor.offset, len(ctrl.doc.blocks[ctrl.cursor.block].text))
        ctrl.relayout()
        ctrl.status = "Block deleted."
        return {"index": ctrl.cursor.block}

    if action in ("set_type", "element_key"):
        etype = _parse_element_type(payload.get("type"))
        if "index" in payload and payload["index"] is not None:
            idx = int(payload["index"])
            if not (0 <= idx < len(ctrl.doc.blocks)):
                raise ValueError(f"Block index out of range: {idx}")
            ctrl.cursor.block = idx
            if "offset" in payload and payload["offset"] is not None:
                ctrl.cursor.offset = max(0, min(len(ctrl.doc.blocks[idx].text), int(payload["offset"])))
            else:
                ctrl.cursor.offset = len(ctrl.doc.blocks[idx].text)
        convert_only = bool(payload.get("convert_only", action == "set_type"))
        ok = ctrl.press_element_key(etype, convert_only=convert_only)
        return {"applied": ok, "type": etype.value}

    if action == "press_enter":
        if "index" in payload and payload["index"] is not None:
            idx = max(0, min(len(ctrl.doc.blocks) - 1, int(payload["index"])))
            ctrl.cursor.block = idx
        if "offset" in payload and payload["offset"] is not None:
            ctrl.cursor.offset = max(0, min(len(ctrl.doc.blocks[ctrl.cursor.block].text), int(payload["offset"])))
        ok = ctrl.press_enter()
        return {"applied": ok}

    if action == "press_tab":
        if "index" in payload and payload["index"] is not None:
            idx = max(0, min(len(ctrl.doc.blocks) - 1, int(payload["index"])))
            ctrl.cursor.block = idx
        if "offset" in payload and payload["offset"] is not None:
            ctrl.cursor.offset = max(0, min(len(ctrl.doc.blocks[ctrl.cursor.block].text), int(payload["offset"])))
        reverse = bool(payload.get("reverse", False))
        ok = ctrl.press_tab(reverse=reverse)
        return {"applied": ok}

    if action == "set_cursor":
        idx = max(0, min(len(ctrl.doc.blocks) - 1, int(payload.get("block", 0))))
        off = max(0, min(len(ctrl.doc.blocks[idx].text), int(payload.get("offset", 0))))
        ctrl.cursor.block = idx
        ctrl.cursor.offset = off
        return {"block": idx, "offset": off}

    if action == "toggle_dual_dialogue":
        if "index" in payload and payload["index"] is not None:
            idx = max(0, min(len(ctrl.doc.blocks) - 1, int(payload["index"])))
            ctrl.cursor.block = idx
        ok = ctrl.toggle_dual_dialogue()
        return {"applied": ok}

    if action == "lock_scenes":
        locked = bool(payload.get("locked", True))
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="lock-scenes")
        ctrl.doc.lock_scenes(locked)
        ctrl.relayout()
        ctrl.status = "Scenes locked." if locked else "Scenes unlocked."
        return {"scenesLocked": ctrl.doc.scenes_locked}

    if action == "unlock_scenes":
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="unlock-scenes")
        ctrl.doc.lock_scenes(False)
        ctrl.relayout()
        ctrl.status = "Scenes unlocked."
        return {"scenesLocked": False}

    if action == "toggle_numbering":
        ctrl.doc.numbering_visible = not ctrl.doc.numbering_visible
        ctrl.relayout()
        ctrl.status = "Scene numbers shown." if ctrl.doc.numbering_visible else "Scene numbers hidden."
        return {"numberingVisible": ctrl.doc.numbering_visible}

    if action == "omit_scene":
        idx = int(payload.get("index", ctrl.cursor.block))
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="omit-scene")
        ok = ctrl.doc.omit_scene(idx)
        ctrl.relayout()
        if ok:
            ctrl.status = "Scene omitted."
        return {"applied": ok}

    if action == "lock_pages":
        ctrl.lock_pages()
        return {"pagesLocked": True}

    if action == "unlock_pages":
        ctrl.unlock_pages()
        return {"pagesLocked": False}

    if action == "toggle_ritual_mode":
        enforce_cap = payload.get("enforce_cap")
        page_cap = payload.get("page_cap")
        theme = payload.get("theme")
        if page_cap is not None:
            page_cap = int(page_cap)
        if "enabled" in payload and payload["enabled"] is not None:
            desired = bool(payload["enabled"])
            if ctrl.doc.meta.ritual_mode.enabled != desired:
                ctrl.toggle_ritual_mode(enforce_cap=enforce_cap, page_cap=page_cap)
            else:
                if enforce_cap is not None:
                    ctrl.doc.meta.ritual_mode.enforce_cap = str(enforce_cap)
                if page_cap is not None:
                    ctrl.doc.meta.ritual_mode.segment_page_cap = page_cap
        else:
            ctrl.toggle_ritual_mode(enforce_cap=enforce_cap, page_cap=page_cap)
        if theme in ("mono-white", "crt-amber", "crt-green"):
            ctrl.doc.meta.ritual_mode.theme = theme
        return ctrl.doc.meta.ritual_mode.to_dict()

    if action == "set_ritual_theme":
        theme = str(payload.get("theme", "mono-white"))
        if theme not in ("mono-white", "crt-amber", "crt-green"):
            raise ValueError(f"Unknown ritual theme: {theme!r}")
        ctrl.doc.meta.ritual_mode.theme = theme
        ctrl.status = f"Ritual CRT theme: {theme}"
        return {"theme": theme}

    if action == "new_act_segment":
        title = payload.get("title")
        seg = ctrl.new_act_segment(title=str(title) if title else None)
        return seg.to_dict()

    if action == "add_revision_set":
        name = payload.get("name")
        date = str(payload.get("date", ""))
        mark = str(payload.get("mark", "*"))
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="add-revision-set")
        rev = ctrl.doc.add_revision_set(name=str(name) if name else None, date=date, mark=mark)
        ctrl.relayout()
        ctrl.status = f"Active revision set: {rev.name}"
        return rev.to_dict()

    if action == "switch_revision_set":
        rev_id = payload.get("revision_id", payload.get("id"))
        if rev_id is None or rev_id == "":
            ctrl.doc.active_revision_id = None
            ctrl.doc.revision_mode = False
            ctrl.status = "Revision mode OFF."
        else:
            rs = ctrl.doc.get_revision(str(rev_id))
            if rs is None:
                raise ValueError(f"Unknown revision set: {rev_id!r}")
            ctrl.doc.active_revision_id = rs.id
            ctrl.doc.revision_mode = bool(payload.get("revision_mode", rs.id != "rev-white"))
            ctrl.status = f"Revision set: {rs.name}"
        ctrl.relayout()
        return {
            "activeRevisionId": ctrl.doc.active_revision_id,
            "revisionMode": ctrl.doc.revision_mode,
        }

    if action == "toggle_revision_mode":
        ctrl.doc.revision_mode = not ctrl.doc.revision_mode
        if ctrl.doc.revision_mode and not ctrl.doc.active_revision_id:
            if len(ctrl.doc.revision_sets) > 1:
                ctrl.doc.active_revision_id = ctrl.doc.revision_sets[-1].id
            else:
                ctrl.doc.add_revision_set()
        ctrl.relayout()
        ctrl.status = "Revision mode ON." if ctrl.doc.revision_mode else "Revision mode OFF."
        return {"revisionMode": ctrl.doc.revision_mode, "activeRevisionId": ctrl.doc.active_revision_id}

    if action == "clear_revision_marks":
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="clear-revisions")
        cleared = ctrl.doc.clear_revision_marks()
        ctrl.relayout()
        ctrl.status = f"Cleared {cleared} revision mark(s)."
        return {"cleared": cleared}

    if action == "undo":
        ok = ctrl.undo()
        return {"applied": ok}

    if action == "redo":
        ok = ctrl.redo()
        return {"applied": ok}

    if action == "move_scene":
        if "index" in payload and payload["index"] is not None:
            idx = max(0, min(len(ctrl.doc.blocks) - 1, int(payload["index"])))
            ctrl.cursor.block = idx
        raw_dir = payload.get("direction", -1)
        if isinstance(raw_dir, str):
            direction = -1 if raw_dir.lower() in ("up", "-1", "prev") else 1
        else:
            direction = -1 if int(raw_dir) < 0 else 1
        ok = ctrl.move_scene(direction)
        return {"applied": ok}

    if action == "update_meta":
        ctrl.history.checkpoint(ctrl.doc, ctrl.cursor, label="update-meta")
        m = ctrl.doc.meta
        if "title" in payload:
            m.title = str(payload["title"])
        if "credit" in payload:
            m.credit = str(payload["credit"])
        if "authors" in payload:
            authors = payload["authors"]
            if isinstance(authors, str):
                m.authors = [a.strip() for a in authors.split(",") if a.strip()]
            elif isinstance(authors, list):
                m.authors = [str(a) for a in authors]
        if "source" in payload:
            m.source = str(payload["source"])
        if "draft_date" in payload:
            m.draft_date = str(payload["draft_date"])
        if "contact" in payload:
            m.contact = str(payload["contact"])
        if "show_scene_contd" in payload:
            m.show_scene_contd = bool(payload["show_scene_contd"])
        if "show_char_contd" in payload:
            m.show_char_contd = bool(payload["show_char_contd"])
        ctrl.relayout()
        ctrl.status = "Metadata updated."
        return m.to_dict()

    if action == "new_document":
        ctrl.doc = Document()
        ctrl.cursor.block = 0
        ctrl.cursor.offset = 0
        ctrl.clear_selection()
        ctrl.history.clear()
        ctrl.file_path = None
        ctrl.relayout()
        ctrl.status = "New screenplay created."
        return {"reset": True}

    raise ValueError(f"Unknown action: {action!r}")


def _build_report(ctrl: EditorController, kind: str, scope: str = "global") -> Dict[str, Any]:
    kind = kind.strip().lower()
    scope = scope.strip().lower() if scope else "global"
    if scope not in ("global", "current", "forward"):
        scope = "global"

    if kind == "scene":
        rows = scene_report(ctrl.doc, layout=ctrl.layout, scope=scope, current_block=ctrl.cursor.block)
        return {
            "rows": [
                {
                    "sceneNumber": r.scene_number,
                    "intExt": r.int_ext,
                    "location": r.location,
                    "timeOfDay": r.time_of_day,
                    "pageLabel": r.page_label,
                    "eighths": r.eighths,
                    "lines": r.lines,
                    "cast": list(r.cast),
                    "omitted": r.omitted,
                }
                for r in rows
            ],
            "text": format_scene_report_text(rows),
            "csv": export_scene_report_csv(rows),
        }

    if kind == "character":
        return {"rows": character_dialogue_report(ctrl.doc, scope=scope, current_block=ctrl.cursor.block)}

    if kind == "dood":
        scene_nums, matrix = cast_dood_matrix(ctrl.doc, scope=scope, current_block=ctrl.cursor.block)
        return {
            "scenes": scene_nums,
            "matrix": [{"character": char, "presence": flags} for char, flags in matrix],
        }

    if kind == "location":
        return {"rows": location_report(ctrl.doc, layout=ctrl.layout, scope=scope, current_block=ctrl.cursor.block)}

    if kind == "revision":
        return revision_report(ctrl.doc, layout=ctrl.layout)

    raise ValueError(f"Unknown report kind: {kind!r}")


class MovieMasterHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: Tuple[str, int], ctrl: EditorController) -> None:
        self.ctrl: EditorController = ctrl
        self.lock: threading.RLock = threading.RLock()
        super().__init__(server_address, MovieMasterRequestHandler)


class MovieMasterRequestHandler(BaseHTTPRequestHandler):
    server: MovieMasterHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # Keep stdout/stderr quiet during normal operation and unit tests.
        return

    def _send_bytes(
        self,
        data: bytes,
        content_type: str,
        status: int = HTTPStatus.OK,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, obj: Any, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send_bytes(raw, "application/json; charset=utf-8", status=status)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        if length > 50 * 1024 * 1024:
            raise ValueError("Request payload too large.")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object.")
        return data

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            if not UI_HTML_PATH.exists():
                self._send_json({"ok": False, "error": "web_ui.html not found"}, status=HTTPStatus.NOT_FOUND)
                return
            self._send_bytes(UI_HTML_PATH.read_bytes(), "text/html; charset=utf-8")
            return

        if path == "/api/state":
            with self.server.lock:
                state = serialize_state(self.server.ctrl)
            self._send_json(state)
            return

        if path == "/api/report":
            kind = (qs.get("kind") or ["scene"])[0]
            scope = (qs.get("scope") or ["global"])[0]
            try:
                with self.server.lock:
                    report = _build_report(self.server.ctrl, kind, scope=scope)
                self._send_json({"ok": True, "kind": kind, "scope": scope, "data": report})
            except ValueError as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            return

        if path == "/api/export":
            fmt = (qs.get("format") or [""])[0].strip().lower()
            if fmt not in EXPORT_META:
                self._send_json(
                    {"ok": False, "error": f"Unsupported export format: {fmt!r}"},
                    status=HTTPStatus.BAD_REQUEST,
                )
                return
            revised_only = (qs.get("revised_only") or ["0"])[0].lower() in ("1", "true", "yes")
            tint_revised = (qs.get("tint_revised_pages") or ["0"])[0].lower() in ("1", "true", "yes")
            ext, mime = EXPORT_META[fmt]
            try:
                with self.server.lock:
                    stem = _safe_filename_stem(self.server.ctrl.doc.meta.title)
                    with tempfile.TemporaryDirectory(prefix="mm_next_export_") as tmpdir:
                        out_path = Path(tmpdir) / f"{stem}{ext}"
                        _msg, warnings = self.server.ctrl.export_file(
                            out_path,
                            fmt,
                            revised_only=revised_only,
                            tint_revised_pages=tint_revised,
                        )
                        data = out_path.read_bytes()
                headers = {
                    "Content-Disposition": f'attachment; filename="{stem}{ext}"',
                }
                if warnings:
                    headers["X-MM-Warnings"] = "; ".join(warnings)[:512]
                self._send_bytes(data, mime, extra_headers=headers)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"ok": False, "error": f"Not found: {path}"}, status=HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/action":
            try:
                payload = self._read_json_body()
                with self.server.lock:
                    result = _apply_action(self.server.ctrl, payload)
                    state = serialize_state(self.server.ctrl)
                self._send_json({"ok": True, "result": result, "state": state})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        if path == "/api/import":
            try:
                payload = self._read_json_body()
                filename = str(payload.get("filename", "import.fountain")).strip() or "import.fountain"
                b64 = payload.get("data", payload.get("content_base64", ""))
                if not isinstance(b64, str) or not b64:
                    raise ValueError("Missing base64 'data' field.")
                raw = base64.b64decode(b64, validate=True)
                safe_name = Path(filename).name
                with self.server.lock:
                    with tempfile.TemporaryDirectory(prefix="mm_next_import_") as tmpdir:
                        tmp_file = Path(tmpdir) / safe_name
                        tmp_file.write_bytes(raw)
                        fmt = self.server.ctrl.open_file(tmp_file)
                        self.server.ctrl.file_path = None
                        self.server.ctrl.status = f"Imported {safe_name} ({fmt})"
                    state = serialize_state(self.server.ctrl)
                self._send_json({"ok": True, "format": fmt, "filename": safe_name, "state": state})
            except (ValueError, KeyError, json.JSONDecodeError) as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
            return

        self._send_json({"ok": False, "error": f"Not found: {path}"}, status=HTTPStatus.NOT_FOUND)


def create_server(
    ctrl: EditorController,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> MovieMasterHTTPServer:
    """Create a configured ThreadingHTTPServer bound to (host, port)."""
    return MovieMasterHTTPServer((host, port), ctrl)


def run_web_server(
    ctrl: EditorController,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    """Start the offline Slugline web GUI server and optionally open the browser."""
    server = create_server(ctrl, host=host, port=port)
    actual_host, actual_port = server.server_address[:2]
    url = f"http://{actual_host}:{actual_port}/"
    print(f"Slugline Web GUI running at {url} (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
