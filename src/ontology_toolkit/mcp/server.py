"""Dual-profile MCP server factory and CLI entrypoint."""

from __future__ import annotations

import argparse
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from mcp.server.mcpserver import MCPServer

from ontology_toolkit.mcp.read_tools import register_read_tools
from ontology_toolkit.mcp.verify_tools import register_verify_tools
from ontology_toolkit.mcp.write_tools import register_write_tools
from ontology_toolkit.store import OntologyWorkspace

McpMode = Literal["implementation", "elicitation"]


def create_mcp_server(workspace_root: Path, mode: McpMode = "implementation") -> MCPServer:
    """Build an MCPServer exposing read/verify tools and, in elicitation mode, governance tools."""
    if mode not in ("implementation", "elicitation"):
        raise ValueError(f"Unsupported MCP mode: {mode!r}; expected 'implementation' or 'elicitation'")
    resolved_root = Path(workspace_root).resolve()
    workspace = OntologyWorkspace(resolved_root)
    server = MCPServer(
        name="ontology-toolkit",
        instructions=f"Ontology Toolkit MCP server ({mode} profile)",
    )
    register_read_tools(server, workspace)
    register_verify_tools(server, workspace, resolved_root)
    if mode == "elicitation":
        # Frozen-Spec Shield: mutation tools are only registered in elicitation mode.
        register_write_tools(server, workspace)
    return server


def _probe_directory(start_dir: Path | None) -> Path:
    claude_dir = os.environ.get("CLAUDE_PROJECT_DIR", "").strip()
    if claude_dir:
        return Path(claude_dir).resolve()
    if start_dir is not None:
        return start_dir.resolve()
    return Path(".").resolve()


def _find_ontology_ancestor(probe_dir: Path) -> Path | None:
    for candidate in (probe_dir, *probe_dir.parents):
        if (candidate / ".ontology").is_dir():
            return candidate
    return None


def _resolve_git_toplevel(probe_dir: Path) -> Path | None:
    proc = subprocess.run(
        ["git", "-C", str(probe_dir), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        return Path(proc.stdout.strip()).resolve()
    return None


def resolve_workspace_root(explicit_root: Path | None = None, start_dir: Path | None = None) -> Path:
    """Resolve workspace root from explicit arg, env vars, .ontology/ ancestry, git, or probe_dir."""
    if explicit_root is not None:
        return explicit_root.resolve()
    env_root = os.environ.get("ONTOLOGY_WORKSPACE_ROOT", "").strip()
    if env_root:
        return Path(env_root).resolve()
    probe_dir = _probe_directory(start_dir)
    ontology_root = _find_ontology_ancestor(probe_dir)
    if ontology_root is not None:
        return ontology_root
    git_root = _resolve_git_toplevel(probe_dir)
    if git_root is not None:
        return git_root
    if probe_dir.is_dir():
        return probe_dir
    raise RuntimeError("Cannot determine workspace root; pass --root <path> explicitly.")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ontology-mcp", description="Run the Ontology Toolkit MCP server.")
    parser.add_argument("--root", type=Path, default=None, help="Workspace root containing .ontology/")
    parser.add_argument(
        "--mode",
        choices=("implementation", "elicitation"),
        default="implementation",
        help="Server profile: implementation (6 read/verify tools) or elicitation (11 tools).",
    )
    parser.add_argument("--print-tools", action="store_true", help="Print registered tool names and exit.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse CLI arguments, construct the MCP server, and run stdio transport."""
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    root = resolve_workspace_root(args.root)
    server = create_mcp_server(root, mode=args.mode)
    if args.print_tools:
        for tool in server._tool_manager.list_tools():
            print(tool.name)
        return 0
    server.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
