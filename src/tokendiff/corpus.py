"""SQLite record store and the search/holdout split that guards against a false pass."""

import json
import random
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path

from tokendiff.models import Record

MIN_PARTITION = 30


class CorpusTooSmall(Exception):
    """Raised when a partition would hold too few records to be evidence."""


class Corpus:
    """Persistent record store whose reads come back in a stable order."""

    def __init__(self, db_path: Path) -> None:
        """Open the corpus, creating the database and table if absent.

        Args:
            db_path: Location of the SQLite file.
        """
        self._db_path = db_path
        with closing(sqlite3.connect(db_path)) as conn, conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS records ("
                "record_id TEXT PRIMARY KEY, inputs TEXT NOT NULL, "
                "baseline_output TEXT NOT NULL, errored INTEGER NOT NULL)"
            )

    def add(self, records: Iterable[Record]) -> int:
        """Store records.

        Args:
            records: Records to insert; each record_id must be new.

        Returns:
            The number of records stored.

        Raises:
            sqlite3.IntegrityError: If a record_id already exists.
        """
        rows = [
            (r.record_id, json.dumps(r.inputs, ensure_ascii=False), r.baseline_output, r.errored)
            for r in records
        ]
        with closing(sqlite3.connect(self._db_path)) as conn, conn:
            conn.executemany("INSERT INTO records VALUES (?, ?, ?, ?)", rows)
        return len(rows)

    def scorable(self) -> list[Record]:
        """Return the non-errored records, ordered by record_id.

        Returns:
            Records whose production call succeeded. The explicit ORDER BY is what makes a
            seeded shuffle of this list reproducible, since SQLite promises no row order.
        """
        with closing(sqlite3.connect(self._db_path)) as conn:
            rows = conn.execute(
                "SELECT record_id, inputs, baseline_output FROM records "
                "WHERE errored = 0 ORDER BY record_id"
            ).fetchall()
        return [Record(rid, json.loads(inputs), out) for rid, inputs, out in rows]

    def errored_count(self) -> int:
        """Count records excluded from scoring because their production call failed.

        Returns:
            The number of errored records.
        """
        with closing(sqlite3.connect(self._db_path)) as conn:
            (count,) = conn.execute("SELECT COUNT(*) FROM records WHERE errored = 1").fetchone()
        return int(count)

    def split(self, holdout_fraction: float, seed: int) -> tuple[list[Record], list[Record]]:
        """Partition scorable records into a search set and a never-searched holdout.

        Args:
            holdout_fraction: Share of scorable records reserved for the holdout.
            seed: Shuffle seed; the same corpus and seed always yield the same partitions.

        Returns:
            A (search, holdout) pair that is disjoint and together covers every scorable record.

        Raises:
            CorpusTooSmall: If either partition would hold fewer than 30 records.
        """
        records = self.scorable()
        holdout_n = round(len(records) * holdout_fraction)
        search_n = len(records) - holdout_n
        if min(search_n, holdout_n) < MIN_PARTITION:
            raise CorpusTooSmall(
                f"found {len(records)} scorable records, splitting into search={search_n} and "
                f"holdout={holdout_n}; each partition needs at least {MIN_PARTITION}"
            )
        random.Random(seed).shuffle(records)
        return records[holdout_n:], records[:holdout_n]

    def sample(self, n: int, seed: int) -> list[Record]:
        """Draw a reproducible random subset of scorable records.

        Args:
            n: Number of records to draw; fewer are returned if the corpus is smaller.
            seed: Shuffle seed.

        Returns:
            Up to n distinct scorable records.
        """
        records = self.scorable()
        random.Random(seed).shuffle(records)
        return records[:n]
