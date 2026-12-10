#!/usr/bin/env python3
"""The demo MCP server over streamable HTTP, for trying the HTTP replay.

Serves the same tools as demo_server.py, but over HTTP instead of stdio:

    python3 examples/demo_http_server.py [--port 8000] [--drifted]

Then replay the shipped cassette against it:

    mcp-contract-tester replay --server-url http://127.0.0.1:8000/mcp \\
        examples/demo.cassette.json

With --drifted it serves the drifted tool definitions instead, and the
same replay fails with exit code 1.
"""

from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import demo_server


def choose_tool_definitions(use_drifted_definitions: bool):
    if use_drifted_definitions:
        import demo_server_drifted

        return (
            demo_server_drifted.TOOL_DEFINITIONS,
            demo_server_drifted.call_tool,
        )
    return demo_server.TOOL_DEFINITIONS, demo_server.call_tool


class DemoHttpRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    tool_definitions: list[dict[str, Any]] = demo_server.TOOL_DEFINITIONS
    tool_call_function = staticmethod(demo_server.call_tool)

    def log_message(self, *arguments):  # keep the demo output readable
        pass

    def do_POST(self):
        request_body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            request_message = json.loads(request_body)
        except json.JSONDecodeError:
            self.send_error(400, "request body is not JSON")
            return
        if "id" not in request_message:  # notification: accepted, no body
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        response_message = demo_server.handle_message(
            request_message,
            self.tool_definitions,
            self.tool_call_function,
            demo_server.SERVER_INFORMATION,
        )
        response_body = json.dumps(response_message).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        if request_message.get("method") == "initialize":
            self.send_header("Mcp-Session-Id", "demo-session")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)


def main() -> None:
    argument_parser = argparse.ArgumentParser(description=__doc__)
    argument_parser.add_argument("--port", type=int, default=8000)
    argument_parser.add_argument(
        "--drifted",
        action="store_true",
        help="Serve the drifted tool definitions so replay reports drift.",
    )
    parsed_arguments = argument_parser.parse_args()

    tool_definitions, tool_call_function = choose_tool_definitions(
        parsed_arguments.drifted
    )
    DemoHttpRequestHandler.tool_definitions = tool_definitions
    DemoHttpRequestHandler.tool_call_function = staticmethod(tool_call_function)

    http_server = ThreadingHTTPServer(
        ("127.0.0.1", parsed_arguments.port), DemoHttpRequestHandler
    )
    print(
        f"demo HTTP MCP server on http://127.0.0.1:{parsed_arguments.port}/mcp "
        f"({'drifted' if parsed_arguments.drifted else 'clean'} definitions)"
    )
    try:
        http_server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
