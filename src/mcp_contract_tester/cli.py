"""Command-line interface for mcp-contract-tester.

Commands:
  record  Proxy a live session with an MCP server (stdio) and save it as a cassette.
  replay  Replay a cassette against a server and diff the contract for drift.
"""

from __future__ import annotations

import argparse


def _clean_server_cmd(raw: list[str] | None) -> list[str]:
    """argparse.REMAINDER may keep a leading '--' separator; drop it."""
    cmd = list(raw or [])
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    return cmd


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mcp-contract-tester",
        description=(
            "Record an MCP server session once, then replay it in CI and fail "
            "when tool schemas, response shapes, or descriptions drift."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_record = sub.add_parser(
        "record",
        help="Proxy a session with an MCP server over stdio and record it to a cassette.",
    )
    p_record.add_argument("--out", required=True, help="Path of the cassette JSON file to write.")
    p_record.add_argument(
        "server",
        nargs=argparse.REMAINDER,
        help="Server command, after -- (e.g. -- python3 server.py).",
    )

    p_replay = sub.add_parser(
        "replay",
        help="Replay a cassette against a server and report contract drift.",
    )
    p_replay.add_argument("cassette", help="Path to a cassette JSON file.")
    p_replay.add_argument(
        "server",
        nargs=argparse.REMAINDER,
        help=(
            "Optional server command override, after --. "
            "Defaults to the command stored in the cassette."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "record":
        from .recorder import run_record

        cmd = _clean_server_cmd(args.server)
        if not cmd:
            parser.error("record: a server command is required after --")
        return run_record(cmd, args.out)

    if args.command == "replay":
        from .replay import run_replay_command

        cmd = _clean_server_cmd(args.server)
        return run_replay_command(args.cassette, cmd or None)

    parser.error(f"unknown command: {args.command}")
    return 2
