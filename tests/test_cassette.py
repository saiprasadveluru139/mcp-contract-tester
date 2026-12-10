import pytest

from mcp_contract_tester.cassette import Cassette, CassetteFileError, RecordedExchange


def build_sample_cassette() -> Cassette:
    return Cassette(
        server_command=["python3", "server.py"],
        server_information={"name": "demo", "version": "1.0.0"},
        protocol_version="2025-06-18",
        server_capabilities={"tools": {}},
        tools=[
            {
                "name": "add",
                "description": "Add two numbers.",
                "inputSchema": {"type": "object", "properties": {"a": {"type": "number"}}},
            }
        ],
        exchanges=[
            RecordedExchange(
                method="initialize",
                request_message={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                response_message={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {"serverInfo": {"name": "demo"}},
                },
            ),
            RecordedExchange(
                method="notifications/initialized",
                request_message={"jsonrpc": "2.0", "method": "notifications/initialized"},
                response_message=None,
            ),
            RecordedExchange(
                method="tools/call",
                request_message={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "add", "arguments": {"a": 1}},
                },
                response_message={"jsonrpc": "2.0", "id": 2, "result": {"content": []}},
            ),
        ],
        recorded_at="2026-12-10T12:00:00+00:00",
    )


def test_cassette_round_trip_through_a_file(tmp_path):
    cassette = build_sample_cassette()
    cassette_path = tmp_path / "session.cassette.json"
    cassette.save_to_file(cassette_path)
    loaded_cassette = Cassette.load_from_file(cassette_path)
    assert loaded_cassette.to_json_data() == cassette.to_json_data()


def test_recorded_tool_calls_filters_by_method():
    cassette = build_sample_cassette()
    recorded_calls = cassette.recorded_tool_calls()
    assert len(recorded_calls) == 1
    assert recorded_calls[0].request_parameters["name"] == "add"


def test_exchange_error_detection():
    successful_exchange = RecordedExchange(
        method="tools/call",
        request_message={},
        response_message={"result": {"content": []}},
    )
    tool_error_exchange = RecordedExchange(
        method="tools/call",
        request_message={},
        response_message={"result": {"content": [], "isError": True}},
    )
    protocol_error_exchange = RecordedExchange(
        method="tools/call",
        request_message={},
        response_message={"error": {"code": -1}},
    )
    assert not successful_exchange.response_is_error
    assert tool_error_exchange.response_is_error
    assert protocol_error_exchange.response_is_error


def test_load_rejects_wrong_format(tmp_path):
    cassette_path = tmp_path / "bad.json"
    cassette_path.write_text('{"format": "something-else", "version": 1}')
    with pytest.raises(CassetteFileError):
        Cassette.load_from_file(cassette_path)


def test_load_rejects_wrong_version(tmp_path):
    cassette_path = tmp_path / "bad.json"
    cassette_path.write_text(
        '{"format": "mcp-contract-tester/cassette", "version": 99,'
        ' "server": {"command": ["x"]}, "exchanges": []}'
    )
    with pytest.raises(CassetteFileError):
        Cassette.load_from_file(cassette_path)


def test_load_rejects_missing_server_command(tmp_path):
    cassette_path = tmp_path / "bad.json"
    cassette_path.write_text(
        '{"format": "mcp-contract-tester/cassette", "version": 1,'
        ' "server": {}, "exchanges": []}'
    )
    with pytest.raises(CassetteFileError):
        Cassette.load_from_file(cassette_path)


def test_load_missing_file(tmp_path):
    with pytest.raises(CassetteFileError):
        Cassette.load_from_file(tmp_path / "does-not-exist.json")
