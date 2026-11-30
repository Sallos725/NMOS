"""Panel and standalone browser view routes (/v1/views/* and /views/*)."""

from __future__ import annotations

import secrets
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse

from ..entities import norm
from ..facts import STANDING, excluded_ids, told_chain
from .. import audit, canon, inspector, memorymap, notes, readmodel, statewatch, summaries, views

from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    attention_inputs = ctx.attention_inputs
    auth = ctx.auth
    carry_data = ctx.carry_data
    coverage_view = ctx.coverage_view
    head_turn = ctx.head_turn
    retryable = ctx.retryable
    rt = ctx.rt
    view_of = ctx.view_of
    with_told = ctx.with_told

    def hub_data(conn, conv: dict[str, Any] | None, off: bool, all_off: bool, compact: bool = False) -> dict[str, Any]:
        """What the panel's hub says (PHASE-52 D1, PHASE-69 S4), from what the Inspector's chat page reads."""
        chats = conn.execute("SELECT count(*) AS n FROM conversation").fetchone()["n"]
        if conv is None or conv["head_commit_id"] is None:
            return {"conv": None, "working": {"state": "off" if off or all_off else "idle", "all_off": all_off},
                    "chats": chats}
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head))
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": view["threads"], "unmatched": view["unmatched"],
                                      "conflicts": view["conflicts"], "ambiguous": view["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, "ko")
        cov = coverage_view(conn, cid, usage=True, lost=len(lost))
        parts = [cov.get(k) or {} for k in ("extraction", "embeddings", "canon", "summaries")]
        trace = conn.execute("SELECT id, latency_ms, token_estimate FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        lat = (trace or {}).get("latency_ms") or {}
        placed = lat.get("placed")
        reply = None if trace is None else {
            "placed": sum(int(v or 0) for v in placed.values()) if isinstance(placed, dict) else int(placed or 0),
            "ms": lat.get("sidecar_total")}
        if compact and trace is not None and reply is not None:
            reply["tokens"] = trace.get("token_estimate") or 0
            a = audit.audit(conn, trace["id"]) or {}
            reply["lines"] = [{"kind": x.get("kind"), "text": x.get("text"), "echoed": bool(x.get("echoed"))}
                              for x in a.get("lines") or [] if x.get("placed") and x.get("label") != "hidden"][:10]
        cur = rt["settings"]
        state = "off" if off or all_off else "ok"  # without a model NMOS still recalls excerpts: not an error
        cast = [str(n) for n in lat.get("scene_cast") or []]
        threads = [th for th in view["threads"] if th["status"] == "open"]
        people = scene_now(view, cast)
        active_threads = [th for th in threads if not inspector.stale(th, last)]
        ex = cov.get("extraction") or {}
        em = cov.get("embeddings") or {}
        sm = cov.get("summaries") or {}
        return {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                         "turns": last},
                "working": {"state": state, "all_off": all_off, "reply": reply,
                            "no_extraction": not (cur.llm_url and cur.llm_model),
                            "failed": sum(int(p.get("failed") or 0) for p in parts),
                            "pending": sum(int(p.get("pending") or 0) for p in parts)},
                "memory": {"cast": len(people), "open": len(active_threads),
                           "stale": len(threads) - len(active_threads),
                           "changed": len(notes.changed_lines(view["facts"], secrets=True)),
                           "now": [" · ".join([x["name"], *x["said"]]) for x in people if x["said"]],
                           "threads": [{"kind": th.get("kind"), "text": th.get("text"), "by": th.get("by"),
                                        "to": th.get("to"), "turn": th.get("turn")}
                                       for th in active_threads[:3 if compact else 2]]},
                "work": {"extraction": {"done": int(ex.get("compiled") or 0), "due": int(ex.get("eligible") or 0)},
                         "embeddings": {"done": int(em.get("embedded") or 0), "due": int(em.get("eligible") or 0)},
                         "summaries": int((cov.get("produced") or {}).get("summaries") or 0),
                         "pending": int(sm.get("pending") or 0)},
                "attention": len(queue),
                "usage": {"calls": int((((cov.get("usage") or {}).get("total") or {}).get("calls")) or 0)},
                "chats": chats}

    def hub_html(request: Request, chat: str | None, conversation: UUID | None, lang: str | None, off: bool,
                 all_off: bool, map_: bool = False, compact: bool = False) -> tuple[str, str | None, dict[str, Any]]:
        with request.app.state.pool.connection() as conn:
            conv = None
            if conversation is not None:
                conv = readmodel.conversation(conn, conversation)
            elif chat:
                found = readmodel.list_conversations(conn, host_chat_ref=chat)
                conv = readmodel.conversation(conn, found[0]["id"]) if found else None
            data = hub_data(conn, conv, off, all_off, compact=compact)
        meta = {"conv": data.get("conv"), "working": data.get("working"),
                "attention": data.get("attention", 0), "chats": data.get("chats", 0), "usage": data.get("usage")}
        return views.hub(data, inspector.lang_of(lang), map_, compact=compact), (data["conv"] or {}).get("id"), meta

    def memory_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """What the panel's memory screen holds (PHASE-52 D2), from what the Inspector's chat page reads."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, carried=True))  # PHASE-60 S6: shows carried memory
        # what needs a look is the chat's own memory (PHASE-60 S6): a link in force reads it once more without
        # the carried rows, so its dropped facts, role endings, repairs and threads are counted as before linking
        own = view if "carried" not in view else view_of(conn, head)
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, own)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": own["threads"], "unmatched": own["unmatched"],
                                      "conflicts": own["conflicts"], "ambiguous": own["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, "ko")
        trace = conn.execute("SELECT latency_ms FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        cast = [str(n) for n in ((trace or {}).get("latency_ms") or {}).get("scene_cast") or []]
        entities = character_ids(view)
        if not cast:  # no request yet: the characters most mentioned
            cast = [e["name"] for e in view["entities"] if e.get("type") == "character" and not e.get("excluded")][:6]
        now = [x for x in scene_now(view, cast) if x["said"]]
        threads = [th for th in view["threads"] if th["status"] == "open"]
        key = rt.get("active_summarizer")
        told = summaries.current(conn, cid, head, key) if key else {"scenes": [], "arcs": [], "story": None}
        scenes = [x["summary"] for x in told["scenes"] if x.get("summary")]
        arcs = [x["summary"] for x in (told.get("arcs") or []) if x.get("summary")]
        d = {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                      "turns": last},
             "now": now,
             "threads": [th for th in threads if not inspector.stale(th, last)],
             "stale": sum(1 for th in threads if inspector.stale(th, last)),
             "pairs": inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING], excluded_ids(view)),
             "story": told.get("story"), "scenes": list(reversed(scenes)),
             "secrets": view["secrets"], "changes": notes.changes(view["facts"], secrets=True),
             "facts": len(view["facts"]), "attention": len(queue), "entities": entities}
        if arcs:  # PHASE-78: omit when empty so legacy `< ARC_SIZE` snapshots stay byte-identical
            d["arcs"] = list(reversed(arcs))
        for key in ("beliefs", "forgotten"):  # PHASE-66 part 5: extract-v21 only; absent, the screen is as before
            if view.get(key):
                d[key] = view[key]
        if (carried := carry_data(conn, cid, view)) is not None:  # PHASE-60 S6: only a chat with a link in force
            d["carry"] = carried
        if rt["summarizer"] is not None:
            d["next_summary"] = summaries.next_scene(summaries.replied_turns(conn, head))
        return d

    def map_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """The memory map (PHASE-55), from the read every request makes, and the newest request's scene."""
        cid, head = conv["id"], conv["head_commit_id"]
        # Tier 2 (C/15, owner-agreed): the map draws what a carry link in force carries, as the memory screen does
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))
        trace = conn.execute("SELECT latency_ms FROM retrieval_trace WHERE conversation_id = %s"
                             " ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        cast = [str(n) for n in ((trace or {}).get("latency_ms") or {}).get("scene_cast") or []]
        last = head_turn(conn, head)
        return with_told({"conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                                   "character": conv.get("host_character_name"), "turns": last},
                          "map": memorymap.build(view, last, cast), "entities": character_ids(view)},
                         told_chain(view["told"]))  # PHASE-60 S8: every chain of the chat

    def scene_now(view: dict[str, Any], cast: list[str]) -> list[dict[str, Any]]:
        """Each character of the scene once, with where and how they are now (PHASE-52): the scene's cast may name
        one person twice, a short and a full name, so it is read by entity, with all of their names."""
        ids = character_ids(view)
        by_id = {str(e["id"]): e for e in view["entities"] if e.get("type") == "character"}
        out, seen = [], set()
        for name in cast:
            eid = ids.get(name.casefold())
            if eid is not None and (eid in seen or eid in excluded_ids(view)):  # one line each; none left out (PHASE-47)
                continue
            seen.add(eid)
            e = by_id.get(eid) if eid else None
            names = [str(n) for n in [e.get("name"), *(e.get("names") or [])] if n] if e else [name]
            out.append({"name": e.get("name") if e else name, "said": views.now_said(view["facts"], names)})
        return out

    def _said_differs(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return (a.get("value"), a.get("object"), a.get("polarity")) != (b.get("value"), b.get("object"), b.get("polarity"))

    def character_ids(view: dict[str, Any]) -> dict[str, str]:
        """Each character's names (casefolded) to their entity id: the links of the panel's screens (PHASE-52)."""
        out: dict[str, str] = {}
        for e in view["entities"]:
            if e.get("type") == "character":
                for n in [e.get("name"), *(e.get("names") or [])]:
                    out.setdefault(str(n or "").casefold(), str(e["id"]))
        return out

    def person_data(conn, conv: dict[str, Any], entity_id: UUID, rich: bool = False) -> dict[str, Any]:
        """A person's sheet (PHASE-52 D3, D4; PHASE-69 S3), from the view the Inspector's character page reads."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))  # PHASE-60 S6: shows carried
        e = next((x for x in view["entities"] if str(x["id"]) == str(entity_id)), None)
        if e is None:
            raise HTTPException(status_code=404, detail="person not found")
        last = head_turn(conn, head) or 0
        names = {norm(n) for n in [e.get("name"), *(e.get("names") or [])] if n}
        eid = str(e["id"])
        marks, seen = [], set()
        for f in view["facts"]:
            if str((f.get("subject_entity") or {}).get("id")) != eid:
                continue
            event_major = f["predicate"] == "event" and f.get("salience") == "major"
            history = f.get("history") or [f]
            for i, h in enumerate(history):
                turn = h.get("turn")
                # canon and a carried version (ADR 0085) are before this chat's story: listed, never a mark
                if (h.get("canon") or h.get("carried") or not isinstance(turn, int)
                        or norm(h.get("subject")) not in names):
                    continue
                # a ring: a major event, or a relationship or role that replaced an earlier one (not its first word)
                changed = f["predicate"] in ("relationship", "role_toward") and i > 0 \
                    and _said_differs(history[i - 1], h)
                text = " → ".join(str(x) for x in (h.get("object"), h.get("value")) if x)
                if text and f["predicate"] != "addresses" and (label := inspector.cond_label(h)):
                    text = f"{text} [{label}]"
                if text and (turn, f["predicate"], text) not in seen:
                    seen.add((turn, f["predicate"], text))
                    mark = (turn, event_major or changed, text, f["predicate"])
                    # PHASE-60 S7: when it happened rides as a fifth element, only when the row has one
                    marks.append((*mark, when) if (when := h.get("when_happened")) else mark)
        open_ = [th for th in view["threads"] if th["status"] == "open" and not inspector.stale(th, last)
                 and (norm(th.get("by")) in names or norm(th.get("to")) in names)]
        data = {"conv": {"id": str(cid), "name": conv.get("host_chat_name"), "character": conv.get("host_character_name"),
                         "turns": last},
                "entity": {"id": eid, "name": e.get("name"), "names": list(e.get("names") or []),
                           "persona": bool(e.get("persona")), "excluded": e.get("excluded"),
                           "pinned": next((str(p["repair"]) for p in view.get("pins") or ()  # PHASE-60 S8
                                           if str(p["entity_id"]) == eid), None)},
                "now": views.now_said(view["facts"], str(e.get("name") or "")),
                "pairs": [p for p in inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING],
                                                     excluded_ids(view)) if eid in {str(i) for i in p["ids"]}],
                "threads": open_,
                "knows": [s for s in view["secrets"] if s.get("open") and names & {norm(n) for n in s.get("holders") or []}],
                "kept": [s for s in view["secrets"] if names & {norm(n) for n in s.get("open") or []}],
                "marks": marks, "first": 0, "last": last, "entities": character_ids(view)}
        if rich:  # PHASE-69 S3: self-sufficient Person Sheet (editable facts, held items, disguises, character switcher)
            def _me(ref: dict[str, Any] | None) -> bool:
                return str((ref or {}).get("id") or "") == eid

            mine = [f for f in view["facts"]
                    if _me(f.get("subject_entity")) or _me(f.get("object_entity"))
                    or any(_me(p.get("entity")) for p in f.get("participant_entities") or [])]
            held = [f for f in mine if f["predicate"] == "possesses" and f.get("polarity") == "positive"
                    and _me(f.get("subject_entity"))]
            held_ids = {id(f) for f in held}
            data["facts"] = [f for f in mine if id(f) not in held_ids]
            data["held"] = held
            if ent_note := next((n for n in view.get("entity_notes") or () if str(n["entity_id"]) == eid), None):
                data["entity"]["note"] = {"id": str(ent_note["repair"]), "text": ent_note["text"]}
            if worn := [dg for dg in view.get("disguises") or () if _me(dg.get("subject_entity"))]:
                data["disguises"] = worn
            data["characters"] = [{"id": str(c["id"]), "name": c.get("name") or ""}
                                  for c in view["entities"] if c.get("type") == "character"]
        for key in ("beliefs", "forgotten"):  # PHASE-66 part 5: this person's, extract-v21 only
            if own := [b for b in view.get(key) or () if str((b.get("subject_entity") or {}).get("id")) == eid]:
                data[key] = own
        if (carried := carry_data(conn, cid, view, eid)) is not None:  # PHASE-60 S6: only a chat with a link in force
            data["carry"] = carried
        return with_told(data, told_chain(view["told"], eid))  # PHASE-60 S8: the chains this person tells or hears

    def explore_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """PHASE-69 S1: Everything the card-based Memory Explorer displays for a chat."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head, told=True, carried=True))
        last = head_turn(conn, head)
        cov = coverage_view(conn, cid, usage=False)
        return {
            "conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                     "character": conv.get("host_character_name"), "turns": last},
            "facts": view["facts"],
            "pairs": inspector.pairs([f for f in view["facts"] if f["predicate"] in STANDING], excluded_ids(view)),
            "threads": view["threads"],
            "secrets": view["secrets"],
            "beliefs": view.get("beliefs") or [],
            "forgotten": view.get("forgotten") or [],
            "disguises": view.get("disguises") or [],
            "told": told_chain(view.get("told") or []),
            "items": view["items"],
            "entities": view["entities"],
            "entities_map": character_ids(view),
            "pins": view.get("pins") or [],
            "entity_notes": view.get("entity_notes") or [],
            "excluded": view.get("excluded") or {},
            "canon_rows": canon.manifest(conn, cid),
            "canon_history": canon.history(conn, cid),
            "canon_held": canon.held(conn, cid),
            "canon_read": (cov.get("canon") or {}).get("keys"),
        }

    def attention_data(conn, conv: dict[str, Any], lang: str) -> dict[str, Any]:
        """PHASE-69 S2: Dedicated Attention & Repairs triage data (chat's own memory, matching hub_data)."""
        cid, head = conv["id"], conv["head_commit_id"]
        view = inspector.with_participants(view_of(conn, head))
        last = head_turn(conn, head)
        lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view)
        off_keys = statewatch.dismissed(fixed)
        queue = inspector._attention({"threads": view["threads"], "unmatched": view["unmatched"],
                                      "conflicts": view["conflicts"], "ambiguous": view["ambiguous"],
                                      "dropped": lost, "endings": role_ends,
                                      "state_flags": [f for f in flags if f["id"] not in off_keys]}, fixed, last, lang)
        owned_facts = {f["id"]: f["repair"] for f in view["facts"] if f.get("owner")}
        return {
            "conv": {"id": str(cid), "name": conv.get("host_chat_name"),
                     "character": conv.get("host_character_name"), "turns": last},
            "queue": queue,
            "conflicts": view["conflicts"],
            "repairs": fixed,
            "owned_facts": owned_facts,
        }

    def working_data(conn, conv: dict[str, Any]) -> dict[str, Any]:
        """The panel's working screen (PHASE-52 D5): the newest request's ledger, processing and usage."""
        cid = conv["id"]
        cov = coverage_view(conn, cid, usage=True)
        trace = conn.execute("SELECT id, created_at, latency_ms, token_estimate FROM retrieval_trace"
                             " WHERE conversation_id = %s ORDER BY created_at DESC LIMIT 1", (cid,)).fetchone()
        reply = None
        if trace is not None:
            a = audit.audit(conn, trace["id"]) or {}
            reply = {"at": trace["created_at"].isoformat(), "ms": (trace["latency_ms"] or {}).get("sidecar_total"),
                     "tokens": trace["token_estimate"],
                     "lines": [{"kind": x.get("kind"), "text": x.get("text"), "placed": bool(x.get("placed")),
                                "echoed": bool(x.get("echoed"))} for x in a.get("lines") or [] if x.get("label") != "hidden"]}
        total = (cov.get("usage") or {}).get("total") or {}
        summaries_ = {**(cov.get("summaries") or {}), "produced": (cov.get("produced") or {}).get("summaries", 0)}
        return {"conv": {"id": str(cid), "name": conv.get("host_chat_name")}, "reply": reply,
                "work": {"extraction": cov.get("extraction") or {}, "embeddings": cov.get("embeddings") or {},
                         "summaries": summaries_, "canon": cov.get("canon") or {}},
                "errors": [str(e.get("error") if isinstance(e, dict) else e) for e in cov.get("failed_errors") or []],
                "usage": {"calls": int(total.get("calls") or 0), "input": int(total.get("input") or 0),
                          "output": int(total.get("output") or 0)}}

    def chats_html(request: Request, lang: str | None, current: str | None = None) -> str:
        """The chats NMOS knows with their failed jobs of the active generations (PHASE-52 D7)."""
        with request.app.state.pool.connection() as conn:
            rows = readmodel.list_conversations(conn)
            keys = [g.key for g in retryable().values() if g]
            failed = {r["conversation_id"]: r["n"] for r in conn.execute(
                "SELECT conversation_id, count(*) AS n FROM job WHERE status = 'dead' AND payload->>'generation' = ANY(%s)"
                " GROUP BY conversation_id", (keys,)).fetchall()} if keys else {}
        return views.chats([{**r, "failed": failed.get(r["id"], 0)} for r in rows], inspector.lang_of(lang), current)

    def _page_response(
        html_body: str,
        lang: str,
        *,
        active: str = "hub",
        token: str | None = None,
        conv_id: UUID | str | None = None,
    ) -> HTMLResponse:
        """Render a standalone `/views/*` page with a per-request CSP nonce, `connect-src 'self'`, and `no-store` (PHASE-77)."""
        nonce = secrets.token_urlsafe(18)
        html = views.full_page(
            "NMOS",
            html_body,
            lang,
            active=active,
            token=token,
            nonce=nonce,
            conv_id=str(conv_id) if conv_id else None,
            auth_required=bool(ctx.settings.auth_token),
        )
        csp = (
            "default-src 'none'; img-src data:; "
            f"style-src 'nonce-{nonce}'; script-src 'nonce-{nonce}'; "
            "connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        return HTMLResponse(html, headers={"Content-Security-Policy": csp, "Cache-Control": "no-store"})

    @r.get("/v1/views/chats", dependencies=[Depends(auth)])
    def views_chats(request: Request, lang: str | None = None, current: str | None = None):
        return {"html": chats_html(request, lang, current)}

    @r.get("/views/chats", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_chats_page(request: Request, lang: str | None = None, token: str | None = None):
        return _page_response(chats_html(request, lang), inspector.lang_of(lang), active="chats", token=token)

    @r.get("/v1/views/c/{conv_id}/working", dependencies=[Depends(auth)])
    def views_working(conv_id: UUID, request: Request, lang: str | None = None):
        return {"html": view_page(request, conv_id, lambda conn, conv, lg: views.working(working_data(conn, conv), lg), lang)}

    @r.get("/views/c/{conv_id}/working", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_working_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        return _page_response(
            view_page(request, conv_id, lambda conn, conv, lg: views.working(working_data(conn, conv), lg), lang),
            inspector.lang_of(lang),
            token=token,
            conv_id=conv_id,
        )

    @r.get("/v1/views/c/{conv_id}/person/{entity_id}", dependencies=[Depends(auth)])
    def views_person(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None, rich: bool = False):
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.person(person_data(conn, conv, entity_id, rich=rich), lg, rich=rich)
        return {"html": view_page(request, conv_id, _build, lang)}

    @r.get("/views/c/{conv_id}/person/{entity_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_person_page(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None,
                          token: str | None = None):
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.person(person_data(conn, conv, entity_id, rich=True), lg, rich=True, embed=False,
                                    interactive=True)
        return _page_response(view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token,
                              conv_id=conv_id)

    def view_page(request: Request, conv_id: UUID, build: Any, lang: str | None) -> str:
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return build(conn, conv, inspector.lang_of(lang))

    @r.get("/v1/views/c/{conv_id}/memory", dependencies=[Depends(auth)])
    def views_memory(conv_id: UUID, request: Request, lang: str | None = None, map: bool = False,  # noqa: A002
                     rich: bool = False):
        # `map`: the plugin can open the memory map (PHASE-55); `rich`: PHASE-69 footer links; without them, as before
        return {"html": view_page(request, conv_id,
                                  lambda conn, conv, lg: views.memory(memory_data(conn, conv), lg, map, rich=rich), lang)}

    @r.get("/views/c/{conv_id}/memory", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_memory_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        return _page_response(
            view_page(request, conv_id, lambda conn, conv, lg: views.memory(memory_data(conn, conv), lg, True, rich=True), lang),
            inspector.lang_of(lang),
            token=token,
            conv_id=conv_id,
        )

    @r.get("/v1/views/c/{conv_id}/explore", dependencies=[Depends(auth)])
    def views_explore(conv_id: UUID, request: Request, lang: str | None = None):
        """PHASE-69 S1: card-based Memory Explorer fragment for the panel."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.explore(explore_data(conn, conv), lg)
        return {"html": view_page(request, conv_id, _build, lang)}

    @r.get("/views/c/{conv_id}/explore", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_explore_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        """PHASE-69 S1 / PHASE-77 D6: card-based Memory Explorer standalone browser console."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.explore(explore_data(conn, conv), lg, embed=False, interactive=True)
        return _page_response(view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token,
                              conv_id=conv_id)

    @r.get("/v1/views/c/{conv_id}/attention", dependencies=[Depends(auth)])
    def views_attention(conv_id: UUID, request: Request, lang: str | None = None):
        """PHASE-69 S2: dedicated Attention & Repairs fragment for the panel."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, None, lg):
                return views.attention(attention_data(conn, conv, lg), lg)
        return {"html": view_page(request, conv_id, _build, lang)}

    @r.get("/views/c/{conv_id}/attention", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_attention_page(conv_id: UUID, request: Request, lang: str | None = None, token: str | None = None):
        """PHASE-69 S2 / PHASE-77 D6: dedicated Attention & Repairs standalone browser console."""
        def _build(conn, conv, lg):
            with inspector.turn_links(conv_id, token, lg):
                return views.attention(attention_data(conn, conv, lg), lg, embed=False, interactive=True)
        return _page_response(view_page(request, conv_id, _build, lang), inspector.lang_of(lang), token=token,
                              conv_id=conv_id)

    @r.get("/v1/views/c/{conv_id}/map", dependencies=[Depends(auth)])
    def views_map(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None):
        """The memory map for the panel (PHASE-55): lines only (Q3), `focus` one person and their ties (Q6)."""
        return {"html": view_page(request, conv_id, lambda conn, conv, lg: views.memory_map(
            map_data(conn, conv), lg, str(focus) if focus else None), lang)}

    @r.get("/v1/views/c/{conv_id}/map/graph", dependencies=[Depends(auth)])
    def views_map_graph(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None,
                        all: bool = False):  # noqa: A002
        """The memory map's drawing as data, for the panel to draw and move itself (PHASE-55 step 6)."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            return views.map_graph(map_data(conn, conv), inspector.lang_of(lang), str(focus) if focus else None, all)

    @r.get("/views/c/{conv_id}/map", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_map_page(conv_id: UUID, request: Request, lang: str | None = None, focus: UUID | None = None,
                       all: bool = False, token: str | None = None):  # noqa: A002
        """The memory map in a browser, with its drawing (Q2); `all` draws past the caps (Q7)."""
        return _page_response(
            view_page(request, conv_id, lambda conn, conv, lg: views.memory_map(
                map_data(conn, conv), lg, str(focus) if focus else None, all, page=True), lang),
            inspector.lang_of(lang),
            token=token,
            conv_id=conv_id,
        )

    @r.get("/v1/views/style", dependencies=[Depends(auth)])
    def views_style():
        """The stylesheet of the panel's new screens (PHASE-52), injected by the panel once: every rule under `.nmos`."""
        return {"css": views.STYLE}

    @r.get("/v1/views/hub", dependencies=[Depends(auth)])
    def views_hub(request: Request, chat: str | None = None, conversation: UUID | None = None, lang: str | None = None,
                  off: bool = False, all_off: bool = False, map: bool = False, compact: bool = False):  # noqa: A002
        # `map`: the plugin can open the memory map (PHASE-55); `compact`: Dashboard Home without duplicate nav tiles (PHASE-69)
        html, cid, meta = hub_html(request, chat, conversation, lang, off, all_off, map, compact=compact)
        return {"html": html, "conversation": cid, "meta": meta}

    @r.get("/views/hub", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def views_hub_page(request: Request, chat: str | None = None, conversation: UUID | None = None,
                       lang: str | None = None, token: str | None = None):
        body, cid, _ = hub_html(request, chat, conversation, lang, False, False, True)
        return _page_response(body, inspector.lang_of(lang), active="hub", token=token, conv_id=cid)

    return r
