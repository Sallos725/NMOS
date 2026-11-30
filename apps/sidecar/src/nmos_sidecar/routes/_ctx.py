"""Shared runtime context and cross-domain read helpers for FastAPI routers (Phase 74 W2-5)."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID
import threading

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder

from ..config import Settings
from ..facts import links_of as facts_links_of
from ..parsers import watched
from .. import (
    canonfacts,
    carry,
    dropped,
    endings,
    extraction,
    generations,
    plugin,
    readmodel,
    repairs,
    reveals,
    statewatch,
    summaries,
    uploads,
    usage as model_usage,
    vectors,
)

from .. import api

@dataclass
class AppContext:
    """Shared runtime state and cross-domain read helpers injected into each domain APIRouter."""

    app: FastAPI
    settings: Settings
    config_lock: threading.RLock
    held_lock: threading.Lock
    held_seen: OrderedDict[tuple[UUID, str | None], frozenset[str]]
    plugins: plugin.Seen
    spool: uploads.Uploads
    rt: Any
    snap: Callable[[], api.RuntimeSnapshot]
    publish: Callable[[dict[str, Any]], api.RuntimeSnapshot]
    configuration: Callable[..., dict[str, Any]]
    activate: Callable[..., int]
    startup_steps: Callable[[], int]
    schedule_held: Callable[[UUID, UUID, dict[str, Any]], None]
    auth: Callable[..., None]
    delay: Callable[[], None]

    def __post_init__(self) -> None:
        _bind_helpers(self)


def _bind_helpers(ctx: AppContext) -> None:
    _snap = ctx.snap
    settings = ctx.settings
    rt = ctx.rt
    RuntimeSnapshot = api.RuntimeSnapshot

    def view_of(conn, head: UUID, told: bool = False, carried: bool = False, open_turn: bool = False,
                snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """The chat's memory now (ADR 0013), with its canon facts while they are on (ADR 0047). `told`: with who told
        whom (`view["told"]`, PHASE-60 S8), for the pages that draw chains. `carried`: with the chat's carry link in
        force (ADR 0085): the read-only lists and screens that show carried memory, and (Tier 1, owner-agreed) the
        join, split and exclusion previews, repairs and the author's note, so a carried row can be repaired, pinned,
        left out, joined and noted as the chat's requests read it. Every other reader keeps the chat's own memory
        (PHASE-60 S6)."""
        s = _snap() if snap is None else snap
        link = carried_of(conn, head) if carried else None
        if link is None:
            return api.memory_view(conn, head, s.active_extractor, canon_key=s.active_canon, told=told,
                               include_open_turn=open_turn)
        return api.memory_view(conn, head, s.active_extractor, canon_key=s.active_canon, told=told,
                           carried=link, include_open_turn=open_turn)

    def with_told(out: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
        """A page's data with `told` (PHASE-60 S8) only when there is some: a chat without told rows keeps its data as
        it was. The pages are the owner's view: no memory mode filters them, for facts and told rows alike (ADR 0035)."""
        if rows:
            out["told"] = rows
        return out

    # --- a chat that carries another chat's memory (PHASE-60 S6, ADR 0085) --------------------------------------
    def carried_of(conn, head: UUID) -> carry.Carried | None:
        """What the chat at `head` carries from its link in force now, or None."""
        row = conn.execute("SELECT conversation_id FROM worldline_commit WHERE id = %s", (head,)).fetchone()
        link = carry.in_force(conn, row["conversation_id"]) if row is not None else None
        return carry.target_rows(link) if link is not None else None

    def carry_keys() -> carry.Keys:
        """The readers a request uses now: a link's frozen reading is taken with them."""
        s = _snap()
        return carry.Keys(extractor=s.active_extractor,
                          summarize=s.summarizer.key if s.summarizer else None,
                          canon=s.active_canon)

    def carry_refused(error: carry.CarryError) -> HTTPException:
        if isinstance(error, carry.NoSuchChat):
            return HTTPException(status_code=404, detail=str(error))
        if isinstance(error, carry.CarryChanged):
            return HTTPException(status_code=409, detail={"message": "the source changed since its preview",
                                                          "preview": jsonable_encoder(error.preview)})
        if isinstance(error, carry.TooManyRows):
            return HTTPException(status_code=422,
                                 detail=f"too_many_rows: rows={error.rows} max={error.max} ({error})")
        return HTTPException(status_code=422, detail=str(error))

    def carry_labelled(conn, link: dict[str, Any] | None) -> dict[str, Any] | None:
        if link is None:
            return None
        source = readmodel.conversation(conn, link["source_conversation_id"])
        return {**link, "source": {"id": link["source_conversation_id"], "character": source["host_character_name"],
                                   "chat": source["host_chat_name"]}}

    def carry_data(conn, conv_id: UUID, view: dict[str, Any], entity_id: str | None = None) -> dict[str, Any] | None:
        """What the panel's memory screen or a person's sheet shows of the chat's link in force (ADR 0085), from the
        view the screen reads; None when the view carries nothing (no SQL then) or its link is gone since."""
        carried = view.get("carried")
        if carried is None:
            return None
        link = carry_labelled(conn, carry.in_force(conn, conv_id, snapshot=False))
        if link is None or str(link["id"]) != str(carried["link"]):
            return None
        return {"source": jsonable_encoder(link["source"]), "mode": carried["mode"],
                "names": [str(n) for n in link.get("entity_names") or ()],
                "created_at": jsonable_encoder(link["created_at"]),
                "lines": carry.panel_lines(view, entity_id)}

    def repair_rows(conn, conv_id: UUID, live: list[dict[str, Any]],
                    flags: list[dict[str, Any]] | None = None,
                    dismissed: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Every repair of a chat, newest first, with the item each in force applies to now (ADR 0044); a status
        flag's dismissal, the flag while the chat still raises it (`flags`, PHASE-39 Q4); a dismissal of what needs a
        look, the held row it hides (`dismissed`, PHASE-67 part 4)."""
        applied = {str(x["id"]): x["applied"] for x in live} | (dismissed or {})
        hidden = {str(x["id"]): x["hidden"] for x in live if "hidden" in x}  # an exclusion's (PHASE-47)
        raised = {f["id"] for f in flags or ()}
        # PHASE-67 part 4: why an anchored repair applies to nothing (its message gone, its turn edited)
        detached = {str(x["id"]): x["detached"] for x in live if x.get("detached")}
        rows = conn.execute("SELECT id, kind, target, value, note, created_at, removed_at, batch_id, anchor, anchored_at"
                            " FROM owner_repair WHERE conversation_id = %s ORDER BY created_at DESC, id DESC",
                            (conv_id,)).fetchall()
        return [{**row, "applied": ((row["target"] or {}).get("id") if (row["target"] or {}).get("id") in raised else None)
                 if row["kind"] == "state_dismiss" else applied.get(str(row["id"])),
                 **({"detached": detached[str(row["id"])]} if str(row["id"]) in detached else {}),
                 **({"hidden": hidden.get(str(row["id"]), 0)} if row["kind"] == "entity_exclude" else {})} for row in rows]

    def state_flags(conn, conv: dict[str, Any], snap: RuntimeSnapshot | None = None) -> list[dict[str, Any]]:
        """A chat's status flags (PHASE-39 Q4), every one, dismissed or not; none without a watched key."""
        rules = (_snap() if snap is None else snap).rules
        if not watched(rules) or conv["head_commit_id"] is None:
            return []
        return statewatch.flags_of(conn, conv["head_commit_id"], rules, api.card_of(conn, conv["id"]))

    def head_turn(conn, head: UUID) -> int | None:
        return conn.execute("SELECT max(turn) AS t FROM active_membership WHERE commit_id = %s", (head,)).fetchone()["t"]

    def retryable(snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """The generation each job kind runs now (None when off): only their failed jobs can run again."""
        s = _snap() if snap is None else snap
        return {"extract": s.extractor, "embed": s.projection, "canon": s.canon,
                "summarize": s.summarizer, "reveal": s.reveal}

    def coverage_view(conn, conv_id: UUID, usage: bool = False, lost: int | None = None,
                      snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """With `usage` (the panel's chat card and the Inspector, not the HUD's polls): the model usage, and how many facts
        a re-extraction dropped (PHASE-22 Q6; `lost`: counted already)."""
        s = _snap() if snap is None else snap
        ex_key = s.active_extractor
        pj_key = s.projection.key if s.projection else None
        rv_key = s.reveal.key if s.reveal else None
        spent = {"usage": model_usage.totals(conn, conv_id, {ex_key, pj_key, s.active_summarizer,
                                                              s.active_canon, rv_key} - {None})} if usage else {}
        if usage:
            if lost is None:
                head = conn.execute("SELECT head_commit_id FROM conversation WHERE id = %s", (conv_id,)).fetchone()
                lost = len(dropped.find(conn, head["head_commit_id"], ex_key, view_of(conn, head["head_commit_id"], snap=s))) \
                    if head and head["head_commit_id"] else 0
            spent["dropped"] = lost
            # what to show beside a failed count: the errors of the jobs "retry failed" would run again
            spent["failed_errors"] = extraction.failed_errors(conn, conv_id, [g.key for g in retryable(s).values() if g])
        compiled = extraction.coverage(conn, ex_key, conv_id).get(conv_id)
        if usage:  # PHASE-62 S3: what "read the cut turns again" would read; its `has-cut` shows the panel's button
            spent["cut"] = cut_view(conn, conv_id, snap=s)
        return {
            "extraction": {"generation": generations.describe(conn, ex_key), **(compiled or {}),
                           **({"reveal_checks": reveals.coverage(conn, rv_key, conv_id)} if compiled else {})},
            "embeddings": {"generation": generations.describe(conn, pj_key),
                           **vectors.coverage(conn, pj_key, conv_id).get(conv_id, {})},
            "canon": {"generation": generations.describe(conn, s.active_canon),
                      **canonfacts.coverage(conn, s.active_canon, conv_id)},
            **model_usage.work(conn, conv_id, ex_key, s.active_summarizer),
            **spent,
        }

    def cut_view(conn, conv_id: UUID, snap: RuntimeSnapshot | None = None) -> dict[str, Any]:
        """What "read the cut turns again" would queue for this chat, counts and a token range only (PHASE-62 S3): the
        turns the active extractor would read whole, and apart from them the scene summaries the active summarizer
        would write again. Empty at the default cap. Read by the live generations: the action queues for them."""
        s = _snap() if snap is None else snap
        ex, sm = s.extractor, s.summarizer
        head = (readmodel.conversation(conn, conv_id) or {}).get("head_commit_id")
        out: dict[str, Any] = {"cap": s.settings.extract_target_chars}
        if ex is not None and ex.key == s.active_extractor:
            found = extraction.cut_turns(conn, conv_id, ex)
            out["extract"] = {k: found[k] for k in ("turns", "pending", "failed", "characters", "input_tokens")}
        if sm is not None and sm.key == s.active_summarizer and head is not None:
            found = summaries.cut_windows(conn, conv_id, head, sm)
            out["summarize"] = {"windows": found["windows"], "pending": found["pending"],
                                "characters": found["characters"],
                                "input_tokens": [round(found["shown"] * r) for r in extraction.TOKENS_PER_CHAR]}
        return out

    def attention_inputs(conn, conv: dict[str, Any], head: UUID, view: dict[str, Any],
                         snap: RuntimeSnapshot | None = None) -> tuple[Any, ...]:
        """What "needs a look" is made of besides the view (the Inspector's chat page and the panel's hub, PHASE-52):
        dropped facts (PHASE-22 Q6), role endings (PHASE-28 Q7, PHASE-29 Q5), status flags (PHASE-39 Q4) and the
        owner's repairs with the flags'."""
        s = _snap() if snap is None else snap
        ex_key = s.active_extractor
        lost = dropped.find(conn, head, ex_key, view)
        held, aliases, dismissed = attention_held(conn, conv, head, view, snap=s)
        role_ends = {"automatic": endings.automatic(conn, view, head_turn(conn, head)), "held": held,
                     "aliases_held": aliases}
        flags = state_flags(conn, conv, snap=s)
        return lost, role_ends, flags, repair_rows(conn, conv["id"], view["repairs"], flags, dismissed)

    def attention_held(conn, conv: dict[str, Any], head: UUID, view: dict[str, Any],
                       snap: RuntimeSnapshot | None = None) -> tuple[list, list, dict]:
        """The held role endings and aliases "Needs attention" lists (PHASE-28 Q7, PHASE-29 Q5), without those the
        owner dismissed (`attention_dismiss`, PHASE-67 part 4), and {dismissal id: the row it hides}."""
        s = _snap() if snap is None else snap
        ex_key, r = s.active_extractor, view.get("resolution")
        held, hits = repairs.undismissed(endings.held(conn, head, ex_key, view), view["repairs"], "role_held", r)
        aliases, more = repairs.undismissed(endings.held_aliases(conn, head, ex_key, view,
                                                                 facts_links_of(conn, conv["id"])),
                                            view["repairs"], "alias_held", r)
        return held, aliases, hits | more

    ctx.view_of = view_of  # type: ignore[attr-defined]
    ctx.with_told = with_told  # type: ignore[attr-defined]
    ctx.carried_of = carried_of  # type: ignore[attr-defined]
    ctx.carry_keys = carry_keys  # type: ignore[attr-defined]
    ctx.carry_refused = carry_refused  # type: ignore[attr-defined]
    ctx.carry_labelled = carry_labelled  # type: ignore[attr-defined]
    ctx.carry_data = carry_data  # type: ignore[attr-defined]
    ctx.repair_rows = repair_rows  # type: ignore[attr-defined]
    ctx.state_flags = state_flags  # type: ignore[attr-defined]
    ctx.head_turn = head_turn  # type: ignore[attr-defined]
    ctx.retryable = retryable  # type: ignore[attr-defined]
    ctx.coverage_view = coverage_view  # type: ignore[attr-defined]
    ctx.cut_view = cut_view  # type: ignore[attr-defined]
    ctx.attention_inputs = attention_inputs  # type: ignore[attr-defined]
    ctx.attention_held = attention_held  # type: ignore[attr-defined]
