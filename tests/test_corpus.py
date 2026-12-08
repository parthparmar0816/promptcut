"""Tests for the SQLite corpus store and its deterministic holdout split."""

import random
from pathlib import Path

import pytest

from promptcut.corpus import Corpus, CorpusTooSmall
from promptcut.models import Record


def _records(n: int, errored_every: int = 0) -> list[Record]:
    return [
        Record(
            record_id=f"r{i:03d}",
            inputs={"q": f"question {i}"},
            baseline_output=f"answer {i}",
            errored=bool(errored_every) and i % errored_every == 0,
        )
        for i in range(n)
    ]


def _corpus(tmp_path: Path, records: list[Record], name: str = "c.db") -> Corpus:
    corpus = Corpus(tmp_path / name)
    corpus.add(records)
    return corpus


def _ids(records: list[Record]) -> list[str]:
    return [r.record_id for r in records]


def test_records_round_trip_through_sqlite(tmp_path: Path) -> None:
    records = [
        Record("a", {"text": "नमस्ते दुनिया", "n": 3, "nested": {"k": [1, 2]}}, "उत्तर: हाँ"),
        Record("b", {"text": "નમસ્તે દુનિયા"}, "જવાબ: હા"),
    ]
    assert Corpus(tmp_path / "c.db").add(records) == 2
    reopened = Corpus(tmp_path / "c.db")
    assert reopened.scorable() == records


def test_scorable_excludes_errored_records(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(10, errored_every=4))  # r000, r004, r008 errored
    assert _ids(corpus.scorable()) == ["r001", "r002", "r003", "r005", "r006", "r007", "r009"]
    assert corpus.errored_count() == 3


def test_split_is_deterministic_for_a_seed(tmp_path: Path) -> None:
    records = _records(100)
    first = _corpus(tmp_path, records, "a.db").split(0.3, seed=7)
    again = _corpus(tmp_path, records, "b.db").split(0.3, seed=7)
    assert first == again
    assert first != _corpus(tmp_path, records, "c.db").split(0.3, seed=8)


def test_split_does_not_depend_on_insertion_order(tmp_path: Path) -> None:
    records = _records(100)
    shuffled = records[:]
    random.Random(0).shuffle(shuffled)
    assert _corpus(tmp_path, records, "a.db").split(0.3, seed=7) == _corpus(
        tmp_path, shuffled, "b.db"
    ).split(0.3, seed=7)


def test_split_partitions_are_disjoint_and_complete(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(200, errored_every=10))
    search, holdout = corpus.split(0.3, seed=1)
    assert not set(_ids(search)) & set(_ids(holdout))
    assert sorted(_ids(search) + _ids(holdout)) == sorted(_ids(corpus.scorable()))
    assert len(holdout) == 54 and len(search) == 126  # 180 scorable, 30% held out


def test_split_refuses_a_corpus_too_small(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(5))
    with pytest.raises(CorpusTooSmall, match=r"5.*30"):
        corpus.split(holdout_fraction=0.3, seed=1)


def test_split_refuses_when_only_the_holdout_is_too_small(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(100))  # 10% holdout is 10 records
    with pytest.raises(CorpusTooSmall, match=r"holdout=10\b.*at least 30"):
        corpus.split(holdout_fraction=0.1, seed=1)


def test_split_refuses_when_only_the_search_side_is_too_small(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(100))  # 90% holdout leaves 10 to search
    with pytest.raises(CorpusTooSmall, match=r"search=10\b.*at least 30"):
        corpus.split(holdout_fraction=0.9, seed=1)


def test_split_counts_only_scorable_records(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(200, errored_every=2))  # 100 scorable
    search, holdout = corpus.split(0.3, seed=1)
    assert len(search) + len(holdout) == 100
    corpus = _corpus(tmp_path, _records(100, errored_every=1), "e.db")  # all errored
    with pytest.raises(CorpusTooSmall):
        corpus.split(0.3, seed=1)


def test_sample_is_deterministic_subset(tmp_path: Path) -> None:
    corpus = _corpus(tmp_path, _records(50))
    picked = corpus.sample(10, seed=3)
    assert picked == corpus.sample(10, seed=3)
    assert len(set(_ids(picked))) == 10
    assert set(_ids(picked)) <= set(_ids(corpus.scorable()))
