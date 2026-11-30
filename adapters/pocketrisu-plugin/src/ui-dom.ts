// Shared panel types, constants, and pure DOM helpers extracted from ui.ts (PHASE-74 W2-5).

import type { StatusInfo } from './core';
import type { ChatSwitch } from './chatoff';
import { failureKind } from './failure';
import { OLLAMA_DOCKER, presetMatches, VERTEX_URL, type Section } from './form';
import { t, type Lang, type StringKey } from './i18n';
import type { IconName } from './icons';
import type { EntityRow } from './inspector';
import type { HostChatScan } from './orphans';
import type { ParserPreset } from './parser-form';
import type { Method } from './restore';

export type Tab = 'status' | 'inspector' | 'settings';
export type PrimaryTab = 'home' | 'memory' | 'notes' | 'settings';
export type MemorySub = 'story' | 'explore' | 'attention' | 'map' | 'diag';

export const GROUPS = ['chat', 'connection', 'models', 'memory', 'rules', 'display', 'backup'] as const;
export type Group = typeof GROUPS[number];

export interface HubChatItem { id: string; name: string; character?: string; title?: string; turns?: number }
export interface HubMeta {
  conv?: HubChatItem | null;
  working?: { state?: string; queued?: number; failed?: number } | null;
  attention?: number;
  chats?: HubChatItem[];
}

/** The progress display on the chat screen (D28). */
export interface HudControl {
  /** Asks PocketRisu for main-page access and turns the display on if granted. */
  enable(): Promise<'on' | 'denied' | 'unsupported'>;
  disable(): Promise<void>;
  /** Why the display stopped for this session, if it did. */
  problem(): string | null;
  /** Background work was queued: follow it (this conversation, or the last one seen). */
  background(conversationId?: string): void;
}

export interface PanelDeps {
  api<T>(method: Method, path: string, body?: unknown, timeoutMs?: number): Promise<T>;
  status(): Promise<StatusInfo>;
  getArg(key: string): Promise<string>;
  setArg(key: string, value: string | number): Promise<void>;
  show(): Promise<void>;
  hide(): Promise<void>;
  hud: HudControl;
  /** NMOS off and on for the chat open now (ADR 0048). */
  chat: ChatSwitch;
  /** On-demand read of PocketRisu's active chat IDs for orphan cleanup (PHASE-68, H22). */
  scanHostChats?: () => Promise<HostChatScan>;
  /** Fetch a file from the sidecar and save it under `name` (an archive, ADR 0050); its size in bytes. */
  download(path: string, name: string): Promise<number>;
}

export interface ServerConfig {
  /** `extra_body` and `no_temperature` from PHASE-61 on (ADR 0088). */
  llm: { url: string; model: string; api_key_set: boolean; json_mode: boolean; extra_body?: Record<string, unknown>;
    no_temperature?: boolean };
  /** `max_chunks` (ADR 0062) only from a sidecar that lets the panel change it. */
  embeddings: { url: string; model: string; api_key_set: boolean; query_instruction: string; max_chunks?: number };
  rerank?: { url: string; model: string; timeout_ms: number; format: string; key_set: boolean; configured: boolean;
    note?: string };
  recall: { threshold: number; vector_min_sim: number; embed_timeout_ms?: number; top_k: number; facts_limit: number;
    pin_at_mentions?: boolean; packet_policy?: string };
  /** `on_output` (PHASE-67) only from a sidecar that has the switch. */
  extraction: { backfill: number; summaries?: boolean; canon_facts?: boolean; on_output?: boolean };
  parsers: { rules: unknown; source: string; active_rules: number; errors: string[];
    spec?: unknown; presets?: ParserPreset[] };
  queued_jobs?: number;
  install?: string | null;
}

/** An entities row with what pins/notes add (ADR 0087, ADR 0096): `pinned` is the pin's repair id, only on a pinned
 *  row; `excluded` marks a character the owner left out of cast/memory (`"cast"` or `"memory"`). */
export type PinRow = EntityRow & { excluded?: boolean | string; pinned?: string };

/** `minSim`: the vector similarity bar measured for the preset's model (`docs/perf/embedders.md`); `hint`: said when
 *  the preset is picked. */
export interface Preset { label: string | StringKey; url: string; model?: string; minSim?: number; hint?: StringKey }

/** `GET /v1/conversations/<id>/status/candidates` (PHASE-43 S2): status windows found by their shape in the chat. */
export interface StatusCandidates {
  card: string | null;
  card_name?: string | null;
  candidates: { keys: string[]; count: number; values: Record<string, string>; tracked: boolean; rule_id: string | null }[];
  pins: string[];
}

/** `GET /v1/conversations/<id>/memory-mode` (ADR 0035). */
export interface MemoryMode { strict: boolean; narrator: string | null; characters: string[] }

/** Pages read before this one and where the reader was on them, for the Back button. */
export interface Place { path: string; scroll: number; open: string[]; tab?: string | null }

export interface InspectorTabCtrl {
  getState(): string;
  setState(state: string): void;
  focus(sectionId: string): boolean;
  selectSection(sectionId: string): boolean;
}

export interface CutInfo { turns: number; windows: number; low: number; high: number; slow: number; shigh: number }

export type Localizer = (key: StringKey, vars?: Record<string, string | number>) => string;

export interface PreviewTracker {
  next(spot: HTMLElement): number;
  current(spot: HTMLElement): number | undefined;
}

/** Tracks preview rounds per container so stale responses after a cancel or re-pick are dropped. */
export function createPreviewTracker(): PreviewTracker {
  const rounds = new WeakMap<HTMLElement, number>();
  return {
    next(spot: HTMLElement): number {
      const n = (rounds.get(spot) ?? 0) + 1;
      rounds.set(spot, n);
      return n;
    },
    current(spot: HTMLElement): number | undefined {
      return rounds.get(spot);
    },
  };
}

export const LLM_PRESETS: Preset[] = [
  { label: 'preset.off', url: '' },
  { label: 'preset.ollama', url: OLLAMA_DOCKER },
  { label: 'OpenRouter', url: 'https://openrouter.ai/api/v1' },
  { label: 'OpenAI', url: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
  { label: 'Google Gemini', url: 'https://generativelanguage.googleapis.com/v1beta/openai', model: 'gemini-2.5-flash' },
  { label: 'Google Vertex AI', url: VERTEX_URL, model: 'google/gemini-3.8-flash' },  // checked on real Vertex (ADR 0022)
  { label: 'preset.custom', url: 'custom' },
];

export const EMBED_PRESETS: Preset[] = [
  { label: 'preset.off', url: '' },
  { label: 'preset.ollama', url: OLLAMA_DOCKER, model: 'qwen3-embedding:0.6b', minSim: 0.42 },
  { label: 'OpenAI', url: 'https://api.openai.com/v1', model: 'text-embedding-3-small' },
  { label: 'Voyage AI', url: 'https://api.voyageai.com/v1', model: 'voyage-4-large', minSim: 0.3, hint: 'emb.voyage_hint' },
  { label: 'preset.custom', url: 'custom' },
];

export const PARSER_EXAMPLE = {
  rules: [
    { id: 'roster', kind: 'block', role: 'char', start: '<status>', end: '</status>', entity_line: '\\[(?P<entity>[^\\]]+)\\]' },
    { id: 'hp', kind: 'regex', pattern: 'HP\\s*[:：]\\s*(?P<value>\\d+\\s*/\\s*\\d+)', key: 'HP' },
  ],
};

export const SECTION_TITLE: Record<Section, StringKey> = {
  conn: 'conn.title', llm: 'llm.title', emb: 'emb.title', rerank: 'rerank.title', tune: 'tune.title', trim: 'trimset.title',
};

export type Attrs = Record<string, string | number | boolean | undefined>;

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Attrs = {}, ...children: (Node | string)[]): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === false) continue;
    if (k === 'class') node.className = String(v);
    else if (k === 'text') node.textContent = String(v);
    else node.setAttribute(k, v === true ? '' : String(v));
  }
  for (const child of children) node.append(child);
  return node;
}

/** Visual tone of a repair action button (PHASE-71): clearly separates clickable actions from passive chips. */
export function repairTone(kind: string): 'danger' | 'undo' | 'act' {
  if (kind === 'fact_retract' || kind === 'told_retract' || kind === 'entity_exclude'
      || kind === 'state_dismiss' || kind === 'attention_dismiss') return 'danger';
  if (kind === 'undo' || kind === 'undo_batch') return 'undo';
  return 'act';
}

/** Decorative inline SVG icon for a repair action button (PHASE-71; aria-hidden, preserves exact textContent). */
export function repairIcon(kind: string): IconName | null {
  if (kind === 'fact_retract' || kind === 'told_retract' || kind === 'entity_exclude'
      || kind === 'state_dismiss' || kind === 'attention_dismiss') return 'close';
  if (kind === 'fact_correct' || kind === 'entity_note' || kind === 'fact_add') return 'edit';
  if (kind === 'fact_lock') return 'lock';
  if (kind === 'fact_hidden') return 'eyeOff';
  if (kind === 'undo' || kind === 'undo_batch' || kind === 'fact_restore' || kind === 'thread_reopen') return 'undo';
  if (kind === 'thread_close' || kind === 'alias_join' || kind === 'secret_found_out'
      || kind === 'secret_keep' || kind === 'branch_inherit') return 'check';
  return null;
}

/** An archive's file name: what it holds and when, in local time (`nmos-chat-20260929-181500.nmos.zip`). */
export function archiveName(kind: string, at: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  const stamp = `${at.getFullYear()}${p(at.getMonth() + 1)}${p(at.getDate())}-${p(at.getHours())}${p(at.getMinutes())}${p(at.getSeconds())}`;
  return `nmos-${kind}-${stamp}.nmos.zip`;
}

export function say(target: HTMLElement, text: string, kind: 'ok' | 'err' | 'warn' | 'muted' = 'muted'): void {
  target.className = `${target.classList.contains('text') ? 'text' : 'msg'} ${kind}`;
  target.textContent = text;
}

export function field(labelText: string, input: HTMLElement): HTMLElement {
  return el('div', {}, el('label', { text: labelText }), input);
}

export function presetIndex(presets: Preset[], url: string): number {
  if (!url) return 0;
  const i = presets.findIndex((p) => presetMatches(p.url, url));
  return i >= 0 ? i : presets.length - 1;
}

/** The Status tab's fix for a sidecar it cannot use: a token, a refused host, or the usual checks (audit F27). */
export function fixFor(error: string | undefined): StringKey {
  const kind = failureKind(error);
  return kind === 'unauthorized' ? 'status.fix_token' : kind === 'host_refused' ? 'status.fix_host' : 'status.fix';
}

export function errorText(lang: Lang, error: unknown): string {
  const text = error instanceof Error ? error.message : String(error);
  return text.replace(/^\/v1\/\S+ -> HTTP 422: /, t(lang, 'invalid')).replace(/^\/v1\/\S+ -> /, t(lang, 'sidecar_error'));
}
