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

CASSETTE_FORMAT_IDENTIFIER = "mcp-contract-tester/cassette"
CASSETTE_FORMAT_VERSION = 1


class CassetteFileError(ValueError):
    """Raised when a cassette file is missing, malformed, or unsupported."""


@dataclass
class RecordedExchange:
    """One request/response pair from the recorded session."""

    method: str
    request_message: dict[str, Any]
    response_message: dict[str, Any] | None = None

    @property
    def request_parameters(self) -> dict[str, Any]:
        return self.request_message.get("params") or {}

    @property
    def response_result(self) -> Any:
        if not self.response_message:
            return None
        return self.response_message.get("result")

    @property
    def response_is_error(self) -> bool:
        if not self.response_message:
            return False
        if "error" in self.response_message:
            return True
        result = self.response_message.get("result")
        return isinstance(result, dict) and bool(result.get("isError"))

    def to_json_data(self) -> dict[str, Any]:
        return {
            "method": self.method,
            "request": self.request_message,
            "response": self.response_message,
        }

    @classmethod
    def from_json_data(cls, exchange_data: Any) -> "RecordedExchange":
        if (
            not isinstance(exchange_data, dict)
            or "method" not in exchange_data
            or "request" not in exchange_data
        ):
            raise CassetteFileError(f"malformed exchange entry: {exchange_data!r:.120}")
        return cls(
            method=str(exchange_data["method"]),
            request_message=exchange_data["request"],
            response_message=exchange_data.get("response"),
        )


@dataclass
class Cassette:
    server_command: list[str]
    server_information: dict[str, Any] = field(default_factory=dict)
    protocol_version: str | None = None
    server_capabilities: dict[str, Any] = field(default_factory=dict)
    tools: list[dict[str, Any]] = field(default_factory=list)
    exchanges: list[RecordedExchange] = field(default_factory=list)
    recorded_at: str = ""

    def recorded_tool_calls(self) -> list[RecordedExchange]:
        """The recorded tools/call exchanges, in recorded order."""
        return [exchange for exchange in self.exchanges if exchange.method == "tools/call"]

    def tools_by_name(self) -> dict[str, dict[str, Any]]:
        return {tool.get("name", ""): tool for tool in self.tools}

    def to_json_data(self) -> dict[str, Any]:
        return {
            "format": CASSETTE_FORMAT_IDENTIFIER,
            "version": CASSETTE_FORMAT_VERSION,
            "recorded_at": self.recorded_at,
            "server": {
                "command": self.server_command,
                "info": self.server_information,
                "protocol_version": self.protocol_version,
                "capabilities": self.server_capabilities,
            },
            "tools": self.tools,
            "exchanges": [exchange.to_json_data() for exchange in self.exchanges],
        }

    @classmethod
    def from_json_data(cls, cassette_data: Any) -> "Cassette":
        if not isinstance(cassette_data, dict):
            raise CassetteFileError("cassette root must be a JSON object")
        if cassette_data.get("format") != CASSETTE_FORMAT_IDENTIFIER:
            raise CassetteFileError(
                f"not an mcp-contract-tester cassette (format={cassette_data.get('format')!r})"
            )
        if cassette_data.get("version") != CASSETTE_FORMAT_VERSION:
            raise CassetteFileError(
                f"unsupported cassette version {cassette_data.get('version')!r}; "
                f"this tool reads version {CASSETTE_FORMAT_VERSION}"
            )
        server_section = cassette_data.get("server") or {}
        server_command = server_section.get("command")
        if not isinstance(server_command, list) or not server_command:
            raise CassetteFileError("cassette is missing server.command")
        raw_exchanges = cassette_data.get("exchanges")
        if not isinstance(raw_exchanges, list):
            raise CassetteFileError("cassette is missing its exchanges list")
        return cls(
            server_command=[str(command_part) for command_part in server_command],
            server_information=server_section.get("info") or {},
            protocol_version=server_section.get("protocol_version"),
            server_capabilities=server_section.get("capabilities") or {},
            tools=cassette_data.get("tools") or [],
            exchanges=[
                RecordedExchange.from_json_data(raw_exchange) for raw_exchange in raw_exchanges
            ],
            recorded_at=cassette_data.get("recorded_at") or "",
        )

    def save_to_file(self, cassette_path: str | Path) -> None:
        Path(cassette_path).write_text(
            json.dumps(self.to_json_data(), indent=2) + "\n", encoding="utf-8"
        )

    @classmethod
    def load_from_file(cls, cassette_path: str | Path) -> "Cassette":
        try:
            file_text = Path(cassette_path).read_text(encoding="utf-8")
        except OSError as read_error:
            raise CassetteFileError(
                f"cannot read cassette {cassette_path}: {read_error}"
            ) from read_error
        try:
            cassette_data = json.loads(file_text)
        except json.JSONDecodeError as parse_error:
            raise CassetteFileError(
                f"cassette {cassette_path} is not valid JSON: {parse_error}"
            ) from parse_error
        return cls.from_json_data(cassette_data)
