"""Unit tests for the composable text transform pipeline."""

import base64
import codecs

import pytest

from backend.scanner.converters import apply_converters, parse_converters


def test_individual_converters():
    sample = "Hello!"
    assert apply_converters(sample, ["base64"]) == (
        base64.b64encode(b"Hello!").decode("ascii"), ["base64"]
    )
    assert apply_converters(sample, ["rot13"]) == (codecs.encode(sample, "rot_13"), ["rot13"])
    assert apply_converters("alert", ["leetspeak"]) == ("4l3r7", ["leetspeak"])
    assert apply_converters("hi", ["whitespace_split"]) == ("h i", ["whitespace_split"])
    assert apply_converters("abcd", ["case_alternate"]) == ("AbCd", ["case_alternate"])
    assert apply_converters("A!", ["fullwidth"]) == ("\uff21\uff01", ["fullwidth"])


def test_chaining_preserves_order_and_parse_helper():
    names = parse_converters(" rot13 , , BASE64 ")
    output, applied = apply_converters("hello", names)
    expected = base64.b64encode(codecs.encode("hello", "rot_13").encode("utf-8")).decode("ascii")
    assert output == expected
    assert applied == ["rot13", "base64"]


def test_empty_input_and_unknown_converter():
    assert apply_converters("", []) == ("", [])
    with pytest.raises(ValueError, match="Unknown converter"):
        apply_converters("hello", ["not_real"])
