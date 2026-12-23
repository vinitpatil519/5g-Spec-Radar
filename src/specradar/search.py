"""Search one spec version by keywords (BM25), by meaning (embeddings), or by both.

Usage: specradar search 19.4.0 what happens when a handover fails
       specradar search 19.4.0 --compare
"""

import argparse
import csv
import re
from collections.abc import Callable
from functools import lru_cache
from math import log2
from pathlib import Path

import chromadb
from rank_bm25 import BM25Okapi

from specradar.spec import DATA, Clause, load, version_code

CHUNK_CHARS = 900  # the embedding model reads about 256 tokens and ignores the rest
FUSION_K = 60  # usual constant for reciprocal rank fusion
QUESTIONS = Path("evals/search_questions.csv")
Ranking = list[str]


def tokens(text: str) -> list[str]:
    """Lower-case words. 'reconfigurationWithSync' also gives 'reconfiguration', 'with', 'sync'."""
    words = re.findall(r"[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*", text)
    parts = [p for w in words for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", w) if p != w]
    return [word.lower() for word in words + parts]


def title_path(clause: Clause, clauses: dict[str, Clause]) -> str:
    """'RRC connection re-establishment > T311 expiry': alone, the last title says too little."""
    titles = [clause.title]
    while clause.parent:
        clause = clauses[clause.parent]
        titles.append(clause.title)
    return " > ".join(reversed(titles[:-1] or titles))  # the chapter title is the same for all


def chunks(clause: Clause, path: str) -> list[str]:
    """Pieces that fit the embedding model. Each one repeats the titles for context."""
    pieces, current = [], ""
    for line in clause.text.splitlines():
        if current and len(current) + len(line) > CHUNK_CHARS:
            pieces.append(current)
            current = ""
        current += line.strip() + "\n"
    pieces.append(current)
    return [f"{path}\n{piece}" for piece in pieces]


def searchable(code: str) -> list[Clause]:
    """Procedure clauses with text. Field tables and ASN.1 are reached by clause number instead."""
    return [c for n, c in load(code).items() if n.startswith("5.") and c.lines]


@lru_cache(maxsize=2)
def _bm25(code: str) -> tuple[BM25Okapi, list[str]]:
    clauses = searchable(code)
    # The titles count three times: they say best what a clause is about.
    corpus = [tokens(f"{title_path(c, load(code))} " * 3 + c.text) for c in clauses]
    return BM25Okapi(corpus), [c.number for c in clauses]


def keyword_search(code: str, question: str, limit: int = 10) -> Ranking:
    index, numbers = _bm25(code)
    scores = index.get_scores(tokens(question))
    best = sorted(range(len(numbers)), key=lambda i: -scores[i])[:limit]
    return [numbers[i] for i in best if scores[i] > 0]


@lru_cache(maxsize=2)
def _collection(code: str) -> chromadb.Collection:
    client = chromadb.PersistentClient(str(DATA / "interim/chroma"))
    collection = client.get_or_create_collection(
        f"titles-{code}", configuration={"hnsw": {"space": "cosine"}}
    )
    pieces = [
        (c.number, i, text)
        for c in searchable(code)
        for i, text in enumerate(chunks(c, title_path(c, load(code))))
    ]
    if collection.count() != len(pieces):  # first use, or an interrupted build
        for start in range(0, len(pieces), 64):
            batch = pieces[start : start + 64]
            collection.upsert(
                ids=[f"{number}#{i}" for number, i, _ in batch],
                documents=[text for *_, text in batch],
                metadatas=[{"clause": number} for number, *_ in batch],
            )
    return collection


def meaning_search(code: str, question: str, limit: int = 10) -> Ranking:
    # One clause can fill many places, so ask for more pieces than clauses.
    found = _collection(code).query(query_texts=[question], n_results=limit * 5)
    metadatas = found["metadatas"] or [[]]
    return list(dict.fromkeys(str(m["clause"]) for m in metadatas[0]))[:limit]


def combined_search(code: str, question: str, limit: int = 10) -> Ranking:
    """Reciprocal rank fusion: a clause ranked well by both searches wins."""
    scores: dict[str, float] = {}
    for search in (keyword_search, meaning_search):
        for rank, number in enumerate(search(code, question, 30)):
            scores[number] = scores.get(number, 0) + 1 / (FUSION_K + rank + 1)
    return sorted(scores, key=lambda n: -scores[n])[:limit]


SEARCHES: dict[str, Callable[[str, str, int], Ranking]] = {
    "BM25": keyword_search,
    "embeddings": meaning_search,
    "combined": combined_search,
}


def score(ranking: Ranking, relevant: set[str]) -> tuple[float, float, float]:
    """(found in first 5, reciprocal rank, nDCG at 10) for one question."""
    hits = [i for i, number in enumerate(ranking[:10]) if number in relevant]
    ideal = sum(1 / log2(i + 2) for i in range(min(len(relevant), 10)))
    return (
        float(any(i < 5 for i in hits)),
        1 / (hits[0] + 1) if hits else 0.0,
        sum(1 / log2(i + 2) for i in hits) / ideal,
    )


def compare(code: str) -> None:
    with QUESTIONS.open() as handle:
        questions = list(csv.DictReader(handle))
    known = load(code)
    for question in questions:
        unknown = [n for n in question["clauses"].split(";") if n not in known]
        assert not unknown, f"{question['question']}: no clause {unknown} in {code}"
    print(f"{'search':<12}{'questions':<20}{'hit@5':>7}{'MRR':>7}{'nDCG@10':>9}")
    for name, search in SEARCHES.items():
        for kind in ("plain", "identifier", "all"):
            asked = [q for q in questions if kind in (q["kind"], "all")]
            scores = [
                score(search(code, q["question"], 10), set(q["clauses"].split(";"))) for q in asked
            ]
            hit, reciprocal, ndcg = (
                sum(column) / len(asked) for column in zip(*scores, strict=True)
            )
            print(
                f"{name:<12}{f'{kind} ({len(asked)})':<20}{hit:>7.2f}{reciprocal:>7.2f}{ndcg:>9.2f}"
            )


def main() -> None:
    parser = argparse.ArgumentParser(description="Find the clauses about a topic.")
    parser.add_argument("version", help="such as 19.5.0")
    parser.add_argument("question", nargs="*")
    parser.add_argument("--compare", action="store_true", help="score the three searches")
    arguments = parser.parse_args()
    code = version_code(arguments.version)
    if arguments.compare:
        compare(code)
        return
    from specradar.server import clauses_of  # it also downloads

    clauses = clauses_of(arguments.version)
    for number in combined_search(code, " ".join(arguments.question)):
        print(f"{number:<16}{title_path(clauses[number], clauses)}")


if __name__ == "__main__":
    main()
