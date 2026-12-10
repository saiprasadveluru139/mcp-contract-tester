from mcp_contract_tester.cassette import RecordedExchange
from mcp_contract_tester.differ import (
    find_json_value_differences,
    find_recorded_call_response_changes,
    find_tool_contract_changes,
    structural_shape_of_value,
)

ADD_TOOL = {
    "name": "add",
    "description": "Add two numbers.",
    "inputSchema": {
        "type": "object",
        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
        "required": ["a", "b"],
    },
}


def change_kinds_of(changes):
    return [change.change_kind for change in changes]


def test_no_drift_for_identical_tools():
    assert find_tool_contract_changes([ADD_TOOL], [dict(ADD_TOOL)]) == []


def test_required_order_is_not_drift():
    reordered_tool = dict(ADD_TOOL)
    reordered_tool["inputSchema"] = {**ADD_TOOL["inputSchema"], "required": ["b", "a"]}
    assert find_tool_contract_changes([ADD_TOOL], [reordered_tool]) == []


def test_tool_added_and_removed():
    changes = find_tool_contract_changes([ADD_TOOL], [])
    assert change_kinds_of(changes) == ["tool.removed"]
    changes = find_tool_contract_changes([], [ADD_TOOL])
    assert change_kinds_of(changes) == ["tool.added"]


def test_description_change_detected():
    changed_tool = {**ADD_TOOL, "description": "Add two numbers, differently."}
    changes = find_tool_contract_changes([ADD_TOOL], [changed_tool])
    assert change_kinds_of(changes) == ["tool.description"]


def test_schema_type_change_detected_with_path():
    changed_tool = {
        **ADD_TOOL,
        "inputSchema": {
            **ADD_TOOL["inputSchema"],
            "properties": {"a": {"type": "number"}, "b": {"type": "string"}},
        },
    }
    changes = find_tool_contract_changes([ADD_TOOL], [changed_tool])
    assert change_kinds_of(changes) == ["tool.schema"]
    assert "properties.b.type" in changes[0].change_detail


def test_schema_required_added_detected():
    changed_tool = {
        **ADD_TOOL,
        "inputSchema": {**ADD_TOOL["inputSchema"], "required": ["a", "b", "c"]},
    }
    changes = find_tool_contract_changes([ADD_TOOL], [changed_tool])
    assert any(change.change_kind == "tool.schema" for change in changes)


def test_json_value_differences_for_scalars_and_nesting():
    assert find_json_value_differences({"a": 1}, {"a": 1}) == []
    assert find_json_value_differences({"a": 1}, {"a": 2}) == ["$.a: 1 -> 2"]
    assert find_json_value_differences({"a": {"b": "x"}}, {"a": {"b": 3}}) == [
        "$.a.b: type string -> number"
    ]


def test_shape_ignores_leaf_values():
    first_response = {"content": [{"type": "text", "text": "5"}]}
    second_response = {"content": [{"type": "text", "text": "some other string"}]}
    assert structural_shape_of_value(first_response) == structural_shape_of_value(
        second_response
    )


def test_shape_detects_structure_change():
    recorded_response = {"content": [{"type": "text", "text": "5"}]}
    changed_response = {
        "content": [
            {"type": "text", "text": "5"},
            {"type": "text", "text": "extra"},
        ]
    }
    assert structural_shape_of_value(recorded_response) != structural_shape_of_value(
        changed_response
    )


def build_recorded_call_exchange(result):
    return RecordedExchange(
        method="tools/call",
        request_message={
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": "add", "arguments": {"a": 2, "b": 3}},
        },
        response_message={"jsonrpc": "2.0", "id": 7, "result": result},
    )


def test_recorded_call_same_shape_has_no_changes():
    recorded_exchange = build_recorded_call_exchange(
        {"content": [{"type": "text", "text": "5"}]}
    )
    current_response = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": "5"}]},
    }
    assert find_recorded_call_response_changes(recorded_exchange, current_response) == []


def test_recorded_call_shape_change_detected():
    recorded_exchange = build_recorded_call_exchange(
        {"content": [{"type": "text", "text": "5"}]}
    )
    current_response = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [
                {"type": "text", "text": "5"},
                {"type": "image", "data": "..."},
            ]
        },
    }
    changes = find_recorded_call_response_changes(recorded_exchange, current_response)
    assert changes and all(change.change_kind == "response.shape" for change in changes)


def test_recorded_call_outcome_change_detected():
    recorded_exchange = build_recorded_call_exchange(
        {"content": [{"type": "text", "text": "5"}]}
    )
    current_response = {
        "jsonrpc": "2.0",
        "id": 1,
        "error": {"code": -32602, "message": "bad params"},
    }
    changes = find_recorded_call_response_changes(recorded_exchange, current_response)
    assert change_kinds_of(changes) == ["response.error"]
