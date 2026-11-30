"""Runtime configuration, card parser rules, and status-window tracking/pin routes."""

from __future__ import annotations

from typing import Any
from uuid import UUID
import dataclasses
import re

from fastapi import APIRouter, Depends, HTTPException, Request
import psycopg

from ..config import extra_body_error, secret_path
from ..parsers import _clean as clean_value, parse as parse_rules
from ..state import CARD_SQL, resolve_card
from .. import archive, calls as model_calls, extraction, runtime, statusshape

from .. import api
from ._ctx import AppContext

def router(ctx: AppContext) -> APIRouter:
    r = APIRouter()
    _publish = ctx.publish
    _snap = ctx.snap
    activate = ctx.activate
    auth = ctx.auth
    config_lock = ctx.config_lock
    configuration = ctx.configuration
    settings = ctx.settings
    RuntimeSnapshot = api.RuntimeSnapshot

    @r.get("/v1/config", dependencies=[Depends(auth)])
    def get_config():
        s = _snap()
        return runtime.public_view(s.settings, s.overrides, s.rules)

    def card_target(conn, body: dict[str, Any], card: str) -> str:
        """The card a write from the panel or Settings lands on (G7.2). With the optional `conversation_id`, the card
        that chat is read under (its card ref's binding); otherwise the name sent, as `state.resolve_card` reads it (a
        renamed card's chats are still read under the name it was bound under)."""
        if body.get("conversation_id") is None:
            return resolve_card(conn, card)
        try:
            found = api.card_of(conn, UUID(str(body["conversation_id"])))
        except ValueError:
            found = None
        if not found:
            raise HTTPException(status_code=422, detail="conversation_id: unknown chat, or one without a card yet")
        return found

    @r.put("/v1/parsers/card", dependencies=[Depends(auth)])
    def put_parser_card(body: dict[str, Any], request: Request):
        card = body.get("card")
        errors = runtime.template_errors(body.get("rules"))
        if not isinstance(card, str) or not card.strip() or len(card) > 200:
            errors.append("card must be a character name of 1 to 200 characters")
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                try:
                    spec = runtime.bind_card(runtime.parser_spec(settings, overrides, strict=True), card, body["rules"])
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from None
                overrides[runtime.PARSERS_KEY] = spec
                prepared = configuration(overrides, base=before)
                runtime.save(conn, {runtime.PARSERS_KEY: spec})
                api.rebuild_state(conn, prepared["rules"])
            # Publish only after the database transaction commits; failed writes leave the live rules alone.
            snap = _publish(prepared)
            return runtime.public_view(snap.settings, snap.overrides, snap.rules)

    # --- PHASE-43 S2: status windows found by their shape --------------------------------------------------------
    CANDIDATE_REPLIES = 30  # the head's last replies a chat's status windows are looked for in

    _BOUND_ID = re.compile(r"^(?:card-[0-9a-f]{16}:\d+:)+")

    def apply_card_rules(request: Request, card: str, change, body: dict[str, Any]) -> dict[str, Any]:
        """Rewrite one card's bound rules with `change(rules) -> rules` (template form, ids without their binding prefix),
        as the card Apply does: saved, state rebuilt, published after the commit."""
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                try:
                    spec = runtime.parser_spec(settings, overrides, strict=True)
                    if not isinstance(spec, dict) or not isinstance(spec.get("rules"), list):
                        raise ValueError("existing parser document is malformed; repair it before applying a card")
                    current = [{k: v for k, v in r.items() if k != "card"} | {"id": _BOUND_ID.sub("", str(r.get("id", "")))}
                               for r in spec["rules"] if isinstance(r, dict) and r.get("card") == card]
                    rules = change(current)
                    errors = runtime.template_errors(rules)
                    if errors:
                        raise HTTPException(status_code=422, detail=errors)
                    spec = runtime.bind_card(spec, card, rules)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from None
                overrides[runtime.PARSERS_KEY] = spec
                prepared = configuration(overrides, base=before)
                runtime.save(conn, {runtime.PARSERS_KEY: spec})
                api.rebuild_state(conn, prepared["rules"])
            snap = _publish(prepared)
            return runtime.public_view(snap.settings, snap.overrides, snap.rules)

    @r.get("/v1/conversations/{conversation_id}/status/candidates", dependencies=[Depends(auth)])
    def status_candidates(conversation_id: UUID, request: Request):
        """The status windows found by their shape in the chat's last replies, at least twice with the same keys
        (PHASE-43 S1/S2). Read only: nothing is tracked until the owner confirms one (Q1)."""
        s = _snap()
        with request.app.state.pool.connection() as conn:
            conv = conn.execute(f"SELECT head_commit_id, host_character_name, {CARD_SQL} AS card FROM conversation c"
                                " WHERE id = %s", (conversation_id,)).fetchone()
            if conv is None:
                raise HTTPException(status_code=404, detail="unknown conversation")
            rows = conn.execute(
                "SELECT sr.content FROM active_membership am JOIN source_revision sr ON sr.id = am.source_revision_id"
                " WHERE am.commit_id = %s AND sr.lifecycle = 'accepted' AND sr.metadata->>'role' = 'char'"
                " ORDER BY am.position DESC LIMIT %s", (conv["head_commit_id"], CANDIDATE_REPLIES)).fetchall()
        card = conv["card"]  # G7.2: the card its rules and pins are under (its ref's binding), sent back on a write
        groups: dict[frozenset[str], dict[str, Any]] = {}
        for r in reversed(rows):  # oldest first: the last example and values win
            for block in statusshape.blocks(r["content"] or ""):
                g = groups.setdefault(block.keys, {"keys": [k for k, _ in block.fields], "count": 0})
                g["count"] += 1
                g["values"] = {k: clean_value(v)[:200] for k, v in block.fields}
                g["example"] = r["content"] or ""
        rules = s.rules
        out = []
        for keys, g in groups.items():
            if g["count"] < 2:
                continue
            read = {k for _, k, _ in parse_rules(rules, g["example"], "char", None, card)} if card else set()
            shape = next((r.id for r in rules.rules if r.kind == "shape" and r.card == card
                          and statusshape.covers(frozenset(r.keys), keys)), None)
            out.append({"keys": g["keys"], "count": g["count"], "values": g["values"],
                        "tracked": statusshape.covers(frozenset(read), keys), "rule_id": shape})
        out.sort(key=lambda c: -c["count"])
        pins = dict(runtime.pins_by_card(s.overrides)).get(card or "", ())
        return {"card": card, "card_name": conv["host_character_name"], "candidates": out, "pins": list(pins)}

    @r.post("/v1/parsers/card/track", dependencies=[Depends(auth)])
    def track_status(body: dict[str, Any], request: Request):
        """Track a detected status window on its card (Q1: the owner's confirmation; Q2: the card and its key set). The
        card's other rules stay (Q5). Tracking the same key set again changes nothing."""
        card, keys = body.get("card"), body.get("keys")
        if not isinstance(card, str) or not card.strip() or len(card) > 200:
            raise HTTPException(status_code=422, detail="card must be a character name of 1 to 200 characters")

        def add(rules: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if any(r.get("kind") == "shape" and set(r.get("keys") or []) == set(keys or []) for r in rules):
                return rules
            return rules + [{"id": "status", "kind": "shape", "role": "char", "keys": keys}]
        return apply_card_rules(request, card, add, body)

    @r.post("/v1/parsers/card/untrack", dependencies=[Depends(auth)])
    def untrack_status(body: dict[str, Any], request: Request):
        """Stop tracking one detected status window of a card; its other rules stay."""
        card, rule_id = body.get("card"), body.get("rule_id")
        if not isinstance(card, str) or not card.strip() or not isinstance(rule_id, str):
            raise HTTPException(status_code=422, detail="card and rule_id are required")
        short = _BOUND_ID.sub("", rule_id)
        return apply_card_rules(request, card, lambda rules: [
            r for r in rules if not (r.get("kind") == "shape" and r.get("id") == short)], body)

    @r.put("/v1/parsers/card/pins", dependencies=[Depends(auth)])
    def put_status_pins(body: dict[str, Any], request: Request):
        """A card's pinned status keys, told every time (PHASE-43 Q3). Reading is unchanged: nothing is rebuilt."""
        card, keys = body.get("card"), body.get("keys")
        errors = runtime.pins_errors(card, keys)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                overrides = runtime.stored(conn)
                card = card_target(conn, body, card)
                pins = dict(overrides.get(runtime.STATUS_PINS_KEY) or {})
                if keys:
                    pins[card] = list(dict.fromkeys(k.strip() for k in keys))
                else:
                    pins.pop(card, None)
                overrides[runtime.STATUS_PINS_KEY] = pins
                runtime.save(conn, {runtime.STATUS_PINS_KEY: pins or None})
                prepared = configuration(overrides, base=before)
            _publish(prepared)
            return {"card": card, "pins": pins.get(card, [])}

    MODEL_CHANGE_KEY = "on_model_change"

    def model_choice(update: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """The settings and, apart, what a model change in them should queue (PHASE-57 A3): used for this save only,
        never stored. None (an older plugin, a script) is carry on without the canon."""
        update = dict(update)
        choice = update.pop(MODEL_CHANGE_KEY, None)
        if choice is None:
            return update, None
        if (not isinstance(choice, dict) or set(choice) - {"mode", "canon"}
                or choice.get("mode", "continue") not in ("continue", "recent")
                or not isinstance(choice.get("canon", False), bool)):
            raise HTTPException(status_code=422, detail=[f"{MODEL_CHANGE_KEY}: "
                                                         '{"mode": "continue" | "recent", "canon": bool}'])
        return update, choice

    BODY_KEY = "llm_extra_body"

    def body_secret_errors(conn: psycopg.Connection, clean: dict[str, Any]) -> list[str]:
        """After a save, in its transaction: the body in force holding one of this install's credentials, as the
        archive's scan lists them (review F2). Such a body would sit in every generation spec, show in `/v1/config` and
        refuse every later archive. A new body is refused; a key saved while the body holds it is refused too. Checked
        only when the save touches the body or a key and the body in force is not empty."""
        touched = set(clean) & ({BODY_KEY} | runtime.SECRET)
        if not touched:
            return []
        current = runtime.effective(settings, runtime.stored(conn))
        if not current.llm_extra_body:
            return []
        where = secret_path(current.llm_extra_body, archive._secrets(conn, [settings, current]))
        if where is None:
            return []
        if clean.get(BODY_KEY) is not None:
            return [f"{BODY_KEY}: {held_secret(where)}"]
        return [f"{key}: the extra request body holds this key (at {where}); remove it from the body first"
                for key in sorted(touched & runtime.SECRET)]

    def held_secret(where: str) -> str:
        return (f"{where} holds one of this install's credentials: a key belongs in the key field, which is never shown"
                " or archived")

    def previous_keys(snap: RuntimeSnapshot | None = None) -> tuple[str | None, ...]:
        s = _snap() if snap is None else snap
        return tuple(s[k].key if s[k] else None for k in ("extractor", "projection", "summarizer", "canon"))

    @r.post("/v1/config/preview", dependencies=[Depends(auth)])
    def preview_config(update: dict[str, Any], request: Request):
        """What saving these settings would queue, for each choice a model change offers (PHASE-57 A3): carry on, the
        latest `extract_backfill` turns again, and carry on with the canon read again. Nothing is saved or queued: each
        is worked out in a transaction that is rolled back. `model_change` says whether the save changes the model."""
        update, _ = model_choice(update)
        clean, errors = runtime.validate_update(update)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        choices = {"continue": {"mode": "continue"}, "recent": {"mode": "recent"},
                   "canon": {"mode": "continue", "canon": True}}
        out: dict[str, dict[str, int]] = {}
        changes: dict[str, str] = {}
        with config_lock, request.app.state.pool.connection() as conn:
            before_snap = _snap()
            before = previous_keys(before_snap)
            for name, choice in choices.items():
                counts: dict[str, int] = {}
                with conn.transaction(force_rollback=True):
                    runtime.lock_config(conn)
                    saving = runtime.keys_follow_hosts(settings, runtime.stored(conn), clean)
                    runtime.save(conn, saving)
                    if errors := body_secret_errors(conn, saving):
                        raise HTTPException(status_code=422, detail=errors)
                    prepared = configuration(runtime.stored(conn), base=before_snap)
                    activate(conn, *before, choice=choice, cfg=prepared, counts=counts, changes=changes)
                out[name] = counts
        return {"model_change": "model" in changes.values(), "changes": changes, "queued": out}

    @r.put("/v1/config", dependencies=[Depends(auth)])
    def put_config(update: dict[str, Any], request: Request):
        update, choice = model_choice(update)
        clean, errors = runtime.validate_update(update)
        if errors:
            raise HTTPException(status_code=422, detail=errors)
        with config_lock:
            before = _snap()
            before_ex, before_pj, before_sm, before_cg = before.extractor, before.projection, before.summarizer, before.canon
            before_backfill = before.settings.extract_backfill
            queued = 0
            presets_only = False
            prepared: dict[str, Any] | None = None
            overrides: dict[str, Any] = {}
            with request.app.state.pool.connection() as conn:
                runtime.lock_config(conn)
                latest = runtime.stored(conn)
                clean = runtime.keys_follow_hosts(settings, latest, clean)
                runtime.save(conn, clean)
                if errors := body_secret_errors(conn, clean):  # raised in the transaction: nothing is saved
                    raise HTTPException(status_code=422, detail=errors)
                overrides = runtime.stored(conn)
                presets_only = set(clean) <= {runtime.PRESETS_KEY}
                prepared = None if presets_only else configuration(overrides, base=before)
                if runtime.PARSERS_KEY in clean:
                    assert prepared is not None
                    api.rebuild_state(conn, prepared["rules"])
                # Saving inactive templates (or active parser rules) never schedules extraction work.
                if set(clean) - {runtime.PARSERS_KEY, runtime.PRESETS_KEY}:
                    assert prepared is not None
                    queued = activate(conn, before_ex.key if before_ex else None, before_pj.key if before_pj else None,
                                      before_sm.key if before_sm else None, before_cg.key if before_cg else None,
                                      choice=choice, cfg=prepared)
                    ex = prepared["extractor"]
                    if ex and before_ex and ex.key == before_ex.key and prepared["settings"].extract_backfill != before_backfill:
                        # what nothing serves, a turn an earlier generation serves left to it (PHASE-66 part 5)
                        queued += extraction.schedule_generation(conn, ex.key, prepared["settings"].extract_backfill,
                                                                 uncovered=True)
                    if before.settings.extract_on_output and not prepared["settings"].extract_on_output:
                        extraction.withdraw_early(conn)  # PHASE-67: off means no early call starts from now on
            # Publish atomically only after the DB transaction commits; failures leave the live snapshot untouched.
            if presets_only:
                snap = _publish(dataclasses.replace(before, overrides=dict(overrides)))
            else:
                assert prepared is not None
                snap = _publish(prepared)
            return {**runtime.public_view(snap.settings, snap.overrides, snap.rules), "queued_jobs": queued}

    def key_for(body: dict[str, Any], kind: str, snap: RuntimeSnapshot | None = None) -> tuple[str, str]:
        """The key a test or model list sends, and a note when the saved one was kept from another host."""
        cur = (_snap() if snap is None else snap).settings
        if kind == "embeddings":
            saved_url, saved_key = cur.embed_url, cur.embed_api_key
        elif kind == "rerank":
            saved_url, saved_key = cur.rerank_url, cur.rerank_api_key
        else:
            saved_url, saved_key = cur.llm_url, cur.llm_api_key
        given_key = body.get("api_key") or (body.get("rerank_api_key") if kind == "rerank" else "")
        if given_key:
            return given_key, ""
        target_url = body.get("url") or (body.get("rerank_url") if kind == "rerank" else "") or ""
        key = runtime.saved_key_for(target_url, saved_url, saved_key)
        return key, runtime.withheld_note(saved_url) if saved_key and not key else ""

    def noted(result: dict[str, Any], note: str) -> dict[str, Any]:
        return {**result, "error": result["error"] + note} if note and not result.get("ok") and "error" in result else result

    @r.post("/v1/config/test", dependencies=[Depends(auth)])
    def test_config(body: dict[str, Any], request: Request):
        s = _snap()
        cur = s.settings
        kind = body.get("kind")
        if kind == "llm":
            # PHASE-61 S3: the body and the switch under test, checked as a save checks them; absent, the saved ones
            extra_body = body.get("extra_body") if "extra_body" in body else cur.llm_extra_body
            no_temperature = body.get("no_temperature") if "no_temperature" in body else cur.llm_no_temperature
            errors = [f"extra_body: {reason}"] if (reason := extra_body_error(extra_body)) is not None else []
            if not errors and extra_body:  # review F2: never send one of this install's credentials as a value
                with request.app.state.pool.connection() as conn:
                    where = secret_path(extra_body, archive._secrets(conn, [settings, cur]))
                if where is not None:
                    errors.append(f"extra_body: {held_secret(where)}")
            if not isinstance(no_temperature, bool):
                errors.append("no_temperature: expected a JSON boolean")
            if errors:
                raise HTTPException(status_code=422, detail=errors)
            key, note = key_for(body, kind, snap=s)
            return noted(runtime.test_llm(body.get("url") or cur.llm_url, body.get("model") or cur.llm_model, key,
                                          bool(body.get("json_mode", cur.llm_json_mode)), extra_body=extra_body,
                                          no_temperature=no_temperature,
                                          observer=model_calls.observer(cur.database_url, "test")), note)
        if kind == "embeddings":
            key, note = key_for(body, kind, snap=s)
            return noted(runtime.test_embeddings(body.get("url") or cur.embed_url, body.get("model") or cur.embed_model,
                                                 key, observer=model_calls.observer(cur.database_url, "test")), note)
        if kind == "rerank":
            key, note = key_for(body, kind, snap=s)
            if "timeout_ms" in body:
                raw_timeout = body.get("timeout_ms")
            elif "rerank_timeout_ms" in body:
                raw_timeout = body.get("rerank_timeout_ms")
            else:
                raw_timeout = cur.rerank_timeout_ms
            if isinstance(raw_timeout, float) and raw_timeout.is_integer():
                raw_timeout = int(raw_timeout)
            if body.get("format") is not None:
                fmt = body.get("format")
            elif body.get("rerank_format") is not None:
                fmt = body.get("rerank_format")
            else:
                fmt = cur.rerank_format
            url = body.get("url") or body.get("rerank_url") or cur.rerank_url
            model = body.get("model") or body.get("rerank_model") or cur.rerank_model
            return noted(runtime.test_rerank(url, model, key, timeout_ms=raw_timeout, format=fmt,
                                             observer=model_calls.observer(cur.database_url, "test")), note)
        raise HTTPException(status_code=422, detail="kind must be 'llm', 'embeddings', or 'rerank'")

    @r.post("/v1/config/models", dependencies=[Depends(auth)])
    def config_models(body: dict[str, Any]):
        kind = body.get("kind", "llm")
        key, note = key_for(body, kind)
        return noted(runtime.list_models(body.get("url") or "", key, kind), note)

    return r
