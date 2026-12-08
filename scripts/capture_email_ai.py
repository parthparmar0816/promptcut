"""Capture promptcut traffic from email-ai's extraction call site, through a local Ollama model.

A dev tool for ONE subject, not shipped library code. It depends on a sibling checkout of
``email-ai`` and on ``langchain-ollama``, which email-ai lists only under its ``local`` extra.
Run it with email-ai's own interpreter so the real ``extract_record_helper`` and its
dependencies import, adding langchain-ollama on ``PYTHONPATH`` if the venv lacks it::

    PYTHONPATH=<dir holding langchain_ollama> <email-ai>/.venv/bin/python
    scripts/capture_email_ai.py <email-ai> tests/fixtures/email_ai_extraction_traffic.jsonl
    --call-def tests/fixtures/email_ai_extraction_call.json

It generates 150 deterministic document texts (English, Devanagari and Gujarati), drives the
real extraction call over each at temperature 0, and writes one JSON object per line:
``id``, ``text`` (the prompt input), ``output`` (``RecordDraft`` as JSON, only the keys the
model set) and ``errored``.
It also writes ``--call-def``: the call definition promptcut replays, with the real prompt.
``exclude_unset`` keeps the logged output shaped like the model's raw reply, which is what a
replay returns; dumping pydantic's filled-in defaults makes every replay look different.
Nothing here touches a hosted provider or spends money.
"""

import argparse
import asyncio
import importlib
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

LLM_NAME = "llama3.2:latest"
OLLAMA_URL = "http://localhost:11434"
DOCUMENT_COUNT = 150
SEED = 20261208
PLACEHOLDER = "{{text}}"
CATEGORIES = [
    SimpleNamespace(
        name="Invoice",
        description="A supplier's request for payment for goods or services supplied.",
        expected_fields=["invoice_number", "total"],
    ),
    SimpleNamespace(
        name="Receipt",
        description="Proof that a purchase was paid for at a shop.",
        expected_fields=["receipt_number", "total"],
    ),
    SimpleNamespace(
        name="Utility bill",
        description="A periodic bill for electricity, water, gas or telecoms.",
        expected_fields=["account_number", "amount_due"],
    ),
]
VENDORS = {
    "en": ["Acme Supplies Ltd", "Northwind Traders", "Bluebird Stationery", "Harbour Freight Co"],
    "hi": ["शर्मा ट्रेडर्स", "गुप्ता इलेक्ट्रॉनिक्स", "भारत स्टील कंपनी", "सुंदर किराना स्टोर"],
    "gu": ["પટેલ એન્ટરપ્રાઇઝ", "શાહ કાપડ ભંડાર", "ગુજરાત મસાલા હાઉસ", "દેસાઈ હાર્ડવેર"],
}
ITEMS = {
    "en": ["Copier paper A4", "Ink cartridge", "Steel bolts (box)", "Packing tape", "Desk lamp"],
    "hi": ["चावल (५ किलो)", "तेल का डिब्बा", "स्टील के बोल्ट", "सीमेंट की बोरी", "चाय पत्ती"],
    "gu": ["ચોખા (૫ કિલો)", "તેલનો ડબ્બો", "સ્ટીલના બોલ્ટ", "સિમેન્ટની થેલી", "ચા પત્તી"],
}
LABELS = {
    "en": ("Date", "Total", "Qty", "Bill to"),
    "hi": ("दिनांक", "कुल", "मात्रा", "ग्राहक"),
    "gu": ("તારીખ", "કુલ", "જથ્થો", "ગ્રાહક"),
}
KINDS = ("Invoice", "Receipt", "Electricity bill", "Delivery note")


def make_document(rng: random.Random, index: int) -> str:
    """Generate one varied document text.

    Args:
        rng: The seeded source of every choice, so the corpus is reproducible.
        index: Position in the corpus; seeds a unique reference number.

    Returns:
        A plain-text invoice, receipt, utility bill or delivery note. About one document in
        three is in Hindi or Gujarati.
    """
    lang = rng.choices(["en", "hi", "gu"], weights=[4, 1, 1])[0]
    kind = KINDS[index % len(KINDS)]
    vendor = rng.choice(VENDORS[lang])
    when = date(2026, 1, 1) + timedelta(days=rng.randrange(330))
    date_label, total_label, qty_label, bill_label = LABELS[lang]
    lines = [f"{kind} #{1000 + index}", vendor, f"{date_label}: {when.isoformat()}"]
    lines.append(f"{bill_label}: {rng.choice(VENDORS['en'])}")
    total = 0.0
    for name in rng.sample(ITEMS[lang], rng.randint(1, 4)):
        qty, price = rng.randint(1, 12), rng.randrange(50, 9000) / 10
        total += qty * price
        lines.append(f"{name}  {qty_label} {qty} x {price:.2f} = {qty * price:.2f}")
    lines.append(f"{total_label}: INR {total:.2f}")
    return "\n".join(lines)


def inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    """Replace every ``$ref`` into ``$defs`` with its definition.

    Args:
        node: A JSON-schema fragment.
        defs: The schema's ``$defs`` table.

    Returns:
        The fragment with references expanded; promptfoo cannot resolve ``#/$defs`` pointers
        placed under a provider's config.
    """
    if isinstance(node, dict):
        if "$ref" in node:
            return inline_refs(defs[node["$ref"].rsplit("/", 1)[1]], defs)
        return {k: inline_refs(v, defs) for k, v in node.items() if k != "$defs"}
    if isinstance(node, list):
        return [inline_refs(item, defs) for item in node]
    return node


async def capture(email_ai: Path, out: Path, call_def_out: Path, limit: int) -> None:
    """Run email-ai's real extraction over the generated documents and write the corpus.

    Args:
        email_ai: Root of the email-ai checkout, whose ``src`` package is imported.
        out: JSONL file to write.
        call_def_out: Call definition JSON to write.
        limit: How many documents to run; the full corpus is ``DOCUMENT_COUNT``.
    """
    sys.path.insert(0, str(email_ai))
    helper: Any = importlib.import_module("src.ai.extraction_helper")
    temperature: float = importlib.import_module("src.ai.llm_factory").LLM_TEMPERATURE
    chat_ollama: Any = importlib.import_module("langchain_ollama").ChatOllama
    llm = chat_ollama(model=LLM_NAME, temperature=temperature, base_url=OLLAMA_URL)
    rng = random.Random(SEED)
    texts = [make_document(rng, i) for i in range(DOCUMENT_COUNT)][:limit]
    prompt = helper.build_extraction_prompt_helper(text=PLACEHOLDER, categories=CATEGORIES)
    raw_schema = importlib.import_module("src.ai.schemas").RecordDraft.model_json_schema()
    schema = inline_refs(raw_schema, raw_schema.get("$defs", {}))
    call_def_out.write_text(
        json.dumps(
            {
                "prompt": prompt,
                "model": f"ollama:chat:{LLM_NAME}",
                "params": {"temperature": temperature, "format": schema},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with out.open("w", encoding="utf-8") as sink:
        for i, text in enumerate(texts):
            row: dict[str, Any] = {
                "id": f"doc{i:03d}",
                "text": text,
                "output": "",
                "errored": False,
            }
            try:
                draft = await helper.extract_record_helper(
                    llm=llm, text=text, categories=CATEGORIES
                )
                row["output"] = draft.model_dump_json(exclude_unset=True)
            except Exception as error:  # a failed production call is itself logged traffic
                row["errored"] = True
                print(f"doc{i:03d} failed: {error!r}", file=sys.stderr)
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"{i + 1}/{len(texts)}", file=sys.stderr)


def main() -> None:
    """Parse arguments and run the capture."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("email_ai", type=Path, help="Path to the email-ai checkout.")
    parser.add_argument("out", type=Path, help="JSONL corpus to write.")
    parser.add_argument("--call-def", type=Path, required=True, help="Call definition to write.")
    parser.add_argument("--limit", type=int, default=DOCUMENT_COUNT, help="Documents to run.")
    args = parser.parse_args()
    asyncio.run(capture(args.email_ai.resolve(), args.out, args.call_def, args.limit))


if __name__ == "__main__":
    main()
