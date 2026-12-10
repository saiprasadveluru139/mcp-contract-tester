import pytest

from mcp_contract_tester.cassette import Cassette, CassetteError, Exchange


def sample_cassette() -> Cassette:
    return Cassette(
        server_command=["python3", "server.py"],
        server_info={"name": "demo", "version": "1.0.0"},
        protocol_version="2025-06-18",
        capabilities={"tools": {}},
        tools=[
            {
                "name": "add",
                "description": "Add two numbers.",
                "inputSchema": {"type": "object", "properties": {"a": {"type": "number"}}},
            }
        ],
        exchanges=[
            Exchange(
                method="initialize",
                request={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
                response={"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "demo"}}},
            ),
            Exchange(
                method="notifications/initialized",
                request={"jsonrpc": "2.0", "method": "notifications/initialized"},
                response=None,
            ),
            Exchange(
                method="tools/call",
                request={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "add", "arguments": {"a": 1}},
                },
                response={"jsonrpc": "2.0", "id": 2, "result": {"content": []}},
            ),
        ],
        recorded_at="2026-12-10T12:00:00+00:00",
    )


def test_round_trip(tmp_path):
    cassette = sample_cassette()
    path = tmp_path / "session.cassette.json"
    cassette.save(path)
    loaded = Cassette.load(path)
    assert loaded.to_dict() == cassette.to_dict()


def test_tool_calls_filters_by_method():
    cassette = sample_cassette()
    calls = cassette.tool_calls()
    assert len(calls) == 1
    assert calls[0].params["name"] == "add"


def test_exchange_error_detection():
    ok = Exchange(method="tools/call", request={}, response={"result": {"content": []}})
    tool_err = Exchange(
        method="tools/call", request={}, response={"result": {"content": [], "isError": True}}
    )
    proto_err = Exchange(method="tools/call", request={}, response={"error": {"code": -1}})
    assert not ok.is_error
    assert tool_err.is_error
    assert proto_err.is_error


def test_load_rejects_wrong_format(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"format": "something-else", "version": 1}')
    with pytest.raises(CassetteError):
        Cassette.load(path)


def test_load_rejects_wrong_version(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        '{"format": "mcp-contract-tester/cassette", "version": 99,'
        ' "server": {"command": ["x"]}, "exchanges": []}'
    )
    with pytest.raises(CassetteError):
        Cassette.load(path)


def test_load_rejects_missing_command(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        '{"format": "mcp-contract-tester/cassette", "version": 1,'
        ' "server": {}, "exchanges": []}'
    )
    with pytest.raises(CassetteError):
        Cassette.load(path)


def test_load_missing_file(tmp_path):
    with pytest.raises(CassetteError):
        Cassette.load(tmp_path / "does-not-exist.json")
