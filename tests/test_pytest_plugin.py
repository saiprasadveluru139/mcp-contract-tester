"""Tests for the pytest plugin: the replay function, the report, the fixture."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from mcp_contract_tester.cassette import CassetteFileError
from mcp_contract_tester.differ import ContractChange
from mcp_contract_tester.pytest_plugin import CassetteReplayReport, replay_cassette

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIRECTORY = PROJECT_ROOT / "examples"
DEMO_CASSETTE_PATH = EXAMPLES_DIRECTORY / "demo.cassette.json"
DEMO_SERVER_COMMAND = [sys.executable, str(EXAMPLES_DIRECTORY / "demo_server.py")]
DRIFTED_SERVER_COMMAND = [
    sys.executable,
    str(EXAMPLES_DIRECTORY / "demo_server_drifted.py"),
]
# The subprocess runs outside this repo, so hand it the package the same
# way an installed distribution would: on the import path.
SUBPROCESS_ENVIRONMENT = {
    **os.environ,
    "PYTHONPATH": str(PROJECT_ROOT / "src"),
}


def test_replay_cassette_reports_no_drift_for_the_matching_demo_server():
    replay_report = replay_cassette(DEMO_CASSETTE_PATH, server_command=DEMO_SERVER_COMMAND)

    assert not replay_report.has_drift
    assert replay_report.contract_changes == []
    replay_report.assert_no_drift()  # must not raise


def test_replay_cassette_reports_drift_for_the_drifted_demo_server():
    replay_report = replay_cassette(
        DEMO_CASSETTE_PATH, server_command=DRIFTED_SERVER_COMMAND
    )

    assert replay_report.has_drift
    assert len(replay_report.contract_changes) == 5
    with pytest.raises(AssertionError) as raised_error:
        replay_report.assert_no_drift()
    assert "5 change(s)" in str(raised_error.value)


def test_replay_cassette_raises_a_clear_error_for_a_missing_cassette(tmp_path):
    with pytest.raises(CassetteFileError):
        replay_cassette(tmp_path / "no-such-cassette.json")


def test_report_describes_each_change_on_its_own_line():
    replay_report = CassetteReplayReport(
        cassette_path="example.cassette.json",
        contract_changes=[
            ContractChange("tool.removed", "add", "tool 'add' is gone"),
            ContractChange("tool.schema", "echo", "property 'text' changed type"),
        ],
    )

    description_lines = replay_report.describe_changes().splitlines()

    assert len(description_lines) == 2
    assert "tool.removed" in description_lines[0]
    assert "tool.schema" in description_lines[1]


def test_fixture_fails_the_test_when_the_server_has_drifted(tmp_path):
    """Run a real pytest subprocess that uses the fixture, as an adopter would."""
    adopter_test_file = tmp_path / "test_adopters_contract.py"
    adopter_test_file.write_text(
        textwrap.dedent(
            f"""
            CASSETTE_PATH = {str(DEMO_CASSETTE_PATH)!r}
            SERVER_COMMAND = {DRIFTED_SERVER_COMMAND!r}

            def test_contract(mcp_cassette_replay):
                mcp_cassette_replay(CASSETTE_PATH, server_command=SERVER_COMMAND)
            """
        ),
        encoding="utf-8",
    )

    completed_process = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "mcp_contract_tester.pytest_plugin",
            str(adopter_test_file),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env=SUBPROCESS_ENVIRONMENT,
    )

    assert completed_process.returncode == 1
    assert "MCP contract drift" in completed_process.stdout


def test_fixture_passes_the_test_when_the_server_matches(tmp_path):
    adopter_test_file = tmp_path / "test_adopters_contract.py"
    adopter_test_file.write_text(
        textwrap.dedent(
            f"""
            CASSETTE_PATH = {str(DEMO_CASSETTE_PATH)!r}
            SERVER_COMMAND = {DEMO_SERVER_COMMAND!r}

            def test_contract(mcp_cassette_replay):
                report = mcp_cassette_replay(
                    CASSETTE_PATH, server_command=SERVER_COMMAND
                )
                assert not report.has_drift
            """
        ),
        encoding="utf-8",
    )

    completed_process = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "mcp_contract_tester.pytest_plugin",
            str(adopter_test_file),
        ],
        capture_output=True,
        text=True,
        timeout=120,
        env=SUBPROCESS_ENVIRONMENT,
    )

    assert completed_process.returncode == 0, completed_process.stdout
