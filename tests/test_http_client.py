"""HTTP transports: streamable HTTP (JSON and event-stream replies) and the
legacy HTTP + server-sent-events transport, against in-process test servers.
"""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mcp_contract_tester.http_client import (
    HttpServerClient,
    parse_server_sent_event_blocks,
)

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIRECTORY = REPOSITORY_ROOT / "examples"


def load_demo_server_module():
    module_specification = importlib.util.spec_from_file_location(
        "demo_server", EXAMPLES_DIRECTORY / "demo_server.py"
    )
    demo_server_module = importlib.util.module_from_spec(module_specification)
    module_specification.loader.exec_module(demo_server_module)
    return demo_server_module


demo_server = load_demo_server_module()


def build_demo_response(request_message: dict) -> dict | None:
    return demo_server.handle_message(
        request_message,
        demo_server.TOOL_DEFINITIONS,
        demo_server.call_tool,
        demo_server.SERVER_INFORMATION,
    )


class StreamableHttpTestServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, respond_with_event_stream: bool):
        super().__init__(("127.0.0.1", 0), StreamableHttpRequestHandler)
        self.respond_with_event_stream = respond_with_event_stream
        self.session_identifiers_seen_on_requests: list[str | None] = []


class StreamableHttpRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *arguments):  # keep test output quiet
        pass

    def do_POST(self):
        server: StreamableHttpTestServer = self.server  # type: ignore[assignment]
        server.session_identifiers_seen_on_requests.append(
            self.headers.get("Mcp-Session-Id")
        )
        request_body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        request_message = json.loads(request_body)
        if "id" not in request_message:  # notification: accepted, no body
            self.send_response(202)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        response_message = build_demo_response(request_message)
        response_body = json.dumps(response_message).encode("utf-8")
        self.send_response(200)
        if request_message.get("method") == "initialize":
            self.send_header("Mcp-Session-Id", "test-session-identifier")
        if server.respond_with_event_stream:
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(response_body) + 8))
            self.end_headers()
            self.wfile.write(b"data: " + response_body + b"\n\n")
        else:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response_body)))
            self.end_headers()
            self.wfile.write(response_body)


class LegacyEventStreamTestServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), LegacyEventStreamRequestHandler)
        self.event_stream_writer = None
        self.event_stream_lock = threading.Lock()
        self.event_stream_closed = threading.Event()

    def send_event_to_client(self, event_name: str, data_text: str) -> None:
        with self.event_stream_lock:
            if self.event_stream_writer is not None:
                self.event_stream_writer.write(
                    f"event: {event_name}\ndata: {data_text}\n\n".encode("utf-8")
                )
                self.event_stream_writer.flush()


class LegacyEventStreamRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *arguments):
        pass

    def do_GET(self):
        server: LegacyEventStreamTestServer = self.server  # type: ignore[assignment]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        server.event_stream_writer = self.wfile
        server.send_event_to_client("endpoint", "/messages/?session_id=test-session")
        server.event_stream_closed.wait(timeout=30)

    def do_POST(self):
        server: LegacyEventStreamTestServer = self.server  # type: ignore[assignment]
        request_body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not self.path.startswith("/messages"):
            # The base endpoint refuses POSTs: this is what tells the client
            # to fall back to the legacy transport.
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        request_message = json.loads(request_body)
        self.send_response(202)
        self.send_header("Content-Length", "0")
        self.end_headers()
        if "id" in request_message:
            response_message = build_demo_response(request_message)
            server.send_event_to_client("message", json.dumps(response_message))


@pytest.fixture()
def streamable_json_server():
    test_server = StreamableHttpTestServer(respond_with_event_stream=False)
    threading.Thread(target=test_server.serve_forever, daemon=True).start()
    yield test_server
    test_server.shutdown()
    test_server.server_close()


@pytest.fixture()
def streamable_event_stream_server():
    test_server = StreamableHttpTestServer(respond_with_event_stream=True)
    threading.Thread(target=test_server.serve_forever, daemon=True).start()
    yield test_server
    test_server.shutdown()
    test_server.server_close()


@pytest.fixture()
def legacy_event_stream_server():
    test_server = LegacyEventStreamTestServer()
    threading.Thread(target=test_server.serve_forever, daemon=True).start()
    yield test_server
    test_server.event_stream_closed.set()
    test_server.shutdown()
    test_server.server_close()


def server_url(test_server) -> str:
    host_name, port_number = test_server.server_address
    return f"http://{host_name}:{port_number}/mcp"


def exercise_full_replay_conversation(test_server) -> None:
    with HttpServerClient(server_url(test_server)) as http_server_client:
        initialize_result = http_server_client.initialize_server_connection()
        assert initialize_result["serverInfo"]["name"] == "demo-server"
        tool_names = {
            tool["name"] for tool in http_server_client.list_tools_from_server()
        }
        assert tool_names == {"add", "greet"}
        add_response = http_server_client.call_tool_on_server(
            "add", {"a": 2, "b": 3}
        )
        assert add_response["result"]["content"][0]["text"] == "5"


def test_streamable_http_with_json_responses(streamable_json_server):
    exercise_full_replay_conversation(streamable_json_server)
    # The session identifier from the initialize response must be sent back
    # on the requests that follow it.
    assert "test-session-identifier" in (
        streamable_json_server.session_identifiers_seen_on_requests
    )


def test_streamable_http_with_event_stream_responses(streamable_event_stream_server):
    exercise_full_replay_conversation(streamable_event_stream_server)


def test_legacy_http_with_server_sent_events_transport(legacy_event_stream_server):
    exercise_full_replay_conversation(legacy_event_stream_server)


def test_parse_server_sent_event_blocks():
    event_lines = [
        ": keep-alive comment\n",
        "event: endpoint\n",
        "data: /messages/?session_id=one\n",
        "\n",
        "data: {\"jsonrpc\": \"2.0\",\n",
        "data:  \"id\": 1}\n",
        "\n",
    ]
    parsed_events = list(parse_server_sent_event_blocks(event_lines))
    assert parsed_events[0] == ("endpoint", "/messages/?session_id=one")
    assert parsed_events[1][0] == "message"
    assert json.loads(parsed_events[1][1])["id"] == 1


def test_replay_cli_against_http_server(streamable_json_server):
    import os
    import subprocess
    import sys

    environment = dict(os.environ)
    environment["PYTHONPATH"] = (
        str(REPOSITORY_ROOT / "src")
        + os.pathsep
        + environment.get("PYTHONPATH", "")
    )
    cli_result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mcp_contract_tester",
            "replay",
            "--server-url",
            server_url(streamable_json_server),
            str(EXAMPLES_DIRECTORY / "demo.cassette.json"),
        ],
        capture_output=True,
        text=True,
        cwd=REPOSITORY_ROOT,
        env=environment,
        timeout=60,
    )
    assert cli_result.returncode == 0, cli_result.stdout + cli_result.stderr
    assert "no drift" in cli_result.stdout


def test_replay_command_against_http_server(streamable_json_server, capsys):
    from mcp_contract_tester.replay import run_replay_command

    exit_code = run_replay_command(
        str(EXAMPLES_DIRECTORY / "demo.cassette.json"),
        None,
        server_url=server_url(streamable_json_server),
    )
    captured_output = capsys.readouterr()
    assert exit_code == 0, captured_output.out + captured_output.err
    assert "no drift" in captured_output.out
