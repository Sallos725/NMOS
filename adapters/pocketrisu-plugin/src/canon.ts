// Canon sources (Phase 14, ADR 0045): what the card, the chat's author's note, its persona and the lorebooks say,
// as the host shows them to this chat. Pure: the host reads are in host.ts, the sync in core.ts.

import { canonicalJson, normalizeText } from './canonical';
import { sha256Hex } from './hash';
import { stripNoteBlocks } from './notes';
import { isTextPart } from './placement';
import type { HostChat, PromptMessage } from './types';

/** A lorebook entry as `getCurrentLorebookEntries()` returns it (H19). */
export interface HostLoreEntry {
  id?: string;
  key?: string;
  secondkey?: string;
  comment?: string;
  content?: string;
  mode?: string;
  alwaysActive?: boolean;
  folder?: string;
}

/** The card's story fields, read with the character off the request path (H19). */
export interface HostCard {
  name?: string;
  desc?: string;
  personality?: string;
  scenario?: string;
  firstMessage?: string;
  alternateGreetings?: string[];
  globalLore?: HostLoreEntry[];
}

export interface HostPersona {
  id?: string;
  name?: string;
  personaPrompt?: string;
}

export interface CanonText {
  key: string;
  text: string;
  metadata: Record<string, unknown>;
}

const ID = /^[A-Za-z0-9_.:-]{1,110}$/; // the sidecar's key pattern; `~` is kept for the suffix of a repeated key
/** A text longer than this is not kept (the sidecar takes up to 2,000,000 characters per text). */
export const MAX_CANON_CHARS = 1_900_000;

/** FNV-1a (32-bit), for a stable key of an entry that has no id. */
function fnv(text: string): string {
  let h = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(16).padStart(8, '0');
}

/** An entry's canon key: its host id, else a hash of what names it (not its content, so an edit keeps the key). */
export function loreKey(entry: HostLoreEntry): string {
  if (typeof entry.id === 'string' && ID.test(entry.id)) return `lore:${entry.id}`;
  return `lore:f${fnv([entry.comment ?? '', entry.key ?? '', entry.secondkey ?? '', entry.mode ?? ''].join('\u0000'))}`;
}

/** The words of a lorebook key field (comma- or line-separated). */
function keysOf(field: string | undefined): string[] {
  return (field ?? '').split(/[,\n]/).map((k) => k.trim()).filter(Boolean);
}

const text = (value: unknown): string => (typeof value === 'string' ? value.trim() : '');

interface LoreIndex {
  refs: Set<HostLoreEntry>;
  ids: Set<string>;
  byContent: Map<string | undefined, HostLoreEntry[]>;
}

/** O(1)-average lookup table preserving exact `same(a, b)` semantics:
 *  `a === b || (!!a.id && a.id === b.id) || (a.content === b.content && a.key === b.key && a.comment === b.comment)`. */
function indexLore(entries: HostLoreEntry[]): LoreIndex {
  const refs = new Set<HostLoreEntry>();
  const ids = new Set<string>();
  const byContent = new Map<string | undefined, HostLoreEntry[]>();
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    if (!e) continue;
    refs.add(e);
    if (e.id) ids.add(e.id);
    const bucket = byContent.get(e.content);
    if (bucket) bucket.push(e);
    else byContent.set(e.content, [e]);
  }
  return { refs, ids, byContent };
}

function hasLore(index: LoreIndex, entry: HostLoreEntry): boolean {
  if (index.refs.has(entry)) return true;
  if (entry.id && index.ids.has(entry.id)) return true;
  const bucket = index.byContent.get(entry.content);
  if (!bucket) return false;
  for (let i = 0; i < bucket.length; i++) {
    const e = bucket[i]!;
    if (e.key === entry.key && e.comment === entry.comment) return true;
  }
  return false;
}

/**
 * The chat's canon: the card's story fields and the greeting it started from, the author's note, the persona's
 * prompt, and every lorebook entry with content (folders are structure, not canon). Instructions, example messages
 * and assets are not canon (PHASE-14 Q1).
 */
export function canonTexts(card: HostCard | null, chat: HostChat, lore: HostLoreEntry[], persona: HostPersona | null):
  CanonText[] {
  const out: CanonText[] = [];
  const add = (key: string, value: unknown, metadata: Record<string, unknown> = {}) => {
    // Kept as the host has it (only its hash is normalized); an empty or blank text is no canon.
    if (typeof value === 'string' && value.trim() && value.length <= MAX_CANON_CHARS) out.push({ key, text: value, metadata });
  };
  if (card) {
    for (const field of ['name', 'desc', 'personality', 'scenario'] as const) add(`card:${field}`, card[field], { field });
    const index = Number.isInteger(chat.fmIndex) ? Number(chat.fmIndex) : -1;
    add('card:greeting', index < 0 ? card.firstMessage : card.alternateGreetings?.[index], { field: 'greeting', index });
  }
  if (typeof chat.note === 'string') { // NMOS's own sections are not canon; the metadata names them (PHASE-50 S5)
    const note = stripNoteBlocks(chat.note);
    add('note', note.text, note.blocks.length ? { nmos_blocks: note.blocks } : {});
  }
  if (persona) add('persona', persona.personaPrompt, { name: text(persona.name) || undefined, persona_id: persona.id });
  const local = Array.isArray(chat.localLore) ? chat.localLore : [];
  const global = Array.isArray(card?.globalLore) ? card!.globalLore! : [];
  const localIdx = lore.length > 0 && local.length > 0 ? indexLore(local) : null;
  const globalIdx = lore.length > 0 && global.length > 0 ? indexLore(global) : null;
  const seen = new Map<string, number>();
  for (const entry of lore) {
    if (!entry || entry.mode === 'folder') continue;
    let key = loreKey(entry);
    const n = seen.get(key) ?? 0;
    seen.set(key, n + 1);
    if (n) key = `${key}~${n}`; // two entries alike in what names them: keep both, in host order
    const scope = (localIdx && hasLore(localIdx, entry)) ? 'chat'
      : (globalIdx && hasLore(globalIdx, entry)) ? 'character'
      : card ? 'module' : null;
    // `keys` are what the entry is about (the sidecar reads them as its names); a selective entry's secondary keys
    // (`secondkey`) only gate when it fires, so they go apart, and only when there are any (an entry without them
    // keeps the metadata, and the manifest id, it had).
    const triggers = keysOf(entry.secondkey);
    add(key, entry.content, { scope: scope ?? undefined, mode: entry.mode, always_active: !!entry.alwaysActive,
      keys: keysOf(entry.key), trigger_keys: triggers.length ? triggers : undefined,
      comment: text(entry.comment) || undefined });
  }
  return out;
}

const NAME_MACRO = /\{\{\s*(char|bot|user)\s*\}\}/gi;
/** A line shorter than this says too little to show that its text is in a prompt. */
const HELD_MIN_LINE = 12;
/** The share of a text's lines a prompt must hold when the text is not in it whole (ADR 0047). */
const HELD_SHARE = 0.8;
/** Minimum canon entry count to engage the 262,144-bit trigram Bloom filter + prompt line set prefilter. */
const PREFILTER_MIN_ENTRIES = 8;

function trigramHash(s: string, i: number): number {
  return ((s.charCodeAt(i) * 31 + s.charCodeAt(i + 1)) * 31 + s.charCodeAt(i + 2)) & 0x3ffff;
}

function trigramProbes(s: string): [number, number, number] {
  const end = s.length - 3;
  if (end < 0) return [-1, -1, -1];
  const h0 = trigramHash(s, 0);
  const h1 = end > 0 ? trigramHash(s, end >> 1) : h0;
  const h2 = end > 0 ? trigramHash(s, end) : h0;
  return [h0, h1, h2];
}

function bloomHasProbes(bloom: Uint32Array, h0: number, h1: number, h2: number): boolean {
  if (h0 < 0) return true;
  if ((bloom[h0 >>> 5]! & (1 << (h0 & 31))) === 0) return false;
  if ((bloom[h2 >>> 5]! & (1 << (h2 & 31))) === 0) return false;
  if ((bloom[h1 >>> 5]! & (1 << (h1 & 31))) === 0) return false;
  return true;
}

export interface PreparedCanonLine {
  text: string;
  h0: number;
  h1: number;
  h2: number;
}

export interface PreparedCanonEntry {
  key: string;
  whole: string;
  h0: number;
  h1: number;
  h2: number;
  lines: PreparedCanonLine[];
}

/** Pre-normalizes canon entries and precomputes trigram probes once per unchanged canon snapshot (Phase 75, K36). */
export function prepareHeldCanon(canon: CanonText[]): PreparedCanonEntry[] {
  const character = canon.find((c) => c.key === 'card:name')?.text.trim();
  const persona = canon.find((c) => c.key === 'persona')?.metadata.name;
  const user = typeof persona === 'string' && persona.trim() ? persona.trim() : undefined;
  const named = (value: string) =>
    value.replace(NAME_MACRO, (m, which: string) => (which.toLowerCase() === 'user' ? user : character) ?? m);
  const prepared: PreparedCanonEntry[] = [];
  for (let i = 0; i < canon.length; i++) {
    const c = canon[i]!;
    if (c.key === 'card:name') continue;
    const whole = normalizeText(named(c.text)).trim();
    const [h0, h1, h2] = trigramProbes(whole);
    const rawLines = whole.split('\n');
    const lines: PreparedCanonLine[] = [];
    for (let j = 0; j < rawLines.length; j++) {
      const l = rawLines[j]!.trim();
      if (l.length >= HELD_MIN_LINE && !l.includes('{{')) {
        const [lh0, lh1, lh2] = trigramProbes(l);
        lines.push({ text: l, h0: lh0, h1: lh1, h2: lh2 });
      }
    }
    prepared.push({ key: c.key, whole, h0, h1, h2, lines });
  }
  return prepared;
}

/** Matches pre-prepared canon entries against `prompt` with 0%-false-negative trigram Bloom + prompt-line prefilter
 *  and exact early-exit line accounting. Bit-for-bit identical to naive `heldKeys`. */
export function heldKeysPrepared(prepared: PreparedCanonEntry[], prompt: PromptMessage[], canonCount = prepared.length): string[] {
  if (prepared.length === 0) return [];
  // A multipart message's text parts count too (the same reading as `contentText`, kept here so the bundle's module
  // order stays as it was).
  const textOf = (content: unknown): string => (typeof content === 'string' ? content
    : Array.isArray(content) ? content.filter(isTextPart).map((part) => part.text).join('\n') : '');
  const all = normalizeText(prompt.map((m) => textOf(m?.content)).join('\n'));

  let bloom: Uint32Array | null = null;
  let promptLines: Set<string> | null = null;
  if (canonCount >= PREFILTER_MIN_ENTRIES) {
    bloom = new Uint32Array(8192); // 262,144 bits (mask 0x3ffff)
    const limit = all.length - 2;
    for (let i = 0; i < limit; i++) {
      const h = ((all.charCodeAt(i) * 31 + all.charCodeAt(i + 1)) * 31 + all.charCodeAt(i + 2)) & 0x3ffff;
      bloom[h >>> 5]! |= 1 << (h & 31);
    }
    promptLines = new Set<string>();
    const split = all.split('\n');
    for (let i = 0; i < split.length; i++) {
      const trimmed = split[i]!.trim();
      if (trimmed.length >= HELD_MIN_LINE) promptLines.add(trimmed);
    }
  }

  const out: string[] = [];
  for (let i = 0; i < prepared.length; i++) {
    const entry = prepared[i]!;
    if (promptLines) {
      if (promptLines.has(entry.whole) || (bloomHasProbes(bloom!, entry.h0, entry.h1, entry.h2) && all.includes(entry.whole))) {
        out.push(entry.key);
        continue;
      }
    } else if (all.includes(entry.whole)) {
      out.push(entry.key);
      continue;
    }
    const lines = entry.lines;
    if (lines.length < 2) continue;
    const threshold = HELD_SHARE * lines.length;
    let hits = 0;
    for (let j = 0; j < lines.length; j++) {
      const line = lines[j]!;
      const matched = promptLines
        ? (promptLines.has(line.text) || (bloomHasProbes(bloom!, line.h0, line.h1, line.h2) && all.includes(line.text)))
        : all.includes(line.text);
      if (matched) {
        hits++;
        if (hits >= threshold) {
          out.push(entry.key);
          break;
        }
      }
      if (hits + (lines.length - 1 - j) < threshold) break;
    }
  }
  return out;
}

/**
 * The canon keys whose text the outgoing prompt holds (the host sent them; an entry it activated, H19). The host puts
 * the names in for its name macros (`{{char}}`, `{{user}}`) and may render other syntax in a text, so a text counts as
 * held when, with the names in, it is in the prompt whole, or when HELD_SHARE of its lines are (lines of at least
 * HELD_MIN_LINE characters and no other macro; a text needs two such lines).
 */
export function heldKeys(canon: CanonText[], prompt: PromptMessage[]): string[] {
  return heldKeysPrepared(prepareHeldCanon(canon), prompt, canon.length);
}

export interface CanonEntry {
  key: string;
  hash: string;
  metadata: Record<string, unknown>;
}

/** The hash a canon text is sent and kept under: SHA-256 of its normalized text (the sidecar's `content_hash`). */
export function canonHash(text: string): Promise<string> {
  return sha256Hex(normalizeText(text));
}

/** A manifest's id: SHA-256 of the canonical JSON of its entries in key order (the sidecar's `manifest_id`,
 *  fixtures/unit/canon-manifest-v1.json). */
export function canonManifestId(entries: CanonEntry[]): Promise<string> {
  const rows = entries.map((e) => ({ key: e.key, hash: e.hash, metadata: e.metadata ?? {} }))
    .sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  return sha256Hex(canonicalJson(rows));
}
