"""Text normalisation and near-duplicate detection used by the leakage audit and the v3 dataset checks.

normalise(): lower case, every digit -> 0, whitespace collapsed. Two texts are exact duplicates when their
normalised forms are equal. Near duplicates compare word 3-shingle sets of the normalised text:
- jaccard >= NEAR_JACCARD (the same message reworded or re-masked), or
- containment >= NEAR_CONTAINMENT of the shorter text's shingles inside the longer one, when the shorter text has
  at least MIN_CONTAINMENT_TOKENS tokens (one message quoted inside a longer post).
Brute force over pairs: fine for a few thousand rows.
"""
from __future__ import annotations

import re
from typing import Iterable, Sequence

_DIGIT_RE = re.compile(r"\d")
_WS_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"\w+", re.UNICODE)

NEAR_JACCARD = 0.8
NEAR_CONTAINMENT = 0.9
MIN_CONTAINMENT_TOKENS = 8
SHINGLE = 3


def normalise(text: str) -> str:
    return _WS_RE.sub(" ", _DIGIT_RE.sub("0", (text or "").lower())).strip()


def tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(normalise(text))


def shingles(text: str, k: int = SHINGLE) -> frozenset:
    toks = tokens(text)
    if not toks:
        return frozenset()
    if len(toks) < k:
        return frozenset({tuple(toks)})
    return frozenset(tuple(toks[i:i + k]) for i in range(len(toks) - k + 1))


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b) if a | b else 0.0


def containment(a: frozenset, b: frozenset) -> float:
    """Share of the smaller set found in the larger one."""
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    return len(small & big) / len(small) if small else 0.0


def compare(text_a: str, text_b: str) -> dict:
    sa, sb = shingles(text_a), shingles(text_b)
    short_tokens = min(len(tokens(text_a)), len(tokens(text_b)))
    j, c = jaccard(sa, sb), containment(sa, sb)
    exact = normalise(text_a) == normalise(text_b)
    near = exact or j >= NEAR_JACCARD or (c >= NEAR_CONTAINMENT and short_tokens >= MIN_CONTAINMENT_TOKENS)
    return {"exact": exact, "near": near, "jaccard": round(j, 3), "containment": round(c, 3)}


def cross_pairs(a: Sequence[tuple[str, str]], b: Sequence[tuple[str, str]]) -> dict:
    """a, b: [(row_id, text)]. Exact and near duplicate pairs between two collections (ids only)."""
    prep_b = [(rid, normalise(t), shingles(t), len(tokens(t))) for rid, t in b]
    exact, near = [], []
    for rid, t in a:
        na, sa, la = normalise(t), shingles(t), len(tokens(t))
        for rid_b, nb, sb, lb in prep_b:
            if na == nb:
                exact.append((rid, rid_b))
                continue
            j = jaccard(sa, sb)
            c = containment(sa, sb)
            if j >= NEAR_JACCARD or (c >= NEAR_CONTAINMENT and min(la, lb) >= MIN_CONTAINMENT_TOKENS):
                near.append((rid, rid_b, round(j, 3), round(c, 3)))
    return {"exact": exact, "near": near}


def within_pairs(rows: Sequence[tuple[str, str]]) -> dict:
    """Exact and near duplicate pairs inside one collection (each unordered pair once)."""
    prepared = [(rid, normalise(t), shingles(t), len(tokens(t))) for rid, t in rows]
    exact, near = [], []
    for i in range(len(prepared)):
        ra, na, sa, la = prepared[i]
        for j in range(i + 1, len(prepared)):
            rb, nb, sb, lb = prepared[j]
            if na == nb:
                exact.append((ra, rb))
                continue
            jac = jaccard(sa, sb)
            con = containment(sa, sb)
            if jac >= NEAR_JACCARD or (con >= NEAR_CONTAINMENT and min(la, lb) >= MIN_CONTAINMENT_TOKENS):
                near.append((ra, rb, round(jac, 3), round(con, 3)))
    return {"exact": exact, "near": near}


def clusters(ids: Iterable[str], pairs: Iterable[tuple]) -> list[list[str]]:
    """Union-find over duplicate pairs: each cluster is one distinct base text."""
    parent: dict[str, str] = {i: i for i in ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for p in pairs:
        a, b = p[0], p[1]
        if a in parent and b in parent:
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    groups: dict[str, list[str]] = {}
    for i in parent:
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: (-len(g), g[0]))
