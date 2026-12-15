"""Slugline — CLI, TUI & Offline Web GUI Launcher."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mm_next import __version__
from mm_next.editor import EditorController
from mm_next.production import (
    cast_dood_matrix,
    character_dialogue_report,
    export_scene_report_csv,
    format_scene_report_text,
    location_report,
    revision_report,
    scene_report,
)


def cmd_inspect(path: Path) -> int:
    ctrl = EditorController()
    fmt = ctrl.open_file(path)
    info = {
        "file": str(path),
        "detectedFormat": fmt,
        "title": ctrl.doc.meta.title,
        "authors": ctrl.doc.meta.authors,
        "blocks": len(ctrl.doc.blocks),
        "scenes": ctrl.doc.scene_count(),
        "pages": ctrl.layout.page_count,
        "roles": ctrl.doc.roles,
        "scenesLocked": ctrl.doc.scenes_locked,
        "pagesLocked": ctrl.doc.pages_locked,
    }
    print(json.dumps(info, indent=2, ensure_ascii=False))
    return 0


def cmd_convert(args: argparse.Namespace) -> int:
    ctrl = EditorController()
    in_fmt = ctrl.open_file(Path(args.input))
    out_path = Path(args.output)
    out_fmt = args.format
    if not out_fmt:
        ext_map = {
            ".mmx": "mmx",
            ".fountain": "fountain",
            ".ftn": "fountain",
            ".fdx": "fdx",
            ".pdf": "pdf",
            ".scr": "scr3",
            ".ppg": "ppg",
        }
        out_fmt = ext_map.get(out_path.suffix.lower(), "mmx")
    msg, warnings = ctrl.export_file(
        out_path,
        out_fmt,
        revised_only=args.revised_only,
        tint_revised_pages=args.tint,
    )
    print(f"[{in_fmt} -> {out_fmt}] {msg}")
    if warnings:
        print(f"Transcoding warnings ({len(warnings)}): {', '.join(warnings[:10])}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    ctrl = EditorController()
    ctrl.open_file(Path(args.input))
    kind = args.kind
    if kind == "scene":
        rows = scene_report(ctrl.doc, ctrl.layout, scope=args.scope)
        print(export_scene_report_csv(rows) if args.csv else format_scene_report_text(rows))
    elif kind == "character":
        print(json.dumps(character_dialogue_report(ctrl.doc, scope=args.scope), indent=2))
    elif kind == "dood":
        scenes, matrix = cast_dood_matrix(ctrl.doc, scope=args.scope)
        print("CHARACTER       " + " ".join(f"{s:>3}" for s in scenes))
        for name, flags in matrix:
            print(f"{name[:15]:<15} " + " ".join("  X" if f else "  ." for f in flags))
    elif kind == "location":
        print(json.dumps(location_report(ctrl.doc, ctrl.layout, scope=args.scope), indent=2))
    elif kind == "revision":
        print(json.dumps(revision_report(ctrl.doc, ctrl.layout), indent=2))
    return 0


def cmd_edit(file_path: str | None = None) -> int:
    from mm_next.tui import MovieMasterTUI

    ctrl = EditorController()
    if file_path:
        ctrl.open_file(Path(file_path))
    MovieMasterTUI(ctrl).run()
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    from mm_next.web_server import run_web_server

    ctrl = EditorController()
    if args.file:
        ctrl.open_file(Path(args.file))
    run_web_server(
        ctrl,
        room=args.room,
        backup_dir=args.backup_dir,
        host=args.host,
        port=args.port,
        open_browser=not args.no_browser,
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="slugline",
        description="Slugline — Screenwriting Engine, TUI & Offline Web GUI",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd")

    p_ins = sub.add_parser("inspect", help="Detect format and inspect a screenplay file")
    p_ins.add_argument("input")

    p_conv = sub.add_parser(
        "convert",
        help="Convert between .SCR (v3/v4/v5/.PPG), .FDX, Fountain, .mmx, and PDF",
    )
    p_conv.add_argument("input")
    p_conv.add_argument("output")
    p_conv.add_argument("--format", choices=["mmx", "fountain", "fdx", "pdf", "scr3", "scr4", "scr5", "ppg"])
    p_conv.add_argument("--revised-only", action="store_true")
    p_conv.add_argument("--tint", action="store_true")

    p_rep = sub.add_parser("report", help="Generate Hollywood production reports")
    p_rep.add_argument("input")
    p_rep.add_argument("--kind", choices=["scene", "character", "dood", "location", "revision"], default="scene")
    p_rep.add_argument("--scope", choices=["current", "forward", "global"], default="global")
    p_rep.add_argument("--csv", action="store_true")

    p_edit = sub.add_parser("edit", help="Launch interactive curses TUI")
    p_edit.add_argument("file", nargs="?")

    p_web = sub.add_parser("web", help="Launch offline local Web / CRT GUI")
    p_web.add_argument("file", nargs="?", help="Optional screenplay file to open")
    p_web.add_argument("--room", action="store_true", help="Open a private live co-writing room on loopback")
    p_web.add_argument("--backup-dir", type=Path, help="Auto-save MMX versions to this local or synced folder")
    p_web.add_argument("--host", default="127.0.0.1", help="Loopback host (127.0.0.1 or localhost)")
    p_web.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765)")
    p_web.add_argument("--no-browser", action="store_true", help="Do not open a browser window automatically")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "inspect":
        return cmd_inspect(Path(args.input))
    if args.cmd == "convert":
        return cmd_convert(args)
    if args.cmd == "report":
        return cmd_report(args)
    if args.cmd == "web":
        return cmd_web(args)
    return cmd_edit(args.file if args.cmd == "edit" else None)


if __name__ == "__main__":
    raise SystemExit(main())
