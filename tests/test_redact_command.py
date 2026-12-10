import json

from mcp_contract_tester.cassette import Cassette, RecordedExchange
from mcp_contract_tester.cli import main


def write_cassette_with_a_secret(tmp_path):
    cassette = Cassette(
        server_command=["python3", "server.py"],
        exchanges=[
            RecordedExchange(
                method="tools/call",
                request_message={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "send_message",
                        "arguments": {
                            "recipient": "ada",
                            "password": "correct-horse-battery-staple",
                            "customer_email": "ada@example.com",
                        },
                    },
                },
                response_message={"result": {"content": []}},
            )
        ],
    )
    cassette_path = tmp_path / "session.cassette.json"
    cassette.save_to_file(cassette_path)
    return cassette_path


def test_redact_command_writes_a_copy_without_the_secret(tmp_path):
    cassette_path = write_cassette_with_a_secret(tmp_path)
    redacted_path = tmp_path / "session.redacted.cassette.json"
    exit_code = main(
        [
            "redact",
            str(cassette_path),
            "--out",
            str(redacted_path),
            "--redact",
            "customer_email",
        ]
    )
    assert exit_code == 0
    redacted_text = redacted_path.read_text(encoding="utf-8")
    assert "correct-horse-battery-staple" not in redacted_text
    assert "ada@example.com" not in redacted_text
    redacted_data = json.loads(redacted_text)
    arguments = redacted_data["exchanges"][0]["request"]["params"]["arguments"]
    assert arguments == {
        "recipient": "ada",
        "password": "[REDACTED]",
        "customer_email": "[REDACTED]",
    }
    # The original cassette is left exactly as recorded.
    assert "correct-horse-battery-staple" in cassette_path.read_text(encoding="utf-8")


def test_redact_command_reports_a_bad_cassette_with_exit_code_2(tmp_path):
    missing_path = tmp_path / "missing.cassette.json"
    exit_code = main(
        ["redact", str(missing_path), "--out", str(tmp_path / "out.json")]
    )
    assert exit_code == 2
