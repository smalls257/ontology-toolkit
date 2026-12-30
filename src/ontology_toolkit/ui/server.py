"""Loopback-hardened HTTP server for the live 1D Hybrid Blueprint Atlas UI."""

from __future__ import annotations

import json
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Literal

from ontology_toolkit.domain import Err, Ok, Result
from ontology_toolkit.store.workspace import OntologyWorkspace
from ontology_toolkit.ui.compiler import compile_atlas_payload
from ontology_toolkit.ui.renderer import render_atlas_html

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_CSP_HEADER = (
    "default-src 'self'; img-src 'self' data:; "
    "style-src 'unsafe-inline'; script-src 'unsafe-inline'"
)


@dataclass(frozen=True)
class AtlasServerConfig:
    """Configuration for the local 1D Hybrid Atlas HTTP server."""

    host: str = "127.0.0.1"
    port: int = 8770
    bind_scope: Literal["loopback", "lan"] = "loopback"
    launch_browser: bool = False


class _AtlasServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int], workspace_root: Path) -> None:
        self.workspace_root = Path(workspace_root)
        super().__init__(server_address, _AtlasRequestHandler)


class _AtlasRequestHandler(BaseHTTPRequestHandler):
    server: _AtlasServer  # type: ignore[assignment]

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._handle_index()
            return
        if path == "/api/atlas":
            self._handle_api_atlas()
            return
        self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not Found")

    def _handle_index(self) -> None:
        res = render_atlas_html(OntologyWorkspace(self.server.workspace_root), live_api=True)
        if not res.is_ok:
            body = json.dumps({"error": res.error, "code": res.code}).encode("utf-8")
            self._send_bytes(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", body)
            return
        self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", res.value.encode("utf-8"))

    def _handle_api_atlas(self) -> None:
        res = compile_atlas_payload(OntologyWorkspace(self.server.workspace_root))
        if not res.is_ok:
            body = json.dumps({"error": res.error, "code": res.code}).encode("utf-8")
            self._send_bytes(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", body)
            return
        body = json.dumps(res.value).encode("utf-8")
        self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body)

    def _send_bytes(self, status: HTTPStatus, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", _CSP_HEADER)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


def create_atlas_http_server(
    workspace_root: Path,
    config: AtlasServerConfig | None = None,
) -> Result[ThreadingHTTPServer]:
    """Create a loopback-only HTTP server for the live 1D Hybrid Atlas UI."""
    cfg = config or AtlasServerConfig()
    cleaned_host = cfg.host.strip().lower()
    if cfg.bind_scope != "lan" and cleaned_host not in _LOOPBACK_HOSTS:
        return Err(
            error=f"non-loopback host {cfg.host!r} is forbidden unless bind_scope='lan' is passed",
            code="non_loopback_forbidden",
        )
    try:
        server = _AtlasServer((cfg.host, cfg.port), workspace_root)
    except OSError as exc:
        return Err(error=f"failed to bind atlas server on {cfg.host}:{cfg.port}: {exc}", code="bind_failed")
    return Ok(server)


def serve_atlas(
    workspace_root: Path,
    config: AtlasServerConfig | None = None,
) -> Result[None]:
    """Run the 1D Hybrid Atlas HTTP server until interrupted."""
    cfg = config or AtlasServerConfig()
    server_res = create_atlas_http_server(workspace_root, config=cfg)
    if not server_res.is_ok:
        return server_res  # type: ignore[return-value]
    server = server_res.value
    if cfg.launch_browser:
        import webbrowser

        bound_port = server.server_address[1]
        webbrowser.open(f"http://{cfg.host}:{bound_port}/")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        return Ok(None)
    finally:
        server.server_close()
    return Ok(None)
