"""A minimal synchronous MCP client speaking JSON-RPC over standard input/output.

Just enough of the protocol for replay: start a server, initialize,
list tools, and call tools. No third-party dependencies.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
from typing import Any

from . import __version__

DEFAULT_PROTOCOL_VERSION = "2025-06-18"


class ServerCommunicationError(RuntimeError):
    """Raised when the server cannot be reached or a request times out."""


class StandardInputOutputServerClient:
    """Talks to one MCP server process over its standard input and output."""

    def __init__(self, server_command: list[str], response_timeout_seconds: float = 30.0):
        self.server_command = server_command
        self.response_timeout_seconds = response_timeout_seconds
        self.server_process: subprocess.Popen[str] | None = None
        self.response_queues_by_request_identifier: dict[Any, queue.Queue] = {}
        self.request_lock = threading.Lock()
        self.next_request_identifier = 0
        self.server_standard_error_text = ""

    def __enter__(self) -> "StandardInputOutputServerClient":
        self.start_server()
        return self

    def __exit__(self, *exception_details: Any) -> None:
        self.close_server()

    # -- lifecycle ---------------------------------------------------------

    def start_server(self) -> None:
        try:
            self.server_process = subprocess.Popen(
                self.server_command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as start_error:
            raise ServerCommunicationError(
                f"cannot start server {self.server_command!r}: {start_error}"
            ) from start_error
        threading.Thread(target=self.read_server_messages, daemon=True).start()
        threading.Thread(target=self.drain_server_standard_error, daemon=True).start()

    def close_server(self) -> None:
        if self.server_process is None:
            return
        try:
            if self.server_process.stdin:
                self.server_process.stdin.close()
        except OSError:
            pass
        try:
            self.server_process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.server_process.kill()
        self.server_process = None

    # -- plumbing ----------------------------------------------------------

    def read_server_messages(self) -> None:
        assert self.server_process is not None and self.server_process.stdout is not None
        for raw_line in self.server_process.stdout:
            line = raw_line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            if "id" in message and ("result" in message or "error" in message):
                with self.request_lock:
                    response_queue = self.response_queues_by_request_identifier.get(
                        message["id"]
                    )
                if response_queue is not None:
                    response_queue.put(message)
            elif "id" in message and "method" in message:
                # Server -> client request (e.g. roots/list). This client does
                # not implement client features; answer with a JSON-RPC error.
                self.write_message(
                    {
                        "jsonrpc": "2.0",
                        "id": message["id"],
                        "error": {
                            "code": -32601,
                            "message": "method not supported by client",
                        },
                    }
                )

    def drain_server_standard_error(self) -> None:
        assert self.server_process is not None and self.server_process.stderr is not None
        error_line_chunks = []
        for error_line in self.server_process.stderr:
            error_line_chunks.append(error_line)
        self.server_standard_error_text = "".join(error_line_chunks)

    def write_message(self, message: dict[str, Any]) -> None:
        assert self.server_process is not None and self.server_process.stdin is not None
        self.server_process.stdin.write(json.dumps(message) + "\n")
        self.server_process.stdin.flush()

    # -- protocol ----------------------------------------------------------

    def send_request_and_wait_for_response(
        self, method: str, parameters: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Send a request and return the full JSON-RPC response message."""
        with self.request_lock:
            self.next_request_identifier += 1
            request_identifier = self.next_request_identifier
            response_queue: queue.Queue = queue.Queue()
            self.response_queues_by_request_identifier[request_identifier] = response_queue
        request_message: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": request_identifier,
            "method": method,
        }
        if parameters is not None:
            request_message["params"] = parameters
        try:
            self.write_message(request_message)
        except (OSError, AssertionError) as write_error:
            raise ServerCommunicationError(
                f"failed to send {method}: {write_error}"
            ) from write_error
        try:
            return response_queue.get(timeout=self.response_timeout_seconds)
        except queue.Empty:
            raise ServerCommunicationError(
                f"timed out after {self.response_timeout_seconds:.0f}s "
                f"waiting for {method} response"
            ) from None
        finally:
            with self.request_lock:
                self.response_queues_by_request_identifier.pop(request_identifier, None)

    def send_notification(
        self, method: str, parameters: dict[str, Any] | None = None
    ) -> None:
        notification_message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if parameters is not None:
            notification_message["params"] = parameters
        self.write_message(notification_message)

    def initialize_server_connection(
        self, protocol_version: str = DEFAULT_PROTOCOL_VERSION
    ) -> dict[str, Any]:
        initialize_response = self.send_request_and_wait_for_response(
            "initialize",
            {
                "protocolVersion": protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "mcp-contract-tester", "version": __version__},
            },
        )
        if "error" in initialize_response:
            raise ServerCommunicationError(
                f"initialize failed: {initialize_response['error']}"
            )
        self.send_notification("notifications/initialized")
        return initialize_response["result"]

    def list_tools_from_server(self) -> list[dict[str, Any]]:
        list_response = self.send_request_and_wait_for_response("tools/list")
        if "error" in list_response:
            raise ServerCommunicationError(f"tools/list failed: {list_response['error']}")
        return list_response["result"].get("tools") or []

    def call_tool_on_server(
        self, tool_name: str, tool_arguments: dict[str, Any]
    ) -> dict[str, Any]:
        """Call a tool and return the full JSON-RPC response message."""
        return self.send_request_and_wait_for_response(
            "tools/call", {"name": tool_name, "arguments": tool_arguments}
        )
