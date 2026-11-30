"""Raw Inspector browser/embedded routes (/inspector/*, /v1/inspector/*, /dashboard)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from ..extraction import job_counts, recent_errors
from ..facts import STANDING, told_chain
from ..state import current_state, history as state_history
from .. import (
    __version__,
    audit,
    calls as model_calls,
    canon,
    extraction,
    generations,
    inspector,
    overuse,
    plugin,
    readmodel,
    scene,
    statewatch,
    summaries,
    vectors,
)

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _snap = ctx.snap
    attention_inputs = ctx.attention_inputs
    auth = ctx.auth
    coverage_view = ctx.coverage_view
    head_turn = ctx.head_turn
    plugins = ctx.plugins
    view_of = ctx.view_of
    with_told = ctx.with_told
    RuntimeSnapshot = api.RuntimeSnapshot

    def inspector_index_html(request: Request, token: str | None, lang: str | None, embed: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            ex_key = s.active_extractor
            pj_key = s.projection.key if s.projection else None
            return inspector.index(readmodel.list_conversations(conn), token, job_counts(conn),
                                   {"extraction": generations.describe(conn, ex_key),
                                    "embeddings": generations.describe(conn, pj_key),
                                    "summaries": generations.describe(conn, s.active_summarizer)},
                                   # no generation ever active: "—", not a 0 % that reads as unfinished work
                                   extraction.coverage(conn, ex_key) if ex_key else {},
                                   vectors.coverage(conn, pj_key) if pj_key else {},
                                   lang=inspector.lang_of(lang), embed=embed,
                                   plugin={"expected": plugin.expected(), "seen": plugins.recent()},
                                   version=__version__, errors=recent_errors(conn))

    def inspector_detail_html(conv_id: UUID, request: Request, token: str | None, lang: str | None,
                              embed: bool = False, span: str | None = None, lazy: bool = False,
                              status_lazy: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            ex_key = s.active_extractor
            pj_key = s.projection.key if s.projection else None
            view = inspector.with_participants(view_of(conn, head, snap=s))
            lost, role_ends, flags, fixed = attention_inputs(conn, conv, head, view, snap=s)
            traces = readmodel.traces(conn, conv_id)
            cov = coverage_view(conn, conv_id, usage=True, lost=len(lost), snap=s)
            off = statewatch.dismissed(fixed)
            with inspector.turn_links(conv_id, token, inspector.lang_of(lang)):  # turn cells lead to their turns
                html = inspector.detail(conv, current_state(conn, head, s.rules.version),
                                        readmodel.membership(conn, head, ex_key, pj_key),
                                        readmodel.commits(conn, conv_id), traces,
                                        view["facts"][:300], token, cov,
                                        lang=inspector.lang_of(lang), embed=embed, claims=view["claims"],
                                        other=view["other"], entities=view["entities"], ambiguous=view["ambiguous"],
                                        conflicts=view["conflicts"], items=view["items"], threads=view["threads"],
                                        unmatched=view["unmatched"], secrets=view["secrets"],
                                        unrevealed=view["unrevealed"],
                                        standing=[f for f in view["facts"] if f["predicate"] in STANDING],
                                        packet=audit.audit(conn, traces[0]["id"]) if traces else None,
                                        summaries=summary_view(conn, conv_id, head, view["secrets"], snap=s),
                                        repairs=fixed, last_turn=head_turn(conn, head),
                                        canon_rows=canon.manifest(conn, conv_id), canon_history=canon.history(conn, conv_id),
                                        canon_held=canon.held(conn, conv_id), canon_read=cov["canon"].get("keys"),
                                        canon_facts=view.get("canon_facts", 0), dropped=lost,
                                        beliefs=view.get("beliefs"), forgotten=view.get("forgotten"),  # PHASE-66
                                        endings=role_ends, span=inspector.span_of(span),
                                        cast=None if embed else cast_of(view, traces), lazy=lazy,
                                        overuse=overuse.placement(readmodel.ledgers(conn, conv_id)),
                                        status=state_history(conn, head, s.rules.version)
                                        if s.rules.rules and not embed else None,
                                        # the panel's closed section needs only to know there is something to draw
                                        status_lazy=status_lazy and s.rules.rules != () and conn.execute(
                                            "SELECT 1 FROM state_observation WHERE conversation_id = %s"
                                            " AND rules_version = %s LIMIT 1",
                                            (conv_id, s.rules.version)).fetchone() is not None, state_flags=[f for f in flags if f["id"] not in off])
            return html

    def inspector_status_html(conv_id: UUID, request: Request, lang: str | None, span: str | None) -> str:
        """The status window's lanes alone for the panel (PHASE-39 Q3a), asked for when their section opens."""
        rules = _snap().rules
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            hist = state_history(conn, head, rules.version) if rules.rules else {}
            return inspector.conversation_status(hist, head_turn(conn, head), inspector.lang_of(lang),
                                                 inspector.span_of(span))

    def inspector_cast_html(conv_id: UUID, request: Request, lang: str | None, span: str | None) -> str:
        """The conversation's cast lines alone for the panel (PHASE-32 step 3), asked for when their section opens."""
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            view = inspector.with_participants(view_of(conn, conv["head_commit_id"]))
            return inspector.conversation_cast(conv, cast_of(view, readmodel.traces(conn, conv_id)),
                                               head_turn(conn, conv["head_commit_id"]), inspector.lang_of(lang),
                                               inspector.span_of(span))

    def cast_of(view: dict[str, Any], traces: list[dict[str, Any]]) -> dict[str, Any]:
        """What the conversation page's cast lines draw (PHASE-32): every fact and entity, and the characters of the
        newest request's scene (its trace records their names), first."""
        r = view.get("resolution")
        names = ((traces[0].get("latency_ms") or {}).get("scene_cast") or []) if traces else []
        return {"facts": view["facts"], "entities": view["entities"],
                "scene": [scene.key(r, n) for n in names] if r is not None else []}

    def summary_view(conn, conv_id: UUID, head: UUID, secrets: list[dict[str, Any]],
                     snap: RuntimeSnapshot | None = None) -> dict[str, Any] | None:
        """The Inspector's summaries of a chat (PHASE-12 step 6), with the generation and whether packets use them."""
        s = _snap() if snap is None else snap
        key = s.active_summarizer
        if key is None:
            return None
        view = summaries.inspect(conn, conv_id, head, key, secrets)
        view.update(generation=generations.describe(conn, key), on=s.summarizer is not None)
        return view

    def inspector_character_html(conv_id: UUID, entity_id: UUID, request: Request, token: str | None,
                                 lang: str | None, embed: bool = False, span: str | None = None, lazy: bool = False,
                                 part: bool = False) -> str:
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            view = inspector.with_participants(view_of(conn, conv["head_commit_id"], told=True, snap=s))
            # PHASE-60 S8: the chains this entity tells or hears, in the page's data only when there are some
            told = told_chain(view.pop("told"), str(entity_id))
            with_told(view, told)
            with inspector.turn_links(conv_id, token, inspector.lang_of(lang)):
                if part:  # the timeline alone, for the panel (PHASE-32 step 3)
                    return inspector.character_timeline(conv, str(entity_id), view, inspector.lang_of(lang),
                                                        head_turn(conn, conv["head_commit_id"]), inspector.span_of(span))
                return inspector.character(conv, str(entity_id), view, token, active=s.active_extractor,
                                           lang=inspector.lang_of(lang), embed=embed,
                                           now=None if embed else head_turn(conn, conv["head_commit_id"]),
                                           span=inspector.span_of(span), lazy=lazy)

    def inspector_turn_html(conv_id: UUID, turn: int, request: Request, token: str | None, lang: str | None,
                            embed: bool = False) -> str:
        """The source-turn page (PHASE-33 Q7): read-only, the same token handling as the other pages."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = readmodel.conversation(conn, conv_id)
            if conv is None or conv["head_commit_id"] is None:
                raise HTTPException(status_code=404, detail="conversation not found")
            head = conv["head_commit_id"]
            messages = readmodel.turn_messages(conn, head, turn)
            revisions = {str(m["revision_id"]) for m in messages}
            view = view_of(conn, head, snap=s)
            made = [a for a in view.get("assertions") or [] if a.get("turn") == turn]
            return inspector.source_turn(
                conv, turn, messages, made, readmodel.turn_generations(conn, [m["revision_id"] for m in messages]),
                readmodel.turn_uses(conn, conv_id, revisions, {str(a["id"]) for a in made}),
                readmodel.turn_bounds(conn, head), token, lang=inspector.lang_of(lang), embed=embed,
                active=s.active_extractor)

    @r.get("/inspector", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_index(request: Request, token: str | None = None, lang: str | None = None):
        return inspector_index_html(request, token, lang)

    def model_calls_html(request: Request, token: str | None, lang: str | None, embed: bool = False) -> str:
        with request.app.state.pool.connection() as conn:
            rows, summary = model_calls.recent(conn, 200), model_calls.summary(conn)
        return inspector.model_calls(rows, summary, token, inspector.lang_of(lang), embed=embed)

    @r.get("/inspector/calls", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_calls(request: Request, token: str | None = None, lang: str | None = None):
        return model_calls_html(request, token, lang)

    @r.get("/v1/inspector/calls", dependencies=[Depends(auth)])
    def inspector_calls_embed(request: Request, lang: str | None = None):
        return {"html": model_calls_html(request, None, lang, embed=True)}

    # The Docker-free bundles' tray and menu bar open this (PHASE-23 Q8): the Inspector's first page, which holds
    # the version, the plugin build, the generations in use, the background jobs and their recent errors.
    @r.get("/dashboard", dependencies=[Depends(auth)])
    def dashboard(token: str | None = None, lang: str | None = None):
        q = "&".join(f"{k}={quote(v)}" for k, v in (("token", token), ("lang", lang)) if v)
        return RedirectResponse("/inspector" + (f"?{q}" if q else ""), status_code=307)

    @r.get("/inspector/c/{conv_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_detail(conv_id: UUID, request: Request, token: str | None = None, lang: str | None = None,
                         span: str | None = None):
        return inspector_detail_html(conv_id, request, token, lang, span=span)

    @r.get("/inspector/c/{conv_id}/e/{entity_id}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_character(conv_id: UUID, entity_id: UUID, request: Request, token: str | None = None,
                            lang: str | None = None, span: str | None = None):
        return inspector_character_html(conv_id, entity_id, request, token, lang, span=span)

    @r.get("/inspector/c/{conv_id}/t/{turn}", response_class=HTMLResponse, dependencies=[Depends(auth)])
    def inspector_turn(conv_id: UUID, turn: int, request: Request, token: str | None = None, lang: str | None = None):
        return inspector_turn_html(conv_id, turn, request, token, lang)

    # The same pages as body fragments for the plugin panel, which cannot open a browser tab (H15).
    @r.get("/v1/inspector", dependencies=[Depends(auth)])
    def inspector_index_embed(request: Request, lang: str | None = None):
        return {"html": inspector_index_html(request, None, lang, embed=True)}

    # PHASE-32 step 3: a plugin that can show the timeline asks with `timeline=lazy` (a closed section to fill), then
    # for the timeline alone with `part=timeline` when that section opens. Without them the answer is as before.
    @r.get("/v1/inspector/c/{conv_id}", dependencies=[Depends(auth)])
    def inspector_detail_embed(conv_id: UUID, request: Request, lang: str | None = None, timeline: str | None = None,
                               part: str | None = None, span: str | None = None, status: str | None = None):
        if part == "timeline":
            return {"html": inspector_cast_html(conv_id, request, lang, span)}
        if part == "status":  # PHASE-39 Q3a
            return {"html": inspector_status_html(conv_id, request, lang, span)}
        # PHASE-39: a plugin that asks with `status=lazy` gets the status window's section to fill as `part=status`
        return {"html": inspector_detail_html(conv_id, request, None, lang, embed=True, lazy=timeline == "lazy",
                                              status_lazy=status == "lazy")}

    @r.get("/v1/inspector/c/{conv_id}/e/{entity_id}", dependencies=[Depends(auth)])
    def inspector_character_embed(conv_id: UUID, entity_id: UUID, request: Request, lang: str | None = None,
                                  timeline: str | None = None, part: str | None = None, span: str | None = None):
        return {"html": inspector_character_html(conv_id, entity_id, request, None, lang, embed=True, span=span,
                                                 lazy=timeline == "lazy", part=part == "timeline")}

    @r.get("/v1/inspector/c/{conv_id}/t/{turn}", dependencies=[Depends(auth)])
    def inspector_turn_embed(conv_id: UUID, turn: int, request: Request, lang: str | None = None):
        return {"html": inspector_turn_html(conv_id, turn, request, None, lang, embed=True)}

    return r
