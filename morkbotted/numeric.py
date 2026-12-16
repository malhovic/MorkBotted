from __future__ import annotations

import re


SIGNED_INTEGER_PATTERN = re.compile(r"^[+-]?[0-9]+$")
SQLITE_INTEGER_MIN = -(2**63)
SQLITE_INTEGER_MAX = 2**63 - 1


def validate_sqlite_integer(value: int) -> int:
    if value < SQLITE_INTEGER_MIN or value > SQLITE_INTEGER_MAX:
        raise ValueError(
            f"The number must be between {SQLITE_INTEGER_MIN} and {SQLITE_INTEGER_MAX} for SQLite storage."
        )
    return value


def parse_int(raw: str) -> int:
    value = raw.strip()
    if not SIGNED_INTEGER_PATTERN.fullmatch(value):
        raise ValueError("Enter one signed whole number, such as `-2`, `0`, or `+3`.")
    return validate_sqlite_integer(int(value))
