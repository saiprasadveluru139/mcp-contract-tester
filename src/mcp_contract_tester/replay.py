"""The ``replay`` command: re-run a cassette against a live server and compare.

Exit codes: 0 = no drift, 1 = drift detected, 2 = replay could not run.
"""

from __future__ import annotations

import sys
from typing import Any

from .cassette import Cassette, CassetteFileError
from .client import (
    DEFAULT_PROTOCOL_VERSION,
    ServerCommunicationError,
    StandardInputOutputServerClient,
)
from .differ import (
    ContractChange,
    find_recorded_call_response_changes,
    find_tool_contract_changes,
)
from .http_client import HttpServerClient


def collect_contract_changes_from_live_server(
    cassette: Cassette,
    server_command_override: list[str] | None = None,
    server_url: str | None = None,
) -> list[ContractChange]:
    """Replay a loaded cassette against a live server and return every change.

    This is the shared core behind the ``replay`` CLI command and the
    pytest plugin: it opens the server (over stdio, or over HTTP when
    ``server_url`` is given), compares the live tool list against the
    recorded contract, re-issues every recorded tool call, and compares
    each response shape. Raises :class:`ServerCommunicationError` when
    the server cannot be reached or does not answer.
    """
    server_command = server_command_override or cassette.server_command
    if server_url:
        server_client_context_manager: Any = HttpServerClient(server_url)
    else:
        server_client_context_manager = StandardInputOutputServerClient(server_command)

    changes: list[ContractChange] = []
    with server_client_context_manager as server_client:
        server_client.initialize_server_connection(
            cassette.protocol_version or DEFAULT_PROTOCOL_VERSION
        )
        current_tools = server_client.list_tools_from_server()
        changes.extend(find_tool_contract_changes(cassette.tools, current_tools))
        for recorded_call in cassette.recorded_tool_calls():
            tool_name = recorded_call.request_parameters.get("name", "")
            tool_arguments = recorded_call.request_parameters.get("arguments") or {}
            current_response = server_client.call_tool_on_server(
                tool_name, tool_arguments
            )
            changes.extend(
                find_recorded_call_response_changes(recorded_call, current_response)
            )
    return changes


def run_replay_command(
    cassette_path: str,
    server_command_override: list[str] | None,
    server_url: str | None = None,
) -> int:
    try:
        cassette = Cassette.load_from_file(cassette_path)
    except CassetteFileError as cassette_error:
        print(f"error: {cassette_error}", file=sys.stderr)
        return 2

    server_command = server_command_override or cassette.server_command
    recorded_calls = cassette.recorded_tool_calls()
    print(f"cassette: {cassette_path} (recorded {cassette.recorded_at or 'unknown'})")
    if server_url:
        print(f"server:   {server_url} (HTTP)")
    else:
        print(f"server:   {' '.join(server_command)}")
    print(f"contract: {len(cassette.tools)} tool(s), {len(recorded_calls)} recorded call(s)")
    print()

    try:
        changes = collect_contract_changes_from_live_server(
            cassette, server_command_override, server_url
        )
    except ServerCommunicationError as communication_error:
        print(f"error: replay failed: {communication_error}", file=sys.stderr)
        return 2

    if not changes:
        print("OK: no drift — the server still matches the recorded contract.")
        return 0

    print(f"DRIFT DETECTED: {len(changes)} change(s)")
    for change in changes:
        print(f"  {change}")
    return 1
