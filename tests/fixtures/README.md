# Fixtures

`email_ai_extraction_*` are a real capture of the `email-ai` extraction call site
(`extract_record_helper`), driven over 150 generated documents (English, Hindi and Gujarati)
through a local Ollama `llama3.2:latest` at temperature 0. No hosted provider was used.

- `email_ai_extraction_traffic.jsonl` — `id`, `text`, `output`, `errored` per record.
- `email_ai_extraction_call.json` — the real prompt (taxonomy filled in, `{{text}}` as the
  placeholder), the model, and the `RecordDraft` JSON schema passed as Ollama's `format`.
- `email_ai_extraction_config.yaml` — the run configuration used for the first real run.

Regenerate from a sibling `email-ai` checkout (needs Ollama serving `llama3.2:latest`; about 12
minutes). `langchain-ollama` is only in email-ai's `local` extra, so put it on `PYTHONPATH`:

```bash
PYTHONPATH=<dir with langchain_ollama> ../email-ai/.venv/bin/python scripts/capture_email_ai.py \
  ../email-ai tests/fixtures/email_ai_extraction_traffic.jsonl \
  --call-def tests/fixtures/email_ai_extraction_call.json
```

Regenerating changes the outputs, so `docs/first-run.md` stops describing the committed file.
`promptfoo_echo_results.json` is unrelated: a recorded promptfoo results file for the runner tests.
