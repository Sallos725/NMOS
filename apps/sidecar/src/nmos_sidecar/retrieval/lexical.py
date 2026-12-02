"""Lexical, keyword, and Korean-particle SQL lookup, RRF fusion, rerank helpers, and head helpers."""

from __future__ import annotations

from typing import Any
from uuid import UUID
import math
import re
import time

from collections.abc import Callable, Mapping
from datetime import datetime
from psycopg import sql
import psycopg

from ..facts import FIRST_CUE, FUNCTION_SYLLABLES, HISTORY_CUE
from ..keywords import particle_lookup
from ..packet import EXCERPT_FLOOR, anchor_rank, best_anchor_span
from .. import generations, normtext, rerank

from .options import CANDIDATE_LIMIT, RecallOptions
# A query that matches more head messages than this is too broad to score (a character's name alone,
# a phrase every reply repeats): lexical recall abstains for it instead of scoring most of the chat
# (Track A, A3; docs/perf/scale.md). Vectors, state and facts still run.
BROAD_LIMIT = 200


RRF_K = 60


# The keyword route (PHASE-18, ADR 0052): each keyword of the user's message (keywords.py) is looked up on its own at
# this word_similarity bar, near an exact match of the word. A keyword in more than BROAD_LIMIT head messages, or in
# more than half of them, names what every scene holds (a main character) and is dropped.
KEYWORD_THRESHOLD = 0.8


# Index envelope only: a whole two-syllable keyword before a particle retains
# at least two of its three boundary trigrams. Exact admission is checked below.
PARTICLE_PREFILTER = 0.6


# Each keyword's lookup gets at most this long; a word that takes longer is as common as a dropped one (a two-syllable
# word's three trigrams can leave the index thousands of long messages to recheck), so it is dropped and the other
# keywords still run (measured at 10,000 messages: 2–3 ms for a rare word, 37 ms for one capped at 201 matches).
KEYWORD_SLICE_MS = 25


# A head of at most this many messages and characters is looked up by its own revisions (ADR 0052 amendment 1): the
# trigram index spans every chat's revisions, and rechecking another chat's long messages took a short chat's keyword
# past its slice. Restricted, the planner rechecks every head revision instead, so the cost follows the head's text: on a
# trial install's recorded requests, heads under 100,000 characters went from 72 of 245 word lookups over 25 ms to 0,
# larger ones from 75 of 276 to 257. Past 500 messages the id list itself costs ~1 ms a statement per 500 more.
HEAD_FIRST_MAX = 500


HEAD_FIRST_CHARS = 100_000


# Candidates must match the user's message; the previous AI turn only breaks ties in ranking
# (as a filter it pulled in near-duplicate filler during manual testing).
AI_TIEBREAK_WEIGHT = 0.2


def _cut(conn: psycopg.Connection, head: UUID, upto: int | None = None) -> int:
    """Messages at or before the last 'allBefore' cut are hidden from the model by the host (inv. 7)."""
    return conn.execute(
        "SELECT coalesce(max(am.position), -1) AS position FROM active_membership am"
        " JOIN source_revision sr ON sr.id = am.source_revision_id"
        " WHERE am.commit_id = %s AND sr.metadata->>'disabled' = 'allBefore' AND am.position <= %s",
        (head, 2**31 - 1 if upto is None else upto),
    ).fetchone()["position"]


# Settings applied to the lexical statement only (restored after it; a cancelled savepoint reverts them).
#  - pg_trgm.word_similarity_threshold: the `<%` bar (D11, D15).
#  - enable_seqscan / enable_indexscan off: the planner cannot estimate `<%` selectivity and otherwise
#    filters every head row with word_similarity instead of asking the trigram index (measured with
#    long messages: 82 ms at 1k and 818 ms at 10k, vs 1 ms / 0.05 ms through the index).
#  - statement_timeout: a safety net. Broad queries are stopped by BROAD_LIMIT first; before that
#    limit a query whose words occur in nearly every message scored every row (6 s at 10k).
_RESTORED = ("enable_seqscan", "enable_indexscan", "statement_timeout")  # the threshold is always set before use


def _lexical(conn: psycopg.Connection, head: UUID, query: str, previous_ai: str, cut: int,
             threshold: float, timeout_ms: int, upto: int | None = None,
             ids: list[UUID] | None = None, replies: bool = False) -> tuple[list[dict[str, Any]], str]:
    """Lexical candidates over the normalized projection (#9) and the trace mode: "on", "too_broad"
    (more than BROAD_LIMIT matches) or "timeout". Recall abstains from lexical candidates in the last two."""
    try:
        with conn.transaction():  # savepoint: a cancelled statement does not abort the request
            previous = conn.execute("SELECT " + ", ".join(f"current_setting('{k}') AS \"{k}\""
                                                          for k in _RESTORED)).fetchone()
            wanted = {"pg_trgm.word_similarity_threshold": str(threshold), "enable_seqscan": "off",
                      "enable_indexscan": "off", "statement_timeout": str(timeout_ms)}
            _apply(conn, wanted)
            matches = _lexical_matches(conn, head, query, cut, BROAD_LIMIT + 1, upto, ids)
            rows = (_lexical_candidates(conn, head, matches, query, previous_ai, replies) if len(matches) <= BROAD_LIMIT
                    else None)
            _apply(conn, dict(previous))
            return (rows, "on") if rows is not None else ([], "too_broad")
    except psycopg.errors.QueryCanceled:
        return [], "timeout"


def _apply(conn: psycopg.Connection, settings: dict[str, str]) -> None:
    conn.execute("SELECT " + ", ".join("set_config(%s, %s, true)" for _ in settings),
                 [x for kv in settings.items() for x in kv])


# The active head revisions a word or message matches (`<%`), at most `limit` (`_lexical_matches`). The matches are
# found through the trigram index first (`hit`, materialized), then kept if they are on the head: planned from the
# membership instead, the lookup checks every head message with word_similarity (40 ms instead of 5 at 146 messages,
# linear in the chat), and the planner chose that whenever its statistics did not hold the head yet: after a reroll,
# an edit or a deletion makes a new head commit (D4), until the next autoanalyze. It could also plan a known head
# through revision_text's primary key, checking every revision. `hit` has no other condition (the normalizer is checked
# after it), so the trigram index is its only way in with sequential scans off.
# PHASE-48 D3: a chat remembering the AI's replies only has no user message among its candidates, on any route. With
# the flag off the clause is true for every row, so every route returns what it did.
REPLIES_ONLY = "AND NOT (%(replies)s AND coalesce(sr.metadata->>'role', '') = 'user')"


_MATCHES_HEAD = """
    SELECT sr.id
    FROM hit
    JOIN active_membership am ON am.source_revision_id = hit.source_revision_id
    JOIN source_revision sr ON sr.id = am.source_revision_id
    WHERE am.commit_id = %(head)s
      AND sr.lifecycle = 'accepted'
      AND am.position > %(cut)s AND am.position <= %(upto)s
      AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
      AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
      AND hit.normalizer = %(norm)s
    """


_MATCHES = """
    WITH hit AS MATERIALIZED (
        SELECT source_revision_id, normalizer FROM revision_text WHERE %(q)s <%% clean_content
    )
    """ + _MATCHES_HEAD + " LIMIT %(limit)s"


# Exact-particle lookup only, after legacy keyword lookups (PHASE-41). The
# coarse trigram envelope covers every word boundary; two cheap LIKE guards
# avoid expensive trigram rechecks for common start/space-prefixed occurrences.
# Both boundaries and the finite particle suffix are checked before counting.
_PARTICLE_MATCHES = """
    WITH hit AS MATERIALIZED (
        SELECT source_revision_id, normalizer, clean_content FROM revision_text
        WHERE clean_content LIKE ANY(%(prefixes)s) OR %(q)s <%% clean_content
    )
    """ + _MATCHES_HEAD + """
      AND hit.clean_content ~ %(particle)s
    LIMIT %(limit)s
    """


def _matches_params(head: UUID, query: str, cut: int, limit: int, upto: int | None = None,
                    ids: list[UUID] | None = None) -> dict[str, Any]:
    return {"head": head, "q": query, "cut": cut, "limit": limit, "norm": normtext.active(),
            "upto": 2**31 - 1 if upto is None else upto, "ids": ids}


_HIT_WHERE = re.compile(r"FROM revision_text\s+WHERE ([^\n]*)")


def _head_first(sql: str) -> str:
    """`sql`'s lookup over the head's own revisions (`ids`) instead of the trigram index, the rest of the statement
    unchanged: the head filters after it still decide, so the matches are the same and no other chat's message is
    rechecked. The revisions are read first behind an `OFFSET 0` fence: left to the planner, the index path came back
    with its statistics and rechecked a 10,000-message chat for a 41-message one."""
    return _HIT_WHERE.sub(lambda m: "FROM (SELECT * FROM revision_text WHERE source_revision_id = ANY(%(ids)s::uuid[])"
                                    f" OFFSET 0) AS revision_text WHERE {m[1]}", sql, count=1)


def _head_ids(conn: psycopg.Connection, head: UUID, cut: int, upto: int | None = None) -> list[UUID] | None:
    """The revisions a lookup may find on the head (after the cut, up to `upto`), or None past HEAD_FIRST_MAX messages
    or HEAD_FIRST_CHARS characters: then the index-first lookup is the cheaper one."""
    rows = conn.execute(
        "SELECT am.source_revision_id AS id, coalesce(rt.clean_chars, 0) AS chars FROM active_membership am"
        " LEFT JOIN revision_text rt ON rt.source_revision_id = am.source_revision_id AND rt.normalizer = %s"
        " WHERE am.commit_id = %s AND am.position > %s AND am.position <= %s LIMIT %s",
        (normtext.active(), head, cut, 2**31 - 1 if upto is None else upto, HEAD_FIRST_MAX + 1)).fetchall()
    if len(rows) > HEAD_FIRST_MAX or sum(r["chars"] for r in rows) > HEAD_FIRST_CHARS:
        return None
    return [r["id"] for r in rows]


def _lexical_matches(conn: psycopg.Connection, head: UUID, query: str, cut: int, limit: int,
                     upto: int | None = None, ids: list[UUID] | None = None) -> list[UUID]:
    """Active head revisions the query matches (`<%`), at most `limit`: the statement stops there, after checking the
    trigram index's candidates up to that many head matches (candidates of other chats and earlier revisions are checked
    too, then left out), so a broad query is dropped by its slice or the timeout. Never prepared on the server: after
    five runs Postgres may plan a prepared statement without its parameters, and without the word it cannot tell that
    the trigram index is the narrow way in. Either slow plan took a keyword past its slice, which dropped it as if it
    were too common, and a replay could find what its request had not (ADR 0027)."""
    sql = _MATCHES if ids is None else _head_first(_MATCHES)
    return [r["id"] for r in conn.execute(sql, _matches_params(head, query, cut, limit, upto, ids),
                                          prepare=False).fetchall()]


def _lexical_candidates(conn: psycopg.Connection, head: UUID, ids: list[UUID], query: str,
                        previous_ai: str, replies: bool = False) -> list[dict[str, Any]]:
    """Score the matched revisions: the user's message, with the previous AI turn as a tiebreak."""
    if not ids:
        return []
    return conn.execute(
        """
        SELECT sr.id, am.position, am.turn, so.host_logical_id, rt.clean_content AS clean, sr.metadata->>'role' AS role,
               sr.metadata->>'name' AS name, s.user_score,
               s.user_score + %(w)s * CASE WHEN %(ai)s = '' THEN 0 ELSE word_similarity(%(ai)s, rt.clean_content) END AS score
        FROM active_membership am
        JOIN source_revision sr ON sr.id = am.source_revision_id
        JOIN source_object so ON so.id = sr.source_object_id
        JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
        CROSS JOIN LATERAL (SELECT word_similarity(%(q)s, rt.clean_content) AS user_score) s
        WHERE am.commit_id = %(head)s AND sr.id = ANY(%(ids)s)
        """ + REPLIES_ONLY + """
        ORDER BY score DESC, am.position DESC
        LIMIT %(limit)s
        """,
        {"head": head, "ids": ids, "q": query, "ai": previous_ai, "w": AI_TIEBREAK_WEIGHT, "limit": CANDIDATE_LIMIT,
         "norm": normtext.active(), "replies": replies},
    ).fetchall()


def _keyword_lexical(conn: psycopg.Connection, head: UUID, words: list[str], cut: int, timeout_ms: int,
                     upto: int | None = None, *, particles: bool = False,
                     head_ids: list[UUID] | None = None, replies: bool = False,
                     v21: bool = False, v22: bool = False) -> tuple[list[dict[str, Any]], str]:
    """The keyword route (ADR 0052): messages holding the message's keywords, scored by the keywords' rarity
    (log of messages over matches, summed), best first, and the trace mode: "on", "none" (no keyword), "too_broad"
    (every keyword dropped as too common) or "timeout". All keywords share one budget of `timeout_ms`.
    With particles, exact additions spend only each word's unused slice and follow the unchanged legacy list.
    """
    if not words:
        return [], "none"
    counted: list[int] = []

    def total() -> int:
        """The messages a keyword may be found in, counted as _lexical_matches filters them, once and only when a
        keyword matched (every revision has its normalized text, so that join is left out: 5–9 ms at 10,000)."""
        if not counted:
            counted.append(conn.execute(
                """
                SELECT count(*) AS n
                FROM active_membership am
                JOIN source_revision sr ON sr.id = am.source_revision_id
                WHERE am.commit_id = %(head)s AND sr.lifecycle = 'accepted'
                  AND am.position > %(cut)s AND am.position <= %(upto)s
                  AND coalesce(sr.metadata->>'disabled', '') NOT IN ('true', 'allBefore')
                  AND coalesce(sr.metadata->>'isComment', 'false') <> 'true'
                """, {"head": head, "cut": cut, "upto": 2**31 - 1 if upto is None else upto}).fetchone()["n"])
        return counted[0]

    deadline = time.perf_counter() + timeout_ms / 1000  # every statement of the route runs before it

    def within(most: float | None = None, *, threshold: float | None = None) -> None:
        """This connection's statement timeout: what is left of the route's budget (at most `most` ms)."""
        left = (deadline - time.perf_counter()) * 1000
        if left < 1:
            raise psycopg.errors.QueryCanceled()
        settings = {"statement_timeout": str(max(1, int(left if most is None else min(left, most))))}
        if threshold is not None:
            settings["pg_trgm.word_similarity_threshold"] = str(threshold)
        _apply(conn, settings)

    weights: dict[Any, float] = {}
    additions: dict[Any, float] = {}
    hits: dict[Any, int] = {}
    # Only complete, non-broad legacy lookups can supply a trustworthy combined
    # denominator. Each supplemental lookup spends the same word's unused slice.
    supplements: list[tuple[str, set[UUID], float]] = []
    found = dropped = 0
    try:
        with conn.transaction():  # savepoint: a cancelled statement does not abort the request
            previous = conn.execute("SELECT " + ", ".join(f"current_setting('{k}') AS \"{k}\""
                                                          for k in _RESTORED)).fetchone()
            _apply(conn, {"pg_trgm.word_similarity_threshold": str(KEYWORD_THRESHOLD), "enable_seqscan": "off",
                          "enable_indexscan": "off"})
            for word in words:
                started = time.perf_counter() if particles else 0.0
                try:
                    with conn.transaction():  # the original legacy lookup and its original slice
                        within(KEYWORD_SLICE_MS)
                        ids = _lexical_matches(conn, head, word, cut, BROAD_LIMIT + 1, upto, head_ids)
                except psycopg.errors.QueryCanceled:
                    if (deadline - time.perf_counter()) * 1000 < 1:
                        raise  # the route's budget, not the word's slice, ran out
                    found += 1
                    dropped += 1
                    continue
                remaining = KEYWORD_SLICE_MS - (time.perf_counter() - started) * 1000 if particles else 0.0
                if not ids:
                    if particles:
                        supplements.append((word, set(), remaining))
                    continue
                found += 1
                within()
                n = total()
                if len(ids) > BROAD_LIMIT or len(ids) * 2 > n:
                    dropped += 1
                    continue
                weight = math.log(n / len(ids))  # the original rarity and order are preserved
                for i in ids:
                    weights[i] = weights.get(i, 0.0) + weight
                    hits[i] = hits.get(i, 0) + 1
                if particles:
                    supplements.append((word, set(ids), remaining))
            if particles and len(weights) < CANDIDATE_LIMIT:
                for word, legacy_ids, remaining in supplements:
                    particle = (particle_lookup(word, v22=True) if v22
                                else (particle_lookup(word, v21=True) if v21 else particle_lookup(word)))
                    if particle is None or remaining < 1:
                        continue
                    prefixes, pattern = particle
                    started = time.perf_counter()
                    try:
                        with conn.transaction():  # losing an addition must not discard a valid legacy hit
                            within(remaining, threshold=PARTICLE_PREFILTER)
                            # Index-first even for a short head: kept to the head's revisions, the planner rechecks
                            # every one of them with the boundary pattern and the word's slice runs out.
                            params = _matches_params(head, word, cut, BROAD_LIMIT + 1, upto)
                            exact_ids = {r["id"] for r in conn.execute(
                                _PARTICLE_MATCHES, params | {"prefixes": prefixes, "particle": pattern},
                                prepare=False).fetchall()}
                            # A backend may deliver a result after its SQL timeout.
                            # Do not admit it beyond this word's remaining allowance.
                            finished = time.perf_counter()
                            if (finished - started) * 1000 >= remaining or (deadline - finished) * 1000 < 1:
                                raise psycopg.errors.QueryCanceled()
                    except psycopg.errors.QueryCanceled:
                        if (deadline - time.perf_counter()) * 1000 < 1:
                            raise
                        found += 1
                        dropped += 1
                        continue
                    if not exact_ids:
                        continue
                    found += 1
                    combined = legacy_ids | exact_ids
                    if len(combined) > BROAD_LIMIT:
                        dropped += 1  # already broad; no full-head count is needed
                        continue
                    within()
                    n = total()
                    if len(combined) * 2 > n:
                        dropped += 1
                        continue
                    weight = math.log(n / len(combined))
                    for i in exact_ids - weights.keys():
                        additions[i] = additions.get(i, 0.0) + weight
                        hits[i] = hits.get(i, 0) + 1
            rows = []
            if weights or additions:
                within()
                rows = conn.execute(
                    """
                    SELECT sr.id, am.position, am.turn, so.host_logical_id, rt.clean_content AS clean,
                           sr.metadata->>'role' AS role, sr.metadata->>'name' AS name
                    FROM active_membership am
                    JOIN source_revision sr ON sr.id = am.source_revision_id
                    JOIN source_object so ON so.id = sr.source_object_id
                    JOIN revision_text rt ON rt.source_revision_id = sr.id AND rt.normalizer = %(norm)s
                    WHERE am.commit_id = %(head)s AND sr.id = ANY(%(ids)s)
                    """ + REPLIES_ONLY, {"head": head, "ids": list(weights.keys() | additions.keys()),
                                         "norm": normtext.active(), "replies": replies}).fetchall()
            _apply(conn, dict(previous))
    except psycopg.errors.QueryCanceled:
        return [], "timeout"
    if not weights and not additions:
        return [], "too_broad" if found and dropped == found else "on"
    for r in rows:
        r["keyword_score"] = round((weights if r["id"] in weights else additions)[r["id"]], 4)
        r["keyword_hits"] = hits.get(r["id"], 1)
    if v22:
        # packet-v22: rank combined legacy + particle matches by IDF score so high-IDF Korean particle hits are not
        # buried behind lower-IDF legacy hits.
        rows.sort(key=lambda r: (-r["keyword_score"], r["id"] not in weights, -r["position"], str(r["id"])))
    else:
        # Keep the original list and weights first, then fill only its unused slots.
        # Within each tier: score, later message, id, independent of index scan order.
        rows.sort(key=lambda r: (r["id"] not in weights, -r["keyword_score"], -r["position"], str(r["id"])))
    return rows[:CANDIDATE_LIMIT], "on"


def fuse(lexical: list[dict[str, Any]], vector: list[dict[str, Any]], threshold: float,
         min_sim: float, keyword: list[dict[str, Any]] | None = None, *, v22: bool = False) -> list[dict[str, Any]]:
    """Reciprocal-rank fusion with abstention: a candidate needs a lexical or a vector signal above its bar, or a
    keyword hit (ADR 0052: the keyword route has its own bar, so a keyword-only hit is kept with vectors off).
    Under `v22=True`, multi-keyword exact hits (`keyword_hits >= 2`) receive a scale-free rarity bonus so mediocre
    single-word/vector overlaps do not evict multi-term exact answers, and RRF ties prefer exact word hits over
    recency alone."""
    merged: dict[Any, dict[str, Any]] = {}
    for rank, row in enumerate(lexical):
        item = merged.setdefault(row["id"], {**row, "sim": None, "rrf": 0.0})
        item["rrf"] += 1 / (RRF_K + rank + 1)
    for rank, row in enumerate(keyword or []):
        item = merged.setdefault(row["id"], {**row, "sim": None, "user_score": 0.0, "score": 0.0, "rrf": 0.0})
        item["keyword_score"] = row["keyword_score"]
        kw_hits = int(row.get("keyword_hits") or (1 if row.get("keyword_score") else 0))
        if kw_hits:
            item["keyword_hits"] = kw_hits
        base_rrf = 1 / (RRF_K + rank + 1)
        if v22 and kw_hits >= 2:
            # Scale-free boost for matching >= 2 distinct non-broad rare keywords: each additional rare
            # keyword acts as an independent lexical signal (2 hits -> 2.0x, 3+ hits -> 2.5x cap),
            # preventing mediocre single-word + low-sim hybrids from evicting exact multi-keyword hits.
            item["rrf"] += base_rrf * (1.0 + min(1.5, float(kw_hits - 1)))
        else:
            item["rrf"] += base_rrf
    for rank, row in enumerate(vector):
        item = merged.setdefault(row["id"], {**row, "user_score": 0.0, "score": 0.0, "rrf": 0.0})
        item["sim"] = float(row["sim"])
        item["text_start"], item["text_end"] = row["text_start"], row["text_end"]
        item["rrf"] += 1 / (RRF_K + rank + 1)
    kept = [m for m in merged.values()
            if float(m.get("user_score") or 0) >= threshold or (m.get("sim") is not None and m["sim"] >= min_sim)
            or float(m.get("keyword_score") or 0) > 0]
    if v22:
        kept.sort(
            key=lambda m: (
                round(m["rrf"], 12),
                float(m.get("keyword_score") or 0) > 0 or float(m.get("user_score") or 0) >= threshold,
                float(m.get("keyword_score") or 0),
                m["position"],
            ),
            reverse=True,
        )
    else:
        kept.sort(key=lambda m: (m["rrf"], m["position"]), reverse=True)
    return kept


def one_char_words(query: str) -> tuple[str, ...]:
    """The question's one-character words (책, 집, 돈, 3), which `keywords` drops; a lone Latin letter is no word here.
    packet-v12 breaks a tie of the excerpt's anchor sentence on them (PHASE-31 Q3)."""
    return tuple(dict.fromkeys(w for w in re.findall(r"\w+", query)
                               if len(w) == 1 and not (w.isascii() and not w.isdigit())))


def anchor_words(query: str, words: list[str], tie: tuple[str, ...]) -> tuple[list[str], tuple[str, ...]]:
    """packet-v15 (PHASE-35): the words an excerpt's best sentence is chosen by. A history cue's words (처음, 첫날,
    예전) say when the thing happened, not what it was: they leave the anchor words and only break a tie, as 처음 and
    첫 both do for a first cue (the story says 첫 빵 where the question says 처음). The question's one-syllable words
    break a tie only when they name something (빵, 달), not when they are FUNCTION_SYLLABLES."""
    when = [w for w in words if HISTORY_CUE.search(w)]
    cue_ties = tuple(dict.fromkeys(w for w in (*when, *(("처음", "첫") if FIRST_CUE.search(query) else ()))))
    return ([w for w in words if w not in when],
            tuple(dict.fromkeys((*cue_ties, *(w for w in tie if w not in FUNCTION_SYLLABLES)))))


def _keyword_only(c: dict[str, Any], options: RecallOptions) -> bool:
    """A candidate that only the keyword route admitted (fuse's other two bars not met)."""
    return (float(c.get("keyword_score") or 0) > 0 and float(c.get("user_score") or 0) < options.threshold
            and not (c.get("sim") is not None and c["sim"] >= options.vector_min_sim))


RERANK_DOC_PAD = 200  # packet-v21: characters of the message around the matched chunk the reranker reads


def rerank_doc(c: Mapping[str, Any]) -> str:
    """packet-v21: what the reranker reads of a candidate: the vector chunk it was found by (`text_start`…`text_end`),
    with up to RERANK_DOC_PAD characters around it, at most `rerank.MAX_DOC_CHARS`; the message's start for a candidate
    no chunk found (a lexical or keyword hit)."""
    clean = c.get("clean") or ""
    start, end = c.get("text_start"), c.get("text_end")
    if not isinstance(start, int) or not isinstance(end, int) or not 0 <= start < end:
        return clean[:rerank.MAX_DOC_CHARS]
    room = max(0, rerank.MAX_DOC_CHARS - (end - start))
    lo = max(0, start - min(RERANK_DOC_PAD, room // 2))
    return clean[lo:lo + rerank.MAX_DOC_CHARS]


def reranked_above(eligible: list[dict[str, Any]]) -> frozenset[str]:
    """packet-v21: the candidates the reranker put first or scored at least EXCERPT_FLOOR of its best (when its scores
    are not negative; a score of any sign keeps only the first)."""
    scored = [c for c in eligible if "rerank" in c]
    if not scored:
        return frozenset()
    best = float(scored[0]["rerank"])
    out = {str(scored[0]["id"])}
    if best > 0 and all(float(c["rerank"]) >= 0 for c in scored):
        out |= {str(c["id"]) for c in scored if float(c["rerank"]) >= EXCERPT_FLOOR * best}
    return frozenset(out)


SINGLE_ROUTE_PEAK_RRF = 1.0 / (RRF_K + 1)  # packet-v22 (K46): single-route rank-0 RRF cap


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-60.0, min(60.0, x))))


def excerpt_floor_v22(eligible: list[dict[str, Any]],
                      resting_fn: Callable[[dict[str, Any]], bool]) -> tuple[float, float]:
    """packet-v22 (PHASE-76, K46): returns `(rrf_floor, sim_floor)` where `rrf_floor` caps the RRF peak at a single
    route (`1 / (RRF_K + 1)`) so multi-route rank-0 overlap never starves pure-vector semantic hits, while `sim_floor`
    provides a mild relative vector quality guard (`EXCERPT_FLOOR * best_sim`) when un-reranked."""
    awake = [c for c in eligible if not resting_fn(c)]
    best_rrf = max((float(c["rrf"]) for c in awake), default=0.0)
    best_sim = max((float(c["sim"]) for c in awake if c.get("sim") is not None), default=0.0)
    return EXCERPT_FLOOR * min(best_rrf, SINGLE_ROUTE_PEAK_RRF), EXCERPT_FLOOR * best_sim


def reranked_above_v22(eligible: list[dict[str, Any]]) -> frozenset[str]:
    """packet-v22 (PHASE-76): `reranked_above` extended for mixed/negative cross-encoder logits via logistic sigmoid
    (`sig(s) >= EXCERPT_FLOOR * sig(best)`), preserving exact linear ratio for non-negative probability rerankers."""
    scored = [c for c in eligible if "rerank" in c]
    if not scored:
        return frozenset()
    best = float(scored[0]["rerank"])
    out = {str(scored[0]["id"])}
    if best > 0 and all(float(c["rerank"]) >= 0 for c in scored):
        out |= {str(c["id"]) for c in scored if float(c["rerank"]) >= EXCERPT_FLOOR * best}
    else:
        best_sig = _sigmoid(best)
        out |= {str(c["id"]) for c in scored if _sigmoid(float(c["rerank"])) >= EXCERPT_FLOOR * best_sig}
    return frozenset(out)


def rerank_doc_v22(c: Mapping[str, Any], anchor: str, words: list[str],
                   tie: tuple[str, ...] = (), nouns: tuple[str, ...] = (), *, numeric: bool = False) -> str:
    """packet-v22 (PHASE-76): anchor-centered reranker document window (`<= MAX_DOC_CHARS`).
    Uses the matched vector chunk unless the full turn outranks it on `anchor_rank`; for lexical/keyword hits (and
    chunk-outranked hybrids), centers the window around `best_anchor_span` instead of truncating `clean[:1000]`."""
    clean = c.get("clean") or ""
    if len(clean) <= rerank.MAX_DOC_CHARS:
        return clean
    start, end = c.get("text_start"), c.get("text_end")
    if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(clean):
        chunk = clean[start:end]
        if not ((words or nouns) and anchor_rank(clean, nouns, words, v22=True) > anchor_rank(chunk, nouns, words, v22=True)):
            room = max(0, rerank.MAX_DOC_CHARS - (end - start))
            lo = max(0, start - min(RERANK_DOC_PAD, room // 2))
            return clean[lo:lo + rerank.MAX_DOC_CHARS]
    span = best_anchor_span(clean, anchor, words, tie, numeric=numeric)
    if span is None:
        return clean[:rerank.MAX_DOC_CHARS]
    mid = (span[0] + span[1]) // 2
    lo = max(0, min(len(clean) - rerank.MAX_DOC_CHARS, mid - rerank.MAX_DOC_CHARS // 2))
    return clean[lo:lo + rerank.MAX_DOC_CHARS]


def _unextracted(conn: psycopg.Connection, head: UUID, ids: list[Any], extractor_key: str,
                 known_at: datetime | None = None) -> set[str]:
    """The revisions among `ids` whose turn on the head the generation has not extracted (PHASE-33 Q5). A turn is
    extracted once, on its last message, for every message of it; an extraction of the turn as it was before an edit
    (another window, ADR 0008) does not count, as `readmodel.membership` counts it. With `known_at`, as of an earlier
    request (a replay): an extraction written since does not count, one discarded since still does. An extraction of a
    carry-on peer of the generation (`generations.peers`: it differs only in `revision` or `normalizer`, PHASE-66
    part 5) counts as its own: a revision bump leaves no turn unextracted."""
    return {str(r["id"]) for r in conn.execute(
        """
        SELECT am.source_revision_id AS id FROM active_membership am
        WHERE am.commit_id = %(head)s AND am.source_revision_id = ANY(%(ids)s)
          AND NOT EXISTS (SELECT 1 FROM active_membership t JOIN extraction x ON x.source_revision_id = t.source_revision_id
                           AND x.window_hash = t.turn_hash
                          WHERE t.commit_id = %(head)s AND t.turn = am.turn AND t.turn_hash IS NOT NULL
                            AND x.extractor_key = ANY(%(keys)s)
                            AND x.created_at <= coalesce(%(at)s::timestamptz, now())
                            AND (x.discarded_at IS NULL OR x.discarded_at > coalesce(%(at)s::timestamptz, now())))
        """, {"head": head, "ids": ids, "keys": generations.peers(conn, extractor_key), "at": known_at},
        prepare=False).fetchall()}


def _last_position(conn: psycopg.Connection, head: UUID, upto: int | None) -> int | None:
    row = conn.execute("SELECT max(position) AS p FROM active_membership WHERE commit_id = %s AND position <= %s",
                       (head, 2**31 - 1 if upto is None else upto)).fetchone()
    return row["p"] if row else None


def _head_turn(conn: psycopg.Connection, head: UUID, upto: int | None = None) -> int | None:
    """The turn of the head's last message (as of `upto`): the turn a request answers."""
    return conn.execute("SELECT max(turn) AS t FROM active_membership WHERE commit_id = %s AND position <= %s",
                        (head, 2**31 - 1 if upto is None else upto)).fetchone()["t"]


def _window_start(conn: psycopg.Connection, head: UUID, in_context: set[str], upto: int | None) -> int | None:
    """The lowest head position (as of `upto`) of a message in context: where the chat window starts (ADR 0056)."""
    return conn.execute(
        "SELECT min(am.position) AS p FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
        " JOIN source_object so ON so.id = sr.source_object_id WHERE am.commit_id = %s AND am.position <= %s"
        " AND so.host_logical_id = ANY(%s)", (head, 2**31 - 1 if upto is None else upto, sorted(in_context))).fetchone()["p"]


def _head_last(conn: psycopg.Connection, head: UUID, upto: int | None) -> str | None:
    """Host id of the head's last message (as of `upto`)."""
    row = conn.execute(
        "SELECT so.host_logical_id FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
        " JOIN source_object so ON so.id = sr.source_object_id WHERE am.commit_id = %s AND am.position <= %s"
        " ORDER BY am.position DESC LIMIT 1", (head, 2**31 - 1 if upto is None else upto)).fetchone()
    return row["host_logical_id"] if row else None
