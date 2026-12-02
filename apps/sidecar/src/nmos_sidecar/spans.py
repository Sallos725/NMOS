"""Reused spans between two texts (ADR 0027): what a reply took from a packet line (echo), and whether an
excerpt only repeats a fact line (packet-v1). Pure.

For Korean (or other CJK) text a span is a run of 4 characters, spaces ignored; for Latin-script text,
a word of at least 4 letters that is not a common one. Spans the request itself held do not count: a span
whose first or last 3 characters occur in the user's message or the previous reply is that request's
word with another ending (Korean particles: "비밀번호가" asked, "비밀번호는" in the reply).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import re

from .entities import norm

SPAN_WIDE = 4  # characters of a reused span when the content is mostly Korean (or other non-Latin script)
WORD_MIN = 4  # otherwise a reused word: at least this long and not a common word
COMMON = frozenset("that this with from have they them their there what when where which about into your said "
                   "says will would been were than then also just like only some very over".split())


@lru_cache(maxsize=4096)
def _squash(text: str | None) -> str:
    return "".join(norm(text).split())


def _grams(text: str, n: int) -> set[str]:
    return {text[i: i + n] for i in range(len(text) - n + 1)}


def _wide(text: str) -> bool:
    return sum(1 for ch in text if ord(ch) > 0x2E7F) * 2 >= len(text)  # mostly CJK or Hangul


@lru_cache(maxsize=4096)
def _words(text: str | None) -> frozenset[str]:
    return frozenset(w for w in re.findall(r"[a-z0-9']+", norm(text)) if len(w) >= WORD_MIN and w not in COMMON)


@dataclass(frozen=True)
class PreparedText:
    """Pre-squashed, pre-grammed form of a text for repeated `reuse_prepared` checks."""

    squashed: str
    wide: bool
    grams: frozenset[str]
    words: frozenset[str]


@dataclass(frozen=True)
class PreparedRequest:
    """Pre-squashed request/exclusion strings and their (SPAN_WIDE - 1)-gram lookup set."""

    asked: tuple[str, ...]
    trigrams: frozenset[str]
    words: frozenset[str]


EMPTY_REQUEST = PreparedRequest((), frozenset(), frozenset())


def prepare_text(text: str | None) -> PreparedText:
    squashed = _squash(text)
    if not squashed:
        return PreparedText("", False, frozenset(), frozenset())
    wide = _wide(squashed)
    grams = frozenset(_grams(squashed, SPAN_WIDE)) if len(squashed) > SPAN_WIDE else frozenset()
    return PreparedText(squashed, wide, grams, _words(text))


def prepare_request(request: tuple[str | None, ...] = ()) -> PreparedRequest:
    if not request:
        return EMPTY_REQUEST
    asked = tuple(dict.fromkeys(s for x in request if x and (s := _squash(x))))
    if not asked:
        return EMPTY_REQUEST
    k = SPAN_WIDE - 1
    trigrams = frozenset(a[i: i + k] for a in asked if len(a) >= k for i in range(len(a) - k + 1))
    words = frozenset().union(*(_words(x) for x in request if x))
    return PreparedRequest(asked, trigrams, words)


def merge_requests(a: PreparedRequest, b: PreparedRequest) -> PreparedRequest:
    if not a.asked:
        return b
    if not b.asked:
        return a
    return PreparedRequest(
        tuple(dict.fromkeys((*a.asked, *b.asked))),
        a.trigrams | b.trigrams,
        a.words | b.words,
    )


def reuse_prepared(content: PreparedText, reply: PreparedText, request: PreparedRequest = EMPTY_REQUEST) -> float:
    """Exact equivalent of `reuse(content, reply, request)` using precomputed spans."""
    c, r = content.squashed, reply.squashed
    if not c or not r:
        return 0.0
    if not content.wide:
        if not content.words:
            return 1.0 if c in r and not any(c in a for a in request.asked) else 0.0
        return len((content.words & reply.words) - request.words) / len(content.words)
    if len(c) <= SPAN_WIDE:
        return 1.0 if c in r and not any(c in a for a in request.asked) else 0.0
    trigrams = request.trigrams
    if not trigrams:
        return len(content.grams & reply.grams) / len(content.grams)
    reused_count = sum(1 for g in (content.grams & reply.grams) if g[:-1] not in trigrams and g[1:] not in trigrams)
    return reused_count / len(content.grams)


def reuse(content: str | None, reply: str | None, request: tuple[str | None, ...] = ()) -> float:
    """Share of the content's spans (Korean) or words (Latin script) the reply reuses that the request
    itself did not contain (see the module notes); 0.0 when none. Content shorter than a span counts
    whole."""
    c, r = _squash(content), _squash(reply)
    if not c or not r:
        return 0.0
    asked = [_squash(x) for x in request if x]
    if not _wide(c):
        words, said = _words(content), frozenset().union(*(_words(x) for x in request if x)) if request else frozenset()
        if not words:
            return 1.0 if c in r and not any(c in a for a in asked) else 0.0
        return len((words & _words(reply)) - said) / len(words)
    n = SPAN_WIDE
    if len(c) <= n:
        return 1.0 if c in r and not any(c in a for a in asked) else 0.0
    grams = _grams(c, n)
    # A span whose first or last n-1 characters the request holds is the request's word with another
    # ending (Korean particles: "비밀번호가" asked, "비밀번호는" in the reply), not reuse.
    if len(asked) > 4:
        k = n - 1
        trigrams = {a[i: i + k] for a in asked if len(a) >= k for i in range(len(a) - k + 1)}
        reused_count = sum(1 for g in (grams & _grams(r, n)) if g[:-1] not in trigrams and g[1:] not in trigrams)
        return reused_count / len(grams)
    reused = {g for g in grams & _grams(r, n) if not any(g[:-1] in a or g[1:] in a for a in asked)}
    return len(reused) / len(grams)


def reused(content: str | None, reply: str | None, request: tuple[str | None, ...] = ()) -> bool:
    return reuse(content, reply, request) > 0
