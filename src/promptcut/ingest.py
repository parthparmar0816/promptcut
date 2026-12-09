"""Trust boundary: turn a client's log export and call definition into validated promptcut types.

Ingest fails loudly rather than guessing. A wrong guess about which column holds the model's
output would silently corrupt every downstream number, so column mappings are never inferred.
"""

import csv
import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from promptcut.models import CallDefinition, Record

_FALSEY_STRINGS = frozenset({"false", "0", "no"})


def _is_errored(value: Any) -> bool:
    """Interpret an error-column value, treating CSV strings like "false" as not errored."""
    if isinstance(value, str):
        text = value.strip().lower()
        return bool(text) and text not in _FALSEY_STRINGS
    return bool(value)


class AmbiguousSchema(Exception):
    """Raised when rows are normalized without an explicit column mapping.

    Attributes:
        columns: Every column name seen across the rows, for the user to map by hand.
    """

    def __init__(self, columns: list[str]) -> None:
        """Record the columns seen.

        Args:
            columns: Every column name seen across the rows.
        """
        super().__init__(f"no mapping supplied; columns seen: {columns}")
        self.columns = columns


class Mapping(BaseModel):
    """Explicit assignment of log columns to the fields of a Record."""

    model_config = ConfigDict(extra="forbid")

    inputs: list[str]
    baseline_output: str
    record_id: str | None = None
    error_field: str | None = None


class _CallDefinitionFile(BaseModel):
    """Schema of the call definition file; prompt and model are required."""

    model_config = ConfigDict(extra="forbid")

    prompt: str
    model: str
    params: dict[str, Any] = Field(default_factory=dict)


def _require_objects(rows: list[Any], name: str, what: str) -> None:
    """Refuse any row that is not a JSON object, whichever file format held it.

    Args:
        rows: The parsed rows or array items.
        name: The file name, for the message.
        what: What one row is called in this format, for the message.

    Raises:
        ValueError: On the first row that is not an object, so it is named here rather than
            surfacing as a `TypeError` several stages later.
    """
    for item in rows:
        if not isinstance(item, dict):
            raise ValueError(
                f"{name}: expected every {what} to be an object, found {type(item).__name__}"
            )


def load(path: Path) -> list[dict[str, Any]]:
    """Read a log export into row dictionaries, dispatching on file suffix.

    Args:
        path: A `.jsonl`, `.csv` or `.json` file, read as UTF-8.

    Returns:
        One dict per row. CSV values are always strings.

    Raises:
        ValueError: If the suffix is not supported, a `.json` file is not an array of objects,
            or a `.jsonl` line is not an object.
    """
    suffix = path.suffix.lower()
    with path.open(encoding="utf-8", newline="") as f:
        if suffix == ".jsonl":
            rows = [json.loads(line) for line in f if line.strip()]
            _require_objects(rows, path.name, "line")
            return rows
        if suffix == ".csv":
            return list(csv.DictReader(f))
        if suffix == ".json":
            data = json.load(f)
            if not isinstance(data, list):
                raise ValueError(
                    f"{path.name}: expected a JSON array of objects, found {type(data).__name__}"
                )
            _require_objects(data, path.name, "array item")
            return data
    raise ValueError(f"unsupported log format {suffix!r}; expected .jsonl, .csv or .json")


def normalize(rows: list[dict[str, Any]], mapping: Mapping | None) -> list[Record]:
    """Convert raw rows to Records using an explicit column mapping.

    Records whose production call errored are kept and flagged, not dropped, so the error
    count can be reported separately. A record whose baseline output is empty or only
    whitespace is flagged the same way: a call that produced nothing is not evidence that a
    candidate reproduced anything, and scoring it would inflate accuracy.

    Args:
        rows: Raw rows from `load`.
        mapping: Which columns hold inputs, output, id and error. Never inferred.

    Returns:
        One Record per row. Without a mapped id, the row index is the id.

    Raises:
        AmbiguousSchema: If mapping is None, carrying every column seen.
        KeyError: If a mapped column is absent from a row.
        ValueError: If a scorable row's baseline output is not a string, or two rows share a
            record id. SQLite would otherwise rewrite a number or boolean to text, or refuse
            a null, an object or a repeated id with its own constraint message.
    """
    if mapping is None:
        raise AmbiguousSchema(list(dict.fromkeys(col for row in rows for col in row)))
    records: list[Record] = []
    seen: set[str] = set()
    for i, row in enumerate(rows):
        record_id = str(row[mapping.record_id]) if mapping.record_id else str(i)
        if record_id in seen:
            raise ValueError(
                f"record_id {record_id!r} appears more than once; row {i} repeats an earlier "
                "row's id, and an id has to name exactly one logged call"
            )
        seen.add(record_id)
        output = row[mapping.baseline_output]
        errored = mapping.error_field is not None and _is_errored(row[mapping.error_field])
        if not isinstance(output, str):
            if not errored:
                raise ValueError(
                    f"record {record_id!r}: baseline_output column {mapping.baseline_output!r} "
                    f"holds {type(output).__name__}, not a string; promptcut compares the "
                    "output text exactly and will not convert it"
                )
            output = ""  # an errored row is never scored, so its output is not evidence
        records.append(
            Record(
                record_id=record_id,
                inputs={col: row[col] for col in mapping.inputs},
                baseline_output=output,
                errored=errored or not output.strip(),
            )
        )
    return records


def load_call_definition(path: Path) -> CallDefinition:
    """Read and validate a call definition file.

    Args:
        path: A `.json`, `.yaml` or `.yml` file with `prompt`, `model` and optional `params`,
            read as UTF-8. JSON is parsed as JSON, not YAML, because PyYAML reads exponent
            floats such as `1e-3` as strings.

    Returns:
        The validated call definition.

    Raises:
        ValueError: If the suffix is not supported.
        pydantic.ValidationError: If `prompt` or `model` is missing or malformed.
    """
    suffix = path.suffix.lower()
    text = path.read_text(encoding="utf-8")
    if suffix == ".json":
        raw = json.loads(text)
    elif suffix in {".yaml", ".yml"}:
        raw = yaml.safe_load(text)
    else:
        raise ValueError(f"unsupported call definition format {suffix!r}; expected .json, .yaml")
    parsed = _CallDefinitionFile.model_validate(raw)
    return CallDefinition(parsed.prompt, parsed.model, parsed.params)
