"""The ``mock`` command: serve a stand-in MCP server from a cassette.

Point a client (or CI) at the mock instead of the real server and it
answers from the recording — no live server, no keys, no cost. The
answers come from a :class:`MockServerResponses`:

* ``initialize`` — the recorded initialize result (or one assembled from
  the cassette's server information when the recording has none).
* ``tools/list`` — the recorded tool list, exactly as recorded.
* ``tools/call`` — the recorded response for a call with the same tool
  name and the same arguments. A call with no recorded match gets a
  JSON-RPC error saying so, instead of an invented answer.

Nothing is computed and nothing is guessed: if it was not recorded, the
mock does not serve it.
"""

from __future__ import annotations

import copy
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, TextIO

from .cassette import Cassette, CassetteFileError, RecordedExchange
from .client import DEFAULT_PROTOCOL_VERSION

NO_RECORDED_RESPONSE_ERROR_CODE = -32000
METHOD_NOT_FOUND_ERROR_CODE = -32601


def build_result_response_message(
    request_identifier: Any, result: Any
) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_identifier, "result": result}


def build_error_response_message(
    request_identifier: Any, error_code: int, error_message: str
) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": request_identifier,
        "error": {"code": error_code, "message": error_message},
    }


class MockServerResponses:
    """Answers MCP requests from one recorded cassette."""

    def __init__(self, cassette: Cassette):
        self.cassette = cassette
        self.recorded_tool_calls_by_tool_name: dict[str, list[RecordedExchange]] = {}
        for recorded_call in cassette.recorded_tool_calls():
            tool_name = recorded_call.request_parameters.get("name", "")
            self.recorded_tool_calls_by_tool_name.setdefault(tool_name, []).append(
                recorded_call
            )

    # -- individual request answers -----------------------------------------

    def build_initialize_result(self) -> dict[str, Any]:
        for exchange in self.cassette.exchanges:
            if exchange.method == "initialize" and exchange.response_result is not None:
                return copy.deepcopy(exchange.response_result)
        return {
            "protocolVersion": self.cassette.protocol_version
            or DEFAULT_PROTOCOL_VERSION,
            "capabilities": copy.deepcopy(self.cassette.server_capabilities),
            "serverInfo": copy.deepcopy(self.cassette.server_information),
        }

    def build_tool_list_result(self) -> dict[str, Any]:
        return {"tools": copy.deepcopy(self.cassette.tools)}

    def find_recorded_tool_call_response(
        self, tool_name: str, tool_arguments: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The recorded response message for this exact call, or ``None``."""
        for recorded_call in self.recorded_tool_calls_by_tool_name.get(tool_name, []):
            recorded_arguments = recorded_call.request_parameters.get("arguments") or {}
            if recorded_arguments == tool_arguments:
                return recorded_call.response_message
        return None

    def build_tool_call_response_message(
        self, request_identifier: Any, request_parameters: dict[str, Any]
    ) -> dict[str, Any]:
        tool_name = request_parameters.get("name", "")
        tool_arguments = request_parameters.get("arguments") or {}
        recorded_response_message = self.find_recorded_tool_call_response(
            tool_name, tool_arguments
        )
        if recorded_response_message is None:
            return build_error_response_message(
                request_identifier,
                NO_RECORDED_RESPONSE_ERROR_CODE,
                "no recorded response for tools/call to tool "
                f"{tool_name!r} with arguments "
                f"{json.dumps(tool_arguments, sort_keys=True)}: this mock "
                "server only answers calls that were recorded in its cassette",
            )
        response_message = copy.deepcopy(recorded_response_message)
        response_message["id"] = request_identifier
        return response_message

    # -- request dispatch -----------------------------------------------------

    def build_response_message(
        self, request_message: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Answer one JSON-RPC message; ``None`` means no answer is owed
        (the message was a notification)."""
        if "id" not in request_message:
            return None
        request_identifier = request_message["id"]
        method_name = request_message.get("method")
        if method_name == "initialize":
            return build_result_response_message(
                request_identifier, self.build_initialize_result()
            )
        if method_name == "tools/list":
            return build_result_response_message(
                request_identifier, self.build_tool_list_result()
            )
        if method_name == "tools/call":
            return self.build_tool_call_response_message(
                request_identifier, request_message.get("params") or {}
            )
        if method_name == "ping":
            return build_result_response_message(request_identifier, {})
        return build_error_response_message(
            request_identifier,
            METHOD_NOT_FOUND_ERROR_CODE,
            f"method not found: {method_name} (this mock server answers "
            "initialize, tools/list, tools/call, and ping from its cassette)",
        )


# -- stdio serving -----------------------------------------------------------


def serve_mock_server_over_standard_input_output(
    mock_responses: MockServerResponses,
    input_stream: TextIO,
    output_stream: TextIO,
) -> None:
    """Answer newline-delimited JSON-RPC messages until the input closes."""
    for input_line in input_stream:
        stripped_line = input_line.strip()
        if not stripped_line:
            continue
        try:
            request_message = json.loads(stripped_line)
        except json.JSONDecodeError:
            continue
        if not isinstance(request_message, dict):
            continue
        response_message = mock_responses.build_response_message(request_message)
        if response_message is not None:
            output_stream.write(json.dumps(response_message) + "\n")
            output_stream.flush()


# -- HTTP serving -------------------------------------------------------------

MOCK_SERVER_SESSION_IDENTIFIER = "mcp-contract-tester-mock-session"


class MockServerHttpRequestHandler(BaseHTTPRequestHandler):
    """Serves one mock's recorded answers over streamable HTTP.

    ``mock_responses`` is set on the class before the server starts (the
    same pattern the bundled demo HTTP server uses). Responses are plain
    JSON documents; notifications are accepted with an empty 202 reply.
    """

    protocol_version = "HTTP/1.1"
    mock_responses: MockServerResponses | None = None

    def log_message(self, *arguments: Any) -> None:  # keep the output readable
        pass

    def do_POST(self) -> None:
        request_body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            request_message = json.loads(request_body)
        except json.JSONDecodeError:
            self.send_error(400, "request body is not JSON")
            return
        if not isinstance(request_message, dict):
            self.send_error(400, "request body is not a JSON object")
            return
        if self.mock_responses is None:
            self.send_error(500, "mock server is not configured")
            return
        response_message = self.mock_responses.build_response_message(request_message)
        if response_message is None:  # notification: accepted, no body
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        response_body = json.dumps(response_message).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if request_message.get("method") == "initialize":
            self.send_header("Mcp-Session-Id", MOCK_SERVER_SESSION_IDENTIFIER)
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)


def serve_mock_server_over_http(
    mock_responses: MockServerResponses, port_number: int
) -> None:
    """Serve the mock over streamable HTTP until interrupted."""
    MockServerHttpRequestHandler.mock_responses = mock_responses
    http_server = ThreadingHTTPServer(
        ("127.0.0.1", port_number), MockServerHttpRequestHandler
    )
    print(
        f"mock server: listening on http://127.0.0.1:{port_number}/mcp "
        "(streamable HTTP; the path itself is not enforced)",
        file=sys.stderr,
    )
    try:
        http_server.serve_forever()
    finally:
        http_server.server_close()


# -- the command ---------------------------------------------------------------


def run_mock_command(cassette_path: str, port_number: int | None = None) -> int:
    try:
        cassette = Cassette.load_from_file(cassette_path)
    except CassetteFileError as cassette_error:
        print(f"error: {cassette_error}", file=sys.stderr)
        return 2
    mock_responses = MockServerResponses(cassette)
    recorded_call_count = len(cassette.recorded_tool_calls())
    if port_number is not None:
        print(
            f"mock server: serving {len(cassette.tools)} tool(s) and "
            f"{recorded_call_count} recorded call(s) from {cassette_path} "
            "over HTTP",
            file=sys.stderr,
        )
        try:
            serve_mock_server_over_http(mock_responses, port_number)
        except KeyboardInterrupt:
            pass
        return 0
    print(
        f"mock server: serving {len(cassette.tools)} tool(s) and "
        f"{recorded_call_count} recorded call(s) from {cassette_path} over stdio",
        file=sys.stderr,
    )
    try:
        serve_mock_server_over_standard_input_output(
            mock_responses, sys.stdin, sys.stdout
        )
    except KeyboardInterrupt:
        pass
    return 0
