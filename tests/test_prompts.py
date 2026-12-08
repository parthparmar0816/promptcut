"""Tests for mechanical prompt variants: identity first, deterministic text transforms only."""

import pytest

from tokendiff.prompts import variants


def _text(variant_id: str, template: str, extra: dict[str, str] | None = None) -> str:
    return dict(variants(template, extra))[variant_id]


def test_variants_always_include_identity_first() -> None:
    assert variants("hello")[0] == ("identity", "hello")


def test_variant_ids_are_in_documented_order() -> None:
    template = "a  \n\n\n\nExample: x\n\nb"
    ids = [vid for vid, _ in variants(template, {"mine": "x"})]
    assert ids == ["identity", "collapse_whitespace", "drop_examples", "mine"]


def test_tight_prompt_yields_only_identity() -> None:
    template = "Extract the invoice total and vendor name. Return JSON."
    assert variants(template) == [("identity", template)]


def test_no_op_transforms_are_dropped_but_distinct_ones_survive() -> None:
    template = "Do it.\n\nExample: x"
    assert [vid for vid, _ in variants(template)] == ["identity", "drop_examples"]


def test_variant_text_is_never_repeated_and_first_occurrence_wins() -> None:
    result = variants("hello", {"dup_of_identity": "hello", "a": "x", "b": "x"})
    assert result == [("identity", "hello"), ("a", "x")]


def test_collapse_whitespace_variant_removes_blank_run() -> None:
    assert _text("collapse_whitespace", "a\n\n\n\n\nb") == "a\n\nb"


def test_collapse_whitespace_strips_trailing_spaces() -> None:
    assert _text("collapse_whitespace", "a   \nb\t\n") == "a\nb\n"


def test_collapse_whitespace_treats_space_only_lines_as_blank() -> None:
    assert _text("collapse_whitespace", "a\n  \n \t \n\nb") == "a\n\nb"


def test_collapse_whitespace_preserves_non_ascii() -> None:
    prompt = "નમસ્તે   \n\n\n\nनमस्ते दुनिया \n"
    assert _text("collapse_whitespace", prompt) == "નમસ્તે\n\nनमस्ते दुनिया \n"


def test_drop_examples_variant_removes_example_paragraph() -> None:
    template = "Extract the total.\n\nExample: input 1 -> 1\nmore example\n\nReturn JSON."
    assert _text("drop_examples", template) == "Extract the total.\n\nReturn JSON."


def test_drop_examples_is_case_insensitive_and_keeps_mid_paragraph_mentions() -> None:
    template = "EXAMPLES:\nx\n\nSee the example below.\n\nexample 2\ny"
    assert _text("drop_examples", template) == "See the example below."


def test_drop_examples_keeps_non_ascii_paragraphs() -> None:
    template = "નમસ્તે\n\nExample: नमस्ते\n\nदुनिया"
    assert _text("drop_examples", template) == "નમસ્તે\n\nदुनिया"


def test_client_supplied_variant_with_distinct_text_is_kept() -> None:
    result = variants("hello", {"terse": "hi"})
    assert result == [("identity", "hello"), ("terse", "hi")]


@pytest.mark.parametrize("builtin_id", ["identity", "collapse_whitespace", "drop_examples"])
def test_extra_key_colliding_with_a_builtin_id_raises(builtin_id: str) -> None:
    with pytest.raises(ValueError, match=builtin_id):
        variants("hello", {builtin_id: "something else"})
