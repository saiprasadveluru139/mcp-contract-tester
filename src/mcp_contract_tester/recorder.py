"""The ``record`` command: a stdio proxy that captures a live MCP session.

The tool sits between a client and the server::

    client  <--stdio-->  mcp-contract-tester record  <--stdio-->  server

Everything the client sends is forwarded to the server and everything the
server replies is forwarded back untouched, while each request/response
pair is stored in a cassette file.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import datetime, timezone
from typing import Any

from .cassette import Cassette, RecordedExchange


def run_record_command(
    server_command: list[str],
    output_cassette_path: str,
    additional_sensitive_argument_names: list[str] | None = None,
) -> int:
    try:
        server_process = subprocess.Popen(
            server_command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except OSError as start_error:
        print(
            f"error: cannot start server {server_command!r}: {start_error}",
            file=sys.stderr,
        )
        return 2

    pending_requests_by_identifier: dict[Any, dict[str, Any]] = {}
    recorded_exchanges: list[RecordedExchange] = []
    exchange_lock = threading.Lock()

    def forward_client_messages_to_server() -> None:
        assert server_process.stdin is not None
        try:
            for input_line in sys.stdin:
                stripped_line = input_line.strip()
                if stripped_line:
                    try:
                        client_message = json.loads(stripped_line)
                    except json.JSONDecodeError:
                        client_message = None
                    if isinstance(client_message, dict) and "method" in client_message:
                        with exchange_lock:
                            if "id" in client_message:
                                pending_requests_by_identifier[client_message["id"]] = (
                                    client_message
                                )
                            else:  # notification: no response will follow
                                recorded_exchanges.append(
                                    RecordedExchange(
                                        method=client_message["method"],
                                        request_message=client_message,
                                        response_message=None,
                                    )
                                )
                server_process.stdin.write(
                    input_line if input_line.endswith("\n") else input_line + "\n"
                )
                server_process.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                server_process.stdin.close()
            except OSError:
                pass

    forwarding_thread = threading.Thread(
        target=forward_client_messages_to_server, daemon=True
    )
    forwarding_thread.start()

    assert server_process.stdout is not None
    for server_output_line in server_process.stdout:
        sys.stdout.write(server_output_line)
        sys.stdout.flush()
        stripped_line = server_output_line.strip()
        if not stripped_line:
            continue
        try:
            server_message = json.loads(stripped_line)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(server_message, dict)
            and "id" in server_message
            and ("result" in server_message or "error" in server_message)
        ):
            with exchange_lock:
                original_request = pending_requests_by_identifier.pop(
                    server_message["id"], None
                )
                if original_request is not None:
                    recorded_exchanges.append(
                        RecordedExchange(
                            method=str(original_request.get("method", "")),
                            request_message=original_request,
                            response_message=server_message,
                        )
                    )

    forwarding_thread.join(timeout=5)
    try:
        server_process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        server_process.kill()

    cassette = Cassette(
        server_command=server_command,
        recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        exchanges=recorded_exchanges,
    )
    for recorded_exchange in recorded_exchanges:
        exchange_result = recorded_exchange.response_result
        if not isinstance(exchange_result, dict):
            continue
        if recorded_exchange.method == "initialize":
            cassette.server_information = exchange_result.get("serverInfo") or {}
            cassette.protocol_version = exchange_result.get("protocolVersion")
            cassette.server_capabilities = exchange_result.get("capabilities") or {}
        elif recorded_exchange.method == "tools/list":
            cassette.tools = exchange_result.get("tools") or []

    from .redaction import redact_tool_call_arguments_in_cassette

    number_of_values_redacted = redact_tool_call_arguments_in_cassette(
        cassette, additional_sensitive_argument_names
    )
    cassette.save_to_file(output_cassette_path)
    print(
        f"recorded {len(recorded_exchanges)} exchange(s), "
        f"{len(cassette.tools)} tool(s) -> {output_cassette_path}",
        file=sys.stderr,
    )
    if number_of_values_redacted:
        print(
            f"redacted {number_of_values_redacted} sensitive argument value(s) "
            "before saving (see the redact command for the rules)",
            file=sys.stderr,
        )
    return 0
