"""Git-backed .ontology/ persistence and disposable SQLite graph/FTS index."""

from ontology_toolkit.store.locking import workspace_lock
from ontology_toolkit.store.sqlite_index import SqliteOntologyIndex, build_sqlite_index
from ontology_toolkit.store.trace_store import decode_trace_event
from ontology_toolkit.store.workspace import OntologyWorkspace

__all__ = [
    "OntologyWorkspace",
    "SqliteOntologyIndex",
    "build_sqlite_index",
    "decode_trace_event",
    "workspace_lock",
]
