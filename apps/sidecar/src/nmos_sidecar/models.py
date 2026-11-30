"""HTTP API models."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, PlainValidator, model_serializer, model_validator

from .canonical import storable

Hex64 = Field(pattern=r"^[0-9a-f]{64}$")

# Pydantic refuses a str holding a lone surrogate, which a browser sends for half an emoji (ADR 0029).
# Free text the sidecar stores or queries with has them replaced before validation.
Text = Annotated[str, BeforeValidator(storable)]
MAX_BODY_CHARS = 2_000_000


def _body_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ValueError("must be a string")
    if len(value) > MAX_BODY_CHARS:
        raise ValueError(f"must have at most {MAX_BODY_CHARS} characters")
    return value


# A message body as sent: its hash is verified on this text, then `ledger.store_bodies` makes it storable.
BodyText = Annotated[str, PlainValidator(_body_text)]


class ManifestMessage(BaseModel):
    host_logical_id: str = Field(min_length=1, max_length=200)
    revision_hash: str = Hex64
    role: Literal["user", "char"]
    name: Text | None = None
    disabled: bool | Literal["allBefore"] | None = None
    is_comment: bool | None = None
    swipe_id: int | None = None
    swipe_count: int = 0
    generation_id: str | None = None
    special_comments: list[Text] = Field(default_factory=list, max_length=8)


# Supported chat length (#12, docs/perf/scale.md): measured up to 25,000 messages; the extra room
# keeps a chat that grows past the measured tier syncing instead of failing with 422.
MAX_MANIFEST_MESSAGES = 30_000


class ReconcileRequest(BaseModel):
    host: Literal["pocketrisu"] = "pocketrisu"
    chat_id: str = Field(min_length=1, max_length=200)
    character_ref: Text | None = None
    # Display labels (the host's bot and chat names), refreshed on every sync; never identity.
    character_name: Text | None = Field(default=None, max_length=200)
    chat_name: Text | None = Field(default=None, max_length=200)
    # The user's persona name in this chat (ADR 0023): resolved as the persona, refreshed like the labels.
    persona_name: Text | None = Field(default=None, max_length=200)
    # The plugin's build id (ADR 0037): tells an outdated plugin. Older plugins send none.
    plugin_build: str | None = Field(default=None, max_length=40)
    hash_version: Literal[1] = 1
    # Full mode: `messages` is set and all `delta_*` / `base_*` fields are None.
    # Suffix-Delta mode (Phase 75 W2-1): `messages` is omitted (so pre-Phase-75 sidecars deterministically
    # reject with HTTP 422 instead of retracting prefix history) and `base_*` + `delta_*` carry the tail.
    messages: list[ManifestMessage] | None = Field(default=None, max_length=MAX_MANIFEST_MESSAGES)
    base_manifest_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    base_commit_id: UUID | None = None
    base_length: int | None = Field(default=None, ge=0, le=MAX_MANIFEST_MESSAGES)
    delta_start: int | None = Field(default=None, ge=0, le=MAX_MANIFEST_MESSAGES)
    delta_messages: list[ManifestMessage] | None = Field(default=None, max_length=MAX_MANIFEST_MESSAGES)
    # Why the plugin synced (PHASE-67): "request" before a main generation (and every older plugin, which sends none);
    # "output" for its background sync about 20 s after a reply. With `extract_on_output` on, an output sync schedules
    # the open turn's extraction early (`extraction.enqueue_open_turn`); off, it is only recorded.
    trigger: Literal["request", "output"] = "request"

    @model_validator(mode="after")
    def _validate_mode(self) -> ReconcileRequest:
        has_delta = any(
            v is not None
            for v in (self.base_manifest_hash, self.base_commit_id, self.base_length,
                      self.delta_start, self.delta_messages)
        )
        if self.messages is not None:
            if has_delta:
                raise ValueError("cannot combine full `messages` with delta fields")
            return self
        if (self.delta_messages is None or self.base_manifest_hash is None
                or self.base_length is None or self.delta_start is None):
            raise ValueError("either `messages` or complete delta fields (`base_manifest_hash`, `base_length`, `delta_start`, `delta_messages`) are required")
        if self.delta_start > self.base_length:
            raise ValueError("`delta_start` must not exceed `base_length`")
        if self.delta_start + len(self.delta_messages) > MAX_MANIFEST_MESSAGES:
            raise ValueError(f"manifest exceeds {MAX_MANIFEST_MESSAGES} messages")
        return self


class RevisionRef(BaseModel):
    host_logical_id: str
    revision_hash: str


class ReconcileResponse(BaseModel):
    conversation_id: UUID
    status: Literal["noop", "applied", "needs_bodies", "need_full_manifest"]
    active_commit: UUID | None
    manifest_hash: str
    needed_bodies: list[RevisionRef] = Field(default_factory=list)
    changes_summary: dict[str, int] = Field(default_factory=dict)
    commit_reason: str | None = None
    head_length: int | None = None
    memory_rev: str | None = None


class Body(BaseModel):
    host_logical_id: str
    revision_hash: str = Hex64
    content: BodyText
    metadata: dict[str, Any]


class BodiesRequest(BaseModel):
    host: Literal["pocketrisu"] = "pocketrisu"
    chat_id: str
    bodies: list[Body] = Field(max_length=20000)
    then_reconcile: ReconcileRequest | None = None


class BodiesResponse(BaseModel):
    ok: bool
    stored: int
    rejected: list[RevisionRef] = Field(default_factory=list)
    reconcile: ReconcileResponse | None = None


class CanonEntry(BaseModel):
    """One canon text of the chat as the host shows it (ADR 0045): its key, the hash of its text and what it is."""
    key: str = Field(pattern=r"^(card:(name|desc|personality|scenario|greeting)|note|persona|lore:[A-Za-z0-9_.:-]{1,120}(~[0-9]{1,4})?)$")
    hash: str = Hex64
    metadata: dict[str, Any] = Field(default_factory=dict)


class CanonSyncRequest(BaseModel):
    host: Literal["pocketrisu"] = "pocketrisu"
    chat_id: str
    entries: list[CanonEntry] = Field(max_length=5000)
    contents: dict[str, BodyText] = Field(default_factory=dict, max_length=5000)  # hash -> text the sidecar asked for
    observed_at: int | None = Field(default=None, ge=0)  # when the plugin read this canon (ms since the epoch)


class CanonSyncResponse(BaseModel):
    needed: list[str] = Field(default_factory=list)
    stored: int = 0
    applied: bool = False  # this manifest became the conversation's canon
    stale: bool = False  # a newer observation is in force: not applied
    manifest_id: str | None = None
    in_force: int | None = None


class TrimRequest(BaseModel):
    """Opt-in step-quantized old-turn trim parameters (PHASE-60 S1, ADR 0083 item 5). The default keeps 16 recent turns
    (Tier 2, owner-agreed: a multiple of the scene-summary window, `summaries.WINDOW`, aligned with the plugin); a
    request may name another."""
    keep_recent_turns: int = Field(default=16, ge=4, le=200)
    step: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _default_step(self) -> TrimRequest:
        if self.step is None:
            self.step = self.keep_recent_turns
        return self


class RetrieveRequest(BaseModel):
    host: Literal["pocketrisu"] = "pocketrisu"
    chat_id: str
    active_commit: UUID | None = None
    manifest_hash: str | None = None
    query: Text = Field(max_length=200_000)
    previous_ai: Text | None = Field(default=None, max_length=200_000)
    in_context_ids: list[str] = Field(default_factory=list, max_length=20000)
    budget_tokens: int = Field(ge=0, le=20000)
    budget_ms: int | None = Field(default=None, ge=50, le=30000)  # optional remaining client deadline (Phase 73 W0-2)
    client_timings_ms: dict[str, float] = Field(default_factory=dict)
    canon_manifest_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")  # the canon this prompt was built with
    canon_held: list[str] = Field(default_factory=list, max_length=5000)  # canon keys this prompt holds (ADR 0045)
    trim: TrimRequest | None = None


class Packet(BaseModel):
    text: str
    token_estimate: int
    excerpt_count: int


class MemoryFit(BaseModel):
    """How much memory the budget held (ADR 0036): memory lines offered (state, promises, facts, claims),
    those left out for the budget, and the smallest budget in 100s up to `packet.FIT_CAP` that holds them all (None:
    nothing left out, or more than FIT_CAP needed)."""
    offered: int
    cut: int
    fits_at: int | None = None


class CoverageResponse(BaseModel):
    """Extraction and scene-summary coverage of the head as of the request (PHASE-60 S1)."""
    recorded_through_turn: int | None = None
    covered_through_turn: int | None = None


class TrimResponse(BaseModel):
    """The sidecar's step-quantized trim boundary decision (PHASE-60 S1, ADR 0083 item 5)."""
    keep_from_id: str | None = None
    keep_from_turn: int | None = None
    reason: Literal["off", "short", "uncovered", "no_summaries", "stale", "empty_packet"] | None = None


class RetrieveResponse(BaseModel):
    trace_id: UUID
    freshness: Literal["fresh", "stale", "unknown_conversation"]
    packet: Packet
    memory: MemoryFit | None = None
    # Whether vector search ran (PHASE-15 Q5, K34): "on", "off" (no embedder, or nothing to search), or "fallback" (the
    # embedder failed or did not answer in time, so recall was lexical only). None: not recalled (stale or unknown).
    vectors: Literal["on", "off", "fallback"] | None = None
    coverage: CoverageResponse | None = None
    trim: TrimResponse | None = None
    memory_rev: str | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler: Any) -> dict[str, Any]:
        data = handler(self)
        if self.trim is None:
            data.pop("trim", None)
        if self.memory_rev is None:
            data.pop("memory_rev", None)
        return data


class OutputRequest(BaseModel):
    host: Literal["pocketrisu"] = "pocketrisu"
    chat_id: str
    host_logical_id: str | None = None
    generation_id: str | None = None
    revision_hash: str | None = None
    message_index: int | None = None


class MemoryModeRequest(BaseModel):
    """This chat's memory mode (ADR 0035): strict withholding, and a first-person narrator (None: none)."""
    strict: bool = False
    narrator: Text | None = Field(default=None, max_length=60)


class RepliesOnlyRequest(BaseModel):
    """Remember this chat's AI replies only (PHASE-48 S1): for full impersonation, where the user's message directs."""
    on: bool


class FactStatement(BaseModel):
    """A statement the owner adds (`fact_add`, PHASE-67 part 4): a REGISTRY predicate as the extractor states one,
    narrated and actual, with the knowledge marks the owner gives."""
    predicate: Text = Field(min_length=1, max_length=40)
    subject: Text = Field(min_length=1, max_length=120)
    subject_type: Literal["character", "place", "item", "group", "concept"] = "character"
    object: Text | None = Field(default=None, max_length=200)
    object_type: Literal["character", "place", "item", "group", "concept"] | None = None
    value: Text | None = Field(default=None, max_length=500)
    known_by: list[Text] = Field(default_factory=list, max_length=20)
    hidden_from: list[Text] = Field(default_factory=list, max_length=20)


class RepairRequest(BaseModel):
    """The owner repairs one item of a conversation's memory (ADR 0044): the id the Inspector shows for a thread, a
    secret or a fact (for a name split, a name of the entity), what to do, and what the kind needs: a close's outcome,
    a secret's character, a correction's new object or value, a split's other name, and the turn it takes effect.
    `fact_lock` keeps a canon fact or a correction current against the story (ADR 0047); `fact_restore` adds back a fact
    a re-extraction dropped (PHASE-22 Q7); `state_dismiss` dismisses a status flag (PHASE-39 Q4); `entity_exclude`
    leaves a name (`item`) out of the cast, or with `scope` "memory" out of memory too (PHASE-47); `entity_pin` pins a
    character (`item`, a name or an entity id) for every request of the chat (PHASE-60 S8, ADR 0087)."""
    kind: Literal["thread_close", "thread_reopen", "secret_found_out", "secret_keep", "fact_retract", "fact_correct",
                  "name_split", "fact_lock", "fact_restore", "state_dismiss", "entity_exclude", "entity_pin",
                  "fact_add", "told_retract", "fact_hidden", "attention_dismiss", "entity_note"]
    item: Text = Field(default="", max_length=120)
    outcome: Text | None = Field(default=None, max_length=32)
    character: Text | None = Field(default=None, max_length=120)
    turn: int | None = Field(default=None, ge=0)
    note: Text | None = Field(default=None, max_length=300)
    new_subject: Text | None = Field(default=None, max_length=120)
    new_object: Text | None = Field(default=None, max_length=200)
    new_value: Text | None = Field(default=None, max_length=500)
    other: Text | None = Field(default=None, max_length=120)
    entity_type: Literal["character", "place", "item", "group", "concept"] = "character"
    expect: str | None = Field(default=None, max_length=64)  # a split's preview fingerprint (PHASE-20 Q4)
    scope: Literal["cast", "memory"] = "cast"  # an exclusion's (PHASE-47 Q1): the cast only, or memory too
    # a correction of a canon statement a story conflict lists (PHASE-57 B2): the corrected canon is kept, locked
    lock: bool = False
    # PHASE-67 part 4: a correction's stated cause (none is kept from the corrected row unless given here); `fact_add`'s
    # statement (`item` is the host message id it is anchored to, or omitted with `turn` since PHASE-77); `fact_hidden`'s
    # side (kept from `character`, or not); what `attention_dismiss` dismisses (`item` is the held row's id)
    new_because: Text | None = Field(default=None, max_length=300)
    fact: FactStatement | None = None
    hidden: bool | None = None
    attention: Literal["role_held", "alias_held"] | None = None

    @model_validator(mode="after")
    def _require_item(self) -> RepairRequest:
        if not self.item and not (self.kind == "fact_add" and self.turn is not None):
            raise ValueError("item must be non-empty unless kind is 'fact_add' with turn")
        return self


class BatchRepairRequest(BaseModel):
    """Several repairs of one chat at once (PHASE-57 B1): every one is planned against the same read of its memory and
    written in one transaction, or none is. `undo` takes repairs back in the same transaction. With `preview`, only
    the plan: nothing is written."""
    items: list[RepairRequest] = Field(default_factory=list, max_length=200)
    undo: list[UUID] = Field(default_factory=list, max_length=200)
    preview: bool = False


class EntityLinkRequest(BaseModel):
    """The owner says two names of one conversation are the same entity (ADR 0025)."""
    entity_type: Literal["character", "place", "item", "group", "concept"]
    name: Text = Field(min_length=1, max_length=120)
    same_as: Text = Field(min_length=1, max_length=120)
    expect: str | None = Field(default=None, max_length=64)  # the preview's fingerprint (PHASE-20 Q4)
    # PHASE-29 Q5: the held alias (its assertion id) the owner links from "Needs attention"; its names may be mentioned
    # only in that row, so they need not be mentioned elsewhere on the head (the link waits for a mention, ADR 0025)
    held_alias: int | None = Field(default=None, ge=1)


class ReextractRequest(BaseModel):
    """The turns an undo's preview listed for re-extraction (PHASE-20 Q7): at most these are queued."""
    turns: list[int] | None = Field(default=None, max_length=10_000)


class CarryRequest(BaseModel):
    """A chat carries another chat's memory (PHASE-60 S6, ADR 0085): its source, the mode and, for `regression`, the
    characters who remember; a turn of the source's current head to stop at, or None for its end now."""
    source_conversation_id: UUID
    mode: Literal["continue", "regression"]
    entity_names: list[Annotated[Text, Field(min_length=1, max_length=120)]] = Field(default_factory=list, max_length=8)
    cutoff_turn: int | None = Field(default=None, ge=0)
    expect: str | None = Field(default=None, max_length=64)  # the preview's fingerprint


class ExpectRequest(BaseModel):
    """An undo of a join or a split, made from its preview (PHASE-20 Q4): the preview's fingerprint."""
    expect: str | None = Field(default=None, max_length=64)


class ArchiveUploadCreate(BaseModel):
    """An archive the panel is about to upload for a restore (PHASE-38 Q3): its size in bytes."""
    bytes: int = Field(ge=1, strict=True)


class ArchiveUploadChunk(BaseModel):
    """One chunk of it: base64 of its bytes (H23) and their SHA-256 (8 MB of bytes is 11,184,812 base64 characters)."""
    data: str = Field(max_length=11_184_812)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def _no_nul(value: str) -> str:
    if "\x00" in value:
        raise ValueError("must not contain NUL bytes")
    return value


# Host identifiers are stored verbatim (ADR 0029): plain str rejects lone surrogates; _no_nul rejects NUL bytes.
HostId = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_no_nul)]
MAX_ACTIVE_CHAT_REFS = 50_000
MAX_BATCH_DELETE_IDS = 500


class OrphanPreviewRequest(BaseModel):
    """Active host chat refs sent by the plugin on demand to preview conversations missing from the host (PHASE-68, H22)."""
    host: Annotated[str, Field(min_length=1, max_length=60), AfterValidator(_no_nul)] = "pocketrisu"
    active_chat_refs: list[HostId] = Field(default_factory=list, max_length=MAX_ACTIVE_CHAT_REFS)


class BatchDeleteRequest(BaseModel):
    """Conversation UUIDs the owner explicitly selected for bulk deletion (PHASE-68, ADR 0009)."""
    ids: list[UUID] = Field(min_length=1, max_length=MAX_BATCH_DELETE_IDS)
