from mcp_contract_tester.cassette import RecordedExchange
from mcp_contract_tester.differ import diff_call, diff_json, diff_tools, shape_of

ADD = {
    "name": "add",
    "description": "Add two numbers.",
    "inputSchema": {
        "type": "object",
        "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
        "required": ["a", "b"],
    },
}


def kinds(changes):
    return [c.kind for c in changes]


def test_no_drift_for_identical_tools():
    assert diff_tools([ADD], [dict(ADD)]) == []


def test_required_order_is_not_drift():
    reordered = dict(ADD)
    reordered["inputSchema"] = {**ADD["inputSchema"], "required": ["b", "a"]}
    assert diff_tools([ADD], [reordered]) == []


def test_tool_added_and_removed():
    changes = diff_tools([ADD], [])
    assert kinds(changes) == ["tool.removed"]
    changes = diff_tools([], [ADD])
    assert kinds(changes) == ["tool.added"]


def test_description_change_detected():
    changed = {**ADD, "description": "Add two numbers, differently."}
    changes = diff_tools([ADD], [changed])
    assert kinds(changes) == ["tool.description"]


def test_schema_type_change_detected_with_path():
    changed = {
        **ADD,
        "inputSchema": {
            **ADD["inputSchema"],
            "properties": {"a": {"type": "number"}, "b": {"type": "string"}},
        },
    }
    changes = diff_tools([ADD], [changed])
    assert kinds(changes) == ["tool.schema"]
    assert "properties.b.type" in changes[0].detail


def test_schema_required_added_detected():
    changed = {
        **ADD,
        "inputSchema": {**ADD["inputSchema"], "required": ["a", "b", "c"]},
    }
    changes = diff_tools([ADD], [changed])
    assert any(c.kind == "tool.schema" for c in changes)


def test_diff_json_scalars_and_nesting():
    assert diff_json({"a": 1}, {"a": 1}) == []
    assert diff_json({"a": 1}, {"a": 2}) == ["$.a: 1 -> 2"]
    assert diff_json({"a": {"b": "x"}}, {"a": {"b": 3}}) == [
        "$.a.b: type string -> number"
    ]


def test_shape_ignores_leaf_values():
    a = {"content": [{"type": "text", "text": "5"}]}
    b = {"content": [{"type": "text", "text": "some other string"}]}
    assert shape_of(a) == shape_of(b)


def test_shape_detects_structure_change():
    a = {"content": [{"type": "text", "text": "5"}]}
    b = {"content": [{"type": "text", "text": "5"}, {"type": "text", "text": "extra"}]}
    assert shape_of(a) != shape_of(b)


def _call_exchange(result):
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


def test_diff_call_same_shape_no_changes():
    recorded = _call_exchange({"content": [{"type": "text", "text": "5"}]})
    current = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "5"}]}}
    assert diff_call(recorded, current) == []


def test_diff_call_shape_change():
    recorded = _call_exchange({"content": [{"type": "text", "text": "5"}]})
    current = {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"content": [{"type": "text", "text": "5"}, {"type": "image", "data": "..."}]},
    }
    changes = diff_call(recorded, current)
    assert changes and all(c.kind == "response.shape" for c in changes)


def test_diff_call_outcome_change():
    recorded = _call_exchange({"content": [{"type": "text", "text": "5"}]})
    current = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32602, "message": "bad params"}}
    changes = diff_call(recorded, current)
    assert kinds(changes) == ["response.error"]
