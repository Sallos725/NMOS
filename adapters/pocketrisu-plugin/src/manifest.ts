import { canonicalJson, normalizeText } from './canonical';
import { sha256Hex } from './hash';
import type { Body, HostChat, HostMessage, ManifestMessage, ReconcileRequest } from './types';

export const HASH_FORMAT_VERSION = 1;
const SPECIAL_COMMENT = /\{\{specialcomment::[^]*?::\}\}/g;

function selectedSwipe(message: HostMessage | undefined): string | undefined {
  const swipes = message?.swipes;
  const id = message?.swipeId;
  return Array.isArray(swipes) && Number.isInteger(id) && (id as number) >= 0 && (id as number) < swipes.length
    ? swipes[id as number] ?? '' : undefined;
}

/**
 * The text PocketRisu shows and sends: `data`. A swipe switch copies the chosen swipe into it (HOST-FACTS S3), while
 * Lua `setChat`, trigger `modifychat`, a continue and the reparse after a generation rewrite `data` alone and leave the
 * swipe as generated. Read from the swipe, memory kept a reply the model no longer saw (a status bar a trigger had
 * corrected). Only a message without `data` falls back to its selected swipe.
 */
export function selectedContent(message: HostMessage | undefined): string {
  if (typeof message?.data === 'string') return message.data;
  return selectedSwipe(message) ?? '';
}

/** Whether the host rewrote this message after it was generated: its `data` is not its selected swipe. */
export function rewritten(message: HostMessage): boolean {
  const swipe = selectedSwipe(message);
  return swipe !== undefined && typeof message.data === 'string' && message.data !== swipe;
}

export function revisionMetadata(message: HostMessage): Record<string, unknown> {
  const data = typeof message.data === 'string' ? message.data : '';
  return {
    chatId: message.chatId ?? null,
    role: message.role ?? null,
    saying: message.saying ?? null,
    name: message.name ?? null,
    otherUser: message.otherUser ?? null,
    isComment: message.isComment ?? null,
    disabled: message.disabled ?? null,
    swipeId: message.swipeId ?? null,
    generationId: message.generationInfo?.generationId ?? null,
    swipeCount: Array.isArray(message.swipes) ? message.swipes.length : 0,
    specialComments: data.match(SPECIAL_COMMENT) ?? [],
  };
}

export function hashPayload(message: HostMessage): Record<string, unknown> {
  const meta = revisionMetadata(message);
  return {
    v: HASH_FORMAT_VERSION,
    chatId: meta.chatId,
    role: meta.role,
    saying: meta.saying,
    name: meta.name,
    otherUser: meta.otherUser,
    isComment: meta.isComment,
    disabled: meta.disabled,
    swipeId: meta.swipeId,
    selectedContent: selectedContent(message),
    generationId: meta.generationId,
  };
}

/** Bodies by `bodyKey`, built only for the keys the sidecar asks for. */
export interface Bodies {
  get(key: string): Body | undefined;
  /** Whether the message behind `key` was rewritten by the host after it was generated (`rewritten`). */
  rewritten(key: string): boolean;
}

export interface BuiltManifest {
  request: ReconcileRequest;
  bodies: Bodies;
  /** Messages hashed for this manifest (all of them without a cache). */
  hashed: number;
}

export const bodyKey = (logicalId: string, revisionHash: string): string => `${logicalId}\n${revisionHash}`;

export interface Labels {
  characterName?: string | null;
  personaName?: string | null;
}

const LABEL_MAX = 200;

function labelOf(value: unknown): string | undefined {
  const text = typeof value === 'string' ? value.trim() : '';
  return text ? text.slice(0, LABEL_MAX) : undefined;
}

function manifestEntry(m: HostMessage, revisionHash: string): ManifestMessage {
  const meta = revisionMetadata(m);
  return {
    host_logical_id: String(m.chatId ?? ''),
    revision_hash: revisionHash,
    role: m.role,
    name: m.name ?? null,
    disabled: m.disabled ?? null,
    is_comment: m.isComment ?? null,
    swipe_id: m.swipeId ?? null,
    swipe_count: meta.swipeCount as number,
    generation_id: (meta.generationId as string | null) ?? null,
    special_comments: meta.specialComments as string[],
  };
}

/** Compact fixed-size 128-bit 4-lane fingerprint `[length, h1, h2, h3, h4]` over UTF-16 code units. */
function contentFingerprint(s: string): readonly [number, number, number, number, number] {
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b1;
  let h3 = 0x85ebca6b;
  let h4 = 0xc2b2ae35;
  const len = s.length;
  h1 = Math.imul(h1 ^ len, 0x01000193) >>> 0;
  h2 = Math.imul(h2 ^ (len + 17), 0x85ebca6b) >>> 0;
  h3 = Math.imul(h3 ^ (Math.imul(len, 31) + 7), 0xc2b2ae35) >>> 0;
  h4 = Math.imul(h4 ^ ((len << 5) ^ (len >>> 2)), 0x27d4eb2f) >>> 0;
  for (let i = 0; i < len; i++) {
    const c = s.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ (c + 17), 0x85ebca6b) >>> 0;
    h3 = Math.imul(h3 ^ (c * 31 + 7), 0xc2b2ae35) >>> 0;
    h4 = Math.imul(h4 ^ ((c << 5) ^ (c >>> 2)), 0x27d4eb2f) >>> 0;
  }
  h1 ^= h1 >>> 16; h1 = Math.imul(h1, 0x85ebca6b) >>> 0; h1 ^= h1 >>> 13;
  h2 ^= h2 >>> 16; h2 = Math.imul(h2, 0xc2b2ae35) >>> 0; h2 ^= h2 >>> 13;
  h3 ^= h3 >>> 16; h3 = Math.imul(h3, 0x27d4eb2f) >>> 0; h3 ^= h3 >>> 13;
  h4 ^= h4 >>> 16; h4 = Math.imul(h4, 0x165667b1) >>> 0; h4 ^= h4 >>> 13;
  return [len, h1, h2, h3, h4];
}

function isPrimitive(v: unknown): boolean {
  return v === null || v === undefined || (typeof v !== 'object' && typeof v !== 'function');
}

/**
 * Every input of a message's hash and manifest entry, with raw `content` and `data` replaced by
 * fixed-size 128-bit 4-lane fingerprints so zero raw message text is retained in iframe RAM (Phase 75,
 * iOS/WebKit low-memory hardening). `undefined` when a field is not a primitive (always hashed).
 */
interface Snapshot {
  role: unknown;
  saying: unknown;
  name: unknown;
  otherUser: unknown;
  isComment: unknown;
  disabled: unknown;
  swipeId: unknown;
  generationId: unknown;
  swipeCount: number;
  cLen: number;
  c1: number;
  c2: number;
  c3: number;
  c4: number;
  hasDiffData: boolean;
  dLen: number;
  d1: number;
  d2: number;
  d3: number;
  d4: number;
  sourceChars: number;
}

function snapshotOf(m: HostMessage): Snapshot | undefined {
  const content = selectedContent(m);
  const data = typeof m.data === 'string' ? m.data : '';
  const generationId = m.generationInfo?.generationId;
  if (typeof content !== 'string'
    || !isPrimitive(m.role) || !isPrimitive(m.saying) || !isPrimitive(m.name)
    || !isPrimitive(m.otherUser) || !isPrimitive(m.isComment) || !isPrimitive(m.disabled)
    || !isPrimitive(m.swipeId) || !isPrimitive(generationId)) {
    return undefined;
  }
  const swipeCount = Array.isArray(m.swipes) ? m.swipes.length : 0;
  const [cLen, c1, c2, c3, c4] = contentFingerprint(content);
  const hasDiffData = data !== content;
  let dLen = 0, d1 = 0, d2 = 0, d3 = 0, d4 = 0;
  if (hasDiffData) {
    [dLen, d1, d2, d3, d4] = contentFingerprint(data);
  }
  return {
    role: m.role,
    saying: m.saying,
    name: m.name,
    otherUser: m.otherUser,
    isComment: m.isComment,
    disabled: m.disabled,
    swipeId: m.swipeId,
    generationId,
    swipeCount,
    cLen, c1, c2, c3, c4,
    hasDiffData,
    dLen, d1, d2, d3, d4,
    sourceChars: cLen + (hasDiffData ? dLen : 0),
  };
}

function sameSnapshot(a: Snapshot, b: Snapshot): boolean {
  if (a.role !== b.role || a.saying !== b.saying || a.name !== b.name || a.otherUser !== b.otherUser
    || a.isComment !== b.isComment || a.disabled !== b.disabled || a.swipeId !== b.swipeId
    || a.generationId !== b.generationId || a.swipeCount !== b.swipeCount
    || a.cLen !== b.cLen || a.c1 !== b.c1 || a.c2 !== b.c2 || a.c3 !== b.c3 || a.c4 !== b.c4
    || a.hasDiffData !== b.hasDiffData) {
    return false;
  }
  if (a.hasDiffData) {
    return a.dLen === b.dLen && a.d1 === b.d1 && a.d2 === b.d2 && a.d3 === b.d3 && a.d4 === b.d4;
  }
  return true;
}

interface Cached {
  snapshot: Snapshot;
  entry: ManifestMessage;
}

function finish(chat: HostChat, messages: HostMessage[], entries: ManifestMessage[], characterRef: string | null,
                labels: Labels, hashed: number): BuiltManifest {
  const index = new Map<string, number>();
  entries.forEach((e, i) => index.set(bodyKey(e.host_logical_id, e.revision_hash), i));
  const bodies: Bodies = {
    get(key) {
      const i = index.get(key);
      if (i === undefined) return undefined;
      const m = messages[i] as HostMessage;
      const e = entries[i] as ManifestMessage;
      return { host_logical_id: e.host_logical_id, revision_hash: e.revision_hash,
        content: normalizeText(selectedContent(m)), metadata: revisionMetadata(m) };
    },
    rewritten(key) {
      const i = index.get(key);
      return i !== undefined && rewritten(messages[i] as HostMessage);
    },
  };
  return {
    request: {
      host: 'pocketrisu', chat_id: String(chat.id ?? ''), character_ref: characterRef,
      character_name: labelOf(labels.characterName), chat_name: labelOf(chat.name),
      persona_name: labelOf(labels.personaName), hash_version: 1, messages: entries,
    },
    bodies,
    hashed,
  };
}

export async function buildManifest(chat: HostChat, characterRef: string | null, labels: Labels = {}): Promise<BuiltManifest> {
  const messages = Array.isArray(chat.message) ? chat.message : [];
  const hashes = await Promise.all(messages.map((m) => sha256Hex(canonicalJson(hashPayload(m)))));
  const entries = messages.map((m, i) => manifestEntry(m, hashes[i] as string));
  return finish(chat, messages, entries, characterRef, labels, messages.length);
}

const CACHED_CHATS = 2;
// WebKit/iPhone Safari logical source-char cap: keep 2 normal chats warm, evict older giant chat when 2 chats exceed 12M logical chars.
const CACHED_CHARS_LIMIT = 12_000_000;
/** Hard single-chat entry cap aligned with sidecar `MAX_MANIFEST_MESSAGES` (Phase 75, W1-2). */
export const MAX_CACHED_ENTRIES = 30_000;

/**
 * `buildManifest` that hashes only new or changed messages (Track A, A2). Per host chat, it keeps each
 * message's compact 128-bit fingerprint and entry, keyed by message id (zero raw message text retained);
 * order is rebuilt on every call, so order changes stay visible. Output is identical to `buildManifest`.
 */
export function createManifestBuilder() {
  const chats = new Map<string, { map: Map<string, Cached>; chars: number }>();
  let totalChars = 0;

  async function build(chat: HostChat, characterRef: string | null, labels: Labels = {}): Promise<BuiltManifest> {
    const messages = Array.isArray(chat.message) ? chat.message : [];
    const chatKey = String(chat.id ?? '');
    const prevEntry = chats.get(chatKey);
    const previous = prevEntry?.map ?? new Map<string, Cached>();
    if (prevEntry) {
      totalChars -= prevEntry.chars;
      chats.delete(chatKey);
    }
    const next = new Map<string, Cached>();
    let nextChars = 0;
    const entries: (ManifestMessage | undefined)[] = new Array(messages.length);
    const snapshots: (Snapshot | undefined)[] = new Array(messages.length);
    const missing: number[] = [];
    const seen = new Set<string>();
    messages.forEach((m, i) => {
      const id = m.chatId;
      // Ids are unique within a chat (H6). A message without a usable id, or a repeat of an id, is
      // hashed every time and never cached.
      const snapshot = typeof id === 'string' && id !== '' && !seen.has(id) ? snapshotOf(m) : undefined;
      if (typeof id === 'string') seen.add(id);
      snapshots[i] = snapshot;
      const hit = snapshot ? previous.get(id as string) : undefined;
      if (hit && sameSnapshot(hit.snapshot, snapshot!)) {
        entries[i] = hit.entry;
        if (next.size < MAX_CACHED_ENTRIES) {
          next.set(id as string, hit);
          nextChars += hit.snapshot.sourceChars;
        }
      } else {
        missing.push(i);
      }
    });
    const hashes = await Promise.all(missing.map((i) => sha256Hex(canonicalJson(hashPayload(messages[i] as HostMessage)))));
    missing.forEach((i, j) => {
      const m = messages[i] as HostMessage;
      const entry = manifestEntry(m, hashes[j] as string);
      entries[i] = entry;
      const snapshot = snapshots[i];
      if (snapshot && next.size < MAX_CACHED_ENTRIES) {
        next.set(m.chatId as string, { snapshot, entry });
        nextChars += snapshot.sourceChars;
      }
    });
    chats.set(chatKey, { map: next, chars: nextChars });
    totalChars += nextChars;
    while (chats.size > CACHED_CHATS || (chats.size > 1 && totalChars > CACHED_CHARS_LIMIT)) {
      const oldestKey = chats.keys().next().value as string;
      const evicted = chats.get(oldestKey);
      chats.delete(oldestKey);
      if (evicted) totalChars -= evicted.chars;
    }
    return finish(chat, messages, entries as ManifestMessage[], characterRef, labels, missing.length);
  }

  return Object.assign(build, {
    clear(): void {
      chats.clear();
      totalChars = 0;
    },
  });
}
