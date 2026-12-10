"""Command-line interface for mcp-contract-tester.

Commands:
  record  Proxy a live session with an MCP server (stdio) and save it as a cassette.
  replay  Replay a cassette against a server and compare the contract for drift.
  mock    Serve a stand-in MCP server that answers from a cassette.
  redact  Write a copy of a cassette with sensitive argument values replaced.
"""

from __future__ import annotations

import argparse


def server_command_without_separator(raw_server_command: list[str] | None) -> list[str]:
    """argparse.REMAINDER may keep a leading '--' separator; drop it."""
    server_command = list(raw_server_command or [])
    if server_command and server_command[0] == "--":
        server_command = server_command[1:]
    return server_command


def build_argument_parser() -> argparse.ArgumentParser:
    argument_parser = argparse.ArgumentParser(
        prog="mcp-contract-tester",
        description=(
            "Record an MCP server session once, then replay it in CI and fail "
            "when tool schemas, response shapes, or descriptions drift."
        ),
    )
    subcommand_parsers = argument_parser.add_subparsers(dest="command", required=True)

    record_subcommand_parser = subcommand_parsers.add_parser(
        "record",
        help="Proxy a session with an MCP server over stdio and record it to a cassette.",
    )
    record_subcommand_parser.add_argument(
        "--out", required=True, help="Path of the cassette JSON file to write."
    )
    record_subcommand_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="ARGUMENT_NAME",
        help=(
            "Also redact this argument name when saving the cassette. "
            "Repeatable. A built-in list of common sensitive names "
            "(password, api_key, access_token, secret, and similar) is "
            "always redacted in recorded tool-call arguments."
        ),
    )
    record_subcommand_parser.add_argument(
        "server",
        nargs=argparse.REMAINDER,
        help="Server command, after -- (e.g. -- python3 server.py).",
    )

    replay_subcommand_parser = subcommand_parsers.add_parser(
        "replay",
        help="Replay a cassette against a server and report contract drift.",
    )
    replay_subcommand_parser.add_argument("cassette", help="Path to a cassette JSON file.")
    replay_subcommand_parser.add_argument(
        "--server-url",
        default=None,
        help=(
            "Replay against an HTTP server at this URL instead of launching "
            "a stdio server command (streamable HTTP, with fallback to the "
            "legacy HTTP + server-sent-events transport)."
        ),
    )
    replay_subcommand_parser.add_argument(
        "server",
        nargs=argparse.REMAINDER,
        help=(
            "Optional server command override, after --. "
            "Defaults to the command stored in the cassette."
        ),
    )

    mock_subcommand_parser = subcommand_parsers.add_parser(
        "mock",
        help=(
            "Serve a stand-in MCP server that answers initialize, tools/list, "
            "and tools/call from a cassette — no live server needed."
        ),
    )
    mock_subcommand_parser.add_argument("cassette", help="Path to a cassette JSON file.")
    mock_subcommand_parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=(
            "Serve the mock over streamable HTTP on this port "
            "(127.0.0.1) instead of over stdio."
        ),
    )

    redact_subcommand_parser = subcommand_parsers.add_parser(
        "redact",
        help=(
            "Write a copy of a cassette with sensitive tool-call argument "
            "values replaced by [REDACTED], so the cassette is safe to commit."
        ),
    )
    redact_subcommand_parser.add_argument("cassette", help="Path to a cassette JSON file.")
    redact_subcommand_parser.add_argument(
        "--out",
        required=True,
        help="Path of the redacted cassette JSON file to write.",
    )
    redact_subcommand_parser.add_argument(
        "--redact",
        action="append",
        default=[],
        metavar="ARGUMENT_NAME",
        help=(
            "Also redact this argument name. Repeatable. A built-in list "
            "of common sensitive names is always applied."
        ),
    )
    return argument_parser


def main(argument_list: list[str] | None = None) -> int:
    argument_parser = build_argument_parser()
    parsed_arguments = argument_parser.parse_args(argument_list)

    if parsed_arguments.command == "record":
        from .recorder import run_record_command

        server_command = server_command_without_separator(parsed_arguments.server)
        if not server_command:
            argument_parser.error("record: a server command is required after --")
        return run_record_command(
            server_command,
            parsed_arguments.out,
            additional_sensitive_argument_names=parsed_arguments.redact,
        )

    if parsed_arguments.command == "replay":
        from .replay import run_replay_command

        server_command = server_command_without_separator(parsed_arguments.server)
        if parsed_arguments.server_url and server_command:
            argument_parser.error(
                "replay: pass either --server-url or a server command after --, not both"
            )
        return run_replay_command(
            parsed_arguments.cassette,
            server_command or None,
            server_url=parsed_arguments.server_url,
        )

    if parsed_arguments.command == "redact":
        from .redaction import run_redact_command

        return run_redact_command(
            parsed_arguments.cassette,
            parsed_arguments.out,
            additional_sensitive_argument_names=parsed_arguments.redact,
        )

    if parsed_arguments.command == "mock":
        from .mock_server import run_mock_command

        return run_mock_command(
            parsed_arguments.cassette, port_number=parsed_arguments.port
        )

    argument_parser.error(f"unknown command: {parsed_arguments.command}")
    return 2
