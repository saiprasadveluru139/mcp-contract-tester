# mcp-contract-tester

**Record an MCP server session once. Replay it in CI. Fail the build when the contract drifts.**

You changed a tool's input schema. Or its description. Or the shape of what it
returns. Nothing told you what broke — your users' agents found out at runtime.

`mcp-contract-tester` is a small, dependency-free CLI that gives MCP
(Model Context Protocol) servers the regression test they don't have:

1. **Record** a real session with your server once, through a stdio proxy.
   The session — `initialize`, `tools/list`, every `tools/call` — is saved as
   a JSON *cassette*.
2. **Replay** the cassette against the server in CI. The tool re-runs the
   recorded calls and diffs the live server against the recording.
3. **Fail** (exit code 1) when anything drifted: a tool was added or removed,
   a description changed, an input schema changed, or a response changed
   shape or outcome.
4. **Mock** the server from the cassette: serve the recording as a stand-in
   server, so clients and CI can run against it with no live server, no
   keys, and no cost.

> Status: v0.5, brand new. Recording works over stdio; replay works over
> stdio and HTTP (streamable HTTP, plus the legacy HTTP + server-sent-events
> transport); the mock serves over stdio and streamable HTTP; sensitive
> tool-call argument values are redacted before a cassette is saved, and a
> `redact` command cleans up cassettes recorded earlier. Roadmap: a
> pytest plugin is planned. Publication to PyPI is prepared — releases
> will be published from this repository's release workflow using PyPI
> trusted publishing — so once the first PyPI release is published,
> `pip install mcp-contract-tester` will work without the git URL below.

## Install

Once the first PyPI release is published, installation will be:

```bash
pip install mcp-contract-tester
```

Until then, install from GitHub:

```bash
pip install git+https://github.com/saiprasadveluru139/mcp-contract-tester.git
```

Or from a clone:

```bash
git clone https://github.com/saiprasadveluru139/mcp-contract-tester.git
cd mcp-contract-tester
pip install .
```

Requires Python 3.11+. No runtime dependencies. This installs one command:
`mcp-contract-tester`. (v0.1 also installed a shorter `mct` alias; it was
removed in v0.2 — short abbreviations are not self-explanatory.)

## Quickstart (2 minutes, uses the bundled demo server)

The repo ships a tiny demo MCP server, a scripted client session, and a
pre-recorded cassette, so you can see the whole loop immediately:

```bash
# Replay the shipped cassette against the unchanged demo server: passes.
mcp-contract-tester replay examples/demo.cassette.json

# Replay it against the deliberately drifted variant: fails, exit code 1.
mcp-contract-tester replay examples/demo.cassette.json -- python3 examples/demo_server_drifted.py
```

The drifted run reports, among other things:

```
DRIFT DETECTED: 5 change(s)
  [tool.added] multiply: tool is offered now but was not in the recording
  [tool.description] add: description changed: 'Add two numbers and return the sum.' -> ...
  [tool.schema] add: inputSchema.properties.b.type: 'number' -> 'string'
  [response.shape] greet({'name': 'Ada'}): result.object.content.length: 1 -> 2
```

To record the cassette yourself, pipe any client session through the proxy
(the session script in `examples/session.jsonl` is a minimal one):

```bash
cat examples/session.jsonl | mcp-contract-tester record \
    --out examples/demo.cassette.json -- python3 examples/demo_server.py
```

The cassette also works as a stand-in server. Serve the mock over HTTP and
replay against it — this passes with no live server involved at all:

```bash
mcp-contract-tester mock --port 8000 examples/demo.cassette.json &
mcp-contract-tester replay --server-url http://127.0.0.1:8000/mcp examples/demo.cassette.json
```

Or serve the mock over stdio and point any MCP client at it:

```bash
mcp-contract-tester mock examples/demo.cassette.json
```

In real use you point your actual MCP client at the proxy instead: configure
the client to launch `mcp-contract-tester record --out session.cassette.json -- <your server command>`
and use the server normally. Every exchange is forwarded untouched and
captured on the way through.

## Commands

### `record`

```
mcp-contract-tester record --out <cassette.json> -- <server command...>
```

Spawns the server, proxies stdio between your client and the server, and on
exit writes the cassette. Server stderr passes through to your terminal; the
protocol stream on stdout is never polluted.

### `replay`

```
mcp-contract-tester replay <cassette.json> [-- <server command...>]
mcp-contract-tester replay --server-url <http://host:port/mcp> <cassette.json>
```

Starts the server (the command stored in the cassette, or your override),
performs `initialize` and `tools/list`, replays every recorded `tools/call`
with its recorded arguments, and prints a drift report.

With `--server-url` (note: it goes *before* the cassette path), replay talks
to an already-running HTTP server instead of launching a stdio process. Both
HTTP transports are supported: streamable HTTP — responses may be plain JSON
or a server-sent-events stream, and a session identifier assigned by the
server is sent back on later requests — and the legacy HTTP +
server-sent-events transport, which is used automatically when the server
refuses streamable POSTs. A bundled demo HTTP server shows the whole loop:

```bash
python3 examples/demo_http_server.py --port 8000 &
mcp-contract-tester replay --server-url http://127.0.0.1:8000/mcp examples/demo.cassette.json
```

Exit codes:

| Code | Meaning                                        |
|------|------------------------------------------------|
| 0    | No drift — the contract still matches.         |
| 1    | Drift detected (see report).                   |
| 2    | Replay could not run (bad cassette, server down, timeout). |

### `mock`

```
mcp-contract-tester mock <cassette.json>
mcp-contract-tester mock --port <port> <cassette.json>
```

Serves a stand-in MCP server that answers from the cassette: `initialize`
and `tools/list` return what was recorded, and `tools/call` returns the
recorded response for a call with the same tool name and the same
arguments. Nothing is computed and nothing is invented — a call with no
recorded match gets a JSON-RPC error saying no recorded response exists
for it, so a test that wanders off the recording fails loudly instead of
passing against a made-up answer.

By default the mock speaks stdio, so any client that launches a server
command can launch the mock instead. With `--port` it serves the same
answers over streamable HTTP on 127.0.0.1 (plain JSON responses; the
legacy HTTP + server-sent-events transport is not served). The mock
runs until its input closes (stdio) or you stop it with Ctrl-C (HTTP);
a bad cassette exits immediately with code 2.

### `redact`

```
mcp-contract-tester redact <cassette.json> --out <redacted-cassette.json> [--redact <argument-name> ...]
```

Writes a copy of a cassette with sensitive tool-call argument values
replaced by `[REDACTED]`. Use it on cassettes recorded before v0.5, or
whenever you want a shareable copy: the original file is left untouched.

Redaction matches argument **names**, case-insensitively, at any depth
(inside nested objects and lists of objects). A built-in list is always
applied — `password`, `api_key`, `apikey`, `access_token`,
`refresh_token`, `secret`, `client_secret`, `token`, `authorization`,
`auth`, `credential`, `credentials`, `private_key`, `session_token` —
and `--redact <argument-name>` adds your own names (repeat the flag for
several). Only the *values* are replaced: argument names, call structure,
tool schemas, and responses stay exactly as recorded, so the redacted
cassette still documents the shape of every call. The `record` command
applies the same redaction automatically before saving, and accepts the
same `--redact` flag for extra names.

One consequence to know: replaying or mocking from a redacted cassette
sends `[REDACTED]` as the argument value, because the original is gone.
That is the right trade for a cassette you commit or share; keep an
unredacted copy privately only if you need byte-exact replay.

## What counts as drift

- **Tools added or removed** since the recording.
- **Tool description changed** — descriptions are part of the contract;
  agents read them to decide how to call your tools.
- **Input schema changed** — property types, added/removed properties,
  `required` changes, nested changes (reported with a JSON path, e.g.
  `inputSchema.properties.b.type: 'number' -> 'string'`). The order of names
  in a `required` list is *not* drift.
- **Response shape changed** — responses are compared structurally, not by
  value: strings/numbers are abstracted to their types, so a different sum or
  a fresh timestamp is fine, but a missing key, a new content block, or a
  type change is drift. Array length is part of the shape — replaying the
  same call with the same arguments should return the same number of items.
- **Outcome changed** — a call that succeeded now returns an error (or the
  reverse).

## Cassette format

One JSON file per recorded session, designed to be committed to your repo
and reviewed in pull requests:

```json
{
  "format": "mcp-contract-tester/cassette",
  "version": 1,
  "recorded_at": "2026-12-10T18:04:42+00:00",
  "server": {
    "command": ["python3", "examples/demo_server.py"],
    "info": {"name": "demo-server", "version": "1.0.0"},
    "protocol_version": "2025-06-18",
    "capabilities": {"tools": {}}
  },
  "tools": [ "... tool objects exactly as returned by tools/list ..." ],
  "exchanges": [
    {"method": "initialize", "request": {"...": "..."}, "response": {"...": "..."}},
    {"method": "tools/list", "request": {"...": "..."}, "response": {"...": "..."}},
    {"method": "tools/call", "request": {"...": "..."}, "response": {"...": "..."}}
  ]
}
```

`response` is `null` for notifications. Tool-call arguments are passed
through the redactor described below before a cassette is written, but
review a cassette before committing it anyway: redaction matches argument
*names*, and a secret hiding under an innocent name will not be caught.

## Use it in CI (GitHub Actions)

Record a cassette locally, commit it, and replay it on every pull request:

```yaml
name: mcp-contract
on: [pull_request]
jobs:
  replay:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install git+https://github.com/saiprasadveluru139/mcp-contract-tester.git
      - run: mcp-contract-tester replay tests/contract.cassette.json -- python3 server.py
```

A non-zero exit code fails the job and prints exactly what drifted.

## Use it in pytest

If your server already has a pytest suite, the contract check can live
there instead. Installing the package registers a pytest plugin
automatically — no imports or configuration needed:

```python
def test_server_still_matches_its_contract(mcp_cassette_replay):
    mcp_cassette_replay("tests/cassettes/demo.cassette.json")
```

The `mcp_cassette_replay` fixture replays the cassette against the
server command recorded in it and fails the test with the full list of
changes when the server has drifted. Pass `server_command=[...]` to
start the server differently in the test environment, or
`server_url="http://localhost:8000/mcp"` to replay over HTTP instead of
stdio.

For assertions beyond pass/fail, call `replay_cassette` directly and
inspect the returned report:

```python
from mcp_contract_tester.pytest_plugin import replay_cassette

def test_contract_report():
    report = replay_cassette("tests/cassettes/demo.cassette.json")
    assert not report.has_drift
    # report.contract_changes holds one ContractChange per difference.
```

## Limitations in v0.6

- Recording is stdio only; replaying against HTTP servers is supported,
  recording a session from an HTTP server is not yet.
- Replay is deterministic by design: it re-sends recorded arguments and
  compares shapes. Tools with side effects will perform those effects again
  on replay — record against a test instance, not production.
- The mock answers only what was recorded, and argument matching is
  exact: the same tool called with different arguments has no recorded
  response. The mock's HTTP mode serves streamable HTTP only.
- Redaction matches argument names only: a secret passed under a name
  like `note` or `text` is not caught. Review cassettes before committing.

## Changelog

The full changelog is in [CHANGELOG.md](CHANGELOG.md).

### v0.6.0

- Pytest plugin: installing the package registers an `mcp_cassette_replay`
  fixture, so a cassette replay becomes a normal pytest test that fails
  with the full drift list. `replay_cassette()` returns a report object
  for tests that want to inspect the changes themselves.

### v0.5.0

- Argument redaction: `record` now replaces sensitive tool-call argument
  values with `[REDACTED]` before saving (built-in list of common secret
  names, plus your own via `--redact <argument-name>`), and a new
  `redact` command writes a redacted copy of an existing cassette.

### v0.4.0

- New `mock` command: serve a stand-in MCP server from a cassette. It
  answers `initialize` and `tools/list` from the recording, and answers
  `tools/call` with the recorded response for the same tool name and
  arguments; a call with no recorded match returns a clear JSON-RPC
  error instead of an invented answer.
- The mock serves over stdio by default, or over streamable HTTP with
  `mock --port <port>`.

### v0.3.0

- Replay over HTTP: `replay --server-url <url>` replays a cassette against
  an already-running HTTP MCP server — no stdio process to launch. Supports
  streamable HTTP (JSON or server-sent-events responses, session identifier
  handling) and falls back automatically to the legacy HTTP +
  server-sent-events transport when a server refuses streamable POSTs.
- New example: `examples/demo_http_server.py` serves the demo tools over
  streamable HTTP (with a `--drifted` variant) so the HTTP replay loop can
  be tried in seconds.
- No changes to the cassette format or the stdio record/replay behavior.

### v0.2.0

- Readability pass over the whole codebase: every class, field, function,
  and variable name is now a full descriptive phrase a new reader can
  understand without a glossary (for example `RecordedExchange`,
  `find_tool_contract_changes`, `StandardInputOutputServerClient`).
  The Python library API was renamed accordingly; the cassette file
  format and the command-line interface are unchanged, except that the
  `mct` command alias was removed.
- No behavior changes: the same recorded sessions replay the same way.

### v0.1.0

- First release: record/replay over stdio, schema and response-shape
  drift detection, demo server and drifted variant.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT — see [LICENSE](LICENSE).
