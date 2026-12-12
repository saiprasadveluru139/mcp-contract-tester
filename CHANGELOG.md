# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-12

### Changed

- Stability declaration, no behaviour change from 0.6.0. The stable
  1.x surface is: cassette format version 1, the `record` / `replay` /
  `mock` / `redact` commands and the `replay` exit codes (0 no drift,
  1 drift detected, 2 replay could not run), argument redaction with
  its built-in sensitive-name list and `--redact` additions, replay
  over stdio and HTTP (streamable HTTP with legacy HTTP +
  server-sent-events fallback), the mock server over stdio and HTTP,
  and the pytest plugin (`mcp_cassette_replay` fixture and the
  `replay_cassette()` helper). Development Status moved from Alpha to
  Beta.

## [0.6.0] - 2026-12-10

### Added

- Pytest plugin, registered automatically on install through the
  `pytest11` entry point. The `mcp_cassette_replay` fixture replays a
  cassette against the recorded (or an overridden) server command — or
  over HTTP with `server_url` — and fails the test with the full list
  of contract changes when the server has drifted; an unreadable
  cassette or an unreachable server fails the test with the underlying
  error instead of a stack trace.
- `replay_cassette()` and the `CassetteReplayReport` it returns, for
  tests that want to inspect the changes themselves
  (`report.has_drift`, `report.contract_changes`,
  `report.assert_no_drift()`).

### Changed

- The `replay` command's comparison core was extracted into a shared
  function used by both the CLI and the plugin, so the two can never
  disagree about what counts as drift.

## [0.5.0] - 2026-12-10

### Added

- Argument redaction, so a cassette is safe to commit even when a tool
  call carried a secret. `record` now replaces sensitive tool-call
  argument values with `[REDACTED]` before saving: a built-in list of
  common sensitive names (`password`, `api_key`, `access_token`,
  `secret`, `token`, and similar) is always applied, matched
  case-insensitively at any depth inside nested objects and lists, and
  `record --redact <argument-name>` adds project-specific names.
- New `redact` command: write a redacted copy of an existing cassette
  (`redact <cassette> --out <file> [--redact <name> ...]`); the original
  file is left untouched.

### Notes

- Redaction matches argument names only — a secret under an innocent
  name is not caught, so review cassettes before committing. Replaying
  or mocking from a redacted cassette sends `[REDACTED]` as the value,
  because the original value is gone.

## [0.4.0] - 2026-12-10

### Added

- New `mock` command: serve a stand-in MCP server from a cassette. It
  answers `initialize` and `tools/list` from the recording, and answers
  `tools/call` with the recorded response for the same tool name and
  arguments. A call with no recorded match returns a clear JSON-RPC
  error instead of an invented answer.
- The mock serves over stdio by default, or over streamable HTTP with
  `mock --port <port>`, so clients and CI can run against the recording
  with no live server, no keys, and no cost.

## [0.3.0] - 2026-12-10

### Added

- Replay over HTTP: `replay --server-url <url>` replays a cassette
  against an already-running HTTP MCP server — no stdio process to
  launch. Supports streamable HTTP (JSON or server-sent-events
  responses, session identifier handling) and falls back automatically
  to the legacy HTTP + server-sent-events transport when a server
  refuses streamable POSTs.
- New example: `examples/demo_http_server.py` serves the demo tools over
  streamable HTTP (with a `--drifted` variant) so the HTTP replay loop
  can be tried in seconds.

### Changed

- No changes to the cassette format or the stdio record/replay behavior.

## [0.2.0] - 2026-12-10

### Changed

- Readability pass over the whole codebase: every class, field,
  function, and variable name is now a full descriptive phrase a new
  reader can understand without a glossary (for example
  `RecordedExchange`, `find_tool_contract_changes`,
  `StandardInputOutputServerClient`). The Python library API was
  renamed accordingly; the cassette file format is unchanged.

### Removed

- The `mct` command alias installed by v0.1. Short abbreviations are
  not self-explanatory; the command is `mcp-contract-tester`.

## [0.1.0] - 2026-12-10

### Added

- First release: `record` and `replay` over stdio. Record a session
  with an MCP server once through a stdio proxy; replay it in CI and
  fail (exit code 1) when a tool is added or removed, a description
  changes, an input schema changes, or a response changes shape or
  outcome.
- Demo MCP server, a deliberately drifted variant, a scripted client
  session, and a pre-recorded sample cassette, so the whole loop can be
  tried in minutes.
- GitHub Actions workflow running the test suite.

### Fixed

- Response shapes include array length, so a response that gains or
  loses an item (for example an added content block) registers as
  drift.
