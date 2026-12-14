from __future__ import annotations

import secrets
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass
class StoredFile:
    path: Path
    filename: str
    expires_at: float


class TempFileStore:
    def __init__(self, root: Path, ttl_seconds: int) -> None:
        self.root = root
        self.ttl_seconds = ttl_seconds
        self.items: dict[str, StoredFile] = {}
        self.root.mkdir(parents=True, exist_ok=True)

    def add(self, path: Path, filename: str) -> str:
        token = secrets.token_urlsafe(24)
        self.items[token] = StoredFile(path, filename, time.time() + self.ttl_seconds)
        return token

    def get(self, token: str) -> StoredFile | None:
        item = self.items.get(token)
        if not item:
            return None
        if item.expires_at <= time.time() or not item.path.is_file():
            self.delete(token)
            return None
        return item

    def delete(self, token: str) -> None:
        item = self.items.pop(token, None)
        if item:
            try:
                item.path.unlink(missing_ok=True)
            except OSError:
                pass

    def cleanup(self) -> None:
        now = time.time()
        for token, item in list(self.items.items()):
            if item.expires_at <= now or not item.path.exists():
                self.delete(token)
