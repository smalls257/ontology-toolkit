"""HTML template renderer and static file exporter for the 1D Hybrid Atlas."""

from __future__ import annotations

import json
from pathlib import Path

from ontology_toolkit.domain import Err, Ok, Result
from ontology_toolkit.store.atomic_io import atomic_write_text
from ontology_toolkit.store.workspace import OntologyWorkspace
from ontology_toolkit.ui.compiler import compile_atlas_payload

_TEMPLATE_PATH = Path(__file__).with_name("atlas_1d.html")


def render_atlas_html(workspace: OntologyWorkspace, live_api: bool = False) -> Result[str]:
    """Compile workspace state and inject it safely into the 1D Hybrid Atlas template."""
    payload_res = compile_atlas_payload(workspace)
    if not payload_res.is_ok:
        return payload_res  # type: ignore[return-value]
    try:
        template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    except OSError as exc:
        return Err(error=f"failed to read atlas template {_TEMPLATE_PATH}: {exc}", code="io_error")

    safe_json = (
        json.dumps(payload_res.value, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    live_literal = "true" if live_api else "false"
    rendered = template.replace("__LIVE_API__", live_literal).replace("__ATLAS_PAYLOAD__", safe_json)
    return Ok(rendered)


def export_static_atlas(workspace: OntologyWorkspace, output_path: Path) -> Result[Path]:
    """Export a self-contained static 1D Hybrid Atlas HTML file atomically."""
    html_res = render_atlas_html(workspace, live_api=False)
    if not html_res.is_ok:
        return html_res  # type: ignore[return-value]
    return atomic_write_text(Path(output_path), html_res.value)
