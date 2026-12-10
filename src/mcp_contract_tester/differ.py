"""Contract comparison: tool/schema drift and response-shape drift."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Any

from .cassette import RecordedExchange


@dataclass
class ContractChange:
    """A single detected difference between the cassette and the live server."""

    change_kind: str  # tool.added | tool.removed | tool.description | tool.schema | response.shape | response.error
    affected_subject: str  # tool name, or a label for the recorded call
    change_detail: str

    def __str__(self) -> str:
        return f"[{self.change_kind}] {self.affected_subject}: {self.change_detail}"


def json_type_name_for_value(value: Any) -> str:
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


def shortened_representation(value: Any, maximum_length: int = 60) -> str:
    representation = repr(value)
    if len(representation) <= maximum_length:
        return representation
    return representation[: maximum_length - 3] + "..."


def find_json_value_differences(
    recorded_value: Any, current_value: Any, json_path: str = "$"
) -> list[str]:
    """Deep-compare two JSON values; return human-readable difference lines."""
    differences: list[str] = []
    both_are_numbers = (
        isinstance(recorded_value, (int, float))
        and isinstance(current_value, (int, float))
        and not isinstance(recorded_value, bool)
        and not isinstance(current_value, bool)
    )
    if both_are_numbers:
        if recorded_value != current_value:
            differences.append(
                f"{json_path}: {shortened_representation(recorded_value)}"
                f" -> {shortened_representation(current_value)}"
            )
        return differences
    if type(recorded_value) is not type(current_value):
        differences.append(
            f"{json_path}: type {json_type_name_for_value(recorded_value)}"
            f" -> {json_type_name_for_value(current_value)}"
        )
        return differences
    if isinstance(recorded_value, dict):
        for key in sorted(set(recorded_value) | set(current_value)):
            key_path = f"{json_path}.{key}"
            if key not in recorded_value:
                differences.append(
                    f"{key_path}: added ({shortened_representation(current_value[key])})"
                )
            elif key not in current_value:
                differences.append(
                    f"{key_path}: removed (was {shortened_representation(recorded_value[key])})"
                )
            else:
                differences.extend(
                    find_json_value_differences(
                        recorded_value[key], current_value[key], key_path
                    )
                )
    elif isinstance(recorded_value, list):
        if len(recorded_value) != len(current_value):
            differences.append(
                f"{json_path}: list length {len(recorded_value)} -> {len(current_value)}"
            )
        for item_index, (recorded_item, current_item) in enumerate(
            zip(recorded_value, current_value)
        ):
            differences.extend(
                find_json_value_differences(
                    recorded_item, current_item, f"{json_path}[{item_index}]"
                )
            )
    elif recorded_value != current_value:
        differences.append(
            f"{json_path}: {shortened_representation(recorded_value)}"
            f" -> {shortened_representation(current_value)}"
        )
    return differences


def schema_with_sorted_required_lists(schema_node: Any) -> Any:
    """Deep-copy a JSON Schema with every ``required`` list sorted.

    The order of names in ``required`` carries no meaning, so it must not
    register as drift.
    """
    schema_node = copy.deepcopy(schema_node)
    if isinstance(schema_node, dict):
        for key, child_value in schema_node.items():
            if key == "required" and isinstance(child_value, list):
                schema_node[key] = sorted(child_value)
            else:
                schema_node[key] = schema_with_sorted_required_lists(child_value)
    elif isinstance(schema_node, list):
        return [schema_with_sorted_required_lists(item) for item in schema_node]
    return schema_node


def find_tool_contract_changes(
    recorded_tools: list[dict[str, Any]], current_tools: list[dict[str, Any]]
) -> list[ContractChange]:
    """Compare two tools/list results: added/removed tools, description and schema changes."""
    changes: list[ContractChange] = []
    recorded_tools_by_name = {tool.get("name", ""): tool for tool in recorded_tools}
    current_tools_by_name = {tool.get("name", ""): tool for tool in current_tools}

    for tool_name in sorted(set(recorded_tools_by_name) - set(current_tools_by_name)):
        changes.append(
            ContractChange(
                "tool.removed", tool_name, "tool was recorded but is no longer offered"
            )
        )
    for tool_name in sorted(set(current_tools_by_name) - set(recorded_tools_by_name)):
        changes.append(
            ContractChange(
                "tool.added", tool_name, "tool is offered now but was not in the recording"
            )
        )
    for tool_name in sorted(set(recorded_tools_by_name) & set(current_tools_by_name)):
        recorded_tool = recorded_tools_by_name[tool_name]
        current_tool = current_tools_by_name[tool_name]
        if recorded_tool.get("description") != current_tool.get("description"):
            changes.append(
                ContractChange(
                    "tool.description",
                    tool_name,
                    f"description changed: {shortened_representation(recorded_tool.get('description'))} "
                    f"-> {shortened_representation(current_tool.get('description'))}",
                )
            )
        recorded_schema = schema_with_sorted_required_lists(
            recorded_tool.get("inputSchema") or {}
        )
        current_schema = schema_with_sorted_required_lists(
            current_tool.get("inputSchema") or {}
        )
        for difference_line in find_json_value_differences(
            recorded_schema, current_schema, json_path="inputSchema"
        ):
            changes.append(ContractChange("tool.schema", tool_name, difference_line))
    return changes


def structural_shape_of_value(value: Any) -> Any:
    """Structural signature of a JSON value: types and keys, not leaf values.

    Two responses have the same shape when their signatures are equal, even
    if the actual strings/numbers differ (timestamps, ids, computed values).
    """
    if isinstance(value, dict):
        return {
            "object": {
                key: structural_shape_of_value(item_value)
                for key, item_value in sorted(value.items())
            }
        }
    if isinstance(value, list):
        item_shapes: list[Any] = []
        for item in value:
            item_shape = structural_shape_of_value(item)
            if item_shape not in item_shapes:
                item_shapes.append(item_shape)
        # Length is part of the shape: replaying the same call with the same
        # arguments should return the same number of items (e.g. content
        # blocks), so a count change is contract drift, not data noise.
        return {"array": item_shapes, "length": len(value)}
    return json_type_name_for_value(value)


def response_outcome_name(response_message: dict[str, Any] | None) -> str:
    if not response_message:
        return "no-response"
    if "error" in response_message:
        return "protocol-error"
    result = response_message.get("result")
    if isinstance(result, dict) and result.get("isError"):
        return "tool-error"
    return "ok"


def find_recorded_call_response_changes(
    recorded_exchange: RecordedExchange, current_response_message: dict[str, Any]
) -> list[ContractChange]:
    """Compare one recorded tools/call exchange against its replayed response."""
    tool_name = recorded_exchange.request_parameters.get("name", "?")
    tool_arguments = recorded_exchange.request_parameters.get("arguments") or {}
    call_label = f"{tool_name}({shortened_representation(tool_arguments, 40)})"
    changes: list[ContractChange] = []

    recorded_outcome = response_outcome_name(recorded_exchange.response_message)
    current_outcome = response_outcome_name(current_response_message)
    if recorded_outcome != current_outcome:
        detail = f"outcome changed: {recorded_outcome} -> {current_outcome}"
        if current_outcome == "protocol-error":
            detail += f" ({shortened_representation(current_response_message.get('error'))})"
        changes.append(ContractChange("response.error", call_label, detail))
        return changes  # shapes are not comparable across outcome changes

    recorded_result = recorded_exchange.response_result
    current_result = current_response_message.get("result")
    for difference_line in find_json_value_differences(
        structural_shape_of_value(recorded_result),
        structural_shape_of_value(current_result),
        json_path="result",
    ):
        changes.append(ContractChange("response.shape", call_label, difference_line))
    return changes
