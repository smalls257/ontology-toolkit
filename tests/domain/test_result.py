from __future__ import annotations

from ontology_toolkit.domain.result import Err, Ok, Result


def _parse_positive_count(raw: str) -> Result[int]:
    if not raw.isdigit():
        return Err(error=f"non-numeric count: {raw}", code="invalid_count")
    parsed = int(raw)
    if parsed <= 0:
        return Err(error="count must exceed zero", code="non_positive_count")
    return Ok(parsed)


def test_ok_branch_carries_typed_value() -> None:
    outcome = _parse_positive_count("42")
    assert outcome.is_ok
    match outcome:
        case Ok(value):
            assert value == 42
        case Err():
            raise AssertionError("expected Ok result")


def test_err_branch_carries_reason_and_code() -> None:
    outcome = _parse_positive_count("zero")
    assert not outcome.is_ok
    match outcome:
        case Ok():
            raise AssertionError("expected Err result")
        case Err(error=reason, code=error_code):
            assert "non-numeric" in reason
            assert error_code == "invalid_count"
