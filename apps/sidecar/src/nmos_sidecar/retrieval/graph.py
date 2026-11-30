"""Read-Time 2-Hop entity & cause_links graph expansion (packet-v22, Phase 76, 0 DB migrations).

Layer 3 submodule of `nmos_sidecar.retrieval`: imports only from L0 (`options`), L1 (`casting`),
and L2 (`gating`). Operates strictly in memory over the already-cached `memory_view` (`facts`,
`resolution`, and each row's `cause_event`) without mutating any cached dict.

Security invariant (zero secret leakage by construction):
- No bridge fact may cross a negative, disputed, private, hidden, guise-hidden, narrator-unknown,
  limited-knowledge, persona, or owner-excluded boundary.
- No destination fact injected by 2-Hop may be private, hidden, limited-knowledge, guise-hidden,
  narrator-unknown, negative, or disputed.
- 2-Hop rows are NEVER added to `g.named` (always supportive) and are skipped on small talk.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from ..entities import norm
from ..facts import NOW, NOW_V21, STANDING, WHY_V22, asked_predicates, fact_text
from .. import scene
from ..threads import similarity

from .options import Gathered, RecallOptions
from .casting import _side_names
from .gating import _private, guise_row

TWO_HOP_MAX = 4
TWO_HOP_ENTITY_SEEDS_MAX = 6
TWO_HOP_CAUSE_SCORE = 0.65
TWO_HOP_ENTITY_SCORE = 0.55

BRIDGE_PREDICATES = frozenset({
    "member_of",
    "possesses",
    "located_in",
    "lives_in",
    "contained_in",
    "relationship",
    "role_toward",
    "holds_rank",
    "cover_identity",
})

_CORE_DEST_PREDICATES = NOW | NOW_V21 | STANDING | frozenset({
    "identity",
    "holds_rank",
    "member_of",
    "possesses",
    "located_in",
})


def _entity_id(row: Mapping[str, Any], role: str) -> str | None:
    ent = row.get(f"{role}_entity")
    if isinstance(ent, Mapping) and ent.get("id"):
        return str(ent["id"])
    return None


def _is_safe_row(row: dict[str, Any], view: Mapping[str, Any], cast: dict[str, str], r: Any,
                 options: RecallOptions) -> bool:
    """Strict safety filter for both 2-Hop bridges and 2-Hop destinations."""
    if row.get("polarity") == "negative" or row.get("disputed_by"):
        return False
    if row.get("gone") or row.get("toward_guise"):
        return False
    if row.get("knowledge") == "limited" or row.get("hidden_from") or row.get("known_by"):
        return False
    if row.get("knowledge_scope") not in (None, "", "public", "shared"):
        return False
    if options.narrator and not scene.narrator_knows(row, options.narrator, r):
        return False
    guised = guise_row(row, view) if view.get("disguises") else row
    if guised.get("knowledge") == "limited" or guised.get("hidden_from") or guised.get("known_by"):
        return False
    if _private(guised, cast, r, True):
        return False
    return True


def _query_seed_entities(view: Mapping[str, Any], r: Any, query: str,
                         aliases: Mapping[str, frozenset[str]] | None,
                         excluded: frozenset[str], persona_id: str | None) -> set[str]:
    """Entity IDs explicitly named in `query` (excluding persona and owner-excluded entities)."""
    q = norm(query)
    if not q:
        return set()
    seeds: set[str] = set()
    for ent in view.get("entities") or ():
        eid = str(ent.get("id") or "")
        if not eid or eid == persona_id or eid in excluded:
            continue
        names = {norm(n) for n in (ent.get("names") or [ent.get("name")]) if n}
        if aliases:
            names |= {v for n in list(names) for v in aliases.get(n, ())}
        if any(len(n) >= 2 and n in q for n in names):
            seeds.add(eid)
    # Also seed from resolved entity mentions on directly matched facts (e.g., item/place aliases).
    if not seeds:
        for f in view.get("facts") or ():
            for role in ("subject", "object"):
                eid = _entity_id(f, role)
                if not eid or eid == persona_id or eid in excluded:
                    continue
                if any(n in q for n in _side_names(f, role, r, aliases)):
                    seeds.add(eid)
    return seeds


def _index_events(facts: list[dict[str, Any]]) -> dict[tuple[int, str], dict[str, Any]]:
    """Index event rows by `(position, fact_text)` without mutating cached `cause_event` dicts."""
    idx: dict[tuple[int, str], dict[str, Any]] = {}
    for f in facts:
        if f.get("predicate") != "event":
            continue
        pos = f.get("position")
        if not isinstance(pos, int):
            continue
        idx.setdefault((pos, fact_text(f)), f)
        idx.setdefault((pos, fact_text(f, strip_valueless=True)), f)
        val = f.get("value")
        if val:
            idx.setdefault((pos, str(val)), f)
    return idx


def expand_two_hop(
    view: Mapping[str, Any],
    r: Any,
    query: str,
    in_context: set[str],
    selected_1hop: list[dict[str, Any]],
    claimed: Collection[Any],
    g: Gathered,
    options: RecallOptions,
    aliases: Mapping[str, frozenset[str]] | None = None,
    hard_rest: frozenset[tuple[str, str]] = frozenset(),
) -> list[dict[str, Any]]:
    """Pure Read-Time 2-Hop entity and `cause_links` graph recall (packet-v22, 0 DB migrations).

    Returns up to `TWO_HOP_MAX` safe, supportive destination facts not already in `selected_1hop`,
    `claimed`, `in_context`, or `hard_rest`, ordered by relevance score descending.
    """
    if r is None or options.facts_limit <= 0 or not query.strip():
        return []
    all_facts: list[dict[str, Any]] = list(view.get("facts") or ())
    if not all_facts:
        return []

    raw_excl = view.get("excluded") or {}
    # PHASE-47: scope="cast" leaves the entity out of <Cast> while keeping all its facts; only scope="memory" excludes
    # an entity from memory/graph traversal.
    if isinstance(raw_excl, Mapping):
        excluded = frozenset(
            str(eid) for eid, meta in raw_excl.items()
            if not isinstance(meta, Mapping) or meta.get("scope") == "memory"
        )
    else:
        excluded = frozenset(str(eid) for eid in raw_excl)
    persona_ent = r.entity("character", "{{user}}")
    persona_id = str(persona_ent["id"]) if persona_ent and persona_ent.get("id") else None

    already = {f["id"] for f in selected_1hop} | set(claimed)
    candidates: dict[Any, tuple[float, int, dict[str, Any]]] = {}

    def consider(row: dict[str, Any], score: float) -> None:
        rid = row.get("id")
        if rid in already:
            return
        if row.get("host_logical_id") in in_context and not row.get("held_off"):
            return
        if hard_rest and ("fact", str(rid)) in hard_rest:
            return
        if not _is_safe_row(row, view, g.cast, r, options):
            return
        sid = _entity_id(row, "subject")
        oid = _entity_id(row, "object")
        if (sid and sid in excluded) or (oid and oid in excluded):
            return
        prev = candidates.get(rid)
        if prev is None or score > prev[0]:
            candidates[rid] = (score, int(row.get("position") or 0), row)

    # Path A: cause_links event hop from safe selected 1-hop rows.
    why_boost = 0.15 if WHY_V22.search(query) else 0.0
    event_index = _index_events(all_facts)
    if event_index:
        for src in selected_1hop:
            ce = src.get("cause_event")
            if not isinstance(ce, Mapping):
                continue
            if not _is_safe_row(src, view, g.cast, r, options):
                continue
            pos = ce.get("position")
            txt = ce.get("text")
            if not isinstance(pos, int) or not isinstance(txt, str):
                continue
            ev = event_index.get((pos, txt))
            if ev is not None:
                consider(ev, TWO_HOP_CAUSE_SCORE + why_boost)

    # Path B: Entity 2-Hop traversal (query-seeded Hop-1 -> safe bridge -> Hop-2 destination facts).
    seeds = _query_seed_entities(view, r, query, aliases, excluded, persona_id)
    if seeds:
        hop2_weights: dict[str, float] = {}
        for b in all_facts:
            if b.get("predicate") not in BRIDGE_PREDICATES:
                continue
            if not _is_safe_row(b, view, g.cast, r, options):
                continue
            sid = _entity_id(b, "subject")
            oid = _entity_id(b, "object")
            if not sid or not oid or sid == oid:
                continue
            if sid in excluded or oid in excluded or sid == persona_id or oid == persona_id:
                continue
            target: str | None = None
            if sid in seeds and oid not in seeds:
                target = oid
            elif oid in seeds and sid not in seeds:
                target = sid
            if target is not None:
                w = 1.0 + (0.2 if b["id"] in already else 0.0)
                if w > hop2_weights.get(target, 0.0):
                    hop2_weights[target] = w

        if hop2_weights:
            top_hop2 = {
                eid
                for eid, _ in sorted(hop2_weights.items(), key=lambda kv: (-kv[1], kv[0]))[:TWO_HOP_ENTITY_SEEDS_MAX]
            }
            asked = asked_predicates(query, ontology=True, v22=True)
            for d in all_facts:
                if d.get("predicate") == "event" and d.get("salience") == "minor":
                    continue
                sid = _entity_id(d, "subject")
                oid = _entity_id(d, "object")
                if sid not in top_hop2 and oid not in top_hop2:
                    continue
                if sid in seeds or oid in seeds:
                    continue  # 1-hop already scored this fact directly
                score = TWO_HOP_ENTITY_SCORE
                pred = d.get("predicate")
                if pred in asked:
                    score += 0.20
                elif pred in _CORE_DEST_PREDICATES:
                    score += 0.10
                score += 0.15 * similarity(query, fact_text(d, strip_valueless=True))
                consider(d, score)

    if not candidates:
        return []
    ranked = sorted(candidates.values(), key=lambda x: (x[0], x[1]), reverse=True)
    return [row for _, _, row in ranked[:TWO_HOP_MAX]]
