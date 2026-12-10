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

from .cassette import Cassette, Exchange


def run_record(server_cmd: list[str], out_path: str) -> int:
    try:
        proc = subprocess.Popen(
            server_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except OSError as exc:
        print(f"error: cannot start server {server_cmd!r}: {exc}", file=sys.stderr)
        return 2

    pending: dict[Any, dict[str, Any]] = {}
    exchanges: list[Exchange] = []
    lock = threading.Lock()

    def pump_client_to_server() -> None:
        assert proc.stdin is not None
        try:
            for line in sys.stdin:
                stripped = line.strip()
                if stripped:
                    try:
                        msg = json.loads(stripped)
                    except json.JSONDecodeError:
                        msg = None
                    if isinstance(msg, dict) and "method" in msg:
                        with lock:
                            if "id" in msg:
                                pending[msg["id"]] = msg
                            else:  # notification: no response will follow
                                exchanges.append(
                                    Exchange(method=msg["method"], request=msg, response=None)
                                )
                proc.stdin.write(line if line.endswith("\n") else line + "\n")
                proc.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass

    pump = threading.Thread(target=pump_client_to_server, daemon=True)
    pump.start()

    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        stripped = line.strip()
        if not stripped:
            continue
        try:
            msg = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and "id" in msg and ("result" in msg or "error" in msg):
            with lock:
                request = pending.pop(msg["id"], None)
                if request is not None:
                    exchanges.append(
                        Exchange(
                            method=str(request.get("method", "")),
                            request=request,
                            response=msg,
                        )
                    )

    pump.join(timeout=5)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()

    cassette = Cassette(
        server_command=server_cmd,
        recorded_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        exchanges=exchanges,
    )
    for exchange in exchanges:
        result = exchange.result
        if not isinstance(result, dict):
            continue
        if exchange.method == "initialize":
            cassette.server_info = result.get("serverInfo") or {}
            cassette.protocol_version = result.get("protocolVersion")
            cassette.capabilities = result.get("capabilities") or {}
        elif exchange.method == "tools/list":
            cassette.tools = result.get("tools") or []

    cassette.save(out_path)
    print(
        f"recorded {len(exchanges)} exchange(s), {len(cassette.tools)} tool(s) -> {out_path}",
        file=sys.stderr,
    )
    return 0
