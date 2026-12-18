"""Duplicate / near-duplicate test-case detection (stdlib only).

Similarity is token Jaccard over normalised title + steps + expected
result. It is a review aid, not an auto-delete: pairs are returned with
a score and a recommendation for a human to merge, keep or drop.
"""

from __future__ import annotations

import re
import unicodedata

_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "on", "for", "with",
    "is", "are", "be", "should", "when", "then", "given", "user", "test",
    "verify", "check", "ensure", "that", "this", "it", "as", "at", "by",
}

DEFAULT_THRESHOLD = 0.6


def _tokens(text: str) -> set[str]:
    normalised = unicodedata.normalize("NFKD", text or "")
    ascii_text = normalised.encode("ascii", "ignore").decode().lower()
    words = re.findall(r"[a-z0-9]+", ascii_text)
    return {w for w in words if w not in _STOPWORDS and len(w) > 1}


def case_tokens(case: dict) -> set[str]:
    steps = case.get("steps") or []
    if isinstance(steps, str):
        steps = [steps]
    text = " ".join([
        str(case.get("title", "")),
        " ".join(str(step) for step in steps),
        str(case.get("expected_result", "")),
    ])
    return _tokens(text)


def similarity(left: dict, right: dict) -> float:
    """Token Jaccard similarity in [0, 1]; exact normalised title = 1.0 boost."""
    left_tokens, right_tokens = case_tokens(left), case_tokens(right)
    if not left_tokens or not right_tokens:
        return 0.0
    score = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
    left_title = " ".join(sorted(_tokens(str(left.get("title", "")))))
    right_title = " ".join(sorted(_tokens(str(right.get("title", "")))))
    if left_title and left_title == right_title:
        score = max(score, 0.95)
    return round(score, 3)


def _recommendation(score: float) -> str:
    if score >= 0.85:
        return "Likely duplicate - keep one, merge any unique steps, drop the other."
    if score >= 0.7:
        return "Near-duplicate - review side by side; merge or differentiate the scenario."
    return "Similar coverage - keep both only if the intent/data differs."


def _pair(left: dict, right: dict, score: float, source: str) -> dict:
    return {
        "left_id": left.get("id") or left.get("db_id"),
        "left_title": left.get("title", ""),
        "right_id": right.get("id") or right.get("db_id"),
        "right_title": right.get("title", ""),
        "score": score,
        "source": source,  # "within" the submitted set or "existing" suite
        "recommendation": _recommendation(score),
    }


def find_duplicates(test_cases: list[dict], existing: list[dict] | None = None,
                    threshold: float = DEFAULT_THRESHOLD) -> dict:
    """Pairs within ``test_cases`` and against ``existing`` above threshold."""
    pairs: list[dict] = []
    for index, left in enumerate(test_cases):
        for right in test_cases[index + 1:]:
            score = similarity(left, right)
            if score >= threshold:
                pairs.append(_pair(left, right, score, "within"))
    for left in test_cases:
        for right in existing or []:
            if (left.get("db_id") is not None
                    and left.get("db_id") == right.get("db_id")):
                continue  # same persisted case
            score = similarity(left, right)
            if score >= threshold:
                pairs.append(_pair(left, right, score, "existing"))
    pairs.sort(key=lambda pair: pair["score"], reverse=True)
    return {
        "threshold": threshold,
        "checked": len(test_cases),
        "existing_checked": len(existing or []),
        "duplicate_pairs": pairs,
        "duplicate_count": len(pairs),
    }
