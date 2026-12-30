"""Tests for `ont setup`, `resolve_workspace_root`, and global TLC jar discovery."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ontology_toolkit.cli.commands_setup import TLC_SHA256, _verify_sha256
from ontology_toolkit.cli.main import app
from ontology_toolkit.mcp.server import resolve_workspace_root
from ontology_toolkit.verify.tlc_runner import discover_default_tlc_jar

runner = CliRunner()


def test_resolve_workspace_root_finds_parent_ontology_via_claude_project_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ONTOLOGY_WORKSPACE_ROOT", raising=False)
    parent_ws = tmp_path / "estate"
    (parent_ws / ".ontology").mkdir(parents=True)
    nested_repo = parent_ws / "services" / "billing" / "src"
    nested_repo.mkdir(parents=True)

    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(nested_repo))
    assert resolve_workspace_root() == parent_ws.resolve()

    other_ws = tmp_path / "override"
    other_ws.mkdir()
    monkeypatch.setenv("ONTOLOGY_WORKSPACE_ROOT", str(other_ws))
    assert resolve_workspace_root() == other_ws.resolve()

    explicit_ws = tmp_path / "explicit"
    explicit_ws.mkdir()
    assert resolve_workspace_root(explicit_root=explicit_ws) == explicit_ws.resolve()


def test_resolve_workspace_root_handles_git_and_plain_non_git_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ONTOLOGY_WORKSPACE_ROOT", raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)

    plain_dir = tmp_path / "brand_new_folder"
    plain_dir.mkdir()
    assert resolve_workspace_root(start_dir=plain_dir) == plain_dir.resolve()

    git_repo = tmp_path / "git_repo"
    git_sub = git_repo / "pkg" / "mod"
    git_sub.mkdir(parents=True)
    subprocess.run(["git", "init", str(git_repo)], check=True, capture_output=True)
    assert resolve_workspace_root(start_dir=git_sub) == git_repo.resolve()


def test_setup_writes_mcp_json_preserving_existing_servers(tmp_path: Path) -> None:
    mcp_file = tmp_path / ".mcp.json"
    mcp_file.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "other-tool": {"command": "other-mcp", "args": ["--stdio"]},
                }
            }
        ),
        encoding="utf-8",
    )

    res = runner.invoke(
        app,
        ["setup", "--root", str(tmp_path), "--profile", "elicitation", "--write-mcp-json", "--json"],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["profile"] == "elicitation"
    assert payload["mcp_json_path"] == str(mcp_file.resolve())
    assert any("ontology-architect@ontology-toolkit" in cmd for cmd in payload["claude_marketplace_commands"])
    assert payload["claude_plugin_dir_command"].endswith("plugin/ontology-architect")
    opencode_cmd = payload["opencode_mcp_config"]["mcp"]["ontology-architect"]["command"]
    assert opencode_cmd[0].endswith("ontology-mcp")
    assert opencode_cmd[1:] == ["--mode", "elicitation"]

    written = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert written["mcpServers"]["other-tool"] == {"command": "other-mcp", "args": ["--stdio"]}
    assert written["mcpServers"]["ontology-architect"]["command"].endswith("ontology-mcp")
    assert written["mcpServers"]["ontology-architect"]["args"] == ["--mode", "elicitation"]

    res_impl = runner.invoke(
        app,
        ["setup", "--root", str(tmp_path), "--profile", "implementation", "--write-mcp-json", "--json"],
    )
    assert res_impl.exit_code == 0, res_impl.output
    payload_impl = json.loads(res_impl.stdout)
    assert payload_impl["claude_plugin_dir_command"].endswith("plugin/ontology")
    written_impl = json.loads(mcp_file.read_text(encoding="utf-8"))
    assert written_impl["mcpServers"]["ontology"]["args"] == ["--mode", "implementation"]


def test_setup_wheel_install_without_marketplace_json_omits_site_packages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import ontology_toolkit.cli.commands_setup as setup_mod

    fake_site_pkg = tmp_path / "site-packages"
    fake_site_pkg.mkdir()
    monkeypatch.setattr(setup_mod, "_toolkit_root", lambda: fake_site_pkg)

    res = runner.invoke(
        app,
        ["setup", "--root", str(tmp_path), "--profile", "implementation", "--json"],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["toolkit_path"] is None
    assert "site-packages" not in payload["claude_plugin_dir_command"]
    assert payload["claude_plugin_dir_command"] == "claude --plugin-dir <checkout>/plugin/ontology"
    assert payload["claude_marketplace_commands"][0] == "/plugin marketplace add <path-or-git-url-to-ontology-toolkit>"


def test_setup_rejects_invalid_profile(tmp_path: Path) -> None:
    res = runner.invoke(app, ["setup", "--root", str(tmp_path), "--profile", "unknown", "--json"])
    assert res.exit_code != 0
    payload = json.loads(res.stdout)
    assert payload["code"] == "invalid_profile"


def test_setup_fetch_tlc_copies_local_jar_offline_and_discovers_globally(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo_jar = Path(__file__).resolve().parents[2] / ".tools" / "tla2tools.jar"
    if not repo_jar.is_file() or not _verify_sha256(repo_jar, TLC_SHA256):
        pytest.skip("Local SHA256-pinned .tools/tla2tools.jar not present for offline setup test.")

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))

    project_root = tmp_path / "project"
    project_root.mkdir()
    res = runner.invoke(app, ["setup", "--root", str(project_root), "--fetch-tlc", "--json"])
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)

    expected_global_jar = fake_home / ".ontology-toolkit" / "tools" / "tla2tools.jar"
    assert payload["tlc_jar_path"] == str(expected_global_jar)
    assert expected_global_jar.is_file()
    assert _verify_sha256(expected_global_jar, TLC_SHA256)

    # When package-ancestor .tools/tla2tools.jar is absent, discover_default_tlc_jar falls back to ~/.ontology-toolkit/tools/
    import ontology_toolkit.verify.tlc_runner as tlc_mod

    fake_pkg_file = tmp_path / "site-packages" / "ontology_toolkit" / "verify" / "tlc_runner.py"
    fake_pkg_file.parent.mkdir(parents=True)
    fake_pkg_file.write_text("# stub\n", encoding="utf-8")
    monkeypatch.setattr(tlc_mod, "__file__", str(fake_pkg_file))
    assert discover_default_tlc_jar(search_root=project_root) == expected_global_jar
