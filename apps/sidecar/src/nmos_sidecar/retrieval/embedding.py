"""Query embedding semaphore, short-message semantic query, and prefetch cache."""

from __future__ import annotations

import re
import threading
import time

from concurrent.futures import Future

from ..llm import Embedder, LLMError
from ..policies import SEM_QUERY_POLICIES, V22_POLICIES
QWEN3_QUERY_INSTRUCTION = ("Instruct: Given a question or remark from a role-play chat, retrieve the earlier story "
                           "passage that answers or relates to it\nQuery: ")


# The query embedding's whole HTTP exchange runs this many times `embed_timeout_ms`: long enough
# to answer while recall reads and for the wait after them (QueryEmbedding), short enough that a call the request has
# given up on ends soon after, instead of holding the embedder for the next request (ADR 0061).
EMBED_CALL_FACTOR = 2


# Bound abandoned calls even when OS resolver/transport cleanup outlives async cancellation. Saturation falls back
# to lexical recall immediately. Prefetch shares the same bound; no waiting work queue accumulates.
QUERY_EMBED_MAX_INFLIGHT = 8


_QUERY_EMBED_SLOTS = threading.BoundedSemaphore(QUERY_EMBED_MAX_INFLIGHT)


# A prefetched embedding (Prefetched, ADR 0061 item 7) is asked for at the sync, before its request exists: its call
# may run at least this long, since the request follows the sync by the sync's own time (0.3–2.5 s on a long chat,
# docs/perf/scale.md), and an entry no request took within PREFETCH_TTL_S is dropped.
PREFETCH_CALL_MIN_MS = 2000


PREFETCH_TTL_S = 60.0


class QueryEmbedding:
    """The query's embedding, asked for when recall starts and collected after its reads (ADR 0061, K34).

    Before, recall waited `embed_timeout_ms` for the embedding alone, after lexical recall and before every other read:
    an embedder slower than that (a remote one, or Ollama behind a proxy: 70 % of the owner's production requests)
    gave no vectors, and the request still paid the wait. Now the call runs on its own thread while lexical recall,
    the facts, threads, scene and summaries are read, and the request waits for it at most `embed_timeout_ms` after
    those reads: it never waits longer for the embedding than before, and the embedder gets the reads' time as well.
    (A request that now has vectors pays the vector search and a fuller packet, as one with vectors always did.) The
    HTTP task has a total deadline of EMBED_CALL_FACTOR × the timeout. OS DNS resolution/transport cleanup can
    outlive cancellation; the shared slot cap bounds these outstanding threads too. No thread touches a DB connection."""

    def __init__(self, embedder: Embedder, text: str, timeout_ms: int, call_timeout_ms: int | None = None):
        self.timeout_ms = timeout_ms
        self.call_timeout_ms = call_timeout_ms or EMBED_CALL_FACTOR * timeout_ms  # the call's own bound
        self.started = time.perf_counter()
        self.call_ms: float | None = None  # how long the embedder took, once it answered
        self._future: Future[list[float]] = Future()
        self._future.set_running_or_notify_cancel()
        self._thread = threading.Thread(target=self._run, args=(embedder, text), name="nmos-query-embedding",
                                        daemon=True)
        self._thread.start()

    def _run(self, embedder: Embedder, text: str) -> None:
        if not _QUERY_EMBED_SLOTS.acquire(blocking=False):
            self._future.set_exception(LLMError("query embedding concurrency limit reached"))
            return
        started = time.perf_counter()
        try:
            (vec,) = embedder.embed([text], timeout_s=self.call_timeout_ms / 1000)
        except BaseException as exc:  # noqa: BLE001 — re-raised to the waiter, which classifies it
            self._future.set_exception(exc)
            return
        finally:
            _QUERY_EMBED_SLOTS.release()
        self.call_ms = round((time.perf_counter() - started) * 1000, 2)
        self._future.set_result(vec)

    def failed(self) -> bool:
        """Whether the call has already ended in an error. A prefetched call that failed (the embedder down for the
        moment of the sync) is not given to its request: the request asks again, as one without a prefetch does."""
        return self._future.done() and self._future.exception() is not None

    def result(self) -> list[float]:
        """The vector, waiting at most `timeout_ms` from now. LLMError when it is not there by then (the thread's call
        is cancelled at its HTTP deadline; cleanup can outlast it), or when the call failed; a ValueError (an answer of the
        wrong shape) comes through as it did."""
        try:
            return self._future.result(timeout=self.timeout_ms / 1000)
        except TimeoutError as exc:
            raise LLMError(f"embedding not answered within {self.timeout_ms} ms after recall's reads") from exc


class Prefetched:
    """Query embeddings asked for before their request (ADR 0061 item 7). A sync whose bodies carry the chat's newest
    user message starts that message's embedding (`api.bodies`); the retrieve that follows the sync — the plugin sends
    the same text as its query — takes it instead of asking again, so the embedder has had the sync's time as well.
    Keyed by the projection (D20) and the exact text (prefix included); an entry keeps the embedder it was asked of and
    is given only to a request whose embedder is that object, since a settings save rebuilds the embedder
    (`api.rebuild`) and an entry asked of the old one is not the new one's (the old object's `id()` can be reused by
    the new one, so an id is no identity; Codex on #242). An entry whose call already failed is not given either (the
    request asks again; Codex on #244). An entry is taken once, and one no request took within PREFETCH_TTL_S is
    dropped. A replay never takes one (`gather`: `known_at` is set)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str], tuple[QueryEmbedding, Embedder, float]] = {}

    def start(self, embedder: Embedder, projection: str, text: str, timeout_ms: int) -> QueryEmbedding:
        key = (projection, text)
        with self._lock:
            self._sweep()
            entry = self._entries.get(key)
            if entry is not None and entry[1] is embedder:  # the same text synced twice (a retry): one call
                return entry[0]
            pending = QueryEmbedding(embedder, text, timeout_ms,
                                     call_timeout_ms=max(EMBED_CALL_FACTOR * timeout_ms, PREFETCH_CALL_MIN_MS))
            self._entries[key] = (pending, embedder, time.monotonic())
            return pending

    def take(self, embedder: Embedder, projection: str, text: str) -> QueryEmbedding | None:
        with self._lock:
            self._sweep()
            entry = self._entries.pop((projection, text), None)
        if entry is None or entry[1] is not embedder:  # none, or asked of an embedder a settings save replaced
            return None
        if entry[0].failed():  # the sync's call failed: the request asks again rather than inherit the failure
            return None
        return entry[0]

    def _sweep(self) -> None:
        now = time.monotonic()
        for key in [k for k, (_, _, at) in self._entries.items() if now - at > PREFETCH_TTL_S]:
            del self._entries[key]
        while len(self._entries) > 64:  # requests that never came: the oldest go first
            del self._entries[min(self._entries, key=lambda k: self._entries[k][2])]


prefetched = Prefetched()


SEM_QUERY_MAX_CHARS = 40  # packet-v20 (PHASE-60 S5, ADR 0084): messages shorter than this embed with the previous reply
SEM_QUERY_ELLIPSIS_MAX_CHARS = 120  # packet-v22 (PHASE-76): subject-ellipsed/anaphoric turns up to this length


SEM_QUERY_REPLY_TAIL = 400

_ANAPHORA_CUE_V22 = re.compile(
    r"그거|그것|그건|그걸|그게|그\s?일|그때|아까|방금|그\s?사람|그\s?애|걔|그녀|그가|그는|그를|그놈|그쪽|"
    r"저거|저것|이거|이것|이건|그래서|그러면|그럼|그런데|근데|그러니까|거기|거긴|거길|어떻게\s?됐|어쩌려고|"
    r"무슨\s?뜻|무슨\s?말|왜\s?그래|왜\s?그랬|"
    r"それ|あれ|これ|さっき|あの人|彼|彼女|それで|じゃあ|どうなった|"
    r"\b(?:it|that|this|they|them|their|he|him|his|she|her|there|earlier|before|so what|then what)\b",
    re.IGNORECASE,
)
_PURE_DIALOGUE_V22 = re.compile(r"^[\"'“‘「『][^\"'”’」』\n]{1,118}[\"'”’」』][.!?…~]*$")


def needs_sem_query(query: str, policy: str) -> bool:
    """Pure, DB-free predicate shared identically by `retrieval.pipeline` and `routes.sync._start_prefetch` so
    prefetched query embeddings always match `prefetched.take()` cache keys (ADR 0061, PHASE-76)."""
    if policy not in SEM_QUERY_POLICIES:
        return False
    stripped = query.strip()
    if not stripped:
        return False
    if len(stripped) < SEM_QUERY_MAX_CHARS:
        return True
    if policy in V22_POLICIES and len(stripped) < SEM_QUERY_ELLIPSIS_MAX_CHARS:
        return bool(_ANAPHORA_CUE_V22.search(stripped) or _PURE_DIALOGUE_V22.match(stripped))
    return False


def sem_query(query: str, previous_ai: str) -> str | None:
    """Embedding text for a short message under packet-v20/v21 (PHASE-60 S5, ADR 0084): the previous reply's last
    400 characters, a line break, and the message when the stripped message is shorter than 40 characters and
    there is a previous reply; None otherwise. Both inputs are already `clean_text`-normalized."""
    if not query.strip() or len(query.strip()) >= SEM_QUERY_MAX_CHARS or not previous_ai.strip():
        return None
    return f"{previous_ai[-SEM_QUERY_REPLY_TAIL:]}\n{query}"


def sem_query_for(query: str, previous_ai: str, policy: str) -> str | None:
    """Policy-aware `sem_query` (PHASE-76): identical to `sem_query` for `packet-v20`/`v21`, and extends to
    subject-ellipsed / anaphoric / pure-dialogue turns under `SEM_QUERY_ELLIPSIS_MAX_CHARS` for `packet-v22`."""
    if not previous_ai.strip() or not needs_sem_query(query, policy):
        return None
    return f"{previous_ai[-SEM_QUERY_REPLY_TAIL:]}\n{query}"


def query_prefix(model: str, setting: str) -> str:
    if setting == "auto":
        return QWEN3_QUERY_INSTRUCTION if "qwen3-embedding" in model.lower() else ""
    if setting in ("", "none"):
        return ""
    return f"Instruct: {setting}\nQuery: "
