from mcp_contract_tester.cassette import Cassette, RecordedExchange
from mcp_contract_tester.redaction import (
    REDACTED_VALUE_PLACEHOLDER,
    build_sensitive_argument_name_set,
    redact_sensitive_values_in_json_value,
    redact_tool_call_arguments_in_cassette,
)


def test_default_sensitive_names_include_common_secret_names():
    sensitive_names = build_sensitive_argument_name_set()
    assert "password" in sensitive_names
    assert "api_key" in sensitive_names
    assert "access_token" in sensitive_names


def test_additional_names_are_added_case_insensitively_and_trimmed():
    sensitive_names = build_sensitive_argument_name_set(["  Customer-Email ", ""])
    assert "customer-email" in sensitive_names


def test_redacts_top_level_and_nested_sensitive_values():
    original_value = {
        "username": "ada",
        "password": "correct-horse",
        "options": {"api_key": "key-123", "retries": 3},
    }
    redacted_value, redaction_count = redact_sensitive_values_in_json_value(
        original_value, build_sensitive_argument_name_set()
    )
    assert redaction_count == 2
    assert redacted_value["username"] == "ada"
    assert redacted_value["password"] == REDACTED_VALUE_PLACEHOLDER
    assert redacted_value["options"]["api_key"] == REDACTED_VALUE_PLACEHOLDER
    assert redacted_value["options"]["retries"] == 3
    # The caller's original value is not mutated.
    assert original_value["password"] == "correct-horse"


def test_redacts_sensitive_values_inside_lists_and_matches_case_insensitively():
    original_value = {"recipients": [{"Token": "abc"}, {"name": "bo"}]}
    redacted_value, redaction_count = redact_sensitive_values_in_json_value(
        original_value, build_sensitive_argument_name_set()
    )
    assert redaction_count == 1
    assert redacted_value["recipients"][0]["Token"] == REDACTED_VALUE_PLACEHOLDER
    assert redacted_value["recipients"][1] == {"name": "bo"}


def test_sensitive_object_value_is_replaced_wholesale():
    original_value = {"credentials": {"username": "ada", "password": "x"}}
    redacted_value, redaction_count = redact_sensitive_values_in_json_value(
        original_value, build_sensitive_argument_name_set()
    )
    assert redaction_count == 1
    assert redacted_value == {"credentials": REDACTED_VALUE_PLACEHOLDER}


def test_non_sensitive_values_and_scalars_are_untouched():
    sensitive_names = build_sensitive_argument_name_set()
    assert redact_sensitive_values_in_json_value("hello", sensitive_names) == ("hello", 0)
    assert redact_sensitive_values_in_json_value({"a": 1}, sensitive_names) == ({"a": 1}, 0)


def build_cassette_with_secret_arguments() -> Cassette:
    return Cassette(
        server_command=["python3", "server.py"],
        tools=[{"name": "send_message", "description": "Send.", "inputSchema": {}}],
        exchanges=[
            RecordedExchange(
                method="initialize",
                request_message={"params": {"password": "not-an-argument"}},
                response_message={"result": {}},
            ),
            RecordedExchange(
                method="tools/call",
                request_message={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "send_message",
                        "arguments": {
                            "recipient": "ada",
                            "api_key": "key-123",
                            "customer_email": "ada@example.com",
                        },
                    },
                },
                response_message={"result": {"content": []}},
            ),
            RecordedExchange(
                method="tools/call",
                request_message={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "add", "arguments": {"a": 1, "b": 2}},
                },
                response_message={"result": {"content": []}},
            ),
        ],
    )


def test_cassette_redaction_only_touches_tool_call_arguments():
    cassette = build_cassette_with_secret_arguments()
    redaction_count = redact_tool_call_arguments_in_cassette(
        cassette, additional_sensitive_argument_names=["customer_email"]
    )
    assert redaction_count == 2
    tool_call_arguments = cassette.exchanges[1].request_parameters["arguments"]
    assert tool_call_arguments["api_key"] == REDACTED_VALUE_PLACEHOLDER
    assert tool_call_arguments["customer_email"] == REDACTED_VALUE_PLACEHOLDER
    assert tool_call_arguments["recipient"] == "ada"
    # Non-tools/call exchanges and calls without sensitive names are untouched.
    assert cassette.exchanges[0].request_parameters["password"] == "not-an-argument"
    assert cassette.exchanges[2].request_parameters["arguments"] == {"a": 1, "b": 2}
