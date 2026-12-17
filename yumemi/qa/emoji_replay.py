"""Replay two-axis emoji ranking with synthetic vectors.

Run from the repository root with python -B -m yumemi.qa.emoji_replay.
"""

from math import hypot, isfinite
from typing import Dict, List, Tuple

Vector = Tuple[float, ...]
AXES = ("emotion", "content")
THRESHOLDS = (0.30, 0.35, 0.40, 0.45, 0.50)
CANDIDATES = {
    "wave": {"emotion": (1, 0, 0), "content": (1, 0, 0)},
    "clap": {"emotion": (1, 0, 0), "content": (0, 1, 0)},
    "rest": {"emotion": (0, 1, 0), "content": (0, 0, 1)},
}


def cosine(left: Vector, right: Vector) -> float:
    if len(left) != len(right):
        raise ValueError("Embedding dimensions must match")
    left_norm, right_norm = hypot(*left), hypot(*right)
    if not all(isfinite(norm) and norm > 0 for norm in (left_norm, right_norm)):
        raise ValueError("Embeddings must have finite, nonzero norms")
    return sum((a / left_norm) * (b / right_norm) for a, b in zip(left, right))


def rank_case(
    queries: Dict[str, Vector], candidates: Dict[str, Dict[str, Vector]],
) -> List[Tuple[str, float]]:
    if not queries or queries.keys() - set(AXES):
        raise ValueError("Supply at least one supported query axis")
    scores = [
        (label, sum(cosine(query, vectors[axis]) for axis, query in queries.items()) / len(queries))
        for label, vectors in candidates.items()
        if queries.keys() <= vectors.keys()
    ]
    return sorted(scores, key=lambda candidate: (-candidate[1], candidate[0]))


def main() -> None:
    cases = (
        ("two_axes", {"emotion": (2, 0, 0), "content": (3, 0, 0)}, "wave", [2] * 5),
        ("content_only", {"content": (0, 2, 0)}, "clap", [1] * 5),
        ("emotion_only", {"emotion": (1, 0, 0)}, "clap", [2] * 5),
        ("unrelated", {"emotion": (0, 0, 1)}, "clap", [0] * 5),
    )
    for case, queries, expected_top, expected_counts in cases:
        ranking = rank_case(queries, CANDIDATES)
        counts = [sum(score >= threshold for _, score in ranking) for threshold in THRESHOLDS]
        if ranking[0][0] != expected_top or counts != expected_counts:
            raise AssertionError(f"{case}: unexpected ranking or threshold counts")
        scores = " ".join(f"{label}={score:.2f}" for label, score in ranking)
        print(f"{case}: {scores} | passing {counts}")


if __name__ == "__main__":
    main()
