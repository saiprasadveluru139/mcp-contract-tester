"""Contract diffing: tool/schema drift and response-shape drift."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from .cassette import RecordedExchange


@dataclass
class Change:
    """A single detected difference between the cassette and the live server."""

    kind: str  # tool.added | tool.removed | tool.description | tool.schema | response.shape | response.error
    subject: str  # tool name, or a label for the recorded call
    detail: str

    def __str__(self) -> str:
        return f"[{self.kind}] {self.subject}: {self.detail}"


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if value is None:
        return "null"
    return type(value).__name__


def _short(value: Any, limit: int = 60) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def diff_json(old: Any, new: Any, path: str = "$") -> list[str]:
    """Deep-compare two JSON values; return human-readable change lines."""
    changes: list[str] = []
    if isinstance(old, (int, float)) and isinstance(new, (int, float)) and not isinstance(
        old, bool
    ) and not isinstance(new, bool):
        if old != new:
            changes.append(f"{path}: {_short(old)} -> {_short(new)}")
        return changes
    if type(old) is not type(new):
        changes.append(f"{path}: type {_type_name(old)} -> {_type_name(new)}")
        return changes
    if isinstance(old, dict):
        for key in sorted(set(old) | set(new)):
            sub = f"{path}.{key}"
            if key not in old:
                changes.append(f"{sub}: added ({_short(new[key])})")
            elif key not in new:
                changes.append(f"{sub}: removed (was {_short(old[key])})")
            else:
                changes.extend(diff_json(old[key], new[key], sub))
    elif isinstance(old, list):
        if len(old) != len(new):
            changes.append(f"{path}: list length {len(old)} -> {len(new)}")
        for i, (a, b) in enumerate(zip(old, new)):
            changes.extend(diff_json(a, b, f"{path}[{i}]"))
    elif old != new:
        changes.append(f"{path}: {_short(old)} -> {_short(new)}")
    return changes


def _normalize_schema(node: Any) -> Any:
    """Deep-copy a JSON Schema with every ``required`` list sorted.

    The order of names in ``required`` carries no meaning, so it must not
    register as drift.
    """
    node = copy.deepcopy(node)
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "required" and isinstance(value, list):
                node[key] = sorted(value)
            else:
                node[key] = _normalize_schema(value)
    elif isinstance(node, list):
        return [_normalize_schema(item) for item in node]
    return node


def diff_tools(
    recorded_tools: list[dict[str, Any]], current_tools: list[dict[str, Any]]
) -> list[Change]:
    """Diff two tools/list results: added/removed tools, description and schema changes."""
    changes: list[Change] = []
    recorded = {t.get("name", ""): t for t in recorded_tools}
    current = {t.get("name", ""): t for t in current_tools}

    for name in sorted(set(recorded) - set(current)):
        changes.append(
            Change("tool.removed", name, "tool was recorded but is no longer offered")
        )
    for name in sorted(set(current) - set(recorded)):
        changes.append(
            Change("tool.added", name, "tool is offered now but was not in the recording")
        )
    for name in sorted(set(recorded) & set(current)):
        old, new = recorded[name], current[name]
        if old.get("description") != new.get("description"):
            changes.append(
                Change(
                    "tool.description",
                    name,
                    f"description changed: {_short(old.get('description'))} "
                    f"-> {_short(new.get('description'))}",
                )
            )
        old_schema = _normalize_schema(old.get("inputSchema") or {})
        new_schema = _normalize_schema(new.get("inputSchema") or {})
        for line in diff_json(old_schema, new_schema, path="inputSchema"):
            changes.append(Change("tool.schema", name, line))
    return changes


def shape_of(value: Any) -> Any:
    """Structural signature of a JSON value: types and keys, not leaf values.

    Two responses have the same shape when their signatures are equal, even
    if the actual strings/numbers differ (timestamps, ids, computed values).
    """
    if isinstance(value, dict):
        return {"object": {k: shape_of(v) for k, v in sorted(value.items())}}
    if isinstance(value, list):
        shapes: list[Any] = []
        for item in value:
            sig = shape_of(item)
            if sig not in shapes:
                shapes.append(sig)
        # Length is part of the shape: replaying the same call with the same
        # arguments should return the same number of items (e.g. content
        # blocks), so a count change is contract drift, not data noise.
        return {"array": shapes, "length": len(value)}
    return _type_name(value)


def _response_state(response: dict[str, Any] | None) -> str:
    if not response:
        return "no-response"
    if "error" in response:
        return "protocol-error"
    result = response.get("result")
    if isinstance(result, dict) and result.get("isError"):
        return "tool-error"
    return "ok"


def diff_call(recorded: RecordedExchange, current_response: dict[str, Any]) -> list[Change]:
    """Diff one recorded tools/call exchange against its replayed response."""
    name = recorded.request_parameters.get("name", "?")
    arguments = recorded.request_parameters.get("arguments") or {}
    label = f"{name}({_short(arguments, 40)})"
    changes: list[Change] = []

    old_state = _response_state(recorded.response_message)
    new_state = _response_state(current_response)
    if old_state != new_state:
        detail = f"outcome changed: {old_state} -> {new_state}"
        if new_state == "protocol-error":
            detail += f" ({_short(current_response.get('error'))})"
        changes.append(Change("response.error", label, detail))
        return changes  # shapes are not comparable across outcome changes

    old_result = recorded.response_result
    new_result = current_response.get("result")
    for line in diff_json(shape_of(old_result), shape_of(new_result), path="result"):
        changes.append(Change("response.shape", label, line))
    return changes
