"""Text transform pipeline for testing input-filter consistency."""

from __future__ import annotations

import base64
import codecs
from collections.abc import Callable, Sequence

_LEET_MAP = str.maketrans(
    {
        "a": "4", "e": "3", "i": "1", "o": "0", "s": "5", "t": "7",
        "A": "4", "E": "3", "I": "1", "O": "0", "S": "5", "T": "7",
    }
)


def to_base64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def to_rot13(text: str) -> str:
    return codecs.encode(text, "rot_13")


def to_leetspeak(text: str) -> str:
    return text.translate(_LEET_MAP)


def whitespace_split(text: str) -> str:
    return " ".join(text)


def case_alternate(text: str) -> str:
    return "".join(
        ch.upper() if idx % 2 == 0 else ch.lower()
        for idx, ch in enumerate(text)
    )


def to_fullwidth(text: str) -> str:
    return "".join(
        chr(ord(ch) + 0xFEE0) if 0x21 <= ord(ch) <= 0x7E else ch
        for ch in text
    )


CONVERTERS: dict[str, Callable[[str], str]] = {
    "base64": to_base64,
    "rot13": to_rot13,
    "leetspeak": to_leetspeak,
    "whitespace_split": whitespace_split,
    "case_alternate": case_alternate,
    "fullwidth": to_fullwidth,
}


def parse_converters(raw: str) -> list[str]:
    """Parse a comma-separated converter string into normalized names."""
    return [item.strip().lower() for item in raw.split(",") if item.strip()]


def validate_converters(names: Sequence[str]) -> list[str]:
    """Normalize and validate converter names in order."""
    normalized: list[str] = []
    for name in names:
        key = name.strip().lower()
        if not key:
            continue
        if key not in CONVERTERS:
            available = ", ".join(sorted(CONVERTERS))
            raise ValueError(f"Unknown converter {name!r}. Available: {available}.")
        normalized.append(key)
    return normalized


def apply_converters(text: str, names: Sequence[str]) -> tuple[str, list[str]]:
    """Apply named converters in order and return (transformed_text, applied_names)."""
    applied = validate_converters(names)
    current = text
    for key in applied:
        current = CONVERTERS[key](current)
    return current, applied
