"""The mock server: answers from a cassette, over stdio and over HTTP."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from mcp_contract_tester.cassette import Cassette
from mcp_contract_tester.client import (
    ServerCommunicationError,
    StandardInputOutputServerClient,
)
from mcp_contract_tester.http_client import HttpServerClient
from mcp_contract_tester.mock_server import MockServerResponses

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIRECTORY = REPOSITORY_ROOT / "examples"
SOURCE_DIRECTORY = REPOSITORY_ROOT / "src"
DEMO_CASSETTE_PATH = EXAMPLES_DIRECTORY / "demo.cassette.json"


@pytest.fixture()
def demo_mock_responses() -> MockServerResponses:
    return MockServerResponses(Cassette.load_from_file(DEMO_CASSETTE_PATH))


def build_request_message(method: str, parameters: dict | None = None) -> dict:
    request_message = {"jsonrpc": "2.0", "id": 99, "method": method}
    if parameters is not None:
        request_message["params"] = parameters
    return request_message


# -- unit tests: the response matching ---------------------------------------


def test_mock_initialize_answers_the_recorded_server_information(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message(
            "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}}
        )
    )
    assert response_message["id"] == 99
    assert response_message["result"]["serverInfo"]["name"] == "demo-server"
    assert response_message["result"]["protocolVersion"] == "2025-06-18"


def test_mock_initialize_without_a_recorded_exchange_uses_cassette_details():
    cassette_without_exchanges = Cassette(
        server_command=["python3", "server.py"],
        server_information={"name": "unrecorded-server", "version": "2.0.0"},
        protocol_version="2025-06-18",
        server_capabilities={"tools": {}},
        tools=[],
        exchanges=[],
    )
    mock_responses = MockServerResponses(cassette_without_exchanges)
    response_message = mock_responses.build_response_message(
        build_request_message("initialize", {})
    )
    assert response_message["result"]["serverInfo"]["name"] == "unrecorded-server"
    assert response_message["result"]["protocolVersion"] == "2025-06-18"


def test_mock_tool_list_answers_the_recorded_tools(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message("tools/list")
    )
    recorded_tools = response_message["result"]["tools"]
    assert {tool["name"] for tool in recorded_tools} == {"add", "greet"}
    add_tool = next(tool for tool in recorded_tools if tool["name"] == "add")
    assert add_tool["description"] == "Add two numbers and return the sum."
    assert set(add_tool["inputSchema"]["required"]) == {"a", "b"}


def test_mock_tool_call_with_a_recorded_match_answers_the_recording(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message(
            "tools/call", {"name": "add", "arguments": {"a": 2, "b": 3}}
        )
    )
    # The answer is the recorded one, re-labelled with this request's id.
    assert response_message["id"] == 99
    assert response_message["result"]["content"][0]["text"] == "5"


def test_mock_tool_call_for_greet_answers_the_recording(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message(
            "tools/call", {"name": "greet", "arguments": {"name": "Ada"}}
        )
    )
    assert response_message["result"]["content"][0]["text"] == "Hello, Ada!"


def test_mock_tool_call_with_unrecorded_arguments_is_a_clear_error(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message(
            "tools/call", {"name": "add", "arguments": {"a": 1, "b": 1}}
        )
    )
    assert "result" not in response_message
    error_message = response_message["error"]["message"]
    assert "no recorded response" in error_message
    assert "'add'" in error_message


def test_mock_tool_call_to_an_unrecorded_tool_is_a_clear_error(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message(
            "tools/call", {"name": "multiply", "arguments": {"a": 2, "b": 3}}
        )
    )
    assert "result" not in response_message
    assert "no recorded response" in response_message["error"]["message"]
    assert "'multiply'" in response_message["error"]["message"]


def test_mock_answers_do_not_share_mutable_state_with_the_cassette(demo_mock_responses):
    first_response = demo_mock_responses.build_response_message(
        build_request_message("tools/list")
    )
    first_response["result"]["tools"].clear()
    second_response = demo_mock_responses.build_response_message(
        build_request_message("tools/list")
    )
    assert len(second_response["result"]["tools"]) == 2


def test_mock_notification_gets_no_response(demo_mock_responses):
    notification_message = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert demo_mock_responses.build_response_message(notification_message) is None


def test_mock_unknown_method_is_a_method_not_found_error(demo_mock_responses):
    response_message = demo_mock_responses.build_response_message(
        build_request_message("resources/list")
    )
    assert response_message["error"]["code"] == -32601
    assert "resources/list" in response_message["error"]["message"]


# -- end-to-end: the mock as a real server, through this project's clients ----


def build_subprocess_environment() -> dict:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = (
        str(SOURCE_DIRECTORY)
        + os.pathsep
        + environment.get("PYTHONPATH", "")
    )
    return environment


def test_mock_over_stdio_through_the_standard_input_output_client(monkeypatch):
    monkeypatch.setenv(
        "PYTHONPATH", build_subprocess_environment()["PYTHONPATH"]
    )
    mock_server_command = [
        sys.executable,
        "-m",
        "mcp_contract_tester",
        "mock",
        str(DEMO_CASSETTE_PATH),
    ]
    with StandardInputOutputServerClient(mock_server_command) as server_client:
        initialize_result = server_client.initialize_server_connection()
        assert initialize_result["serverInfo"]["name"] == "demo-server"
        tool_names = {
            tool["name"] for tool in server_client.list_tools_from_server()
        }
        assert tool_names == {"add", "greet"}
        recorded_call_response = server_client.call_tool_on_server(
            "greet", {"name": "Ada"}
        )
        assert recorded_call_response["result"]["content"][0]["text"] == (
            "Hello, Ada!"
        )
        unrecorded_call_response = server_client.call_tool_on_server(
            "greet", {"name": "Grace"}
        )
        assert "no recorded response" in (
            unrecorded_call_response["error"]["message"]
        )


def find_a_free_port_number() -> int:
    with socket.socket() as probe_socket:
        probe_socket.bind(("127.0.0.1", 0))
        return probe_socket.getsockname()[1]


def test_mock_over_http_through_the_http_client():
    port_number = find_a_free_port_number()
    mock_server_process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mcp_contract_tester",
            "mock",
            "--port",
            str(port_number),
            str(DEMO_CASSETTE_PATH),
        ],
        cwd=REPOSITORY_ROOT,
        env=build_subprocess_environment(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        server_url = f"http://127.0.0.1:{port_number}/mcp"
        deadline = time.monotonic() + 15
        while True:
            try:
                with HttpServerClient(server_url) as http_server_client:
                    initialize_result = http_server_client.initialize_server_connection()
                    assert initialize_result["serverInfo"]["name"] == "demo-server"
                    tool_names = {
                        tool["name"]
                        for tool in http_server_client.list_tools_from_server()
                    }
                    assert tool_names == {"add", "greet"}
                    recorded_call_response = http_server_client.call_tool_on_server(
                        "add", {"a": 2, "b": 3}
                    )
                    assert recorded_call_response["result"]["content"][0][
                        "text"
                    ] == "5"
                    unrecorded_call_response = http_server_client.call_tool_on_server(
                        "add", {"a": 5, "b": 5}
                    )
                    assert "no recorded response" in (
                        unrecorded_call_response["error"]["message"]
                    )
                break
            except ServerCommunicationError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
    finally:
        mock_server_process.terminate()
        mock_server_process.wait(timeout=10)
