"""TLC model-checker subprocess runner with behavioral-mutant enforcement."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from ontology_toolkit.domain.models import EntitySpec, FlowSpec
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.domain.verification import VerificationVerdict
from ontology_toolkit.verify.tla_actions import action_name
from ontology_toolkit.verify.tla_compiler import build_symbol_table, compile_tla_spec
from ontology_toolkit.verify.tlc_output_parser import (
    extract_violation,
    is_model_check_violation,
    parse_action_coverage,
    parse_counterexample,
    parse_state_counts,
)

TlcRunner = Callable[[Path, Path, Path], tuple[int, str]]


def discover_default_tlc_jar(search_root: Path | None = None) -> Path | None:
    """Locate `tla2tools.jar` under `search_root`, package root `.tools/`, or `~/.ontology-toolkit/tools/`."""
    candidates: list[Path] = []
    if search_root is not None:
        candidates.append(search_root / ".tools" / "tla2tools.jar")
    candidates.append(Path(__file__).resolve().parents[3] / ".tools" / "tla2tools.jar")
    candidates.append(Path.home() / ".ontology-toolkit" / "tools" / "tla2tools.jar")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def verify_flow_tlc(
    flow: FlowSpec,
    entities: Sequence[EntitySpec] = (),
    tlc_jar_path: Path | None = None,
    runner: TlcRunner | None = None,
    auto_discover_jar: bool = False,
) -> Result[VerificationVerdict]:
    """Compile `flow` to TLA+ and run TLC on both the spec and a planted mutant."""
    resolved_jar = _resolve_tlc_jar(tlc_jar_path, auto_discover_jar=auto_discover_jar)
    if resolved_jar is None and runner is None:
        return Err(
            error="TLC jar not configured; pass --tlc-jar or set TLC_JAR",
            code="tlc_jar_unavailable",
        )
    active_runner = runner or _make_subprocess_runner(resolved_jar)  # type: ignore[arg-type]
    return _execute_tlc_pair(flow, entities, active_runner)


def _resolve_tlc_jar(
    tlc_jar_path: Path | None,
    auto_discover_jar: bool = False,
) -> Path | None:
    if tlc_jar_path is not None:
        return tlc_jar_path if tlc_jar_path.is_file() else None
    env_path = os.environ.get("TLC_JAR", "").strip()
    if env_path:
        candidate = Path(env_path)
        return candidate if candidate.is_file() else None
    if auto_discover_jar:
        return discover_default_tlc_jar()
    return None


def _make_subprocess_runner(jar_path: Path) -> TlcRunner:
    def _run(tla_path: Path, cfg_path: Path, workdir: Path) -> tuple[int, str]:
        cmd = [
            "java",
            "-XX:+UseParallelGC",
            "-cp",
            str(jar_path),
            "tlc2.TLC",
            "-workers",
            "1",
            "-cleanup",
            "-coverage",
            "1",
            "-config",
            str(cfg_path),
            str(tla_path),
        ]
        proc = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True, check=False)
        return proc.returncode, f"{proc.stdout}\n{proc.stderr}"

    return _run


def _execute_tlc_pair(
    flow: FlowSpec,
    entities: Sequence[EntitySpec],
    runner: TlcRunner,
) -> Result[VerificationVerdict]:
    tla_text, cfg_text, mutant_text = compile_tla_spec(flow, entities)
    try:
        main_rc, main_out = _run_in_tempdir(tla_text, cfg_text, runner)
        if main_rc != 0 and not is_model_check_violation(main_out):
            return Err(
                error=f"TLC execution failed (rc={main_rc}): {main_out.strip()}",
                code="tlc_execution_error",
            )
        states_explored, _ = parse_state_counts(main_out)
        if main_rc == 0 and states_explored == 0:
            return Err(
                error="TLC explored 0 states (unsatisfiable Init)",
                code="tlc_zero_states_explored",
            )
        mutant_rc, mutant_out = _run_in_tempdir(mutant_text, cfg_text, runner)
    except FileNotFoundError as exc:
        return Err(error=f"TLC runner executable missing: {exc}", code="tlc_runner_unavailable")
    mutant_killed = mutant_rc != 0 and is_model_check_violation(mutant_out)
    return Ok(_build_verdict(flow, main_rc, main_out, mutant_killed=mutant_killed))


def _run_in_tempdir(tla_text: str, cfg_text: str, runner: TlcRunner) -> tuple[int, str]:
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        mod_name = _extract_module_name(tla_text)
        tla_path = workdir / f"{mod_name}.tla"
        cfg_path = workdir / f"{mod_name}.cfg"
        tla_path.write_text(tla_text, encoding="utf-8")
        cfg_path.write_text(cfg_text, encoding="utf-8")
        return runner(tla_path, cfg_path, workdir)


def _extract_module_name(tla_text: str) -> str:
    match = re.search(r"----\s+MODULE\s+([A-Za-z0-9_]+)\s+----", tla_text)
    return match.group(1) if match else "FlowSpec"


def _build_verdict(
    flow: FlowSpec,
    main_rc: int,
    stdout: str,
    mutant_killed: bool,
) -> VerificationVerdict:
    states, transitions = parse_state_counts(stdout)
    coverage = parse_action_coverage(stdout)
    symbols = build_symbol_table(flow)
    var_to_entity = {var: key for key, var in symbols.entity_vars.items()}
    action_actors = {action_name(idx, step): step.actor for idx, step in enumerate(flow.steps)}
    counterexample = (
        parse_counterexample(stdout, var_to_entity, action_actors) if main_rc != 0 else ()
    )
    violated = _resolve_violation(main_rc, stdout, mutant_killed)
    return VerificationVerdict(
        passed=(main_rc == 0 and mutant_killed),
        engine="tlc",
        flow_id=flow.flow_id,
        states_explored=states,
        transitions_explored=transitions,
        action_coverage=coverage,
        vacuity_mutant_killed=mutant_killed,
        violated_invariant=violated,
        counterexample=counterexample,
        tool_version="tlc-2.19",
    )


def _resolve_violation(main_rc: int, stdout: str, mutant_killed: bool) -> str | None:
    if main_rc != 0:
        return extract_violation(stdout)
    if not mutant_killed:
        return "vacuous_spec_mutant_survived"
    return None
