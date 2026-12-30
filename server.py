#!/usr/bin/env python3
"""Local static + live feedback persistence server for Ontology Toolkit mocks.

Serves static mockups and persists UI pin comments atomically to:
  - feedback/comments.json (structured source of truth for UI pins)
  - FEEDBACK.md (human & coding-agent readable Markdown summary)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parent
FEEDBACK_DIR = ROOT_DIR / "feedback"
COMMENTS_JSON = FEEDBACK_DIR / "comments.json"
FEEDBACK_MD = ROOT_DIR / "FEEDBACK.md"
PORT = int(os.environ.get("ONTOLOGY_MOCK_PORT", "8765"))


def load_comments() -> list[dict]:
    if not COMMENTS_JSON.exists():
        return []
    try:
        data = json.loads(COMMENTS_JSON.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        # Preserve corrupted file rather than silently overwriting
        backup = COMMENTS_JSON.with_suffix(".corrupt.json")
        COMMENTS_JSON.replace(backup)
        return []


def render_markdown(comments: list[dict]) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ")
    lines = [
        "# Ontology Toolkit — Mockup Feedback Log",
        "",
        f"_Auto-synced from browser pins ({len(comments)} total comments, updated {now})._",
        "",
    ]
    if not comments:
        lines.append("_No comments pinned yet._")
        return "\n".join(lines) + "\n"

    by_page: dict[str, list[dict]] = {}
    for c in comments:
        by_page.setdefault(c.get("page", "unknown"), []).append(c)

    for page, items in by_page.items():
        lines.append(f"## `{page}` ({len(items)})")
        lines.append("")
        for c in items:
            num = c.get("num", "?")
            tag = c.get("tag", "Feedback")
            view = c.get("viewLabel") or "Default View"
            snippet = (c.get("contextSnippet") or "").strip()
            quote = (c.get("selectedText") or "").strip()
            body = (c.get("text") or "").strip()
            created = c.get("createdAt", "")
            lines.append(f"### Pin #{num} [{tag}] — {view}")
            if snippet:
                lines.append(f"- **Target Element:** `{snippet}`")
            if quote:
                lines.append(f"- **Highlighted Text:** \"{quote}\"")
            if created:
                lines.append(f"- **Timestamp:** {created}")
            lines.append(f"- **Comment:** {body}")
            lines.append("")
    return "\n".join(lines) + "\n"


def save_comments(comments: list[dict]) -> list[dict]:
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    for idx, item in enumerate(comments, start=1):
        item["num"] = idx

    tmp_json = COMMENTS_JSON.with_suffix(".tmp")
    tmp_json.write_text(json.dumps(comments, indent=2) + "\n", encoding="utf-8")
    tmp_json.replace(COMMENTS_JSON)

    tmp_md = FEEDBACK_MD.with_suffix(".tmp")
    tmp_md.write_text(render_markdown(comments), encoding="utf-8")
    tmp_md.replace(FEEDBACK_MD)
    return comments


class ToolkitRequestHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT_DIR), **kwargs)

    def log_message(self, fmt: str, *args) -> None:
        return

    def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/comments":
            self._send_json({"ok": True, "comments": load_comments(), "storage": "FEEDBACK.md"})
            return
        super().do_GET()

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path != "/api/comments":
            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        body = self._read_json_body()
        comments = load_comments()
        new_item = {
            "id": body.get("id") or f"c_{int(datetime.now(timezone.utc).timestamp() * 1000)}",
            "page": body.get("page", "index.html"),
            "viewKey": body.get("viewKey", ""),
            "viewBtnId": body.get("viewBtnId", ""),
            "viewLabel": body.get("viewLabel", ""),
            "selector": body.get("selector", ""),
            "relX": body.get("relX", 0.5),
            "relY": body.get("relY", 0.5),
            "pageX": body.get("pageX", 100),
            "pageY": body.get("pageY", 100),
            "contextSnippet": body.get("contextSnippet", ""),
            "selectedText": body.get("selectedText", ""),
            "tag": body.get("tag", "Feedback"),
            "text": body.get("text", ""),
            "createdAt": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%SZ"),
        }
        comments.append(new_item)
        saved = save_comments(comments)
        self._send_json({"ok": True, "comments": saved})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/comments/"):
            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        cid = parsed.path.rsplit("/", 1)[-1]
        body = self._read_json_body()
        comments = load_comments()
        updated = False
        for c in comments:
            if c.get("id") == cid:
                if "text" in body:
                    c["text"] = body["text"]
                if "tag" in body:
                    c["tag"] = body["tag"]
                updated = True
                break
        if not updated:
            self._send_json({"ok": False, "error": "Comment ID not found"}, HTTPStatus.NOT_FOUND)
            return
        saved = save_comments(comments)
        self._send_json({"ok": True, "comments": saved})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/comments/"):
            self._send_json({"ok": False, "error": "Not found"}, HTTPStatus.NOT_FOUND)
            return
        cid = parsed.path.rsplit("/", 1)[-1]
        comments = [c for c in load_comments() if c.get("id") != cid]
        saved = save_comments(comments)
        self._send_json({"ok": True, "comments": saved})


if __name__ == "__main__":
    FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
    if not FEEDBACK_MD.exists():
        save_comments([])
    server = ThreadingHTTPServer(("127.0.0.1", PORT), ToolkitRequestHandler)
    print(f"Serving Ontology Toolkit on http://127.0.0.1:{PORT}")
    server.serve_forever()
