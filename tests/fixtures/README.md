# Fixtures

`email_ai_extraction_*` are a real capture of the `email-ai` extraction call site
(`extract_record_helper`), driven over 150 generated documents (English, Hindi and Gujarati)
through a local Ollama `llama3.2:latest` at temperature 0. No hosted provider was used.

- `email_ai_extraction_traffic.jsonl` — `id`, `text`, `output`, `errored` per record.
- `email_ai_extraction_traffic_with_defaults.jsonl` — the same 150 ids and texts, with `output`
  serialised by the default `model_dump_json()` (pydantic's filled-in defaults included) instead
  of `model_dump_json(exclude_unset=True)`. It is the shape of the first capture, whose control
  scored 0.00 (intervention 3 in `docs/first-run.md`). It exists to document that
  intervention and is pinned by a test in `tests/test_end_to_end.py`; it is not for replay.
- `email_ai_extraction_call.json` — a **synthetic** prompt of the same shape (taxonomy filled
  in, `{{text}}` as the placeholder), the model, and the `RecordDraft` JSON schema passed as
  Ollama's `format`. The real email-ai prompt was replaced, and scrubbed from this
  repository's history, because that project is private and this one is public; no test reads the prompt's text, so the swap changes nothing
  the suite checks.
- `email_ai_extraction_config.yaml` — the run configuration used for the first real run.

Regenerate from a sibling `email-ai` checkout (needs Ollama serving `llama3.2:latest`; about 12
minutes). `langchain-ollama` is only in email-ai's `local` extra, so put it on `PYTHONPATH`:

```bash
PYTHONPATH=<dir with langchain_ollama> ../email-ai/.venv/bin/python scripts/capture_email_ai.py \
  ../email-ai tests/fixtures/email_ai_extraction_traffic.jsonl \
  --call-def tests/fixtures/email_ai_extraction_call.json
```

Regenerating changes the outputs, so `docs/first-run.md` stops describing the committed file.
It also rewrites `--call-def` with email-ai's real prompt again: replace it before committing.
`promptfoo_echo_results.json` is unrelated: a recorded promptfoo results file for the runner tests.
