"""Tests for mechanical prompt variants: identity first, deterministic text transforms only."""

from tokendiff.prompts import variants


def _text(variant_id: str, template: str, extra: dict[str, str] | None = None) -> str:
    return dict(variants(template, extra))[variant_id]


def test_variants_always_include_identity_first() -> None:
    assert variants("hello")[0] == ("identity", "hello")


def test_variant_ids_are_in_documented_order() -> None:
    ids = [vid for vid, _ in variants("hello", {"mine": "x"})]
    assert ids == ["identity", "collapse_whitespace", "drop_examples", "mine"]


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


def test_client_supplied_variants_are_included_after_builtins() -> None:
    result = variants("hello", {"terse": "hi"})
    assert result[-1] == ("terse", "hi")
    assert len(result) == 4
