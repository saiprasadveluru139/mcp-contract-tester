#!/usr/bin/env python3
"""A deliberately drifted variant of demo_server.py.

Replaying examples/demo.cassette.json against this server must FAIL.
The drift, relative to the recording:

  1. ``add``: description changed, and parameter ``b`` changed type
     (number -> string) in the input schema.
  2. ``greet``: the response shape changed -- it now returns two content
     blocks instead of one.
  3. ``multiply``: a brand-new tool that was not in the recording.

Try it:

    mcp-contract-tester replay examples/demo.cassette.json \\
        -- python3 examples/demo_server_drifted.py
"""

from __future__ import annotations

import copy
from typing import Any

import demo_server

TOOLS: list[dict[str, Any]] = copy.deepcopy(demo_server.TOOLS)

for tool in TOOLS:
    if tool["name"] == "add":
        tool["description"] = "Add two values together (now with extra steps)."
        tool["inputSchema"]["properties"]["b"] = {
            "type": "string",
            "description": "Second addend, as a string.",
        }

TOOLS.append(
    {
        "name": "multiply",
        "description": "Multiply two numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "number"},
                "b": {"type": "number"},
            },
            "required": ["a", "b"],
        },
    }
)


def call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "add":
        return demo_server._text_result(str(float(arguments["a"]) + float(arguments["b"])))
    if name == "greet":
        greeting = arguments.get("greeting", "Hello")
        return {
            "content": [
                {"type": "text", "text": f"{greeting}, {arguments['name']}!"},
                {"type": "text", "text": "(drifted: this second block was not recorded)"},
            ]
        }
    if name == "multiply":
        return demo_server._text_result(str(arguments["a"] * arguments["b"]))
    raise ValueError(f"unknown tool: {name}")


if __name__ == "__main__":
    demo_server.main(
        tools=TOOLS,
        caller=call_tool,
        info={"name": "demo-server", "version": "1.1.0-drifted"},
    )
