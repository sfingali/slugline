#!/usr/bin/env python3
"""Slugline (Movie Master Next) — Thin CLI wrapper delegating to mm_next.cli:main."""

from __future__ import annotations

from mm_next.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
