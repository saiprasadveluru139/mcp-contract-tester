# mcp-contract-tester

Record an MCP server session once, then replay it in CI and fail the build when the server's contract drifts — for anyone who ships or depends on an MCP (Model Context Protocol) server.

## Why

When you change a tool's input schema, its description, or the shape of what it returns, nothing warns you. Your users' agents find out at runtime, as failed or wrong tool calls. This tool gives an MCP server the regression test it usually doesn't have: record a real session once, then check the live server against that recording on every change.

## Install

```bash
pip install mcp-contract-tester
```

Or install from GitHub:

```bash
pip install git+https://github.com/saiprasadveluru139/mcp-contract-tester.git
```

Requires Python 3.11 or newer. There are no runtime dependencies. Installation provides one command, `mcp-contract-tester`, and registers a pytest plugin (see below).

## Quickstart

The repository ships a small demo MCP server and a pre-recorded session (a *cassette*), so the whole loop runs immediately after a clone:

```bash
git clone https://github.com/saiprasadveluru139/mcp-contract-tester.git
cd mcp-contract-tester
pip install .

# Replay the shipped cassette against the unchanged demo server: passes.
mcp-contract-tester replay examples/demo.cassette.json
# OK: no drift — the server still matches the recorded contract.   (exit code 0)

# Replay it against the deliberately drifted variant: fails.
mcp-contract-tester replay examples/demo.cassette.json -- python3 examples/demo_server_drifted.py
# DRIFT DETECTED: 5 change(s)                                       (exit code 1)
#   [tool.added] multiply: tool is offered now but was not in the recording
#   [tool.description] add: description changed: ...
#   [tool.schema] add: inputSchema.properties.b.type: 'number' -> 'string'
#   [response.shape] greet({'name': 'Ada'}): result.object.content.length: 1 -> 2
```

To record a cassette from your own server, run a client session through the proxy:

```bash
mcp-contract-tester record --out my-session.cassette.json -- python3 my_server.py
```

Configure your MCP client to launch that command instead of the server command; every exchange is forwarded untouched and captured on the way through.

## What it does

- **`record`** — Proxies a session between your client and a server over stdio and saves it as a JSON cassette: the `initialize` and `tools/list` exchanges plus every `tools/call` with its response. Sensitive argument values are redacted before saving (see Limitations).
- **`replay`** — Re-runs the recorded calls against a server and reports drift: a tool added or removed, a description changed, an input schema changed, a response changed shape, or a call's outcome changed (success became error, or the reverse). Responses are compared by shape, not by value, so a fresh timestamp or a different sum is fine. Works over stdio, or against a running HTTP server with `--server-url` (streamable HTTP, with automatic fallback to the legacy HTTP + server-sent-events transport).
- **`mock`** — Serves the cassette as a stand-in MCP server, over stdio or over HTTP with `--port`. It answers from the recording only: a call with no recorded match returns a JSON-RPC error instead of an invented answer, so clients and CI can run with no live server.
- **`redact`** — Writes a copy of an existing cassette with sensitive tool-call argument values replaced by `[REDACTED]`; the original file is left untouched.
- **pytest plugin** — Installing the package registers an `mcp_cassette_replay` fixture, so a replay becomes a normal pytest test:

  ```python
  def test_server_still_matches_its_contract(mcp_cassette_replay):
      mcp_cassette_replay("tests/cassettes/demo.cassette.json")
  ```

  For assertions beyond pass/fail, `replay_cassette()` from `mcp_contract_tester.pytest_plugin` returns a report object with `has_drift` and the list of contract changes.

Exit codes for `replay`: **0** means no drift, **1** means drift was detected, **2** means the replay could not run (bad cassette, server unreachable, timeout). A cassette is a single JSON file designed to be committed to your repository and reviewed in pull requests.

## Limitations

- Redaction matches argument **names** only, case-insensitively, against a built-in list of common sensitive names (such as `password`, `api_key`, `access_token`, `secret`, `token`) plus any names you add with `--redact`. A secret passed under an innocent name like `note` is not caught — review a cassette before committing it. Replaying or mocking from a redacted cassette sends `[REDACTED]` as the argument value, because the original value is gone.
- Recording works over stdio only. Replay works over stdio and HTTP; recording a session from an HTTP server is not supported.
- Replay re-sends the recorded calls, so tools with side effects perform those effects again. Record against a test instance, not production.
- The mock answers only what was recorded, and argument matching is exact: the same tool called with different arguments has no recorded response. The mock's HTTP mode serves streamable HTTP only.

## Stability

Version 1.0.0 declares the stable 1.x surface: cassette format version 1, the `record` / `replay` / `mock` / `redact` commands and the `replay` exit codes, argument redaction, replay and mock over stdio and HTTP, and the pytest plugin. That surface will not change incompatibly within the 1.x series.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Changes are recorded in [CHANGELOG.md](CHANGELOG.md).

## License

MIT — see [LICENSE](LICENSE).
