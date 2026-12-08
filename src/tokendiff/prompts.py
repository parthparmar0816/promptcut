"""Mechanical prompt variants: deterministic text transforms, never an LLM rewrite."""

import re


def _collapse_whitespace(template: str) -> str:
    """Strip trailing spaces and collapse blank-line runs; a no-op on CRLF prompts, by design."""
    # ponytail: "\r" not in [ \t] so CRLF prompts are unchanged; normalise line endings if needed
    template = re.sub(r"[ \t]+$", "", template, flags=re.MULTILINE)
    return re.sub(r"\n{3,}", "\n\n", template)


def _drop_examples(template: str) -> str:
    """Drop paragraphs opening with "example"; a no-op on CRLF and non-English prompts."""
    # ponytail: literal "example" only, so उदाहरण/ઉદાહરણ prompts lose this saving; add Indic markers
    paragraphs = re.split(r"\n[ \t]*\n", template)
    kept = [p for p in paragraphs if not p.lstrip().lower().startswith("example")]
    return "\n\n".join(kept)


def variants(template: str, extra: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Build the prompt variants to try for a template.

    The transforms are deliberately mechanical so a human can see exactly what changed and no
    client prompt is sent through another model to be rewritten.

    Args:
        template: The prompt exactly as the client wrote it.
        extra: Client-supplied variants as a mapping of variant id to prompt text.

    Returns:
        ``(variant_id, prompt)`` pairs: ``identity`` (the unmodified template) always first,
        then ``collapse_whitespace`` and ``drop_examples``, then the ``extra`` variants. A
        variant whose text equals an earlier one is dropped, so a no-op transform vanishes
        instead of costing a duplicate replay.

    Raises:
        ValueError: If an ``extra`` key reuses a built-in variant id.
    """
    built = [
        ("identity", template),
        ("collapse_whitespace", _collapse_whitespace(template)),
        ("drop_examples", _drop_examples(template)),
    ]
    clashes = sorted({vid for vid, _ in built} & set(extra or {}))
    if clashes:
        raise ValueError(f"extra variant ids collide with built-in ids: {clashes}")
    seen: set[str] = set()
    unique = []
    for variant_id, text in built + list((extra or {}).items()):
        if text not in seen:
            seen.add(text)
            unique.append((variant_id, text))
    return unique
