"""The ``mock`` command's answer book: responses served from a cassette.

A :class:`MockServerResponses` is built from a recorded cassette and
answers MCP requests straight from the recording:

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
from typing import Any

from .cassette import Cassette, RecordedExchange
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
