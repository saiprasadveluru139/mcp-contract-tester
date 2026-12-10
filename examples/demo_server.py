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
from typing import Any

SERVER_INFO = {"name": "demo-server", "version": "1.0.0"}

TOOLS: list[dict[str, Any]] = [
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


def _text_result(text: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}]}


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "add":
        return _text_result(str(arguments["a"] + arguments["b"]))
    if name == "greet":
        greeting = arguments.get("greeting", "Hello")
        return _text_result(f"{greeting}, {arguments['name']}!")
    raise ValueError(f"unknown tool: {name}")


def handle(
    msg: dict[str, Any],
    tools: list[dict[str, Any]],
    caller,
    info: dict[str, Any],
) -> dict[str, Any] | None:
    method = msg.get("method")
    if "id" not in msg:  # notification
        return None
    request_id = msg["id"]
    if method == "initialize":
        params = msg.get("params") or {}
        result = {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {}},
            "serverInfo": info,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tools}
    elif method == "tools/call":
        params = msg.get("params") or {}
        try:
            result = caller(params.get("name", ""), params.get("arguments") or {})
        except Exception as exc:  # noqa: BLE001 - demo server: report as tool error
            result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
    else:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": -32601, "message": f"method not found: {method}"},
        }
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def main(
    tools: list[dict[str, Any]] = TOOLS,
    caller=call_tool,
    info: dict[str, Any] = SERVER_INFO,
) -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        response = handle(msg, tools, caller, info)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
