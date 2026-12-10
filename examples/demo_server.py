#!/usr/bin/env python3
"""A tiny demo MCP server (pure standard library) for trying mcp-contract-tester.

Tools:
  add    -- add two numbers
  greet  -- greet a person by name

Run it through the recorder:

    cat examples/session.jsonl | mcp-contract-tester record \\
        --out examples/demo.cassette.json -- python3 examples/demo_server.py
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

SERVER_INFORMATION = {"name": "demo-server", "version": "1.0.0"}

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "add",
        "description": "Add two numbers and return the sum.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "number", "description": "First addend."},
                "b": {"type": "number", "description": "Second addend."},
            },
            "required": ["a", "b"],
        },
    },
    {
        "name": "greet",
        "description": "Greet a person by name.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Who to greet."},
                "greeting": {"type": "string", "default": "Hello"},
            },
            "required": ["name"],
        },
    },
]


def build_text_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def call_tool(tool_name: str, tool_arguments: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "add":
        return build_text_result(str(tool_arguments["a"] + tool_arguments["b"]))
    if tool_name == "greet":
        greeting_word = tool_arguments.get("greeting", "Hello")
        return build_text_result(f"{greeting_word}, {tool_arguments['name']}!")
    raise ValueError(f"unknown tool: {tool_name}")


def handle_message(
    incoming_message: dict[str, Any],
    tool_definitions: list[dict[str, Any]],
    tool_call_function: Callable[[str, dict[str, Any]], dict[str, Any]],
    server_information: dict[str, Any],
) -> dict[str, Any] | None:
    method_name = incoming_message.get("method")
    if "id" not in incoming_message:  # notification
        return None
    request_identifier = incoming_message["id"]
    if method_name == "initialize":
        request_parameters = incoming_message.get("params") or {}
        result = {
            "protocolVersion": request_parameters.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": server_information,
        }
    elif method_name == "ping":
        result = {}
    elif method_name == "tools/list":
        result = {"tools": tool_definitions}
    elif method_name == "tools/call":
        request_parameters = incoming_message.get("params") or {}
        try:
            result = tool_call_function(
                request_parameters.get("name", ""),
                request_parameters.get("arguments") or {},
            )
        except Exception as tool_error:  # demo server: report as a tool error
            result = {
                "content": [{"type": "text", "text": str(tool_error)}],
                "isError": True,
            }
    else:
        return {
            "jsonrpc": "2.0",
            "id": request_identifier,
            "error": {"code": -32601, "message": f"method not found: {method_name}"},
        }
    return {"jsonrpc": "2.0", "id": request_identifier, "result": result}


def main(
    tool_definitions: list[dict[str, Any]] = TOOL_DEFINITIONS,
    tool_call_function: Callable[[str, dict[str, Any]], dict[str, Any]] = call_tool,
    server_information: dict[str, Any] = SERVER_INFORMATION,
) -> None:
    for input_line in sys.stdin:
        stripped_line = input_line.strip()
        if not stripped_line:
            continue
        try:
            incoming_message = json.loads(stripped_line)
        except json.JSONDecodeError:
            continue
        response_message = handle_message(
            incoming_message, tool_definitions, tool_call_function, server_information
        )
        if response_message is not None:
            sys.stdout.write(json.dumps(response_message) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
