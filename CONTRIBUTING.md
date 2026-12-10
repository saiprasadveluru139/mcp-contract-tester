# Contributing to mcp-contract-tester

Thank you for helping improve this tool. Contributions of every size
are welcome: bug reports, feature ideas, documentation fixes, and code.

## Setting up a development environment

You need Python 3.11 or newer. There are no runtime dependencies — the
tool uses only the Python standard library, and contributions must
keep it that way.

```bash
git clone https://github.com/saiprasadveluru139/mcp-contract-tester.git
cd mcp-contract-tester
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Running the tests

```bash
pytest
```

The suite covers the cassette model, the drift differ, the HTTP
transports, the mock server, and end-to-end record/replay runs against
the demo servers in `examples/`. Every change must keep the whole
suite green, and new behavior needs new tests.

To try the tool end to end by hand, use the bundled demo:

```bash
mcp-contract-tester replay examples/demo.cassette.json
mcp-contract-tester mock examples/demo.cassette.json
```

## Coding conventions

- **Full descriptive names.** Every class, field, function, and
  variable name is a complete descriptive phrase a new reader can
  understand without a glossary — `find_recorded_tool_call_response`,
  not `find_resp`. No cryptic abbreviations, no single-letter names in
  public code. This is a hard rule for this project, not a preference.
- **Standard library only.** If a feature seems to need a third-party
  package, open an issue to discuss it first.
- **The cassette format is a public contract.** Cassettes are committed
  to users' repositories and reviewed in pull requests. Do not change
  the format casually; a format change needs a version bump of the
  format and a changelog entry.
- **Small, focused commits** with clear messages, in the style of the
  existing history (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`).
- **Update the docs with the behavior.** User-visible changes belong
  in the README and in `CHANGELOG.md` (under an "Unreleased" heading
  until the next release).

## Reporting issues

Use the GitHub issue templates:

- **Bug report** — for something that behaves incorrectly. Include the
  command you ran, what you expected, what happened instead, and, if
  you can, a cassette or a demo-server session that reproduces it.
- **Feature request** — for something the tool should do. Describe the
  problem you are trying to solve first; the proposed feature second.

## Submitting a pull request

1. Fork the repository and create a branch for your change.
2. Make the change, with tests, following the conventions above.
3. Run `pytest` and confirm the whole suite passes.
4. Open the pull request with a short description of the problem and
   how your change solves it. Link any related issue.

Small pull requests that do one thing are easier to review and more
likely to be merged quickly.
