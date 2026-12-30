"""Deterministic AST, SQL, ORM, OpenAPI, Protobuf, and constrained LLM/ADR extractors."""

from ontology_toolkit.extractors.adr_markdown import extract_adr_proposals
from ontology_toolkit.extractors.ast_sql import extract_code_and_sql_facts
from ontology_toolkit.extractors.openapi_ddl import extract_ddl_and_proto_facts, extract_openapi_facts
from ontology_toolkit.extractors.scanner import scan_repositories, scan_repositories_incremental
from ontology_toolkit.extractors.unstructured_llm import (
    CompletionFn,
    build_http_completion_fn,
    extract_unstructured_proposals,
)

__all__ = [
    "CompletionFn",
    "build_http_completion_fn",
    "extract_adr_proposals",
    "extract_code_and_sql_facts",
    "extract_ddl_and_proto_facts",
    "extract_openapi_facts",
    "extract_unstructured_proposals",
    "scan_repositories",
    "scan_repositories_incremental",
]
