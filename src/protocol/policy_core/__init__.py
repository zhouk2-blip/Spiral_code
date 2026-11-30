"""Shared primitives for the ``policy_core`` modules behind the ``graph_policy`` CLI.

This package file holds only cross-module infrastructure: the protocol error,
durable JSON writes, content hashing, and the subset JSON-Schema validator that
reads ``schemas/research_protocol.schema.json``. Campaign rules live in
``campaign``, evidence in ``evidence``, agent dispatch in ``agents``, and
execution in ``execution``.
"""
from __future__ import annotations

import contextlib
import copy
import datetime as dt
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

PROTOCOL_VERSION = 1
REPO_ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = REPO_ROOT / "schemas" / "research_protocol.schema.json"

__all__ = [
    "PROTOCOL_VERSION",
    "ProtocolError",
    "SCHEMA_PATH",
    "TERMINAL_TICKET_STATES",
    "append_jsonl",
    "canonical_hash",
    "file_sha256",
    "run_file",
    "finite_float",
    "read_json",
    "read_jsonl",
    "utc_now",
    "validate_payload",
    "write_json",
]


#: Ticket statuses after which a ticket never runs again.
TERMINAL_TICKET_STATES = frozenset({"completed", "failed", "cancelled"})


class ProtocolError(ValueError):
    """Raised when a protocol value, payload, or transition is invalid."""


@contextlib.contextmanager
def reraise_as(error: type[ProtocolError]) -> Iterator[None]:
    """Report a protocol violation found inside a block as ``error``."""
    try:
        yield
    except error:
        raise
    except ProtocolError as exc:
        raise error(str(exc)) from exc


def utc_now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat()


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def run_file(run: Path, source: str) -> Path | None:
    """The file a run-relative source names (any ``#fragment`` dropped), or None
    when it resolves outside the run or is not a file."""
    run = Path(run).resolve()
    path = (run / source.split("#", 1)[0]).resolve()
    return path if path.is_relative_to(run) and path.is_file() else None


def file_sha256(path: Path) -> str:
    """SHA-256 of a file's bytes, read in 1 MiB blocks."""
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def finite_float(value: Any) -> float | None:
    """Coerce to a finite float, rejecting bools, ``None``, NaN, and strings."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ProtocolError(f"invalid JSON file {path}: {exc}") from exc


def write_json(path: Path, payload: Any) -> None:
    """Replace one JSON file durably without ever exposing partial contents."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    temporary_path = Path(temporary)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def append_jsonl(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    line = (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(descriptor, line)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def read_jsonl(path: Path) -> Iterator[dict[str, Any]]:
    if not path.is_file():
        return
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            record = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ProtocolError(f"{path}:{number} is not valid JSON: {exc}") from exc
        if not isinstance(record, dict):
            raise ProtocolError(f"{path}:{number} is not a JSON object")
        yield record


_SCHEMA_CACHE: dict[str, Any] = {}


def _schema_document() -> dict[str, Any]:
    if not _SCHEMA_CACHE:
        document = read_json(SCHEMA_PATH)
        if not isinstance(document, dict) or "$defs" not in document:
            raise ProtocolError(f"{SCHEMA_PATH} is not a usable protocol schema")
        _SCHEMA_CACHE.update(document)
    return _SCHEMA_CACHE


def payload_kinds() -> list[str]:
    return sorted(_schema_document()["$defs"])


def output_example(kind: str, context: Mapping[str, Any] | None = None) -> dict:
    """Purpose: Supply the template for the one decision a Search Policy request asks for.
    Input: The selected schema and the request’s current method-account revision.
    Output: Its example from the same version of the protocol schema.
    """
    examples = _schema_document()["$defs"][kind]["examples"]
    tree = (context or {}).get("hypotheses") or {}
    if kind == "method_research" and tree.get("account_revision") and not tree.get("review_due"):
        return {**examples[1], "reuse_revision": tree["account_revision"]}
    return examples[0]


def validate_payload(kind: str, payload: Any, *, label: str | None = None) -> Any:
    """Validate one payload against ``$defs/<kind>`` and return it unchanged.

    The repository ships no ``jsonschema`` dependency, so this implements the
    subset the protocol schema uses: ``type``, ``enum``, ``const``, ``oneOf``,
    ``$ref``, ``required``, ``properties``, ``additionalProperties``, ``items``,
    ``prefixItems``, ``pattern``, ``minLength``, ``maxLength``, and the numeric
    and item-count bounds.
    """
    document = _schema_document()
    definitions = document["$defs"]
    if kind not in definitions:
        raise ProtocolError(f"unknown protocol payload kind {kind}")
    errors: list[str] = []
    _check(payload, definitions[kind], definitions, label or kind, errors)
    if errors:
        raise ProtocolError("; ".join(errors[:8]))
    return payload


_TYPE_MAP: dict[str, Any] = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _type_matches(value: Any, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    expected = _TYPE_MAP.get(name)
    return expected is not None and isinstance(value, expected)


def _check(
    value: Any,
    schema: Mapping[str, Any],
    definitions: Mapping[str, Any],
    path: str,
    errors: list[str],
) -> None:
    reference = schema.get("$ref")
    if reference:
        prefix = "#/$defs/"
        if not reference.startswith(prefix):
            raise ProtocolError(f"unresolvable schema reference {reference}")
        target = definitions
        for part in reference[len(prefix):].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if key not in target:
                raise ProtocolError(f"unresolvable schema reference {reference}")
            target = target[key]
        _check(value, target, definitions, path, errors)
        return

    options = schema.get("oneOf")
    if options:
        matches = 0
        for option in options:
            probe: list[str] = []
            _check(value, option, definitions, path, probe)
            matches += not probe
        if matches != 1:
            errors.append(f"{path} matches {matches} of {len(options)} allowed shapes")
        return

    declared = schema.get("type")
    if declared is not None:
        names = declared if isinstance(declared, list) else [declared]
        if not any(_type_matches(value, str(name)) for name in names):
            errors.append(f"{path} must be {' or '.join(str(n) for n in names)}")
            return

    if "const" in schema and value != schema["const"]:
        errors.append(f"{path} must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path} must be one of {sorted(map(str, schema['enum']))}")

    if isinstance(value, str):
        pattern = schema.get("pattern")
        if pattern and not re.search(str(pattern), value):
            errors.append(f"{path} must match {pattern}")
        minimum_length = schema.get("minLength")
        if minimum_length is not None and len(value) < int(minimum_length):
            errors.append(f"{path} must be at least {minimum_length} characters")
        maximum_length = schema.get("maxLength")
        if maximum_length is not None and len(value) > int(maximum_length):
            errors.append(
                f"{path} must be at most {maximum_length} characters, not {len(value)}"
            )

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        for key, ok, text in (
            ("minimum", lambda a, b: a >= b, "at least"),
            ("maximum", lambda a, b: a <= b, "at most"),
            ("exclusiveMinimum", lambda a, b: a > b, "greater than"),
        ):
            bound = schema.get(key)
            if bound is not None and not ok(value, bound):
                errors.append(f"{path} must be {text} {bound}")

    if isinstance(value, list):
        _check_array(value, schema, definitions, path, errors)
    if isinstance(value, dict):
        _check_object(value, schema, definitions, path, errors)


def _check_array(
    value: Sequence[Any],
    schema: Mapping[str, Any],
    definitions: Mapping[str, Any],
    path: str,
    errors: list[str],
) -> None:
    minimum_items = schema.get("minItems")
    if minimum_items is not None and len(value) < int(minimum_items):
        errors.append(f"{path} must contain at least {minimum_items} items")
    maximum_items = schema.get("maxItems")
    if maximum_items is not None and len(value) > int(maximum_items):
        errors.append(f"{path} must contain at most {maximum_items} items")
    prefix = schema.get("prefixItems")
    if isinstance(prefix, list):
        for index, item_schema in enumerate(prefix):
            if index < len(value):
                _check(value[index], item_schema, definitions, f"{path}[{index}]", errors)
    item_schema = schema.get("items")
    if isinstance(item_schema, dict):
        start = len(prefix) if isinstance(prefix, list) else 0
        for index in range(start, len(value)):
            _check(value[index], item_schema, definitions, f"{path}[{index}]", errors)


def _check_object(
    value: Mapping[str, Any],
    schema: Mapping[str, Any],
    definitions: Mapping[str, Any],
    path: str,
    errors: list[str],
) -> None:
    properties = schema.get("properties")
    properties = properties if isinstance(properties, dict) else {}
    for name in schema.get("required", []):
        if name not in value:
            errors.append(f"{path} is missing required field {name}")
    additional = schema.get("additionalProperties")
    if additional is False:
        unknown = sorted(set(value) - set(properties))
        if unknown:
            errors.append(f"{path} has unknown fields {unknown}")
    for name, item in value.items():
        if name in properties:
            _check(item, properties[name], definitions, f"{path}.{name}", errors)
        elif isinstance(additional, dict):
            _check(item, additional, definitions, f"{path}.{name}", errors)
