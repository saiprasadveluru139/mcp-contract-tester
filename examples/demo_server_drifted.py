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

TOOL_DEFINITIONS: list[dict[str, Any]] = copy.deepcopy(demo_server.TOOL_DEFINITIONS)

for tool_definition in TOOL_DEFINITIONS:
    if tool_definition["name"] == "add":
        tool_definition["description"] = "Add two values together (now with extra steps)."
        tool_definition["inputSchema"]["properties"]["b"] = {
            "type": "string",
            "description": "Second addend, as a string.",
        }

TOOL_DEFINITIONS.append(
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


def call_tool(tool_name: str, tool_arguments: dict[str, Any]) -> dict[str, Any]:
    if tool_name == "add":
        return demo_server.build_text_result(
            str(float(tool_arguments["a"]) + float(tool_arguments["b"]))
        )
    if tool_name == "greet":
        greeting_word = tool_arguments.get("greeting", "Hello")
        return {
            "content": [
                {"type": "text", "text": f"{greeting_word}, {tool_arguments['name']}!"},
                {"type": "text", "text": "(drifted: this second block was not recorded)"},
            ]
        }
    if tool_name == "multiply":
        return demo_server.build_text_result(str(tool_arguments["a"] * tool_arguments["b"]))
    raise ValueError(f"unknown tool: {tool_name}")


if __name__ == "__main__":
    demo_server.main(
        tool_definitions=TOOL_DEFINITIONS,
        tool_call_function=call_tool,
        server_information={"name": "demo-server", "version": "1.1.0-drifted"},
    )
