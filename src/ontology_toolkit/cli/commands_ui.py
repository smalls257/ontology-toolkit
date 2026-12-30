"""CLI handlers for `ont ui` (live 127.0.0.1 server and static single-file HTML export)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import typer

from ontology_toolkit.cli.formatting import emit_json, unwrap_or_exit
from ontology_toolkit.store import OntologyWorkspace
from ontology_toolkit.ui import AtlasServerConfig, export_static_atlas, serve_atlas

OutputFormat = Literal["text", "json"]


def export_ui_command(root: Path, export_path: Path, output_format: OutputFormat) -> None:
    """Export a single-file 1D Atlas HTML snapshot."""
    as_json = output_format == "json"
    out = unwrap_or_exit(export_static_atlas(OntologyWorkspace(root), export_path), as_json)
    if as_json:
        emit_json({"exported": True, "output_path": out})
        return
    typer.echo(f"Exported 1D Hybrid Blueprint Atlas to {out}")


def serve_ui_command(root: Path, config: AtlasServerConfig, output_format: OutputFormat) -> None:
    """Run the 1D Atlas HTTP server."""
    as_json = output_format == "json"
    if not as_json:
        typer.echo(
            f"Serving Current-State Ontology Atlas (1D Hybrid) on http://{config.host}:{config.port}/ (Ctrl+C to stop)"
        )
    unwrap_or_exit(serve_atlas(root, config=config), as_json)
