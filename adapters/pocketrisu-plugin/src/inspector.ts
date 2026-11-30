// The sidecar's inspector pages, shown inside the NMOS panel. The sidecar escapes every value; this
// keeps only the markup those pages use, so nothing else can reach the plugin frame.

import type { Lang, StringKey } from './i18n';

const TAGS = new Set(['DIV', 'P', 'H1', 'H2', 'SPAN', 'B', 'STRONG', 'PRE', 'BR', 'A', 'TABLE', 'THEAD', 'TBODY',
  'TR', 'TH', 'TD', 'DETAILS', 'SUMMARY']);
const UUID = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
// A source-turn page (PHASE-33 Q7): a turn index.
const TURN = '/t/(?:0|[1-9][0-9]{0,6})';
// Section folds and the contents that links to them (`s-facts`, `s-takes_part`, `#s-facts`).
const SECTION = /^s-[a-z_]{1,24}$/;
// The memory map (PHASE-55), whole or around one person.
const MAP = `map(?:\\?focus=${UUID})?`;
// What a page of the sidecar's may ask the plugin to do itself (PHASE-52): nothing else survives in `data-act`.
export const ACTS = new Set(['notes', 'settings', 'backup', 'retry']);

/** The sidecar API path for an inspector link (`/inspector`, `/inspector/calls`, `/inspector/c/<id>`,
 * `/inspector/c/<id>/e/<id>`, `/inspector/c/<id>/t/<turn>`), or null. */
export function inspectorApiPath(href: string | null): string | null {
  const m = new RegExp(`^/inspector(/calls|/c/${UUID}(?:/e/${UUID}|${TURN})?)?(?:[?#]|$)`, 'i').exec(href ?? '');
  if (m) return `/v1/inspector${m[1] ?? ''}`;
  const v = new RegExp(`^/views(/chats|/c/${UUID}/(?:memory|explore|attention|working|${MAP}|person/${UUID})|/hub\\?conversation=${UUID})(?:#|$)`, 'i')
    .exec(href ?? '');
  return v ? `/v1/views${v[1]}` : null; // the panel's screens (PHASE-52, PHASE-55, PHASE-69)
}

/** The conversation id of an inspector conversation, character or source-turn API path, or null. */
export function inspectorConversation(path: string): string | null {
  const m = new RegExp(`^/v1/inspector/c/(${UUID})(?:/e/${UUID}|${TURN})?$`, 'i').exec(path)
    ?? new RegExp(`^/v1/views/c/(${UUID})/(?:memory|explore|attention|working|${MAP}|person/${UUID})$`, 'i').exec(path);
  return m ? (m[1] as string) : null;
}

/** The conversation and entity of an inspector character API path, or null. */
export function inspectorEntity(path: string): { conversation: string; entity: string } | null {
  const m = new RegExp(`^/v1/inspector/c/(${UUID})/e/(${UUID})$`, 'i').exec(path)
    ?? new RegExp(`^/v1/views/c/(${UUID})/person/(${UUID})$`, 'i').exec(path);
  return m ? { conversation: m[1] as string, entity: m[2] as string } : null;
}

/** An entity as `GET /v1/conversations/<id>/entities` lists it; `links` only from sidecars with ADR 0025. */
export interface EntityRow {
  id: string;
  type: string;
  name: string;
  names: string[];
  mentions: number;
  persona?: boolean;
  links?: { id: string; name: string; same_as: string }[];
  aliases?: { name: string; other: string; turn: number | null }[];
  note?: { id: string; text: string };
}

/** A repair the inspector marks for the panel (ADR 0044): what to do, to which item, and a character or field. */
export interface RepairAction { kind: string; item: string; extra: string | null }

const REPAIR = /^(thread_close|thread_reopen|secret_found_out|secret_keep|fact_retract|fact_correct|fact_lock|fact_restore|state_dismiss|entity_exclude|entity_note|undo|undo_batch|alias_join|branch_inherit|told_retract|fact_hidden|attention_dismiss|fact_add):(-?[0-9a-f-]{1,64})(?::([A-Za-z0-9%._~,-]{1,600}))?$/;

/** A request a bulk action sends for one row (PHASE-57 B1): a repair, or a repair taken back. */
export type BulkRequest = { kind: string; item: string; outcome?: string; attention?: 'role_held' | 'alias_held' } | { undo: string };
/** A row of "Needs attention" the panel can select (PHASE-57 B1): its kind, the kind's label, what Apply and Retract
 * send for it. */
export interface BulkMark { g: string; l: string; apply?: BulkRequest; retract?: BulkRequest }

const BULK_KINDS = new Set(['thread_close', 'fact_retract', 'fact_lock', 'fact_restore', 'state_dismiss', 'attention_dismiss']);
const ID = /^-?[0-9a-f-]{1,64}$/;

function bulkRequest(raw: unknown): BulkRequest | undefined | null {
  if (raw === undefined) return undefined;
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if ('undo' in r) return typeof r.undo === 'string' && ID.test(r.undo) && Object.keys(r).length === 1 ? { undo: r.undo } : null;
  if (typeof r.kind !== 'string' || !BULK_KINDS.has(r.kind) || typeof r.item !== 'string' || !ID.test(r.item)) return null;
  if (r.outcome !== undefined && (typeof r.outcome !== 'string' || !/^[a-z_]{1,32}$/.test(r.outcome))) return null;
  if (r.attention !== undefined && r.attention !== 'role_held' && r.attention !== 'alias_held') return null;
  return {
    kind: r.kind, item: r.item,
    ...(typeof r.outcome === 'string' ? { outcome: r.outcome } : {}),
    ...(r.attention === 'role_held' || r.attention === 'alias_held' ? { attention: r.attention } : {}),
  };
}

/** Parse a `data-bulk` value (JSON the sidecar writes); null for anything else. Data only: request bodies and a label. */
export function bulkMark(value: string | null): BulkMark | null {
  if (!value || value.length > 2000) return null;
  let raw: unknown;
  try { raw = JSON.parse(value); } catch { return null; }
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.g !== 'string' || !/^[a-z_]{1,40}$/.test(r.g) || typeof r.l !== 'string' || r.l.length > 120) return null;
  const apply = bulkRequest(r.apply);
  const retract = bulkRequest(r.retract);
  if (apply === null || retract === null || (!apply && !retract)) return null;
  return { g: r.g, l: r.l, ...(apply ? { apply } : {}), ...(retract ? { retract } : {}) };
}

/** Parse a `data-repair` value (`kind:item[:extra]`, the extra percent-encoded, so a name is any text); null for
 * anything else. The extra is data only: a request body and a button's text. */
export function repairAction(value: string | null): RepairAction | null {
  const m = value ? REPAIR.exec(value) : null;
  if (!m?.[1] || !m[2]) return null;
  let extra: string | null = null;
  if (m[3] !== undefined) {
    try {
      extra = decodeURIComponent(m[3]);
    } catch {
      return null;
    }
    if (!extra.trim() || extra.length > 120 || /[\u0000-\u001f\u007f]/.test(extra)) return null;
  }
  return { kind: m[1], item: m[2], extra };
}

/** The two names of a held alias mark (`alias_join:<assertion id>:<name>|<other>`, PHASE-29 Q5); null when they are
 * not two names. The server checks them against the held row again. */
export function aliasPair(action: RepairAction): { name: string; same_as: string } | null {
  if (action.kind !== 'alias_join' || !action.extra || !/^[0-9]+$/.test(action.item)) return null;
  const at = action.extra.indexOf('|');
  const name = at > 0 ? action.extra.slice(0, at).trim() : '';
  const same_as = at > 0 ? action.extra.slice(at + 1).trim() : '';
  return name && same_as ? { name, same_as } : null;
}

/** The outcomes a close mark offers (`kind,kind…`, the default first); empty for a mark without them. */
export function closeOutcomes(extra: string | null): string[] {
  return (extra ?? '').split(',').filter((o) => /^[a-z_]{1,24}$/.test(o));
}

/** The story's aliases the owner can split on an entity's page (ADR 0044, K8): each pair once, and only while both
 * names are this entity's (an alias resolution refused joins nothing). */
export function splitChoices(self: EntityRow): { name: string; other: string }[] {
  const own = new Set(self.names.map((n) => n.trim().toLowerCase()));
  const seen = new Set<string>();
  const out: { name: string; other: string }[] = [];
  for (const { name, other } of self.aliases ?? []) {
    const a = name.trim().toLowerCase();
    const b = other.trim().toLowerCase();
    const key = a < b ? `${a}\u0000${b}` : `${b}\u0000${a}`;
    if (a === b || !own.has(a) || !own.has(b) || seen.has(key)) continue;
    seen.add(key);
    out.push({ name, other });
  }
  return out;
}

/** What the panel offers on an entity's page (ADR 0025): the entity, the others of its type it can be
 * joined with (most mentioned first), and the owner's links it has. Null when the entity is gone or the
 * sidecar has no owner links. */
export function linkChoices(entities: EntityRow[], id: string): { self: EntityRow; others: EntityRow[] } | null {
  const self = entities.find((e) => e.id === id);
  if (!self || !Array.isArray(self.links)) return null;
  const others = entities.filter((e) => e.id !== id && e.type === self.type).sort((a, b) => b.mentions - a.mentions);
  return { self, others };
}

/** The entity that now holds a name, after a link was added or removed (its id may have changed). */
export function entityNamed(entities: EntityRow[], type: string, name: string): EntityRow | null {
  return entities.find((e) => e.type === type && e.names.includes(name)) ?? null;
}

/** The section a contents link points to (`#s-facts` → `s-facts`), or null. */
export function sectionTarget(href: string | null): string | null {
  const id = href?.startsWith('#') ? href.slice(1) : '';
  return SECTION.test(id) ? id : null;
}

// The timeline's marks (PHASE-32 step 3). A position passes only as a plain number from 0 to 100 (`data-l`, `data-w`),
// which `placeMarks` turns into a position; the time window only as one of its two names; a mark's own text only to be
// shown with textContent (`showMark`). A free `style` never passes.
const PERCENT = /^(?:100(?:\.0{1,3})?|\d{1,2}(?:\.\d{1,3})?)$/;
const MARK_TEXT = new Set(['data-v', 'data-s', 'data-o', 'data-k', 'data-p']);
const MARK_TEXT_MAX = 400;

/** Whether an attribute of the inspector markup survives: styling, tooltips, folds, inspector links, where a
 * repair can be made (ADR 0044) and the timeline's marks (PHASE-32). */
export function keepAttribute(name: string, value: string): boolean {
  switch (name) {
    case 'data-act': return ACTS.has(value);
    case 'class': case 'title': case 'open': return true;
    case 'id': return SECTION.test(value);
    case 'href': return inspectorApiPath(value) !== null || sectionTarget(value) !== null;
    case 'data-repair': return repairAction(value) !== null;
    case 'data-bulk': return bulkMark(value) !== null;
    case 'data-l': case 'data-w': return PERCENT.test(value);
    case 'data-span': return value === '' || value === 'recent';
    // PHASE-69 S1: safe read-only filter metadata for the Memory Explorer (never rendered as markup)
    case 'data-cat': return /^[a-z]{1,20}$/.test(value);
    case 'data-who': return value.length <= 240 && !/[\u0000-\u001f\u007f]/.test(value);
    case 'data-canon': return value === '1';
    case 'aria-hidden': return value === 'true';
    default: return MARK_TEXT.has(name) && value.length <= MARK_TEXT_MAX;
  }
}

/** Place the timeline's marks (PHASE-32 step 3): each `data-l` / `data-w` number becomes the mark's position. */
export function placeMarks(root: ParentNode): void {
  for (const mark of Array.from(root.querySelectorAll<HTMLElement>('[data-l]'))) {
    const left = mark.getAttribute('data-l') ?? '';
    if (!PERCENT.test(left)) continue;
    mark.style.left = `${Number(left)}%`;
    const width = mark.getAttribute('data-w');
    if (width !== null && PERCENT.test(width)) mark.style.width = `calc(${Number(width)}% - 2px)`;
  }
}

/** A tapped mark's detail (PHASE-32 Q3), built as text from the mark's own data: what it is, its value, when and how
 * it ended, and the lane's history, which is its lane's bars. */
export function markDetail(mark: Element, notes: { canon: string; owner: string }): HTMLElement {
  const card = document.createElement('div');
  card.className = 'tl-card';
  const line = (text: string, cls = ''): void => {
    const p = document.createElement('p');
    p.textContent = text;
    if (cls) p.className = cls;
    card.append(p);
  };
  const row = mark.closest('.tl-row');  // the lane's name, not its value beside it
  line(mark.getAttribute('data-k') || ((row?.querySelector('.tl-lab .tl-k') ?? row?.querySelector('.tl-lab'))?.textContent ?? ''), 'muted');
  line(mark.getAttribute('data-v') ?? '', 'v');
  const outcome = mark.getAttribute('data-o');
  line((mark.getAttribute('data-s') ?? '') + (outcome ? ` · ${outcome}` : ''));
  const who = mark.getAttribute('data-p');
  if (who) line(who, 'muted');
  if (mark.classList.contains('canon')) line(notes.canon, 'muted');
  if (mark.classList.contains('owner')) line(notes.owner, 'warn');
  const lane = mark.classList.contains('tl-bar') && mark.parentElement
    ? Array.from(mark.parentElement.children).filter((b) => b.classList.contains('tl-bar')) : [];
  if (lane.length > 1) {
    const list = document.createElement('div');
    list.className = 'tl-hist';
    for (const bar of lane) {
      const row = document.createElement('p');
      if (bar === mark) row.className = 'cur';
      row.textContent = `${bar.getAttribute('data-s') ?? ''}  ${bar.getAttribute('data-v') ?? ''}`;
      list.append(row);
    }
    card.append(list);
  }
  return card;
}

/** Parse inspector HTML inertly and drop every element and attribute the inspector does not use. */
export function safeFragment(html: string): DocumentFragment {
  const template = document.createElement('template');
  template.innerHTML = html; // template content is inert: no scripts run, nothing loads
  const clean = (parent: Node): void => {
    for (const node of Array.from(parent.childNodes)) {
      if (node.nodeType === Node.TEXT_NODE) continue;
      if (node.nodeType !== Node.ELEMENT_NODE || !TAGS.has((node as Element).nodeName)) {
        node.remove();
        continue;
      }
      const element = node as Element;
      for (const { name, value } of Array.from(element.attributes)) {
        if (!keepAttribute(name, value)) element.removeAttribute(name);
      }
      clean(element);
    }
  };
  clean(template.content);
  return template.content;
}

/** A sidecar timestamp for the viewer: relative within a week ("3분 전"), else local date and time. */
export function localTime(iso: string, lang: Lang, now: Date = new Date()): { text: string; title: string } | null {
  const then = new Date(iso);
  if (Number.isNaN(then.getTime())) return null;
  const locale = lang === 'en' ? 'en' : 'ko';
  const title = then.toLocaleString(locale);
  const seconds = Math.round((then.getTime() - now.getTime()) / 1000);
  const ago = Math.abs(seconds);
  if (seconds > 60 || ago >= 7 * 86400) { // a clock ahead of the viewer's, or long ago
    const date = then.toLocaleDateString(locale, { year: 'numeric', month: '2-digit', day: '2-digit' });
    const time = then.toLocaleTimeString(locale, { hour: '2-digit', minute: '2-digit' });
    return { text: `${date} ${time}`, title };
  }
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'auto' });
  const [value, unit]: [number, Intl.RelativeTimeFormatUnit] =
    ago < 45 ? [0, 'second'] : ago < 2700 ? [Math.round(seconds / 60), 'minute']
      : ago < 79200 ? [Math.round(seconds / 3600), 'hour'] : [Math.round(seconds / 86400), 'day'];
  return { text: rtf.format(value, unit), title };
}

/** A join, split or undo previewed before it is made (PHASE-20, ADR 0055), as the sidecar answers it. */
export interface PreviewEntity { id: string; name: string; names: string[]; persona: boolean }
export interface PreviewItem { id?: number | string; text?: string | null; turn?: number | null; by?: string; status?: string }
export interface PreviewLine {
  kind: string;
  fact?: PreviewItem; by?: PreviewItem; instead_of?: PreviewItem;
  thread?: PreviewItem; status?: string;
  secret?: PreviewItem; kept_from_holder?: boolean; kept_from_holder_gone?: boolean;
  repair?: { kind: string }; before?: unknown; after?: unknown;
  conflict?: PreviewItem;
  name?: string; other?: string;
}
export interface Preview {
  action: string; changes: boolean; before: PreviewEntity[]; after: PreviewEntity[]; lines: PreviewLine[];
  counts: Record<string, number>; fingerprint: string; reextract?: { turns: number; list?: number[] };
}
/** An exclusion's preview (PHASE-47 S4): what each scope leaves out, and the asked scope's fingerprint. */
export interface ExcludePreview extends Preview {
  scope: 'cast' | 'memory'; scopes: Record<'cast' | 'memory', { pairs: number; facts: number }>;
}
type Say = (key: StringKey, vars?: Record<string, string | number>) => string;

const PREVIEW_ORDER = ['persona', 'self_relation', 'self_thread', 'secret', 'fact_replaced', 'fact_ended',
  'conflict_new', 'repair', 'canon_alias', 'fact_merged', 'thread_status', 'thread_merged', 'secret_merged',
  'fact_back', 'thread_back', 'secret_back', 'self_relation_gone', 'self_thread_gone', 'conflict_gone',
  'persona_gone', 'canon_alias_gone'];

/** A warning the owner should read before confirming (PHASE-20 Q1, Q6): it goes first, whatever its kind. */
export function previewWarning(x: PreviewLine): boolean {
  return x.kind === 'persona' || x.kind === 'self_relation' || x.kind === 'self_thread'
    || (x.kind === 'secret' && !!x.kept_from_holder);
}

/** The item a line is about, whose turn it shows. */
function previewSubject(x: PreviewLine): PreviewItem | undefined {
  if (x.kind === 'fact_replaced') return x.by; // the version that becomes current
  return x.fact ?? x.thread ?? x.secret ?? x.conflict;
}

function previewLine(x: PreviewLine, say: Say, status: (s: string) => string): string | null {
  const text = previewWords(x, say, status);
  if (text === null) return null;
  const turn = previewSubject(x)?.turn;
  return typeof turn === 'number' && turn >= 0 ? `${text}${say('pv.turn', { t: turn })}` : text;
}

function previewWords(x: PreviewLine, say: Say, status: (s: string) => string): string | null {
  const a = (i?: PreviewItem) => i?.text ?? '';
  switch (x.kind) {
    case 'fact_replaced': return say('pv.fact_replaced', { a: a(x.fact), b: a(x.by) });
    case 'fact_merged': return say('pv.fact_merged', { a: a(x.fact), b: a(x.by) });
    case 'fact_ended': return say('pv.fact_ended', { a: a(x.fact) });
    case 'fact_back': return x.instead_of ? say('pv.fact_back_instead', { a: a(x.fact), b: a(x.instead_of) })
      : say('pv.fact_back', { a: a(x.fact) });
    case 'self_relation': case 'self_relation_gone': return say(`pv.${x.kind}`, { a: a(x.fact) });
    case 'self_thread': case 'self_thread_gone': return say(`pv.${x.kind}`, { a: a(x.thread), w: x.thread?.by ?? '' });
    case 'thread_status': return say('pv.thread_status', { a: a(x.thread), s: status(x.status ?? '') });
    case 'thread_merged': case 'thread_back': return say(`pv.${x.kind}`, { a: a(x.thread) });
    case 'secret':
      if (x.kept_from_holder) return say('pv.secret_holder', { a: a(x.secret) });
      if (x.kept_from_holder_gone) return say('pv.secret_holder_gone', { a: a(x.secret) });
      return say('pv.secret', { a: a(x.secret) });
    case 'secret_merged': case 'secret_back': return say(`pv.${x.kind}`, { a: a(x.secret) });
    case 'repair': {
      const k = x.repair?.kind ?? '';
      if (x.after == null) return say('pv.repair_stops', { k });
      return say(x.before == null ? 'pv.repair_starts' : 'pv.repair_moves', { k });
    }
    case 'conflict_new': case 'conflict_gone': return say(`pv.${x.kind}`, { a: a(x.conflict) });
    case 'persona': case 'persona_gone': return say(`pv.${x.kind}`);
    case 'canon_alias': case 'canon_alias_gone': return say(`pv.${x.kind}`, { a: x.name ?? '', b: x.other ?? '' });
    default: return null; // a kind a newer sidecar lists: counted, not worded
  }
}

/** What a preview says, in reading order: the entities before and after, then at most `max` lines, the warnings
 * first, and how many more. "Nothing changes" when nothing does. Pure: the panel only renders it. */
export function previewText(p: Preview, say: Say, status: (s: string) => string = (s) => s, max = 8): string[] {
  if (!p.changes) return [say('pv.nothing')];
  const names = (es: PreviewEntity[]) => es.map((e) => e.name).join(', ');
  const out = [say('pv.entities', { a: names(p.before), b: names(p.after) })];
  for (const e of p.after) {  // the entity after, with every name it goes by and whose page stays (Q1)
    const others = e.names.filter((n) => n !== e.name);
    if (others.length) out.push(say('pv.names', { a: e.name, n: others.join(', ') }));
  }
  const kept = p.after.length === 1 && p.before.length > 1 ? p.before.find((e) => e.id === p.after[0]!.id) : undefined;
  if (kept) out.push(say('pv.kept', { a: kept.name }));
  const rank = (x: PreviewLine) => {
    const i = PREVIEW_ORDER.indexOf(x.kind);
    return (previewWarning(x) ? 0 : 1000) + (i < 0 ? PREVIEW_ORDER.length : i);
  };
  const lines = [...p.lines].sort((x, y) => rank(x) - rank(y))
    .map((x) => previewLine(x, say, status)).filter((x): x is string => x !== null);
  out.push(...lines.slice(0, max));
  const rest = p.lines.length - Math.min(lines.length, max);
  if (rest > 0) out.push(say('pv.more', { n: rest }));
  return out;
}
