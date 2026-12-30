"""Deterministic OpenAPI 3.x, SQL DDL, and Protobuf extractors."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ontology_toolkit.domain.evidence import ObservedFact
from ontology_toolkit.domain.identifiers import ScopedEntityId
from ontology_toolkit.domain.result import Err, Ok, Result
from ontology_toolkit.extractors._shared import SourceCtx, build_fact, normalize_table_name, read_utf8_text

_HTTP_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options", "head"})
_CREATE_TABLE_RE = re.compile(
    r'\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z_"`\[\]][A-Za-z0-9_."`\[\]]*)',
    re.IGNORECASE,
)
_PROTO_MESSAGE_RE = re.compile(r"^\s*message\s+([A-Za-z_][A-Za-z0-9_]*)")


def extract_openapi_facts(
    file_path: Path, context: str, repo_name: str = ""
) -> Result[tuple[ObservedFact, ...]]:
    """Parse an OpenAPI 3.x YAML/JSON spec into api_route and dto_field facts."""
    text_res = read_utf8_text(file_path)
    if isinstance(text_res, Err):
        return text_res
    spec_res = _parse_openapi_mapping(text_res.value, file_path)
    if isinstance(spec_res, Err):
        return spec_res
    src = SourceCtx(file_path=file_path, context=context, repo_name=repo_name)
    spec = spec_res.value
    facts: list[ObservedFact] = []
    facts.extend(_extract_paths_facts(src, spec.get("paths")))
    facts.extend(_extract_component_schema_facts(src, spec.get("components")))
    return Ok(tuple(facts))


def _parse_openapi_mapping(text: str, file_path: Path) -> Result[dict[str, Any]]:
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return Err(error=f"invalid YAML/JSON in {file_path}: {exc}", code="invalid_openapi")
    if not isinstance(loaded, dict):
        return Err(error=f"OpenAPI root must be a mapping in {file_path}", code="invalid_openapi")
    if not any(key in loaded for key in ("openapi", "paths", "components")):
        return Err(error=f"missing OpenAPI keys in {file_path}", code="invalid_openapi")
    return Ok(loaded)


def _extract_paths_facts(src: SourceCtx, paths: Any) -> list[ObservedFact]:
    if not isinstance(paths, dict):
        return []
    facts: list[ObservedFact] = []
    for path_str, path_item in paths.items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if str(method).lower() in _HTTP_METHODS and isinstance(operation, dict):
                facts.extend(_extract_operation_facts(src, str(method).upper(), str(path_str), operation))
    return facts


def _extract_operation_facts(
    src: SourceCtx, method: str, path_str: str, operation: dict[str, Any]
) -> list[ObservedFact]:
    route_label = f"{method} {path_str}"
    route_fact = build_fact(
        src, "api_route", "openapi", src.subject_svc, "EXPOSES_ROUTE",
        route_label, None, route_label,
        {"method": method, "path": path_str, "summary": str(operation.get("summary", ""))},
    )
    facts: list[ObservedFact] = [route_fact]
    facts.extend(_extract_media_properties(src, route_label, operation.get("requestBody")))
    responses = operation.get("responses")
    if isinstance(responses, dict):
        for resp in responses.values():
            facts.extend(_extract_media_properties(src, route_label, resp))
    return facts


def _extract_media_properties(src: SourceCtx, route_label: str, container: Any) -> list[ObservedFact]:
    if not isinstance(container, dict):
        return []
    content = container.get("content")
    if not isinstance(content, dict):
        return []
    facts: list[ObservedFact] = []
    for media in content.values():
        schema = media.get("schema") if isinstance(media, dict) else None
        facts.extend(_extract_schema_properties(src, route_label, schema))
    return facts


def _extract_component_schema_facts(src: SourceCtx, components: Any) -> list[ObservedFact]:
    if not isinstance(components, dict):
        return []
    schemas = components.get("schemas")
    if not isinstance(schemas, dict):
        return []
    facts: list[ObservedFact] = []
    for schema_name, schema_spec in schemas.items():
        facts.extend(_extract_schema_properties(src, str(schema_name), schema_spec))
    return facts


def _extract_schema_properties(src: SourceCtx, owner_name: str, schema: Any) -> list[ObservedFact]:
    if not isinstance(schema, dict):
        return []
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        return []
    facts: list[ObservedFact] = []
    for prop_name, prop_spec in properties.items():
        desc = str(prop_spec.get("description", "")) if isinstance(prop_spec, dict) else ""
        facts.append(build_fact(
            src, "dto_field", "openapi", f"schema:{owner_name}", "HAS_FIELD",
            str(prop_name), None, f"{owner_name}.{prop_name}",
            {"route_or_schema": owner_name, "description": desc},
        ))
    return facts


def extract_ddl_and_proto_facts(
    file_path: Path, context: str, repo_name: str = ""
) -> tuple[ObservedFact, ...]:
    """Extract CREATE TABLE DDL and Protobuf message definitions."""
    text_res = read_utf8_text(file_path)
    if isinstance(text_res, Err):
        return ()
    src = SourceCtx(file_path=file_path, context=context, repo_name=repo_name)
    suffix = file_path.suffix.lower()
    if suffix == ".sql":
        return _extract_ddl_facts(src, text_res.value)
    if suffix == ".proto":
        return _extract_proto_facts(src, text_res.value)
    return ()


def _extract_ddl_facts(src: SourceCtx, text: str) -> tuple[ObservedFact, ...]:
    facts: list[ObservedFact] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = _CREATE_TABLE_RE.search(line)
        if match:
            target = f"postgres://{normalize_table_name(match.group(1))}"
            facts.append(build_fact(
                src, "table_ddl", "sql_ddl", src.subject_svc, "DEFINES_TABLE",
                target, line_no, line.strip(),
            ))
    return tuple(facts)


def _extract_proto_facts(src: SourceCtx, text: str) -> tuple[ObservedFact, ...]:
    facts: list[ObservedFact] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = _PROTO_MESSAGE_RE.search(line)
        if match:
            target = ScopedEntityId(context=src.context, name=match.group(1)).canonical
            facts.append(build_fact(
                src, "event_schema", "protobuf", src.subject_svc, "DEFINES_EVENT_SCHEMA",
                target, line_no, line.strip(),
            ))
    return tuple(facts)
