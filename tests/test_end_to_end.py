"""End-to-end: record against the demo server, replay against both variants."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
SRC = ROOT / "src"


def _env() -> dict:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def _run_cli(args: list[str], stdin_text: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "mcp_contract_tester", *args],
        input=stdin_text,
        capture_output=True,
        text=True,
        cwd=ROOT,
        env=_env(),
        timeout=60,
    )


def test_record_then_replay_round_trip(tmp_path):
    cassette_path = tmp_path / "demo.cassette.json"
    session = (EXAMPLES / "session.jsonl").read_text()

    record = _run_cli(
        [
            "record",
            "--out",
            str(cassette_path),
            "--",
            sys.executable,
            str(EXAMPLES / "demo_server.py"),
        ],
        stdin_text=session,
    )
    assert record.returncode == 0, record.stderr
    assert cassette_path.exists()

    from mcp_contract_tester.cassette import Cassette

    cassette = Cassette.load_from_file(cassette_path)
    assert {t["name"] for t in cassette.tools} == {"add", "greet"}
    assert cassette.server_information.get("name") == "demo-server"
    assert len(cassette.recorded_tool_calls()) == 2

    replay_ok = _run_cli(["replay", str(cassette_path)])
    assert replay_ok.returncode == 0, replay_ok.stdout + replay_ok.stderr
    assert "no drift" in replay_ok.stdout

    replay_drift = _run_cli(
        [
            "replay",
            str(cassette_path),
            "--",
            sys.executable,
            str(EXAMPLES / "demo_server_drifted.py"),
        ]
    )
    assert replay_drift.returncode == 1, replay_drift.stdout + replay_drift.stderr
    assert "DRIFT DETECTED" in replay_drift.stdout
    assert "multiply" in replay_drift.stdout
    assert "response.shape" in replay_drift.stdout


def test_replay_missing_cassette_is_error(tmp_path):
    result = _run_cli(["replay", str(tmp_path / "nope.json")])
    assert result.returncode == 2
