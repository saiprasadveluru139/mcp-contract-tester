"""The cassette: a recorded MCP session stored as one JSON document.

Format (version 1)::

    {
      "format": "mcp-contract-tester/cassette",
      "version": 1,
      "recorded_at": "2026-12-10T12:00:00+00:00",
      "server": {
        "command": ["python3", "server.py"],
        "info": {"name": "demo", "version": "1.0.0"},
        "protocol_version": "2025-06-18",
        "capabilities": {}
      },
      "tools": [ <tool objects exactly as returned by tools/list> ],
      "exchanges": [
        {"method": "initialize", "request": {...}, "response": {...}},
        {"method": "tools/list", "request": {...}, "response": {...}},
        {"method": "tools/call", "request": {...}, "response": {...}}
      ]
    }

``response`` is ``null`` for notifications (messages without an id).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CASSETTE_FORMAT = "mcp-contract-tester/cassette"
CASSETTE_VERSION = 1


class CassetteError(ValueError):
    """Raised when a cassette file is missing, malformed, or unsupported."""


@dataclass
class Exchange:
    """One request/response pair from the recorded session."""

    method: str
    request: dict[str, Any]
    response: dict[str, Any] | None = None

    @property
    def params(self) -> dict[str, Any]:
        return self.request.get("params") or {}

    @property
    def result(self) -> Any:
        if not self.response:
            return None
        return self.response.get("result")

    @property
    def is_error(self) -> bool:
        if not self.response:
            return False
        if "error" in self.response:
            return True
        result = self.response.get("result")
        return isinstance(result, dict) and bool(result.get("isError"))

    def to_dict(self) -> dict[str, Any]:
        return {"method": self.method, "request": self.request, "response": self.response}

    @classmethod
    def from_dict(cls, data: Any) -> "Exchange":
        if not isinstance(data, dict) or "method" not in data or "request" not in data:
            raise CassetteError(f"malformed exchange entry: {data!r:.120}")
        return cls(
            method=str(data["method"]),
            request=data["request"],
            response=data.get("response"),
        )


@dataclass
class Cassette:
    server_command: list[str]
    server_info: dict[str, Any] = field(default_factory=dict)
    protocol_version: str | None = None
    capabilities: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)
    exchanges: list[Exchange] = field(default_factory=list)
    recorded_at: str = ""

    def tool_calls(self) -> list[Exchange]:
        """The recorded tools/call exchanges, in recorded order."""
        return [e for e in self.exchanges if e.method == "tools/call"]

    def tool_map(self) -> dict[str, dict[str, Any]]:
        return {t.get("name", ""): t for t in self.tools}

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": CASSETTE_FORMAT,
            "version": CASSETTE_VERSION,
            "recorded_at": self.recorded_at,
            "server": {
                "command": self.server_command,
                "info": self.server_info,
                "protocol_version": self.protocol_version,
                "capabilities": self.capabilities,
            },
            "tools": self.tools,
            "exchanges": [e.to_dict() for e in self.exchanges],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "Cassette":
        if not isinstance(data, dict):
            raise CassetteError("cassette root must be a JSON object")
        if data.get("format") != CASSETTE_FORMAT:
            raise CassetteError(
                f"not an mcp-contract-tester cassette (format={data.get('format')!r})"
            )
        if data.get("version") != CASSETTE_VERSION:
            raise CassetteError(
                f"unsupported cassette version {data.get('version')!r}; "
                f"this tool reads version {CASSETTE_VERSION}"
            )
        server = data.get("server") or {}
        command = server.get("command")
        if not isinstance(command, list) or not command:
            raise CassetteError("cassette is missing server.command")
        exchanges_raw = data.get("exchanges")
        if not isinstance(exchanges_raw, list):
            raise CassetteError("cassette is missing its exchanges list")
        return cls(
            server_command=[str(c) for c in command],
            server_info=server.get("info") or {},
            protocol_version=server.get("protocol_version"),
            capabilities=server.get("capabilities") or {},
            tools=data.get("tools") or [],
            exchanges=[Exchange.from_dict(e) for e in exchanges_raw],
            recorded_at=data.get("recorded_at") or "",
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Cassette":
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise CassetteError(f"cannot read cassette {path}: {exc}") from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise CassetteError(f"cassette {path} is not valid JSON: {exc}") from exc
        return cls.from_dict(data)
