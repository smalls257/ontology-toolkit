"""Typer entrypoint (`ont`) for ontology-toolkit."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from ontology_toolkit.cli.commands_query import run_blast, run_slice, run_validate_contract
from ontology_toolkit.cli.commands_setup import run_setup
from ontology_toolkit.cli.commands_triage import run_triage
from ontology_toolkit.cli.commands_ui import export_ui_command, serve_ui_command
from ontology_toolkit.cli.commands_verify import run_validate_traces, run_verify
from ontology_toolkit.cli.commands_workspace import run_bootstrap_tbox, run_ingest_doc, run_init, run_scan
from ontology_toolkit.ui import AtlasServerConfig

app = typer.Typer(name="ont", help="Self-contained ontology, drift, and formal verification CLI.", no_args_is_help=True)

RootOpt = Annotated[Path, typer.Option("--root", help="Workspace root containing .ontology/")]
JsonOpt = Annotated[bool, typer.Option("--json", help="Emit machine-readable JSON output.")]


@app.command("init")
def init_cmd(
    root: RootOpt = Path("."),
    name: Annotated[str, typer.Option("--name", help="Workspace display name.")] = "default",
    as_json: JsonOpt = False,
) -> None:
    """Initialize .ontology/ workspace directory layout."""
    run_init(root, name, as_json)


@app.command("scan")
def scan_cmd(
    repo_paths: Annotated[list[Path], typer.Argument(help="Repository directories to scan.")],
    root: RootOpt = Path("."),
    declared_repo: Annotated[list[str] | None, typer.Option("--declared-repo", help="Declared estate repo names.")] = None,
    diff_normative: Annotated[bool, typer.Option("--diff-normative", help="Diff observed facts vs normative TBoxes.")] = False,
    incremental: Annotated[bool, typer.Option("--incremental/--full", help="Scan only git-changed files since last SHA.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Scan repositories for observed facts, proposals, coverage, and polysemy."""
    run_scan(root, repo_paths, diff_normative, as_json, declared_repo, incremental)


@app.command("bootstrap-tbox")
def bootstrap_tbox_cmd(
    root: RootOpt = Path("."),
    overwrite: Annotated[
        bool, typer.Option("--overwrite", help="Replace existing TBoxes from scratch instead of merging.")
    ] = False,
    as_json: JsonOpt = False,
) -> None:
    """Bootstrap draft TBoxes from observed facts into .ontology/tbox/."""
    run_bootstrap_tbox(root, as_json, overwrite)


@app.command("ingest-doc")
def ingest_doc_cmd(
    doc_path: Annotated[Path, typer.Argument(help="Path to unstructured or ADR document to ingest.")],
    root: RootOpt = Path("."),
    source_kind: Annotated[str, typer.Option("--source-kind", help="Document source kind: unstructured or adr.")] = "unstructured",
    as_json: JsonOpt = False,
) -> None:
    """Extract TBox-constrained proposals from a document and stage them."""
    run_ingest_doc(root, doc_path, source_kind, as_json)


@app.command("slice")
def slice_cmd(
    term: Annotated[list[str], typer.Option("--term", "-t", help="Anchor query term (repeatable).")],
    root: RootOpt = Path("."),
    context: Annotated[list[str] | None, typer.Option("--context", "-c", help="Filter bounded contexts.")] = None,
    max_depth: Annotated[int, typer.Option("--max-depth", help="Graph expansion depth (1 or 2).")] = 2,
    token_budget: Annotated[int, typer.Option("--token-budget", help="Approximate token budget.")] = 1200,
    as_json: JsonOpt = False,
) -> None:
    """Compile a token-budgeted normative domain slice."""
    run_slice(root, term, context, max_depth, token_budget, as_json)


@app.command("blast")
def blast_cmd(
    entity_id: Annotated[str, typer.Argument(help="Scoped entity id (Context::Entity).")],
    root: RootOpt = Path("."),
    change: Annotated[str, typer.Option("--change", help="Proposed change description.")] = "proposed change",
    include_observed_drift: Annotated[
        bool, typer.Option("--include-observed-drift/--no-observed-drift", help="Include observed/drift impacts.")
    ] = True,
    as_json: JsonOpt = False,
) -> None:
    """Compute blast-radius impact report for a scoped entity."""
    run_blast(root, entity_id, change, include_observed_drift, as_json)


@app.command("validate-contract")
def validate_contract_cmd(
    files: Annotated[list[Path], typer.Argument(help="Source files to validate.")],
    context: Annotated[str, typer.Option("--context", "-c", help="Bounded context of the edited files.")],
    root: RootOpt = Path("."),
    as_json: JsonOpt = False,
) -> None:
    """Validate source files against normative TBox design contracts."""
    run_validate_contract(root, context, files, as_json)


@app.command("triage")
def triage_cmd(
    root: RootOpt = Path("."),
    quarantine: Annotated[str | None, typer.Option("--quarantine", help="DriftAlert ID to quarantine.")] = None,
    ticket: Annotated[str | None, typer.Option("--ticket", help="Optional ticket reference for quarantine.")] = None,
    ratify: Annotated[str | None, typer.Option("--ratify", help="Proposal ID to ratify.")] = None,
    policy: Annotated[str, typer.Option("--policy", help="Ratification policy name.")] = "",
    actor: Annotated[str, typer.Option("--actor", help="Ratifying actor.")] = "",
    evidence: Annotated[str, typer.Option("--evidence", help="Evidence URI for ratification.")] = "",
    apply: Annotated[bool, typer.Option("--apply/--no-apply", help="Materialize ratified proposal into TBox.")] = True,
    as_json: JsonOpt = False,
) -> None:
    """Quarantine drift alerts or ratify staged proposals."""
    run_triage(root, quarantine, ticket, ratify, policy, actor, evidence, apply, as_json)


@app.command("verify")
def verify_cmd(
    flow: Annotated[str, typer.Option("--flow", help="FlowSpec ID to verify.")],
    root: RootOpt = Path("."),
    engine: Annotated[str, typer.Option("--engine", help="Verification engine: bfs or tlc.")] = "bfs",
    tlc_jar: Annotated[Path | None, typer.Option("--tlc-jar", help="Optional path to tla2tools.jar.")] = None,
    as_json: JsonOpt = False,
) -> None:
    """Verify a FlowSpec via explicit-state BFS or TLC."""
    run_verify(root, flow, engine, tlc_jar, as_json)


@app.command("validate-traces")
def validate_traces_cmd(
    flow: Annotated[str, typer.Option("--flow", help="FlowSpec ID to validate against.")],
    trace_files: Annotated[list[Path] | None, typer.Argument(help="JSONL trace files to validate.")] = None,
    root: RootOpt = Path("."),
    all_traces: Annotated[bool, typer.Option("--all", help="Validate all committed traces in .ontology/traces/.")] = False,
    save_regression: Annotated[str | None, typer.Option("--save-regression", help="Save trace as .ontology/traces/<slug>.jsonl.")] = None,
    as_json: JsonOpt = False,
) -> None:
    """Validate runtime JSONL execution traces against TBox contracts."""
    run_validate_traces(root, flow, trace_files or [], all_traces, save_regression, as_json)


@app.command("mcp")
def mcp_cmd(
    root: RootOpt = Path("."),
    mode: Annotated[str, typer.Option("--mode", help="MCP profile: implementation or elicitation.")] = "implementation",
    print_tools: Annotated[bool, typer.Option("--print-tools", help="Print exposed tools and exit.")] = False,
) -> None:
    """Run the dual-profile ontology-mcp server."""
    from ontology_toolkit.mcp.server import main as run_mcp_main

    args = ["--root", str(root), "--mode", mode]
    if print_tools:
        args.append("--print-tools")
    rc = run_mcp_main(args)
    if rc != 0:
        raise typer.Exit(code=rc)


@app.command("ui")
def ui_cmd(
    root: RootOpt = Path("."),
    export: Annotated[Path | None, typer.Option("--export", help="Export single-file offline HTML snapshot.")] = None,
    host: Annotated[str, typer.Option("--host", help="Bind address (loopback only by default).")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", help="HTTP port for live Atlas server.")] = 8770,
    open_browser: Annotated[bool, typer.Option("--open", help="Open Atlas in default browser.")] = False,
    allow_lan: Annotated[bool, typer.Option("--allow-lan", help="Permit non-loopback bind host.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Serve the live 1D Hybrid Blueprint Atlas UI or export a static HTML snapshot."""
    output_format = "json" if as_json else "text"
    if export is not None:
        export_ui_command(root, export, output_format)
        return
    config = AtlasServerConfig(
        host=host,
        port=port,
        bind_scope="lan" if allow_lan else "loopback",
        launch_browser=open_browser,
    )
    serve_ui_command(root, config, output_format)


@app.command("setup")
def setup_cmd(
    root: RootOpt = Path("."),
    profile: Annotated[str, typer.Option("--profile", help="MCP profile: implementation or elicitation.")] = "implementation",
    write_mcp_json: Annotated[bool, typer.Option("--write-mcp-json", help="Write/merge ontology entry into <root>/.mcp.json.")] = False,
    fetch_tlc: Annotated[bool, typer.Option("--fetch-tlc", help="Install SHA256-pinned tla2tools.jar into ~/.ontology-toolkit/tools/.")] = False,
    as_json: JsonOpt = False,
) -> None:
    """Configure MCP/plugin registration and optionally install global TLC."""
    run_setup(root, profile, write_mcp_json, fetch_tlc, as_json)
