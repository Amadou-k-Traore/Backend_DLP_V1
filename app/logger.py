from __future__ import annotations

import json
import os
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional


@dataclass
class LogContext:
    request_id: str
    username: str
    client_ip: Optional[str] = None
    user_agent: Optional[str] = None


class Logger:
    def __init__(self, log_dir: Path, log_file: str, flush_every: int = 1):
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_file = log_file
        self.flush_every = max(1, int(flush_every))
        self._count = 0

        # additional files (fixed names used by DTA)
        self.media_file = "media_uploads.jsonl"
        self.assistant_file = "assistant_output.jsonl"

    def _append_jsonl(self, filename: str, obj: Dict[str, Any]) -> None:
        path = self.log_dir / filename
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self._count += 1
            if self._count % self.flush_every == 0:
                f.flush()
                os.fsync(f.fileno())

    def sha256_file(self, path: str, chunk_size: int = 1024 * 1024) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                b = f.read(chunk_size)
                if not b:
                    break
                h.update(b)
        return h.hexdigest()

    def log_user_input(self, ctx: LogContext, text: str, meta: Optional[Dict[str, Any]] = None) -> None:
        obj = {
            "type": "text",
            "ts": __import__("datetime").datetime.utcnow().isoformat() + "Z",
            "username": ctx.username,
            "session_id": "unknown",
            "request_id": ctx.request_id,
            "text": text,
            "client_ip": ctx.client_ip,
            "user_agent": ctx.user_agent,
            "meta": meta or {},
        }
        self._append_jsonl(self.log_file, obj)

    def log_media_upload(
        self,
        ctx: LogContext,
        kind: str,
        saved_path: str,
        filename: str,
        content_type: str,
        size: int,
        sha256: str,
        meta: Optional[Dict[str, Any]] = None,
    ) -> None:
        obj = {
            "type": kind,  # "image" or "audio"
            "ts": __import__("datetime").datetime.utcnow().isoformat() + "Z",
            "username": ctx.username,
            "session_id": "unknown",
            "request_id": ctx.request_id,
            "path": saved_path,
            "filename": filename,
            "mime": content_type,
            "size": size,
            "sha256": sha256,
            "client_ip": ctx.client_ip,
            "user_agent": ctx.user_agent,
            "meta": meta or {},
        }
        self._append_jsonl(self.media_file, obj)

    def log_assistant_output(self, ctx: LogContext, text: str, meta: Optional[Dict[str, Any]] = None) -> None:
        obj = {
            "type": "assistant",
            "ts": __import__("datetime").datetime.utcnow().isoformat() + "Z",
            "username": ctx.username,
            "session_id": "unknown",
            "request_id": ctx.request_id,
            "text": text,
            "meta": meta or {},
        }
        self._append_jsonl(self.assistant_file, obj)