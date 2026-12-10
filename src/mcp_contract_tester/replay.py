"""The ``replay`` command: re-run a cassette against a live server and diff.

Exit codes: 0 = no drift, 1 = drift detected, 2 = replay could not run.
"""

from __future__ import annotations

import sys

from .cassette import Cassette, CassetteFileError
from .client import DEFAULT_PROTOCOL_VERSION, McpError, StdioMcpClient
from .differ import ContractChange, find_recorded_call_response_changes, find_tool_contract_changes


def run_replay(cassette_path: str, server_cmd_override: list[str] | None) -> int:
    try:
        cassette = Cassette.load_from_file(cassette_path)
    except CassetteFileError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    command = server_cmd_override or cassette.server_command
    calls = cassette.recorded_tool_calls()
    print(f"cassette: {cassette_path} (recorded {cassette.recorded_at or 'unknown'})")
    print(f"server:   {' '.join(command)}")
    print(f"contract: {len(cassette.tools)} tool(s), {len(calls)} recorded call(s)")
    print()

    changes: list[ContractChange] = []
    try:
        with StdioMcpClient(command) as client:
            client.initialize(cassette.protocol_version or DEFAULT_PROTOCOL_VERSION)
            current_tools = client.list_tools()
            changes.extend(find_tool_contract_changes(cassette.tools, current_tools))
            for call in calls:
                name = call.request_parameters.get("name", "")
                arguments = call.request_parameters.get("arguments") or {}
                response = client.call_tool(name, arguments)
                changes.extend(find_recorded_call_response_changes(call, response))
    except McpError as exc:
        print(f"error: replay failed: {exc}", file=sys.stderr)
        return 2

    if not changes:
        print("OK: no drift — the server still matches the recorded contract.")
        return 0

    print(f"DRIFT DETECTED: {len(changes)} change(s)")
    for change in changes:
        print(f"  {change}")
    return 1
