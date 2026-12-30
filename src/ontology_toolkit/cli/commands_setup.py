"""Setup CLI handler for MCP registration, plugin hints, and global TLC jar installation."""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any

import typer

from ontology_toolkit.cli.formatting import emit_json, fail_cli

TLC_VERSION = "1.7.4"
TLC_URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
_CHUNK_BYTES = 65536


def _toolkit_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _checkout_root() -> Path | None:
    candidate = _toolkit_root()
    if (candidate / ".claude-plugin" / "marketplace.json").is_file():
        return candidate
    return None


def _resolve_mcp_command() -> str:
    found = shutil.which("ontology-mcp")
    if found:
        return found
    local_bin = Path.home() / ".local" / "bin" / "ontology-mcp"
    if local_bin.is_file():
        return str(local_bin)
    return "ontology-mcp"


def _global_tlc_path() -> Path:
    return Path.home() / ".ontology-toolkit" / "tools" / "tla2tools.jar"


def _verify_sha256(jar_path: Path, expected: str = TLC_SHA256) -> bool:
    if not jar_path.is_file():
        return False
    digest = hashlib.sha256()
    with jar_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest().lower() == expected.lower()


def _copy_verified_local_jar(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(".tmp")
    try:
        shutil.copyfile(src, tmp_path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to copy TLC jar from {src}: {exc}") from exc
    if not _verify_sha256(tmp_path):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Copied TLC jar failed SHA256 verification ({TLC_SHA256}).")
    tmp_path.replace(dest)
    return dest


def _download_tlc_jar(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(".tmp")
    try:
        with urllib.request.urlopen(TLC_URL, timeout=60) as resp, tmp_path.open("wb") as out:
            for chunk in iter(lambda: resp.read(_CHUNK_BYTES), b""):
                out.write(chunk)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download TLC {TLC_VERSION} from {TLC_URL}: {exc}") from exc
    if not _verify_sha256(tmp_path):
        tmp_path.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded TLC jar failed SHA256 verification ({TLC_SHA256}).")
    tmp_path.replace(dest)
    return dest


def _install_global_tlc(root: Path) -> Path:
    dest = _global_tlc_path()
    if dest.exists():
        if _verify_sha256(dest):
            return dest
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"Checksum mismatch for {dest}; deleted corrupt jar.")
    for candidate in (root / ".tools" / "tla2tools.jar", _toolkit_root() / ".tools" / "tla2tools.jar"):
        if _verify_sha256(candidate):
            return _copy_verified_local_jar(candidate, dest)
    return _download_tlc_jar(dest)


def _load_mcp_json(mcp_path: Path) -> dict[str, Any]:
    if not mcp_path.exists():
        return {}
    try:
        parsed = json.loads(mcp_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Failed to parse existing {mcp_path}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise RuntimeError(f"Expected JSON object in {mcp_path}.")
    return parsed


def _write_project_mcp_json(root: Path, profile: str) -> Path:
    mcp_path = root / ".mcp.json"
    config = _load_mcp_json(mcp_path)
    servers = config.get("mcpServers")
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        raise RuntimeError(f"Expected 'mcpServers' object in {mcp_path}.")
    server_key = "ontology-architect" if profile == "elicitation" else "ontology"
    servers[server_key] = {"command": _resolve_mcp_command(), "args": ["--mode", profile]}
    config["mcpServers"] = servers
    mcp_path.parent.mkdir(parents=True, exist_ok=True)
    mcp_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return mcp_path


def _build_setup_payload(
    root: Path,
    profile: str,
    mcp_json_path: Path | None,
    tlc_jar_path: Path | None,
) -> dict[str, Any]:
    source_dir = _checkout_root()
    plugin_name = "ontology-architect" if profile == "elicitation" else "ontology"
    mcp_cmd = _resolve_mcp_command()
    marketplace_source = str(source_dir) if source_dir is not None else "<path-or-git-url-to-ontology-toolkit>"
    plugin_dir_cmd = (
        f"claude --plugin-dir {source_dir / 'plugin' / plugin_name}"
        if source_dir is not None
        else f"claude --plugin-dir <checkout>/plugin/{plugin_name}"
    )
    return {
        "root": str(root),
        "profile": profile,
        "toolkit_path": str(source_dir) if source_dir is not None else None,
        "mcp_json_path": str(mcp_json_path) if mcp_json_path is not None else None,
        "tlc_jar_path": str(tlc_jar_path) if tlc_jar_path is not None else None,
        "claude_marketplace_commands": [
            f"/plugin marketplace add {marketplace_source}",
            f"/plugin install {plugin_name}@ontology-toolkit",
        ],
        "claude_plugin_dir_command": plugin_dir_cmd,
        "opencode_mcp_config": {
            "mcp": {
                plugin_name: {
                    "type": "local",
                    "command": [mcp_cmd, "--mode", profile],
                }
            }
        },
    }


def _emit_setup_text(payload: dict[str, Any]) -> None:
    typer.echo(f"Ontology Toolkit setup (profile={payload['profile']}, root={payload['root']})")
    if payload["mcp_json_path"]:
        typer.echo(f"Wrote MCP config (.mcp.json mcpServers): {payload['mcp_json_path']}")
    if payload["tlc_jar_path"]:
        typer.echo(f"Verified TLC v{TLC_VERSION} jar: {payload['tlc_jar_path']}")
    typer.echo("Claude Code Marketplace:")
    for cmd in payload["claude_marketplace_commands"]:
        typer.echo(f"  {cmd}")
    typer.echo(f"Claude Code --plugin-dir:\n  {payload['claude_plugin_dir_command']}")
    typer.echo(f"OpenCode MCP config (opencode.json):\n  {json.dumps(payload['opencode_mcp_config'])}")


def run_setup(
    root: Path,
    profile: str,
    write_mcp_json: bool,
    fetch_tlc: bool,
    as_json: bool,
) -> None:
    """Configure project MCP integration, emit plugin registration commands, and install TLC."""
    if profile not in ("implementation", "elicitation"):
        raise fail_cli(f"unsupported profile {profile!r}; expected 'implementation' or 'elicitation'", as_json, "invalid_profile")
    resolved_root = root.resolve()
    try:
        mcp_path = _write_project_mcp_json(resolved_root, profile) if write_mcp_json else None
        tlc_path = _install_global_tlc(resolved_root) if fetch_tlc else None
    except (OSError, RuntimeError) as exc:
        raise fail_cli(str(exc), as_json, "setup_error") from exc
    payload = _build_setup_payload(resolved_root, profile, mcp_path, tlc_path)
    if as_json:
        emit_json(payload)
        return
    _emit_setup_text(payload)
