"""Cross-language HTML / `safeFragment` contract between sidecar embedded renderers and the plugin (PHASE-73 W1-4).

Generates and verifies `fixtures/unit/panel-html-contract-v1.json`, which the plugin test suite
(`adapters/pocketrisu-plugin/test/panel-html-contract.test.ts`) feeds directly into `safeFragment()` to guarantee
zero dropped elements and zero stripped attributes across every embedded panel screen.

Run `UPDATE_VECTORS=1 uv run pytest tests/test_panel_html_contract.py` to refresh the committed fixture after
intentional markup changes.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any

from nmos_sidecar import inspector, memorymap, views

CONTRACT_PATH = Path(__file__).resolve().parents[3] / "fixtures/unit/panel-html-contract-v1.json"

CID = "0190f3a4-1b2c-7d3e-8f40-123456789abc"
HANA = "0190f3a4-1b2c-7d3e-8f40-000000000001"
MINA = "0190f3a4-1b2c-7d3e-8f40-000000000002"
SWORD = "0190f3a4-1b2c-7d3e-8f40-000000000003"
HARBOR = "0190f3a4-1b2c-7d3e-8f40-000000000004"
REP1 = "0190f3a4-1b2c-7d3e-8f40-0000000000a1"
REP2 = "0190f3a4-1b2c-7d3e-8f40-0000000000a2"
REP3 = "0190f3a4-1b2c-7d3e-8f40-0000000000a3"
BATCH1 = "0190f3a4-1b2c-7d3e-8f40-0000000000b1"
TS = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)

UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

SCHEMA: dict[str, Any] = {
    "version": 1,
    "tags": sorted([
        "A", "B", "BR", "DETAILS", "DIV", "H1", "H2", "P", "PRE",
        "SPAN", "STRONG", "SUMMARY", "TABLE", "TBODY", "TD", "TH", "THEAD", "TR",
    ]),
    "acts": sorted(["backup", "notes", "retry", "settings"]),
    "section_id_regex": r"^s-[a-z_]{1,24}$",
    "repair_kinds": sorted([
        "alias_join", "attention_dismiss", "branch_inherit", "entity_exclude", "entity_note",
        "fact_add", "fact_correct", "fact_hidden", "fact_lock", "fact_restore", "fact_retract",
        "secret_found_out", "secret_keep", "state_dismiss", "thread_close", "thread_reopen",
        "told_retract", "undo", "undo_batch",
    ]),
    "bulk_kinds": sorted([
        "attention_dismiss", "fact_lock", "fact_restore", "fact_retract", "state_dismiss", "thread_close",
    ]),
    "attributes": sorted([
        "aria-hidden", "class", "data-act", "data-bulk", "data-canon", "data-cat",
        "data-k", "data-l", "data-o", "data-p", "data-repair", "data-s",
        "data-span", "data-v", "data-w", "data-who", "href", "id", "open", "title",
    ]),
}


def _sample_entities() -> list[dict[str, Any]]:
    return [
        {"id": HANA, "type": "character", "name": "Hana", "names": ["Hana", "Harbor Keeper"],
         "mentions": 12, "persona": False, "aliases": [{"name": "Hana", "other": "Harbor Keeper", "turn": 2}],
         "links": []},
        {"id": MINA, "type": "character", "name": "Mina", "names": ["Mina"],
         "mentions": 9, "persona": True, "aliases": [], "links": []},
        {"id": SWORD, "type": "item", "name": "Silver Key", "names": ["Silver Key"], "mentions": 4,
         "aliases": [], "links": []},
        {"id": HARBOR, "type": "place", "name": "North Harbor", "names": ["North Harbor"], "mentions": 5,
         "aliases": [], "links": []},
    ]


def _sample_facts() -> list[dict[str, Any]]:
    return [
        {
            "id": 101, "predicate": "location", "subject": "Hana", "object": None, "value": "North Harbor",
            "polarity": "positive", "turn": 3, "position": 5, "text": "Hana is at North Harbor",
            "canon": False, "owner": False,
            "subject_entity": {"id": HANA, "name": "Hana", "type": "character"},
            "history": [
                {"turn": 1, "position": 1, "predicate": "location", "polarity": "positive",
                 "subject": "Hana", "value": "Old Tower", "outcome": "superseded", "closed_turn": 3},
                {"turn": 3, "position": 5, "predicate": "location", "polarity": "positive",
                 "subject": "Hana", "value": "North Harbor", "outcome": "current"},
            ],
        },
        {
            "id": 102, "predicate": "relationship", "subject": "Hana", "object": "Mina", "value": "allies",
            "polarity": "positive", "turn": 4, "position": 7, "text": "Hana and Mina are allies",
            "canon": False, "owner": True, "repair": REP1,
            "subject_entity": {"id": HANA, "name": "Hana", "type": "character"},
            "object_entity": {"id": MINA, "name": "Mina", "type": "character"},
            "history": [
                {"turn": 2, "position": 3, "predicate": "relationship", "polarity": "positive",
                 "subject": "Hana", "object": "Mina", "value": "strangers", "outcome": "superseded", "closed_turn": 4},
                {"turn": 4, "position": 7, "predicate": "relationship", "polarity": "positive",
                 "subject": "Hana", "object": "Mina", "value": "allies", "outcome": "current"},
            ],
        },
        {
            "id": 103, "predicate": "possesses", "subject": "Hana", "object": "Silver Key", "value": "held",
            "polarity": "positive", "turn": 5, "position": 9, "text": "Hana holds Silver Key", "canon": False,
            "subject_entity": {"id": HANA, "name": "Hana", "type": "character"},
            "object_entity": {"id": SWORD, "name": "Silver Key", "type": "item"},
            "history": [{"turn": 5, "position": 9, "predicate": "possesses", "polarity": "positive",
                         "subject": "Hana", "object": "Silver Key", "value": "held", "outcome": "current"}],
        },
        {
            "id": 104, "predicate": "event", "subject": "Mina", "object": None, "value": "signed the harbor pact",
            "salience": "major", "polarity": "positive", "turn": 6, "position": 11,
            "text": "Mina signed the harbor pact",
            "subject_entity": {"id": MINA, "name": "Mina", "type": "character"},
            "participants": ["Hana", "Mina"],
            "participant_entities": [
                {"name": "Hana", "type": "character", "entity": {"id": HANA, "name": "Hana", "type": "character"}},
                {"name": "Mina", "type": "character", "entity": {"id": MINA, "name": "Mina", "type": "character"}},
            ],
            "history": [{"turn": 6, "position": 11, "predicate": "event", "polarity": "positive",
                         "subject": "Mina", "value": "signed the harbor pact", "outcome": "current"}],
        },
        {
            "id": 105, "predicate": "addresses", "subject": "Hana", "object": "Mina", "value": "Captain",
            "address_condition": "public", "polarity": "positive", "turn": 6, "position": 12,
            "subject_entity": {"id": HANA, "name": "Hana", "type": "character"},
            "object_entity": {"id": MINA, "name": "Mina", "type": "character"},
            "history": [{"turn": 6, "position": 12, "predicate": "addresses", "polarity": "positive",
                         "subject": "Hana", "object": "Mina", "value": "Captain",
                         "address_condition": "public", "outcome": "current"}],
        },
    ]


def _sample_threads() -> list[dict[str, Any]]:
    return [
        {"id": 201, "kind": "promise", "by": "Hana", "to": "Mina", "text": "return the ledger before dawn",
         "turn": 4, "status": "open", "closed_by": None, "horizon": "arc"},
        {"id": 202, "kind": "plan", "by": "Mina", "to": "Hana", "text": "meet at the lighthouse",
         "turn": 2, "status": "fulfilled",
         "closed_by": {"predicate": "event", "subject": "Mina", "value": "met at the lighthouse",
                       "evidence": "met at the lighthouse", "turn": 5},
         "closed_turn": 5},
    ]


def _sample_secrets() -> list[dict[str, Any]]:
    return [
        {"id": 301, "text": "Hana hid the cipher under the pier", "turn": 3,
         "holders": ["Hana"], "kept_from": ["Mina"], "open": ["Mina"], "ended": {}},
        {"id": 302, "text": "Hana stole the harbor seal", "turn": 2,
         "holders": ["Hana"], "kept_from": ["Mina"], "open": [],
         "ended": {"Mina": {"turn": 7, "evidence": "Mina found the harbor seal"}}},
    ]


def render_fragments() -> dict[str, str]:
    conv = {"id": CID, "host_chat_ref": "chat-1", "host_chat_name": "Harbor Arc",
            "host_character_name": "Hana", "host": "pocketrisu", "head_commit_id": CID,
            "messages": 14, "commits": 3, "branched_from_host_chat_ref": None, "last_retrieval": TS,
            "message_count": 14, "turn_count": 7, "updated_at": TS, "created_at": TS}
    entities = _sample_entities()
    ent_map = {"hana": HANA, "harbor keeper": HANA, "mina": MINA}
    facts = _sample_facts()
    threads = _sample_threads()
    secrets = _sample_secrets()
    pairs = inspector.pairs([f for f in facts if f["predicate"] in ("relationship", "role_toward", "feels_toward", "addresses")])
    beliefs = [{"id": 401, "subject": "Mina", "value": "the lighthouse is abandoned", "turn": 5,
                "subject_entity": {"id": MINA, "name": "Mina", "type": "character"}}]
    forgotten = [{"id": 402, "subject": "Hana", "value": "the old dock code", "turn": 6,
                  "subject_entity": {"id": HANA, "name": "Hana", "type": "character"}}]
    disguises = [{"id": 403, "subject": "Hana", "value": "dock worker", "known_by": ["Mina"], "turn": 5,
                  "subject_entity": {"id": HANA, "name": "Hana", "type": "character"}}]
    told = [{"id": 501, "about": "cipher", "text": "Hana told Mina about the pier", "turn": 7,
             "steps": [{"by": "Hana", "to": "Mina", "turn": 7, "id": 501}]}]
    repairs_rows = [
        {"id": REP1, "kind": "fact_correct", "target": {"predicate": "relationship", "subject": "Hana", "object": "Mina"},
         "value": {"value": "allies"}, "note": "confirmed", "created_at": TS, "removed_at": None,
         "batch_id": BATCH1, "applied": "102"},
    ]
    queue = inspector._attention(
        {"threads": threads, "unmatched": [], "conflicts": [], "ambiguous": [],
         "dropped": [{"id": 601, "turn": 2, "predicate": "location", "subject": "Hana", "value": "Old Tower",
                      "text": "Hana was at Old Tower"}],
         "endings": {"automatic": [], "held": [], "aliases_held": [
             {"id": 701, "subject": "Hana", "value": "Harbor Keeper", "turn": 4}]},
         "state_flags": []},
        repairs_rows, 7, "ko",
    )
    conv_meta = {"id": CID, "name": "Harbor Arc", "character": "Hana", "turns": 7}

    fragments: dict[str, str] = {}

    hub_payload = {
        "conv": conv_meta,
        "working": {"state": "ok", "all_off": False, "no_extraction": False, "failed": 0, "pending": 0,
                    "reply": {"placed": 4, "ms": 38, "tokens": 210,
                              "lines": [{"kind": "fact", "text": "Hana is at North Harbor", "echoed": True}]}},
        "memory": {"cast": 2, "open": 1, "stale": 0, "changed": 1,
                   "now": ["Hana · North Harbor"], "threads": [threads[0]]},
        "work": {"extraction": {"done": 7, "due": 7}, "embeddings": {"done": 14, "due": 14},
                 "summaries": 1, "pending": 0},
        "attention": len(queue),
        "usage": {"calls": 3},
        "chats": 2,
    }
    fragments["views_hub"] = views.hub(hub_payload, "ko", map_=True, compact=False)
    fragments["views_hub_compact"] = views.hub(hub_payload, "ko", map_=True, compact=True)

    mem_payload = {
        "conv": conv_meta,
        "now": [{"name": "Hana", "said": ["North Harbor"]}],
        "threads": [threads[0]], "stale": 0, "pairs": pairs,
        "story": {"text": "Hana and Mina met at North Harbor.", "first_turn": 1, "last_turn": 6},
        "scenes": [{"text": "Turns 1-6: Harbor pact.", "first_turn": 1, "last_turn": 6}],
        "secrets": secrets, "changes": [{"fact": facts[0], "old": "Old Tower", "new": "North Harbor"}],
        "facts": len(facts), "attention": len(queue), "entities": ent_map,
        "beliefs": beliefs, "forgotten": forgotten,
        "next_summary": {"first_turn": 7, "last_turn": 12, "ready_turn": 13, "remaining": 5},
    }
    fragments["views_memory"] = views.memory(mem_payload, "ko", map_=True, rich=False)
    fragments["views_memory_rich"] = views.memory(mem_payload, "ko", map_=True, rich=True)

    person_payload = {
        "conv": conv_meta,
        "entity": {"id": HANA, "name": "Hana", "names": ["Hana", "Harbor Keeper"], "persona": False,
                   "excluded": None, "pinned": None, "note": {"id": REP2, "text": "Always carries lantern."}},
        "now": ["North Harbor"], "pairs": pairs, "threads": [threads[0]],
        "knows": secrets, "kept": [], "marks": [(3, False, "North Harbor", "location"), (6, True, "pact", "event")],
        "first": 0, "last": 7, "entities": ent_map,
        "facts": [facts[0], facts[1], facts[3], facts[4]], "held": [facts[2]],
        "disguises": disguises, "characters": [{"id": HANA, "name": "Hana"}, {"id": MINA, "name": "Mina"}],
        "beliefs": beliefs, "forgotten": forgotten, "told": told,
    }
    with inspector.turn_links(CID, None, "ko"):
        fragments["views_person"] = views.person(person_payload, "ko", rich=False, embed=True)
        fragments["views_person_rich"] = views.person(person_payload, "ko", rich=True, embed=True)

        explore_payload = {
            "conv": conv_meta, "facts": facts, "pairs": pairs, "threads": threads, "secrets": secrets,
            "beliefs": beliefs, "forgotten": forgotten, "disguises": disguises, "told": told,
            "items": [{"item": "Silver Key", "history": [facts[2]]}],
            "entities": entities, "entities_map": ent_map, "pins": [],
            "entity_notes": [{"entity_id": HANA, "repair": REP2, "text": "Always carries lantern."}],
            "excluded": {},
            "canon_rows": [{"key": "card:description", "label": "Hana card", "hash": "abc", "chars": 40,
                            "active": True, "updated_at": TS}],
            "canon_history": {}, "canon_held": {}, "canon_read": {"card:description": {"facts": 1}},
        }
        fragments["views_explore"] = views.explore(explore_payload, "ko", embed=True)

        attention_payload = {
            "conv": conv_meta, "queue": queue, "conflicts": [], "repairs": repairs_rows,
            "owned_facts": {102: REP1},
        }
        fragments["views_attention"] = views.attention(attention_payload, "ko", embed=True)

    working_payload = {
        "conv": {"id": CID, "name": "Harbor Arc"},
        "reply": {"at": TS.isoformat(), "ms": 42, "tokens": 180,
                  "lines": [{"kind": "fact", "text": "Hana is at North Harbor", "placed": True, "echoed": True}]},
        "work": {"extraction": {"compiled": 7, "eligible": 7, "pending": 0, "failed": 0},
                 "embeddings": {"embedded": 14, "eligible": 14, "pending": 0, "failed": 0},
                 "summaries": {"pending": 0, "failed": 0, "produced": 1},
                 "canon": {"read": 1, "total": 1, "pending": 0, "failed": 0}},
        "errors": [],
        "usage": {"calls": 3, "input": 1200, "output": 300},
    }
    fragments["views_working"] = views.working(working_payload, "ko")
    fragments["views_chats"] = views.chats([{**conv, "failed": 1}], "ko", current=CID)
    map_view = {"entities": entities, "facts": facts, "threads": threads, "secrets": secrets,
                "ambiguous": [], "excluded": {}, "told": told}
    fragments["views_memory_map"] = views.memory_map({
        "conv": conv_meta,
        "map": memorymap.build(map_view, 7, ["Hana"]),
        "entities": ent_map, "told": told,
    }, "ko", focus=None, page=False)

    fragments["inspector_index"] = inspector.index(
        [conv], None, jobs={"queued": 1, "running": 0, "done": 10, "dead": 1},
        gens={"extraction": {"key": "extract-v21:test", "model": "m", "endpoint": "https://llm.example"},
              "embeddings": {"key": "embed-v1:test", "model": "e", "endpoint": "https://emb.example"},
              "summaries": {"key": "sum-v1:test", "model": "m", "endpoint": "https://llm.example"}},
        extraction={CID: {"compiled": 7, "eligible": 7, "pending": 0, "failed": 0}},
        embeddings={CID: {"embedded": 14, "eligible": 14, "pending": 0, "failed": 0}},
        lang="ko", embed=True, plugin={"expected": "0.7.0", "seen": []}, version="0.7.0",
        errors=[{"kind": "extract", "status": "dead", "attempts": 3, "updated_at": TS, "error": "timeout"}],
    )
    fragments["inspector_model_calls"] = inspector.model_calls(
        [{"at": TS.isoformat(), "kind": "extract", "outcome": "ok", "http_status": 200, "ms": 120,
          "usage": {"input": 400, "output": 80}, "endpoint": "https://llm.example", "model": "m", "error": None}],
        {"minutes": 60, "total": 1, "ok": 1, "failed": 0, "by_fault": {}, "median_ms": 120,
         "last_ok_at": TS.isoformat(), "last_failed_at": None},
        None, lang="ko", embed=True,
    )

    usage_block = {
        "generations": [
            {"kind": "extract", "key": "extract-v21:test", "model": "m", "active": True,
             "calls": 3, "input": 1200, "input_reported": 3, "output": 300, "output_reported": 3,
             "cached": 100, "cached_reported": 3, "reported": 3, "not_recorded": 0},
        ],
        "total": {"calls": 3, "input": 1200, "input_reported": 3, "output": 300, "output_reported": 3,
                  "cached": 100, "cached_reported": 3, "reported": 3, "not_recorded": 0},
    }

    with inspector.turn_links(CID, None, "ko"):
        fragments["inspector_detail"] = inspector.detail(
            conv,
            state=[],
            members=[{"position": 0, "turn": 1, "role": "user", "lifecycle": "accepted", "disabled": "", "length": 40,
                      "clean_chars": 40, "extracted_chars": 40, "embedded_chars": 40,
                      "revision_id": REP1, "host_logical_id": "m0", "preview": "Hello"}],
            commits=[{"id": CID, "seq": 1, "reason": "initial", "changes": 14, "kinds": "append",
                      "created_at": TS}],
            traces=[{"id": REP3, "created_at": TS, "query": "Where is Hana?", "token_estimate": 180,
                     "candidates": 6, "selected": 2, "excluded": 1,
                     "latency_ms": {"sidecar_total": 40, "placed": {"fact": 2}}, "freshness": "fresh"}],
            facts=facts, token=None,
            coverage={"extraction": {"compiled": 7, "eligible": 7,
                                     "generation": {"key": "extract-v21:test", "model": "m", "endpoint": "https://llm.example"}},
                      "embeddings": {"embedded": 14, "eligible": 14,
                                     "generation": {"key": "embed-v1:test", "model": "e", "endpoint": "https://emb.example"}},
                      "canon": {"read": 1, "total": 1}, "usage": usage_block},
            lang="ko", embed=True, claims=[], other=[], entities=entities, ambiguous=[], conflicts=[],
            items=[{"item": "Silver Key", "history": [facts[2]]}], threads=threads, unmatched=[],
            packet={"trace_id": REP3, "policy": "packet-v21", "tokens": 180, "budget_tokens": 1200,
                    "summary": {"reply": "ok"},
                    "lines": [{"kind": "fact", "turn": 3, "text": "Hana is at North Harbor", "why": "placed",
                               "placed": True, "tok": 24, "echo": 0.75, "label": "required"}]},
            secrets=secrets, unrevealed=[], standing=[facts[1], facts[4]],
            summaries={"done": 1, "due": 1, "story_current": True,
                       "story": {"text": "Story so far.", "members": ["m1"], "secret_names": []},
                       "story_why": {"leaks": [], "unlisted": [], "near": []},
                       "scenes": [{"window": SimpleNamespace(first_turn=1, last_turn=6),
                                   "summary": {"text": "Harbor pact.", "secret_names": []},
                                   "job": None, "leaks": [], "unlisted": [], "near": []}],
                       "generation": {"key": "sum-v1:test", "model": "m", "endpoint": "https://llm.example"}, "on": True},
            repairs=repairs_rows, last_turn=7,
            canon_rows=[{"key": "card:description", "label": "Hana card", "hash": "abc", "chars": 40,
                         "metadata": {"scope": "char"}, "content": "Hana tends the harbor beacon.",
                         "active": True, "updated_at": TS}],
            canon_history={}, canon_held={}, canon_read={"card:description": {"job": "done", "calls": 1}}, canon_facts=1,
            dropped=[{"id": 601, "turn": 2, "predicate": "location", "subject": "Hana", "value": "Old Tower",
                      "text": "Hana was at Old Tower"}],
            endings={"automatic": [], "held": [], "aliases_held": [
                {"id": 701, "subject": "Hana", "value": "Harbor Keeper", "turn": 4}]},
            lazy=True, status_lazy=True, beliefs=beliefs, forgotten=forgotten,
        )

        # Character page explicitly covers #s-takes_part (via participant_entities) and #s-found_out (via secret ended)
        char_view = {
            "entities": entities, "facts": facts, "claims": [], "other": [],
            "threads": threads, "secrets": secrets, "unrevealed": [],
            "repairs": repairs_rows, "ambiguous": [], "conflicts": [], "unmatched": [],
            "items": [], "told": told, "beliefs": beliefs, "forgotten": forgotten,
        }
        fragments["inspector_character"] = inspector.character(
            conv, HANA, char_view, None, active="extract-v21:test", lang="ko", embed=True, lazy=True,
        )
        fragments["inspector_character_mina"] = inspector.character(
            conv, MINA, char_view, None, active="extract-v21:test", lang="ko", embed=True, lazy=True,
        )
        fragments["inspector_source_turn"] = inspector.source_turn(
            conv, 6,
            messages=[{"position": 10, "role": "user", "name": "Mina", "text": "Mina signed the harbor pact.",
                       "revision_id": REP1, "host_logical_id": "m10", "lifecycle": "accepted"}],
            made=[facts[3]],
            generations=[{"extractor_key": "extract-v21:test", "assertions": 1, "current_window": True}],
            uses=[{"created_at": TS, "kind": "fact", "why": "direct", "text": "Mina signed the harbor pact"}],
            bounds=(0, 7), token=None, lang="ko", embed=True, active="extract-v21:test",
        )
        fragments["inspector_conversation_cast"] = inspector.conversation_cast(
            conv, {"facts": facts, "entities": entities, "scene": ["hana"]}, 7, lang="ko", span="recent",
        )
        fragments["inspector_conversation_status"] = inspector.conversation_status(
            {"hp": [{"turn": 2, "value": "100"}, {"turn": 6, "value": "90"}]}, 7, lang="ko", span="recent",
        )
        fragments["inspector_character_timeline"] = inspector.character_timeline(
            conv, HANA, char_view, lang="ko", now=7, span="recent",
        )

    return fragments


class _TagAttrCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[str] = []
        self.attrs: list[tuple[str, str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        utag = tag.upper()
        self.tags.append(utag)
        for name, val in attrs:
            self.attrs.append((utag, name.lower(), "" if val is None else val))


def test_panel_html_contract_corpus_and_schema():
    fragments = render_fragments()
    payload = {"schema": SCHEMA, "fragments": fragments}

    if os.environ.get("UPDATE_VECTORS") or not CONTRACT_PATH.exists():
        CONTRACT_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONTRACT_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    committed = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
    assert committed["schema"] == SCHEMA, "contract schema drifted; update fixture & plugin inspector.ts together"
    assert committed["fragments"] == fragments, (
        "embedded HTML output changed; re-run with UPDATE_VECTORS=1 and verify plugin panel-html-contract.test.ts"
    )

    # Guard the 4 real mismatches discovered in Phase 73 W1-4 so they stay covered in the corpus.
    all_html = "\n".join(fragments.values())
    assert "<pre" in all_html
    assert "<strong" in all_html
    assert 'id="s-takes_part"' in all_html
    assert 'id="s-found_out"' in all_html
    assert 'aria-hidden="true"' in all_html

    allowed_tags = set(SCHEMA["tags"])
    allowed_attrs = set(SCHEMA["attributes"])
    allowed_acts = set(SCHEMA["acts"])
    sec_re = re.compile(SCHEMA["section_id_regex"])
    href_re = re.compile(
        rf"^(?:/inspector(?:/calls|/c/{UUID_RE}(?:/e/{UUID_RE}|/t/(?:0|[1-9][0-9]{{0,6}}))?)?(?:[?#].*)?|"
        rf"/views(?:/chats|/c/{UUID_RE}/(?:memory|explore|attention|working|map(?:\?focus={UUID_RE})?|person/{UUID_RE})|"
        rf"/hub\?conversation={UUID_RE})(?:#.*)?|#s-[a-z_]{{1,24}})$",
        re.IGNORECASE,
    )

    for name, html in fragments.items():
        parser = _TagAttrCollector()
        parser.feed(html)
        bad_tags = sorted(set(parser.tags) - allowed_tags)
        assert not bad_tags, f"{name} emitted non-allowlisted tags: {bad_tags}"
        for tag, attr, val in parser.attrs:
            assert attr in allowed_attrs, f"{name} <{tag}> emitted non-allowlisted attr {attr}={val!r}"
            if attr == "id":
                assert sec_re.match(val), f"{name} emitted non-contract id={val!r}"
            elif attr == "href":
                assert href_re.match(val), f"{name} emitted non-contract href={val!r}"
            elif attr == "data-act":
                assert val in allowed_acts, f"{name} emitted non-contract data-act={val!r}"
            elif attr == "aria-hidden":
                assert val == "true", f"{name} emitted aria-hidden={val!r}"
