"""End-to-end: record against the demo server, replay against both variants."""

import os
import subprocess
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
EXAMPLES_DIRECTORY = REPOSITORY_ROOT / "examples"
SOURCE_DIRECTORY = REPOSITORY_ROOT / "src"


def build_subprocess_environment() -> dict:
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(SOURCE_DIRECTORY) + os.pathsep + environment.get("PYTHONPATH", "")
    return environment


def run_cli_command(argument_list: list[str], standard_input_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "mcp_contract_tester", *argument_list],
        input=standard_input_text,
        capture_output=True,
        text=True,
        cwd=REPOSITORY_ROOT,
        env=build_subprocess_environment(),
        timeout=60,
    )


def test_record_then_replay_round_trip(tmp_path):
    cassette_path = tmp_path / "demo.cassette.json"
    session_script = (EXAMPLES_DIRECTORY / "session.jsonl").read_text()

    record_result = run_cli_command(
        [
            "record",
            "--out",
            str(cassette_path),
            "--",
            sys.executable,
            str(EXAMPLES_DIRECTORY / "demo_server.py"),
        ],
        standard_input_text=session_script,
    )
    assert record_result.returncode == 0, record_result.stderr
    assert cassette_path.exists()

    from mcp_contract_tester.cassette import Cassette

    cassette = Cassette.load_from_file(cassette_path)
    assert {tool["name"] for tool in cassette.tools} == {"add", "greet"}
    assert cassette.server_information.get("name") == "demo-server"
    assert len(cassette.recorded_tool_calls()) == 2

    clean_replay_result = run_cli_command(["replay", str(cassette_path)])
    assert clean_replay_result.returncode == 0, clean_replay_result.stdout + clean_replay_result.stderr
    assert "no drift" in clean_replay_result.stdout

    drifted_replay_result = run_cli_command(
        [
            "replay",
            str(cassette_path),
            "--",
            sys.executable,
            str(EXAMPLES_DIRECTORY / "demo_server_drifted.py"),
        ]
    )
    assert drifted_replay_result.returncode == 1, drifted_replay_result.stdout + drifted_replay_result.stderr
    assert "DRIFT DETECTED" in drifted_replay_result.stdout
    assert "multiply" in drifted_replay_result.stdout
    assert "response.shape" in drifted_replay_result.stdout


def test_replay_missing_cassette_is_error(tmp_path):
    missing_cassette_result = run_cli_command(["replay", str(tmp_path / "nope.json")])
    assert missing_cassette_result.returncode == 2
