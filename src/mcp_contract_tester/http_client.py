"""A minimal synchronous MCP client speaking JSON-RPC over HTTP.

Supports the two HTTP transports an MCP server may offer:

* **Streamable HTTP** (the current transport): every request is an HTTP
  POST to one endpoint. A response comes back either as a single JSON
  document or as a server-sent-events stream carrying the JSON-RPC
  response. If the server assigns a session identifier in a response
  header, it is sent back on every later request, as the protocol
  requires.
* **Legacy HTTP with server-sent events** (the 2024-11-05 transport):
  the client opens one long-lived GET stream; the server announces a
  separate POST endpoint as the first event on that stream, and every
  response arrives as an event on the stream.

Just enough of the protocol for replay, using only the standard library.
"""

from __future__ import annotations

import json
import queue
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Iterable, Iterator

from . import __version__
from .client import DEFAULT_PROTOCOL_VERSION, ServerCommunicationError

ACCEPT_HEADER_VALUE = "application/json, text/event-stream"


def parse_server_sent_event_blocks(
    event_stream_lines: Iterable[str],
) -> Iterator[tuple[str, str]]:
    """Yield ``(event_name, data_text)`` pairs from server-sent-events lines."""
    event_name = "message"
    data_lines: list[str] = []
    for raw_line in event_stream_lines:
        line = raw_line.rstrip("\r\n")
        if line == "":
            if data_lines:
                yield event_name, "\n".join(data_lines)
            event_name = "message"
            data_lines = []
            continue
        if line.startswith(":"):
            continue  # comment / keep-alive line
        field_name, _, field_value = line.partition(":")
        if field_value.startswith(" "):
            field_value = field_value[1:]
        if field_name == "event":
            event_name = field_value
        elif field_name == "data":
            data_lines.append(field_value)
    if data_lines:
        yield event_name, "\n".join(data_lines)


class HttpServerClient:
    """Talks to one MCP server over HTTP (streamable, with legacy fallback)."""

    def __init__(self, server_url: str, response_timeout_seconds: float = 30.0):
        self.server_url = server_url
        self.response_timeout_seconds = response_timeout_seconds
        self.session_identifier: str | None = None
        self.uses_legacy_server_sent_events_transport = False
        self.legacy_message_posting_url: str | None = None
        self.response_queues_by_request_identifier: dict[Any, queue.Queue] = {}
        self.request_lock = threading.Lock()
        self.next_request_identifier = 0
        self.legacy_event_stream_response: Any = None
        self.legacy_event_stream_is_open = threading.Event()

    def __enter__(self) -> "HttpServerClient":
        return self

    def __exit__(self, *exception_details: Any) -> None:
        self.close_server_connection()

    def close_server_connection(self) -> None:
        if self.legacy_event_stream_response is not None:
            # Shut the socket down first: a plain close() can block until
            # the server closes the (long-lived) event stream itself.
            try:
                underlying_socket = (
                    self.legacy_event_stream_response.fp.raw._sock  # noqa: SLF001
                )
                underlying_socket.shutdown(socket.SHUT_RDWR)
            except (AttributeError, OSError):
                pass
            try:
                self.legacy_event_stream_response.close()
            except OSError:
                pass
            self.legacy_event_stream_response = None

    # -- low-level HTTP ------------------------------------------------------

    def build_request_headers(self) -> dict[str, str]:
        request_headers = {
            "Content-Type": "application/json",
            "Accept": ACCEPT_HEADER_VALUE,
        }
        if self.session_identifier:
            request_headers["Mcp-Session-Id"] = self.session_identifier
        return request_headers

    def open_http_post_request(
        self, message: dict[str, Any], posting_url: str
    ) -> Any:
        encoded_message = json.dumps(message).encode("utf-8")
        http_request = urllib.request.Request(
            posting_url,
            data=encoded_message,
            headers=self.build_request_headers(),
            method="POST",
        )
        try:
            return urllib.request.urlopen(
                http_request, timeout=self.response_timeout_seconds
            )
        except urllib.error.HTTPError as http_error:
            return http_error  # an HTTPError is also a readable response
        except (urllib.error.URLError, OSError) as connection_error:
            raise ServerCommunicationError(
                f"cannot reach server at {posting_url}: {connection_error}"
            ) from connection_error

    def remember_session_identifier(self, response_headers: Any) -> None:
        if response_headers is None:
            return
        session_identifier = response_headers.get("Mcp-Session-Id")
        if session_identifier:
            self.session_identifier = session_identifier

    # -- streamable HTTP transport ------------------------------------------

    def send_streamable_request_and_wait_for_response(
        self, request_message: dict[str, Any]
    ) -> dict[str, Any]:
        http_response = self.open_http_post_request(request_message, self.server_url)
        self.remember_session_identifier(http_response.headers)
        status_code = http_response.getcode()
        if status_code == 405 and not self.uses_legacy_server_sent_events_transport:
            http_response.close()
            raise LegacyTransportRequiredError(
                "server does not accept streamable HTTP POSTs"
            )
        if status_code >= 400:
            error_body_text = http_response.read().decode("utf-8", "replace")
            http_response.close()
            raise ServerCommunicationError(
                f"server answered HTTP {status_code} for "
                f"{request_message.get('method')}: {error_body_text[:500]}"
            )
        content_type = (http_response.headers.get("Content-Type") or "").lower()
        if "text/event-stream" in content_type:
            response_message = self.read_response_message_from_event_stream(
                http_response, request_message["id"]
            )
        else:
            response_body_text = http_response.read().decode("utf-8", "replace")
            http_response.close()
            try:
                response_message = json.loads(response_body_text)
            except json.JSONDecodeError as decode_error:
                raise ServerCommunicationError(
                    f"server returned a non-JSON response for "
                    f"{request_message.get('method')}: {response_body_text[:500]}"
                ) from decode_error
        if not isinstance(response_message, dict):
            raise ServerCommunicationError(
                f"server returned an unexpected response for "
                f"{request_message.get('method')}: {response_message!r}"
            )
        return response_message

    def read_response_message_from_event_stream(
        self, http_response: Any, expected_request_identifier: Any
    ) -> dict[str, Any]:
        decoded_lines = (
            raw_line.decode("utf-8", "replace") for raw_line in http_response
        )
        try:
            for _event_name, data_text in parse_server_sent_event_blocks(decoded_lines):
                try:
                    event_message = json.loads(data_text)
                except json.JSONDecodeError:
                    continue
                if (
                    isinstance(event_message, dict)
                    and event_message.get("id") == expected_request_identifier
                    and ("result" in event_message or "error" in event_message)
                ):
                    return event_message
        finally:
            http_response.close()
        raise ServerCommunicationError(
            f"event stream ended without a response for request "
            f"{expected_request_identifier}"
        )

    def send_streamable_notification(self, notification_message: dict[str, Any]) -> None:
        http_response = self.open_http_post_request(
            notification_message, self.server_url
        )
        self.remember_session_identifier(http_response.headers)
        status_code = http_response.getcode()
        http_response.close()
        if status_code >= 400:
            raise ServerCommunicationError(
                f"server answered HTTP {status_code} for notification "
                f"{notification_message.get('method')}"
            )

    # -- legacy HTTP + server-sent-events transport ---------------------------

    def open_legacy_event_stream(self) -> None:
        http_request = urllib.request.Request(
            self.server_url,
            headers={"Accept": "text/event-stream"},
            method="GET",
        )
        try:
            self.legacy_event_stream_response = urllib.request.urlopen(
                http_request, timeout=None
            )
        except (urllib.error.URLError, OSError) as connection_error:
            raise ServerCommunicationError(
                f"cannot open event stream at {self.server_url}: {connection_error}"
            ) from connection_error
        event_stream_thread = threading.Thread(
            target=self.read_legacy_event_stream, daemon=True
        )
        event_stream_thread.start()
        if not self.legacy_event_stream_is_open.wait(self.response_timeout_seconds):
            raise ServerCommunicationError(
                "legacy server never announced its message endpoint on the "
                "event stream"
            )

    def read_legacy_event_stream(self) -> None:
        assert self.legacy_event_stream_response is not None
        decoded_lines = (
            raw_line.decode("utf-8", "replace")
            for raw_line in self.legacy_event_stream_response
        )
        try:
            self.dispatch_legacy_event_stream_events(decoded_lines)
        except (OSError, ValueError, AttributeError):
            pass  # the stream was closed while reading: nothing left to do

    def dispatch_legacy_event_stream_events(
        self, decoded_lines: Iterable[str]
    ) -> None:
        for event_name, data_text in parse_server_sent_event_blocks(decoded_lines):
            if event_name == "endpoint":
                self.legacy_message_posting_url = urllib.parse.urljoin(
                    self.server_url, data_text.strip()
                )
                self.legacy_event_stream_is_open.set()
                continue
            try:
                event_message = json.loads(data_text)
            except json.JSONDecodeError:
                continue
            if not isinstance(event_message, dict):
                continue
            if "id" in event_message and (
                "result" in event_message or "error" in event_message
            ):
                with self.request_lock:
                    response_queue = self.response_queues_by_request_identifier.get(
                        event_message["id"]
                    )
                if response_queue is not None:
                    response_queue.put(event_message)
            elif "id" in event_message and "method" in event_message:
                # Server -> client request; this client implements no client
                # features, so answer with a JSON-RPC error, like the stdio
                # client does.
                self.post_legacy_message_without_response(
                    {
                        "jsonrpc": "2.0",
                        "id": event_message["id"],
                        "error": {
                            "code": -32601,
                            "message": "method not supported by client",
                        },
                    }
                )

    def post_legacy_message_without_response(self, message: dict[str, Any]) -> None:
        if self.legacy_message_posting_url is None:
            raise ServerCommunicationError("legacy message endpoint is not known yet")
        http_response = self.open_http_post_request(
            message, self.legacy_message_posting_url
        )
        status_code = http_response.getcode()
        http_response.close()
        if status_code >= 400:
            raise ServerCommunicationError(
                f"legacy server answered HTTP {status_code} for "
                f"{message.get('method', 'response')}"
            )

    def switch_to_legacy_transport(self) -> None:
        self.uses_legacy_server_sent_events_transport = True
        self.open_legacy_event_stream()

    # -- protocol -------------------------------------------------------------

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
            if self.uses_legacy_server_sent_events_transport:
                self.post_legacy_message_without_response(request_message)
            else:
                try:
                    return self.send_streamable_request_and_wait_for_response(
                        request_message
                    )
                except LegacyTransportRequiredError:
                    self.switch_to_legacy_transport()
                    self.post_legacy_message_without_response(request_message)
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
        if self.uses_legacy_server_sent_events_transport:
            self.post_legacy_message_without_response(notification_message)
        else:
            self.send_streamable_notification(notification_message)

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


class LegacyTransportRequiredError(Exception):
    """Internal signal: the server only speaks the legacy SSE transport."""
