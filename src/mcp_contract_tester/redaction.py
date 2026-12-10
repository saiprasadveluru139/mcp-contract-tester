"""Redaction of sensitive argument values before a cassette is shared.

A recorded session can contain secrets: a tool call may carry a password,
an API key, or an access token in its arguments, and cassettes are meant
to be committed to a repository and reviewed in pull requests. This module
replaces the *values* of arguments whose names are known to be sensitive
with a fixed placeholder, leaving the argument names, the structure, and
every non-sensitive value untouched — so the cassette still shows the
shape of each call, but not the secret itself.

Matching is by argument name only, case-insensitively, at any depth:
nested objects and lists of objects are walked. Redaction is one-way;
the original values are not stored anywhere.
"""

from __future__ import annotations

from typing import Any

from .cassette import Cassette, CassetteFileError

REDACTED_VALUE_PLACEHOLDER = "[REDACTED]"

DEFAULT_SENSITIVE_ARGUMENT_NAMES = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "auth",
        "authorization",
        "client_secret",
        "credential",
        "credentials",
        "password",
        "private_key",
        "refresh_token",
        "secret",
        "session_token",
        "token",
    }
)


def build_sensitive_argument_name_set(
    additional_argument_names: list[str] | tuple[str, ...] | None = None,
) -> set[str]:
    """The default sensitive names plus any caller-supplied extra names."""
    sensitive_argument_names = {name.lower() for name in DEFAULT_SENSITIVE_ARGUMENT_NAMES}
    for additional_name in additional_argument_names or []:
        cleaned_name = additional_name.strip().lower()
        if cleaned_name:
            sensitive_argument_names.add(cleaned_name)
    return sensitive_argument_names


def redact_sensitive_values_in_json_value(
    json_value: Any, sensitive_argument_names: set[str]
) -> tuple[Any, int]:
    """Return a redacted copy of a JSON value and how many values changed.

    A dictionary entry whose key names a sensitive argument has its whole
    value replaced with the placeholder (even if the value is itself an
    object). Every other object and list is walked recursively.
    """
    if isinstance(json_value, dict):
        redacted_dictionary: dict[str, Any] = {}
        number_of_values_redacted = 0
        for key, nested_value in json_value.items():
            if str(key).lower() in sensitive_argument_names:
                redacted_dictionary[key] = REDACTED_VALUE_PLACEHOLDER
                number_of_values_redacted += 1
            else:
                redacted_nested_value, nested_redaction_count = (
                    redact_sensitive_values_in_json_value(
                        nested_value, sensitive_argument_names
                    )
                )
                redacted_dictionary[key] = redacted_nested_value
                number_of_values_redacted += nested_redaction_count
        return redacted_dictionary, number_of_values_redacted
    if isinstance(json_value, list):
        redacted_list: list[Any] = []
        total_redacted_in_list = 0
        for list_item in json_value:
            redacted_item, item_redaction_count = redact_sensitive_values_in_json_value(
                list_item, sensitive_argument_names
            )
            redacted_list.append(redacted_item)
            total_redacted_in_list += item_redaction_count
        return redacted_list, total_redacted_in_list
    return json_value, 0


def redact_tool_call_arguments_in_cassette(
    cassette: Cassette,
    additional_sensitive_argument_names: list[str] | tuple[str, ...] | None = None,
) -> int:
    """Redact sensitive values in every recorded tools/call's arguments.

    Mutates the cassette in place and returns the total number of values
    replaced. Only the ``arguments`` object of ``tools/call`` requests is
    touched; tool names, schemas, and responses are left exactly as
    recorded.
    """
    sensitive_argument_names = build_sensitive_argument_name_set(
        additional_sensitive_argument_names
    )
    total_number_of_values_redacted = 0
    for recorded_exchange in cassette.exchanges:
        if recorded_exchange.method != "tools/call":
            continue
        request_parameters = recorded_exchange.request_message.get("params")
        if not isinstance(request_parameters, dict):
            continue
        recorded_arguments = request_parameters.get("arguments")
        if not isinstance(recorded_arguments, dict):
            continue
        redacted_arguments, redaction_count = redact_sensitive_values_in_json_value(
            recorded_arguments, sensitive_argument_names
        )
        if redaction_count:
            request_parameters["arguments"] = redacted_arguments
            total_number_of_values_redacted += redaction_count
    return total_number_of_values_redacted


def run_redact_command(
    input_cassette_path: str,
    output_cassette_path: str,
    additional_sensitive_argument_names: list[str] | None = None,
) -> int:
    """The ``redact`` command: write a redacted copy of an existing cassette."""
    import sys

    try:
        cassette = Cassette.load_from_file(input_cassette_path)
    except CassetteFileError as load_error:
        print(f"error: {load_error}", file=sys.stderr)
        return 2
    number_of_values_redacted = redact_tool_call_arguments_in_cassette(
        cassette, additional_sensitive_argument_names
    )
    cassette.save_to_file(output_cassette_path)
    print(
        f"redacted {number_of_values_redacted} sensitive argument value(s) "
        f"-> {output_cassette_path}",
        file=sys.stderr,
    )
    return 0
