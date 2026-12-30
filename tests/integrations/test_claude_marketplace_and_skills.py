"""Tests for Claude Code / Muse Code / OpenCode marketplace, dual plugins, skills, and SessionStart hook."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
from pathlib import Path

import yaml

from ontology_toolkit.mcp.server import create_mcp_server

REPO_ROOT = Path(__file__).resolve().parents[2]
EXPECTED_MCP_TOOLS = {
    "get_domain_slice",
    "check_blast_radius",
    "get_action_contract",
    "validate_design_contract",
    "verify_flow",
    "validate_traces",
    "stage_proposal",
    "ratify_proposal",
    "quarantine_drift",
    "detect_polysemy",
    "extract_unstructured",
}
SKILL_FILES = [
    REPO_ROOT / "plugin/ontology/skills/grounding-domain-changes/SKILL.md",
    REPO_ROOT / "plugin/ontology/skills/verifying-flows-and-traces/SKILL.md",
    REPO_ROOT / "plugin/ontology-architect/skills/bootstrapping-and-governing-ontology/SKILL.md",
    REPO_ROOT / "plugin/ontology-architect/skills/eliciting-and-ratifying-specs/SKILL.md",
]
COMMAND_FILES = [
    REPO_ROOT / "plugin/ontology/commands/ontology.md",
    REPO_ROOT / "plugin/ontology-architect/commands/ontology-govern.md",
]


def _parse_frontmatter(md_path: Path) -> tuple[dict[str, object], list[str]]:
    text = md_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    assert lines[0].strip() == "---", f"Missing YAML frontmatter start in {md_path}"
    end_idx = next((idx for idx, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
    assert end_idx is not None, f"Missing YAML frontmatter end in {md_path}"
    frontmatter = yaml.safe_load("\n".join(lines[1:end_idx]))
    assert isinstance(frontmatter, dict), f"Frontmatter must be a YAML mapping in {md_path}"
    return frontmatter, lines


def test_marketplace_and_plugin_manifests_are_valid() -> None:
    marketplace_path = REPO_ROOT / ".claude-plugin/marketplace.json"
    assert marketplace_path.is_file()
    marketplace = json.loads(marketplace_path.read_text(encoding="utf-8"))

    assert marketplace["name"] == "ontology-toolkit"
    assert marketplace["owner"]["name"] == "ontology-toolkit"
    assert marketplace["metadata"]["version"] == "0.1.0"

    plugins = {entry["name"]: entry for entry in marketplace["plugins"]}
    assert set(plugins.keys()) == {"ontology", "ontology-architect"}
    assert plugins["ontology"]["category"] == "development"
    assert plugins["ontology-architect"]["category"] == "architecture"

    expected_modes = {"ontology": "implementation", "ontology-architect": "elicitation"}
    for name, entry in plugins.items():
        plugin_dir = (REPO_ROOT / entry["source"]).resolve()
        assert plugin_dir.is_dir(), f"Missing plugin source directory: {plugin_dir}"

        manifest_path = plugin_dir / ".claude-plugin/plugin.json"
        assert manifest_path.is_file(), f"Missing plugin.json: {manifest_path}"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert manifest["name"] == name

        mcp_path = (plugin_dir / manifest["mcpServers"]).resolve()
        assert mcp_path.is_file(), f"Missing .mcp.json: {mcp_path}"
        mcp_cfg = json.loads(mcp_path.read_text(encoding="utf-8"))
        server_cfg = mcp_cfg["mcpServers"][name]
        assert server_cfg["command"] == "ontology-mcp"
        assert server_cfg["args"] == ["--mode", expected_modes[name]]

        assert "hooks" in manifest, f"Missing hooks entry in {manifest_path}"
        hooks_path = (plugin_dir / manifest["hooks"]).resolve()
        assert hooks_path.is_file(), f"Missing hooks.json: {hooks_path}"
        hooks_cfg = json.loads(hooks_path.read_text(encoding="utf-8"))
        cmd_str = hooks_cfg["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        assert 'sh "${CLAUDE_PLUGIN_ROOT}/bin/ontology-hook.sh"' in cmd_str
        assert "ontology-hook.cmd" in cmd_str
        assert (plugin_dir / "bin/ontology-hook.sh").is_file()
        assert os.access(plugin_dir / "bin/ontology-hook.sh", os.X_OK)
        assert (plugin_dir / "bin/ontology-hook.cmd").is_file()


def test_skills_and_commands_match_anthropic_rules_and_mcp_tools() -> None:
    server = create_mcp_server(REPO_ROOT, mode="elicitation")
    registered_tools = {tool.name for tool in server._tool_manager.list_tools()}
    assert EXPECTED_MCP_TOOLS <= registered_tools

    referenced_tools: set[str] = set()

    for skill_path in SKILL_FILES:
        assert skill_path.is_file(), f"Missing skill file: {skill_path}"
        fm, lines = _parse_frontmatter(skill_path)
        name = str(fm.get("name", ""))
        desc = str(fm.get("description", ""))

        assert re.fullmatch(r"[a-z0-9-]+", name), f"Invalid skill name {name!r} in {skill_path}"
        assert len(name) <= 64, f"Skill name exceeds 64 chars: {name!r}"
        assert name == skill_path.parent.name, f"Skill name {name!r} must match folder {skill_path.parent.name!r}"
        assert 0 < len(desc) <= 1024, f"Invalid description length in {skill_path}"
        assert not desc.startswith(("I ", "You ", "We ")), f"Skill description must be 3rd-person in {skill_path}"
        assert len(lines) < 250, f"Skill body exceeds 250 lines in {skill_path}"

        content = skill_path.read_text(encoding="utf-8")
        for tool_name in EXPECTED_MCP_TOOLS:
            if tool_name in content:
                referenced_tools.add(tool_name)

    for cmd_path in COMMAND_FILES:
        assert cmd_path.is_file(), f"Missing command file: {cmd_path}"
        fm, lines = _parse_frontmatter(cmd_path)
        assert str(fm.get("description", "")).strip(), f"Missing description in {cmd_path}"
        assert str(fm.get("allowed-tools", "")).strip(), f"Missing allowed-tools in {cmd_path}"
        assert len(lines) < 500, f"Command file exceeds 500 lines in {cmd_path}"

        content = cmd_path.read_text(encoding="utf-8")
        for tool_name in EXPECTED_MCP_TOOLS:
            if tool_name in content:
                referenced_tools.add(tool_name)

    assert referenced_tools == EXPECTED_MCP_TOOLS
    assert referenced_tools <= registered_tools


def test_session_start_hook_reports_missing_binary_without_blocking(tmp_path: Path) -> None:
    hook_script = REPO_ROOT / "plugin/ontology/bin/ontology-hook.sh"
    empty_home = tmp_path / "home"
    empty_home.mkdir()
    env = {
        "PATH": "/usr/bin:/bin",
        "HOME": str(empty_home),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
    }

    proc = subprocess.run(
        ["sh", str(hook_script), "SessionStart"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout.strip())
    assert "systemMessage" in payload
    assert "uv tool install" in payload["systemMessage"]


def test_session_start_hook_reports_active_ontology_workspace(tmp_path: Path) -> None:
    hook_script = REPO_ROOT / "plugin/ontology/bin/ontology-hook.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_mcp = fake_bin / "ontology-mcp"
    fake_mcp.write_text("#!/usr/bin/env sh\nexit 0\n", encoding="utf-8")
    fake_mcp.chmod(fake_mcp.stat().st_mode | stat.S_IXUSR)

    ont_dir = tmp_path / ".ontology"
    ont_dir.mkdir()
    (ont_dir / "config.yaml").write_text("workspace_name: demo\n", encoding="utf-8")

    env = {
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
    }

    proc = subprocess.run(
        ["sh", str(hook_script), "SessionStart"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout.strip())
    assert ".ontology/" in payload["systemMessage"]
    assert "get_domain_slice" in payload["systemMessage"]


def test_session_start_hook_silent_when_installed_without_workspace(tmp_path: Path) -> None:
    hook_script = REPO_ROOT / "plugin/ontology/bin/ontology-hook.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_mcp = fake_bin / "ontology-mcp"
    fake_mcp.write_text("#!/usr/bin/env sh\nexit 0\n", encoding="utf-8")
    fake_mcp.chmod(fake_mcp.stat().st_mode | stat.S_IXUSR)

    env = {
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(tmp_path),
    }

    proc = subprocess.run(
        ["sh", str(hook_script), "SessionStart"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stdout.strip() == ""
    assert os.access(hook_script, os.X_OK)


def test_session_start_hook_finds_parent_ontology_workspace(tmp_path: Path) -> None:
    hook_script = REPO_ROOT / "plugin/ontology/bin/ontology-hook.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    fake_mcp = fake_bin / "ontology-mcp"
    fake_mcp.write_text("#!/usr/bin/env sh\nexit 0\n", encoding="utf-8")
    fake_mcp.chmod(fake_mcp.stat().st_mode | stat.S_IXUSR)

    parent_ws = tmp_path / "estate"
    (parent_ws / ".ontology").mkdir(parents=True)
    (parent_ws / ".ontology" / "config.yaml").write_text("workspace_name: estate\n", encoding="utf-8")
    sub_repo = parent_ws / "services" / "billing"
    sub_repo.mkdir(parents=True)

    env = {
        "PATH": f"{fake_bin}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "CLAUDE_PROJECT_DIR": str(sub_repo),
    }

    proc = subprocess.run(
        ["sh", str(hook_script), "SessionStart"],
        cwd=sub_repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    payload = json.loads(proc.stdout.strip())
    assert ".ontology/" in payload["systemMessage"]
    assert "get_domain_slice" in payload["systemMessage"]
