"""A minimal synchronous MCP client speaking JSON-RPC over stdio.

Just enough of the protocol for replay: spawn a server, initialize,
list tools, and call tools. No third-party dependencies.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
from typing import Any

from . import __version__

DEFAULT_PROTOCOL_VERSION = "2025-06-18"


class McpError(RuntimeError):
    """Raised when the server cannot be reached or a request times out."""


class StdioMcpClient:
    def __init__(self, command: list[str], timeout: float = 30.0):
        self.command = command
        self.timeout = timeout
        self._proc: subprocess.Popen[str] | None = None
        self._queues: dict[Any, queue.Queue] = {}
        self._lock = threading.Lock()
        self._next_id = 0
        self.stderr_text = ""

    def __enter__(self) -> "StdioMcpClient":
        self.start()
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- lifecycle ---------------------------------------------------------

    def start(self) -> None:
        try:
            self._proc = subprocess.Popen(
                self.command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise McpError(f"cannot start server {self.command!r}: {exc}") from exc
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def close(self) -> None:
        if self._proc is None:
            return
        try:
            if self._proc.stdin:
                self._proc.stdin.close()
        except OSError:
            pass
        try:
            self._proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._proc.kill()
        self._proc = None

    # -- plumbing ----------------------------------------------------------

    def _read_loop(self) -> None:
        assert self._proc is not None and self._proc.stdout is not None
        for line in self._proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(msg, dict):
                continue
            if "id" in msg and ("result" in msg or "error" in msg):
                with self._lock:
                    q = self._queues.get(msg["id"])
                if q is not None:
                    q.put(msg)
            elif "id" in msg and "method" in msg:
                # Server -> client request (e.g. roots/list). v0.1 does not
                # implement client features; answer with a JSON-RPC error.
                self._write(
                    {
                        "jsonrpc": "2.0",
                        "id": msg["id"],
                        "error": {"code": -32601, "message": "method not supported by client"},
                    }
                )

    def _drain_stderr(self) -> None:
        assert self._proc is not None and self._proc.stderr is not None
        chunks = []
        for line in self._proc.stderr:
            chunks.append(line)
        self.stderr_text = "".join(chunks)

    def _write(self, msg: dict[str, Any]) -> None:
        assert self._proc is not None and self._proc.stdin is not None
        self._proc.stdin.write(json.dumps(msg) + "\n")
        self._proc.stdin.flush()

    # -- protocol ----------------------------------------------------------

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Send a request and return the full JSON-RPC response message."""
        with self._lock:
            self._next_id += 1
            request_id = self._next_id
            q: queue.Queue = queue.Queue()
            self._queues[request_id] = q
        msg: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            msg["params"] = params
        try:
            self._write(msg)
        except (OSError, AssertionError) as exc:
            raise McpError(f"failed to send {method}: {exc}") from exc
        try:
            return q.get(timeout=self.timeout)
        except queue.Empty:
            raise McpError(
                f"timed out after {self.timeout:.0f}s waiting for {method} response"
            ) from None
        finally:
            with self._lock:
                self._queues.pop(request_id, None)

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        msg: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._write(msg)

    def initialize(self, protocol_version: str = DEFAULT_PROTOCOL_VERSION) -> dict[str, Any]:
        resp = self.request(
            "initialize",
            {
                "protocolVersion": protocol_version,
                "capabilities": {},
                "clientInfo": {"name": "mcp-contract-tester", "version": __version__},
            },
        )
        if "error" in resp:
            raise McpError(f"initialize failed: {resp['error']}")
        self.notify("notifications/initialized")
        return resp["result"]

    def list_tools(self) -> list[dict[str, Any]]:
        resp = self.request("tools/list")
        if "error" in resp:
            raise McpError(f"tools/list failed: {resp['error']}")
        return resp["result"].get("tools") or []

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Call a tool and return the full JSON-RPC response message."""
        return self.request("tools/call", {"name": name, "arguments": arguments})
