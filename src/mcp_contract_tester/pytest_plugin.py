"""Pytest integration: replay a cassette inside a test and fail on drift.

Once the package is installed, pytest picks this module up automatically
through the ``pytest11`` entry point, so a contract check is one fixture
away::

    def test_server_still_matches_its_contract(mcp_cassette_replay):
        mcp_cassette_replay("tests/cassettes/demo.cassette.json")

The fixture fails the test with the full list of changes when the live
server has drifted from the recording, and with a clear error when the
cassette cannot be read or the server cannot be reached. The same check
is available without the fixture through :func:`replay_cassette`, which
returns a :class:`CassetteReplayReport` instead of raising, for tests
that want to inspect the changes themselves.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pytest

from .cassette import Cassette, CassetteFileError
from .client import ServerCommunicationError
from .differ import ContractChange
from .replay import collect_contract_changes_from_live_server


@dataclass
class CassetteReplayReport:
    """The outcome of replaying one cassette against a live server."""

    cassette_path: str
    contract_changes: list[ContractChange] = field(default_factory=list)

    @property
    def has_drift(self) -> bool:
        return bool(self.contract_changes)

    def describe_changes(self) -> str:
        """Every detected change, one per line, in the CLI's format."""
        return "\n".join(str(change) for change in self.contract_changes)

    def assert_no_drift(self) -> None:
        """Raise ``AssertionError`` listing every change, if any were found."""
        if self.has_drift:
            raise AssertionError(
                f"MCP contract drift in {self.cassette_path}: "
                f"{len(self.contract_changes)} change(s)\n"
                + self.describe_changes()
            )


def replay_cassette(
    cassette_path: str | Path,
    server_command: list[str] | None = None,
    server_url: str | None = None,
) -> CassetteReplayReport:
    """Replay a cassette against a live server and report the changes.

    ``server_command`` overrides the command recorded in the cassette
    (useful when the test environment starts the server differently);
    ``server_url`` replays over HTTP instead of stdio. Raises
    :class:`CassetteFileError` for an unreadable cassette and
    :class:`ServerCommunicationError` when the server cannot be reached.
    """
    cassette = Cassette.load_from_file(cassette_path)
    contract_changes = collect_contract_changes_from_live_server(
        cassette, server_command, server_url
    )
    return CassetteReplayReport(
        cassette_path=str(cassette_path), contract_changes=contract_changes
    )


@pytest.fixture
def mcp_cassette_replay() -> Callable[..., CassetteReplayReport]:
    """Fixture: replay a cassette and fail the test if the server drifted.

    Call it with the cassette path; pass ``server_command=[...]`` to
    override the recorded server command or ``server_url="http://..."``
    to replay over HTTP. Returns the :class:`CassetteReplayReport` so a
    test can make further assertions about the replay.
    """

    def check_cassette_for_drift(
        cassette_path: str | Path,
        server_command: list[str] | None = None,
        server_url: str | None = None,
    ) -> CassetteReplayReport:
        try:
            replay_report = replay_cassette(
                cassette_path,
                server_command=server_command,
                server_url=server_url,
            )
        except (CassetteFileError, ServerCommunicationError) as replay_error:
            pytest.fail(f"could not replay cassette {cassette_path}: {replay_error}")
        replay_report.assert_no_drift()
        return replay_report

    return check_cassette_for_drift


def pytest_configure(config: Any) -> None:
    config.addinivalue_line(
        "markers",
        "mcp_contract: mark a test as an MCP cassette contract replay",
    )
