"""Append-only MMX snapshots in a host-selected local or synced folder."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .model import Document

NAME = re.compile(r"[0-9]{8}T[0-9]{12}Z-[a-f0-9]{12}-([a-f0-9]{64})\.mmx")


class Versions:
    def __init__(self, directory: Path):
        self.directory = directory

    def save(self, doc: Document) -> str:
        data = (json.dumps(doc.to_dict(), ensure_ascii=False, indent=2) + "\n").encode()
        digest = hashlib.sha256(data).hexdigest()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        name = f"{stamp}-{uuid4().hex[:12]}-{digest}.mmx"
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.directory, delete=False) as tmp:
            try:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp.close()
                os.replace(tmp.name, self.directory / name)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        return name

    def entries(self) -> list[dict]:
        if not self.directory.exists():
            return []
        return [
            {"name": p.name, "size": p.stat().st_size, "savedAt": p.stat().st_mtime}
            for p in sorted(self.directory.iterdir(), reverse=True)
            if NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()
        ]

    def read(self, name: str) -> Document:
        match = NAME.fullmatch(name)
        if not match:
            raise ValueError("Invalid snapshot name.")
        path = self.directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Snapshot unavailable.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != match[1]:
            raise ValueError("Snapshot checksum mismatch. The current draft is unchanged.")
        raw = json.loads(data)
        if raw.get("format") != "moviemaster-next":
            raise ValueError("Invalid snapshot format.")
        return Document.from_dict(raw)
