// Repair controls, preview engine, inline forms, fact-add form, and entity cards
// extracted from ui.ts (PHASE-74 W2-5).

import { STRING_KEYS, type Lang, type StringKey } from './i18n';
import { icon } from './icons';
import {
  aliasPair, bulkMark, closeOutcomes, entityNamed, inspectorConversation, linkChoices,
  previewText, splitChoices,
  type BulkMark, type BulkRequest, type EntityRow, type ExcludePreview, type Preview, type RepairAction,
} from './inspector';
import {
  el, errorText, field, repairIcon, repairTone, say,
  type Localizer, type PanelDeps, type PinRow, type PreviewTracker,
} from './ui-dom';

export interface RepairsContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  preview: PreviewTracker;
  actionMsg: HTMLElement;
  factAddCard: HTMLElement;
  linkCard: HTMLElement;
  noteCard: HTMLElement;
  pinCard: HTMLElement;
  getInspectorPath(): string;
  getLoads(): number;
  showInspector(): Promise<void>;
  go(path: string, section?: string | null): void;
}

export interface RepairsController {
  bulkBar: HTMLElement;
  toastEl: HTMLElement;
  repairControls(action: RepairAction): Node[];
  resetClosers(): void;
  bindBulkMarks(page: DocumentFragment): void;
  buildFactAdd(conversation: string): Promise<void>;
  showEntityCards(conversation: string, entity: string, load: number): Promise<void>;
  clearPicked(): void;
  cleanup(): void;
}

const NOTE_MAX_CHARS = 300;
function normNote(raw: string): string {
  return raw.trim().replace(/\s+/g, ' ');
}

export function createRepairsController(ctx: RepairsContext): RepairsController {
  const { deps, lang, L, preview, actionMsg, factAddCard, linkCard, noteCard, pinCard } = ctx;

  // Floating Undo toast (#6) shown after applying a repair.
  const toastEl = el('div', { class: 'nmos-toast', style: 'display:none', role: 'status' });
  let toastTimer: ReturnType<typeof setTimeout> | null = null;
  function hideToast(): void {
    if (toastTimer !== null) { clearTimeout(toastTimer); toastTimer = null; }
    toastEl.style.display = 'none';
    toastEl.replaceChildren();
  }
  function showUndoToast(conversation: string, repairId: string): void {
    hideToast();
    const undoBtn = el('button', { class: 'primary mini', text: L('undo.button') });
    undoBtn.addEventListener('click', async () => {
      undoBtn.disabled = true;
      try {
        await deps.api('POST', `/v1/conversations/${conversation}/repairs/${repairId}/remove`, {}, 15_000);
        hideToast();
        say(actionMsg, L('undo.done'), 'ok');
        await ctx.showInspector();
      } catch (error) {
        say(actionMsg, errorText(lang, error), 'err');
        undoBtn.disabled = false;
      }
    });
    const dismiss = el('button', { class: 'ghost mini', 'aria-label': L('close'), text: '×' });
    dismiss.addEventListener('click', hideToast);
    toastEl.replaceChildren(el('span', { text: L('undo.applied') }), el('div', { style: 'display:flex;gap:6px' }, undoBtn, dismiss));
    toastEl.style.display = '';
    toastTimer = setTimeout(hideToast, 7000);
  }

  // The owner's repairs (ADR 0044): the threads picked for closing together, and the close controls on the page now,
  // by thread (one can show twice: under Threads and under Needs attention; its controls stay in step).
  const picked = new Set<string>();
  const chosen = new Map<string, string>(); // the outcome picked for a thread, kept through a refresh
  let closers = new Map<string, { first?: string; boxes: HTMLInputElement[]; selects: HTMLSelectElement[] }>();
  const bulkClose = el('button');
  // Needs attention in bulk (PHASE-57 B1): the rows picked, by what they send; select all of a kind; apply or retract
  // the picked rows after the sidecar's preview. The sidecar says what each row's Apply and Retract are.
  const bulkPicked = new Map<string, BulkMark>();
  let bulkGroups = new Map<string, { label: string; boxes: HTMLInputElement[] }>();
  let pendingBulk: 'apply' | 'retract' | null = null;
  const bulkKinds = el('div', { class: 'btns' });
  const bulkApply = el('button');
  const bulkRetract = el('button');
  const bulkBar = el('div', { class: 'bulk-card', style: 'display:none' }, el('div', { class: 'btns' }, bulkClose, bulkApply, bulkRetract),
    bulkKinds);

  function updateBulk(): void {
    bulkBar.style.display = picked.size || bulkGroups.size ? '' : 'none';
    bulkClose.style.display = picked.size ? '' : 'none';
    bulkClose.textContent = L('rp.bulk', { n: picked.size });
    const marks = [...bulkPicked.values()];
    for (const [button, side, key] of [[bulkApply, 'apply', 'bk.apply'], [bulkRetract, 'retract', 'bk.retract']] as const) {
      button.style.display = marks.length ? '' : 'none';
      button.textContent = pendingBulk === side ? L('bk.again') : L(key, { n: marks.filter((m) => m[side]).length });
    }
    bulkKinds.style.display = bulkGroups.size ? '' : 'none';
  }

  /** Apply or retract the picked rows: first the sidecar's preview (what each would do, what is skipped), then, on a
   * second press, the batch, written in one transaction or not at all. */
  async function runBulk(side: 'apply' | 'retract', button: HTMLButtonElement): Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    if (!conversation || !bulkPicked.size) return;
    const marks = [...bulkPicked.values()];
    const sent = marks.map((m) => m[side]).filter((r): r is BulkRequest => r !== undefined);
    const skipped = marks.length - sent.length;
    if (!sent.length) return void say(actionMsg, L('bk.none', { n: skipped }), 'warn');
    const body = { items: sent.filter((r) => 'kind' in r), undo: sent.flatMap((r) => ('undo' in r ? [r.undo] : [])) };
    const path = `/v1/conversations/${conversation}/repairs/batch`;
    button.disabled = true;
    try {
      if (pendingBulk !== side) {
        const plan = await deps.api<{ counts: Record<string, number>; errors: number; plan: { error?: string }[] }>(
          'POST', path, { ...body, preview: true }, 15_000);
        if (plan.errors) {
          const first = plan.plan.find((p) => p.error)?.error ?? '';
          return void say(actionMsg, L('bk.refused', { n: plan.errors, e: first }), 'err');
        }
        const what = Object.entries(plan.counts).map(([k, n]) => `${L(`rp.${k}` as StringKey)} ${n}`).join(', ');
        pendingBulk = side;
        say(actionMsg, L('bk.confirm', { what, n: skipped }), 'warn');
        return;
      }
      pendingBulk = null;
      await deps.api('POST', path, body, 30_000);
      bulkPicked.clear();
      say(actionMsg, L('bk.done', { n: sent.length }), 'ok');
      await ctx.showInspector();
    } catch (error) {
      pendingBulk = null;
      say(actionMsg, errorText(lang, error), 'err');
    } finally {
      button.disabled = false;
      updateBulk();
    }
  }
  bulkApply.addEventListener('click', () => void runBulk('apply', bulkApply));
  bulkRetract.addEventListener('click', () => void runBulk('retract', bulkRetract));

  /** The outcome a close of this thread sends: the one picked on the page, else its kind's default. */
  function outcomeOf(item: string): Record<string, string> {
    const c = closers.get(item);
    const outcome = c?.selects[0]?.value ?? c?.first;
    return outcome ? { outcome } : {};
  }

  function outcomeLabel(outcome: string): string {
    const key = `oc.${outcome}` as StringKey;
    return STRING_KEYS.includes(key) ? L(key) : outcome;
  }

  /** A join, split or undo shown before it is made (PHASE-20 Q9): the preview in `spot`, then the owner's confirm
   * sends the preview's fingerprint; a 409 (memory changed since) shows the new preview instead. `reextract`, for an
   * undo of a join: a box to re-extract the turns extracted while it held (Q7, off by default). */
  async function withPreview(spot: HTMLElement, button: HTMLButtonElement, previewPath: string,
    previewBody: Record<string, unknown>, confirmKey: StringKey,
    commit: (expect: string, reextract: number[] | null) => Promise<void>, changed = false): Promise<void> {
    const round = preview.next(spot);
    button.disabled = true;
    let p: Preview;
    try {
      p = await deps.api<Preview>('POST', previewPath, previewBody, 15_000);
    } catch (error) {
      if (preview.current(spot) !== round) return;
      say(actionMsg, errorText(lang, error), 'err');
      button.disabled = false;
      return;
    }
    if (preview.current(spot) !== round) return;
    const lines = previewText(p, (key, vars) => L(key, vars), outcomeLabel);
    const box = el('div', { class: 'preview' }, el('b', { text: L('pv.title') }),
      ...(changed ? [el('div', { class: 'warn', text: L('pv.changed') })] : []),
      ...lines.map((text) => el('div', { class: /^(주의|Note):/.test(text) ? 'warn' : '', text })));
    // Offered only when the undo leaves two entities (else the names stay one and nothing is re-extracted).
    const list = p.after.length > 1 ? p.reextract?.list ?? [] : [];
    const turns = list.length;
    const again = el('input', { type: 'checkbox', 'aria-label': L('pv.reextract', { n: turns }) });
    if (turns > 0) box.append(el('div', { class: 'check' }, again, el('span', { text: L('pv.reextract', { n: turns }) })));
    const ok = el('button', { class: 'mini', text: L(confirmKey) });
    const cancel = el('button', { class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => { preview.next(spot); spot.replaceChildren(); button.disabled = false; });
    ok.addEventListener('click', async () => {
      ok.disabled = true;
      try {
        await commit(p.fingerprint, again.checked ? list : null);
        spot.replaceChildren();
      } catch (error) {
        if (/HTTP 409\b/.test(String((error as Error)?.message ?? error))) {
          void withPreview(spot, button, previewPath, previewBody, confirmKey, commit, true);
          return;
        }
        say(actionMsg, errorText(lang, error), 'err');
        ok.disabled = false;
      }
    });
    box.append(el('div', { class: 'btns' }, ok, cancel));
    spot.replaceChildren(box);
  }

  /** The controls for one repair the page marks. */
  function repairControls(action: RepairAction): Node[] {
    if (action.kind === 'thread_close') return closeControls(action);
    const fieldName = (action.extra ?? '').split('.')[0];
    const fieldKey = fieldName === 'subject' ? 'rp.field_subject' : fieldName === 'object' ? 'rp.field_object' : 'rp.field_value';
    const n = action.kind === 'fact_correct' ? L(fieldKey) : action.extra ?? '';
    // canon's statement in a conflict is corrected and kept (PHASE-57 B2)
    const label = action.kind === 'fact_correct' && action.extra?.endsWith('.lock') ? 'rp.fact_correct_lock'
      : action.kind === 'entity_note' ? (action.extra === 'edit' ? 'rp.entity_note_edit' : 'rp.entity_note_add')
        : `rp.${action.kind}`;
    const tone = repairTone(action.kind);
    const ic = repairIcon(action.kind);
    const labelText = L(label as StringKey, { n });
    const button = ic
      ? el('button', { type: 'button', class: `mini rp-btn rp-${tone}` }, icon(ic, 12), labelText)
      : el('button', { type: 'button', class: `mini rp-btn rp-${tone}`, text: labelText });
    const spot = el('div');
    button.addEventListener('click', () => {
      if (action.kind === 'fact_correct') correctForm(action, button);
      else if (action.kind === 'fact_hidden') hiddenForm(action, button);
      else if (action.kind === 'entity_note') noteForm(action, button);
      else if (action.kind === 'branch_inherit') void branchInherit(action, button, spot);
      else if (action.kind === 'undo' && (action.extra === 'name_split' || action.extra === 'entity_exclude')) {
        void undoSplit(action, button, spot); // previewed: a split's and an exclusion's undo (PHASE-20 Q2, PHASE-47)
      } else if (action.kind === 'entity_exclude') void notACharacter(action, button, spot);
      else if (action.kind === 'alias_join') void aliasJoin(action, button, spot);
      else void repairNow(action, button);
    });
    return [button, spot];
  }

  /** A close: the outcomes of the thread's kind (the default first), a box to close several at once, the button. */
  function closeControls(action: RepairAction): Node[] {
    const item = action.item;
    const choices = closeOutcomes(action.extra);
    if (ctx.getInspectorPath().startsWith('/v1/views/')) { // the new screens: one button an ending, no bulk box (PHASE-52)
      const ends = (choices.length ? choices : ['']).map((o) => {
        const b = el('button', { type: 'button', class: 'mini rp-btn rp-act' }, icon('check', 12), o ? outcomeLabel(o) : L('rp.thread_close'));
        b.addEventListener('click', () => void repairNow(action, b, o ? { outcome: o } : {}));
        return b;
      });
      return [el('span', { class: 'rp-ask', text: L('rp.how_ended') }), ...ends];
    }
    let c = closers.get(item);
    if (!c) closers.set(item, c = { first: choices[0], boxes: [], selects: [] });
    const group = c;
    const nodes: Node[] = [];
    const box = el('input', { type: 'checkbox', 'aria-label': L('rp.select') });
    box.checked = picked.has(item);
    box.addEventListener('change', () => {
      if (box.checked) picked.add(item); else picked.delete(item);
      for (const other of group.boxes) other.checked = box.checked;
      updateBulk();
    });
    group.boxes.push(box);
    nodes.push(box);
    if (choices.length > 1) {
      const select = el('select', { class: 'mini', 'aria-label': L('rp.outcome') },
        ...choices.map((o) => el('option', { value: o, text: outcomeLabel(o) })));
      const was = chosen.get(item);
      if (was && choices.includes(was)) select.value = was;
      select.addEventListener('change', () => {
        chosen.set(item, select.value);
        for (const other of group.selects) other.value = select.value;
      });
      group.selects.push(select);
      nodes.push(select);
    }
    const button = el('button', { type: 'button', class: 'mini rp-btn rp-act' }, icon('check', 12), L('rp.thread_close'));
    button.addEventListener('click', () => void repairNow(action, button, outcomeOf(item)));
    nodes.push(button);
    return nodes;
  }

  /** A correction's form in place of its button (PHASE-13 Q5, PHASE-70): the new subject, object or value, and the
   * turn it takes effect (empty: the fact's own turn). */
  function correctForm(action: RepairAction, button: HTMLButtonElement): void {
    const spot = button.parentElement;
    if (!spot) return;
    const rawField = (action.extra ?? '').split('.')[0];
    const targetField = rawField === 'subject' ? 'subject' : rawField === 'object' ? 'object' : 'value';
    const bodyKey = targetField === 'subject' ? 'new_subject' : targetField === 'object' ? 'new_object' : 'new_value';
    const text = el('input', { type: 'text', placeholder: L('rp.correct_prompt', { f: L(`rp.field_${targetField}`) }),
      'aria-label': L(`rp.field_${targetField}`) });
    const turn = el('input', { type: 'number', min: '0', step: '1', class: 'turn', placeholder: L('rp.turn_hint'),
      'aria-label': L('rp.turn') });
    const save = el('button', { type: 'button', class: 'mini primary', text: L('save') });
    const cancel = el('button', { type: 'button', class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => spot.replaceChildren(...repairControls(action)));
    save.addEventListener('click', () => {
      const next = text.value.trim();
      if (!next) return void text.focus();
      const body: Record<string, unknown> = { [bodyKey]: next };
      if (action.extra?.endsWith('.lock')) body.lock = true;  // canon's statement, kept as corrected (PHASE-57 B2)
      const at = turn.value.trim();
      if (at) {
        const n = Number(at);
        if (!Number.isInteger(n) || n < 0) return void say(actionMsg, L('rp.bad_turn'), 'err');
        body.turn = n;
      }
      void repairNow(action, save, body);
    });
    spot.replaceChildren(el('span', { class: 'rpform' }, text, turn, save, cancel));
    text.focus();
  }

  /** Inline form for `entity_note` (PHASE-70, ADR 0096): prefilled safely from the card's `.v-note-text` if present. */
  function noteForm(action: RepairAction, button: HTMLButtonElement): void {
    const spot = button.parentElement;
    if (!spot) return;
    const existing = button.closest('.v-card')?.querySelector('.v-note-text')?.textContent?.trim() ?? '';
    const area = el('textarea', { maxlength: String(NOTE_MAX_CHARS), rows: '2',
      placeholder: L('en.placeholder'), 'aria-label': L('rp.entity_note') });
    area.value = existing;
    const counter = el('span', { class: 'muted', text: L('en.count', { n: normNote(existing).length, max: NOTE_MAX_CHARS }) });
    area.addEventListener('input', () => {
      counter.textContent = L('en.count', { n: normNote(area.value).length, max: NOTE_MAX_CHARS });
    });
    const save = el('button', { class: 'mini primary', text: L('save') });
    const cancel = el('button', { class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => spot.replaceChildren(...repairControls(action)));
    save.addEventListener('click', () => {
      const cleaned = normNote(area.value);
      if (!cleaned) {
        say(actionMsg, L('en.empty'), 'err');
        return void area.focus();
      }
      if (cleaned.length > NOTE_MAX_CHARS) {
        say(actionMsg, L('en.too_long', { max: NOTE_MAX_CHARS }), 'err');
        return void area.focus();
      }
      void repairNow(action, save, { new_value: cleaned });
    });
    spot.replaceChildren(el('div', { class: 'rp-note-form' }, area,
      el('div', { class: 'note-meta' }, counter, el('span', { class: 'btns' }, save, cancel))));
    area.focus();
  }

  /** Inline form for `fact_hidden`: add or remove a character from a story fact's `hidden_from`. */
  function hiddenForm(action: RepairAction, button: HTMLButtonElement): void {
    const spot = button.parentElement;
    if (!spot) return;
    const who = el('input', { type: 'text', placeholder: L('fh.char'), 'aria-label': L('fh.char') });
    const mode = el('select', { class: 'mini' },
      el('option', { value: '1', text: L('fh.hide') }),
      el('option', { value: '0', text: L('fh.unhide') }));
    const save = el('button', { type: 'button', class: 'mini primary', text: L('save') });
    const cancel = el('button', { type: 'button', class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => spot.replaceChildren(...repairControls(action)));
    save.addEventListener('click', () => {
      const name = who.value.trim();
      if (!name) return void who.focus();
      void repairNow(action, save, { character: name, hidden: mode.value === '1' });
    });
    spot.replaceChildren(el('span', { class: 'rpform' }, who, mode, save, cancel));
    who.focus();
  }

  /** Branch back-fill: dry-run preview first, then confirm to copy origin memory for the shared prefix. */
  async function branchInherit(action: RepairAction, button: HTMLButtonElement, spot: HTMLElement): Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath()) ?? action.item;
    if (!conversation) return;
    interface InheritResult { status?: string; prefix?: number; copied?: Record<string, number> }
    const path = `/v1/conversations/${conversation}/branch-inherit`;
    button.disabled = true;
    let pv: InheritResult;
    try {
      pv = await deps.api<InheritResult>('POST', path, { dry_run: true }, 30_000);
    } catch (error) {
      say(actionMsg, errorText(lang, error), 'err');
      button.disabled = false;
      return;
    }
    const c = pv.copied ?? {};
    const total = Object.values(c).reduce((a, b) => a + (Number(b) || 0), 0);
    if (pv.status !== 'done' || total === 0) {
      say(actionMsg, L('bi.empty', { s: pv.status ?? 'empty' }), 'ok');
      spot.replaceChildren();
      button.disabled = false;
      return;
    }
    const ok = el('button', { class: 'mini', text: L('bi.confirm') });
    const cancel = el('button', { class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => { spot.replaceChildren(); button.disabled = false; });
    ok.addEventListener('click', async () => {
      ok.disabled = true;
      try {
        const res = await deps.api<InheritResult>('POST', path, { dry_run: false }, 60_000);
        const rc = res.copied ?? {};
        spot.replaceChildren();
        say(actionMsg, L('bi.done', { x: rc.extractions ?? 0, s: rc.summaries ?? 0, r: rc.repairs ?? 0 }), 'ok');
        await ctx.showInspector();
      } catch (error) {
        say(actionMsg, errorText(lang, error), 'err');
        ok.disabled = false;
      }
    });
    spot.replaceChildren(el('div', { class: 'preview' }, el('b', { text: L('bi.title') }),
      el('div', { text: L('bi.preview', { p: pv.prefix ?? 0, x: c.extractions ?? 0, s: c.summaries ?? 0,
        e: c.embeddings ?? 0, r: c.repairs ?? 0, l: c.links ?? 0 }) }),
      el('div', { class: 'btns' }, ok, cancel)));
  }

  /** A held alias linked by the owner (PHASE-29 Q5): the join's preview and link, naming the held row. */
  async function aliasJoin(action: RepairAction, button: HTMLButtonElement, spot: HTMLElement): Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    const pair = aliasPair(action);
    if (!conversation || !pair) return;
    const path = `/v1/conversations/${conversation}/entity-links`;
    const body = { entity_type: 'character', ...pair, held_alias: Number(action.item) };
    await withPreview(spot, button, `${path}/preview`, body, 'pv.confirm_join', async (expect) => {
      await deps.api('POST', path, { ...body, expect }, 15_000);
      say(actionMsg, L('link.done', { a: pair.name, b: pair.same_as }), 'ok');
      await ctx.showInspector();
    });
  }

  /** "Not a character" (PHASE-47 S4, Q1 a): out of the cast by default, every fact kept; a box offers memory too,
   * with how many facts that also hides. The action carries the fingerprint of the scope it was previewed for. */
  async function notACharacter(action: RepairAction, button: HTMLButtonElement, spot: HTMLElement): Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    if (!conversation) return;
    const path = `/v1/conversations/${conversation}/repairs`;
    const body = { kind: 'entity_exclude', item: action.item };
    const fetchPreview = (scope: string) => deps.api<ExcludePreview>('POST', `${path}/preview`, { ...body, scope }, 15_000);
    button.disabled = true;
    let p: ExcludePreview;
    try {
      p = await fetchPreview('cast');
    } catch (error) {
      say(actionMsg, errorText(lang, error), 'err');
      button.disabled = false;
      return;
    }
    const also = el('input', { type: 'checkbox', 'aria-label': L('ex.also', { f: p.scopes.memory.facts }) });
    const ok = el('button', { class: 'mini', text: L('ex.confirm') });
    const cancel = el('button', { class: 'mini', text: L('cancel') });
    cancel.addEventListener('click', () => { spot.replaceChildren(); button.disabled = false; });
    ok.addEventListener('click', async () => {
      ok.disabled = true;
      const scope = also.checked ? 'memory' : 'cast';
      try {
        const expect = scope === 'cast' ? p.fingerprint : (await fetchPreview('memory')).fingerprint;
        await deps.api('POST', path, { ...body, scope, expect }, 15_000);
        spot.replaceChildren();
        say(actionMsg, L('ex.done'), 'ok');
        await ctx.showInspector();
      } catch (error) {
        say(actionMsg, errorText(lang, error), 'err');
        ok.disabled = false;
      }
    });
    spot.replaceChildren(el('div', { class: 'preview' }, el('b', { text: L('pv.title') }),
      el('div', { text: L('ex.cast', { p: p.scopes.cast.pairs }) }),
      el('div', { class: 'check' }, also, el('span', { text: L('ex.also', { f: p.scopes.memory.facts }) })),
      el('div', { class: 'btns' }, ok, cancel)));
  }

  /** The undo of a name split, previewed like a join (PHASE-20 Q2). */
  async function undoSplit(action: RepairAction, button: HTMLButtonElement, spot: HTMLElement): Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    if (!conversation) return;
    const base = `/v1/conversations/${conversation}/repairs/${action.item}`;
    await withPreview(spot, button, `${base}/remove/preview`, {}, 'pv.confirm_undo', async (expect) => {
      await deps.api('POST', `${base}/remove`, { expect }, 15_000);
      say(actionMsg, L('rp.undone'), 'ok');
      await ctx.showInspector();
    });
  }

  async function repairNow(action: RepairAction, button: HTMLButtonElement, extra: Record<string, unknown> = {}):
    Promise<void> {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    if (!conversation) return;
    let path = `/v1/conversations/${conversation}/repairs`;
    let body: Record<string, unknown> = { kind: action.kind, item: action.item, ...extra };
    if (action.kind === 'undo') {
      path = `${path}/${action.item}/remove`;
      body = {};
    } else if (action.kind === 'undo_batch') {  // every repair of one bulk action still in force (PHASE-57 B1)
      path = `${path}/batch/${action.item}/remove`;
      body = {};
    } else if (action.kind === 'secret_found_out' || action.kind === 'secret_keep') {
      body.character = action.extra;
    } else if (action.kind === 'attention_dismiss' && action.extra) {
      body.attention = action.extra;
    }
    button.disabled = true;
    try {
      const r = await deps.api<{ repair?: { id?: string } }>('POST', path, body, 15_000);
      picked.delete(action.item);
      updateBulk();
      const isUndo = action.kind === 'undo' || action.kind === 'undo_batch';
      say(actionMsg, L(isUndo ? 'rp.undone' : 'rp.done'), 'ok');
      if (!isUndo && typeof r?.repair?.id === 'string' && r.repair.id) showUndoToast(conversation, r.repair.id);
      await ctx.showInspector();
    } catch (error) {
      say(actionMsg, errorText(lang, error), 'err');
      button.disabled = false;
    }
  }

  bulkClose.addEventListener('click', async () => {
    const conversation = inspectorConversation(ctx.getInspectorPath());
    if (!conversation || !picked.size) return;
    bulkClose.disabled = true;
    let done = 0;
    let failed = 0;
    let firstError: unknown = null;
    for (const item of Array.from(picked)) { // one refusal does not stop the others
      try {
        await deps.api('POST', `/v1/conversations/${conversation}/repairs`,
          { kind: 'thread_close', item, ...outcomeOf(item) }, 15_000);
        picked.delete(item);
        done += 1;
      } catch (error) {
        failed += 1;
        firstError ??= error;
      }
    }
    if (failed) {
      say(actionMsg, `${L('rp.bulk_done', { n: done })} ${L('rp.bulk_failed', { n: failed })} ${errorText(lang, firstError)}`,
        'err');
    } else {
      say(actionMsg, L('rp.bulk_done', { n: done }), 'ok');
    }
    bulkClose.disabled = false;
    updateBulk();
    await ctx.showInspector();
  });

  function bindBulkMarks(page: DocumentFragment): void {
    for (const item of Array.from(picked)) if (!closers.has(item)) picked.delete(item); // closed or gone since
    bulkGroups = new Map();
    const shown = new Set<string>();
    for (const spot of Array.from(page.querySelectorAll('span.rq[data-bulk]'))) {
      const mark = bulkMark(spot.getAttribute('data-bulk'));
      if (!mark) continue;
      const key = JSON.stringify([mark.g, mark.apply ?? null, mark.retract ?? null]);
      shown.add(key);
      const box = el('input', { type: 'checkbox', 'aria-label': L('bk.select') });
      box.checked = bulkPicked.has(key);
      box.addEventListener('change', () => {
        if (box.checked) bulkPicked.set(key, mark); else bulkPicked.delete(key);
        pendingBulk = null;
        updateBulk();
      });
      let group = bulkGroups.get(mark.g);
      if (!group) bulkGroups.set(mark.g, group = { label: mark.l, boxes: [] });
      group.boxes.push(box);
      spot.replaceChildren(box);
    }
    for (const key of Array.from(bulkPicked.keys())) if (!shown.has(key)) bulkPicked.delete(key); // settled since
    pendingBulk = null;
    bulkKinds.replaceChildren(...Array.from(bulkGroups.values(), (group) => {
      const all = el('button', { class: 'mini', text: L('bk.all', { k: group.label, n: group.boxes.length }) });
      all.addEventListener('click', () => {
        const on = !group.boxes.every((b) => b.checked);
        for (const b of group.boxes) if (b.checked !== on) { b.checked = on; b.dispatchEvent(new Event('change')); }
      });
      return all;
    }));
    updateBulk();
  }

  let factAddDlSeq = 0;

  /** Inline form for `fact_add`: pick a recent message (or jump to a past turn), enter predicate/subject/object/value with entity autocomplete, and submit. */
  async function buildFactAdd(conversation: string): Promise<void> {
    interface MsgRow { host_logical_id: string; turn: number; position: number; role: string; name: string | null; preview: string }
    factAddCard.replaceChildren(el('b', { text: L('fa.title') }), el('p', { class: 'sub', text: L('act.working') }));
    let msgs: MsgRow[];
    let entities: EntityRow[] = [];
    try {
      const [m, e] = await Promise.all([
        deps.api<MsgRow[]>('GET', `/v1/conversations/${conversation}/messages?limit=40`, undefined, 15_000),
        deps.api<EntityRow[]>('GET', `/v1/conversations/${conversation}/entities`, undefined, 15_000).catch(() => [] as EntityRow[]),
      ]);
      msgs = Array.isArray(m) ? m : [];
      entities = Array.isArray(e) ? e : [];
    } catch (error) {
      factAddCard.replaceChildren(el('b', { text: L('fa.title') }), el('p', { class: 'msg err', text: errorText(lang, error) }));
      return;
    }
    if (!msgs.length) {
      factAddCard.replaceChildren(el('b', { text: L('fa.title') }), el('p', { class: 'sub', text: L('fa.no_msgs') }));
      return;
    }
    interface FactPredSpec {
      pred: string;
      subjectTypes: readonly string[];
      objectTypes: readonly string[] | null;
      needsValue: boolean;
    }
    const preds: FactPredSpec[] = [
      { pred: 'has_status', subjectTypes: ['character'], objectTypes: null, needsValue: true },
      { pred: 'located_in', subjectTypes: ['character', 'item', 'group'], objectTypes: ['place'], needsValue: false },
      { pred: 'identity', subjectTypes: ['character'], objectTypes: null, needsValue: true },
      { pred: 'has_trait', subjectTypes: ['character'], objectTypes: null, needsValue: true },
      { pred: 'relationship', subjectTypes: ['character'], objectTypes: ['character'], needsValue: true },
      { pred: 'role_toward', subjectTypes: ['character'], objectTypes: ['character'], needsValue: true },
      { pred: 'feels_toward', subjectTypes: ['character'], objectTypes: ['character'], needsValue: true },
      { pred: 'addresses', subjectTypes: ['character'], objectTypes: ['character'], needsValue: true },
      { pred: 'possesses', subjectTypes: ['character', 'group'], objectTypes: ['item'], needsValue: false },
      { pred: 'destroyed', subjectTypes: ['item'], objectTypes: null, needsValue: true },
      { pred: 'member_of', subjectTypes: ['character'], objectTypes: ['group'], needsValue: false },
      { pred: 'knows', subjectTypes: ['character'], objectTypes: null, needsValue: true },
      { pred: 'goal', subjectTypes: ['character', 'group'], objectTypes: null, needsValue: true },
      { pred: 'question', subjectTypes: ['character', 'group'], objectTypes: null, needsValue: true },
      { pred: 'threat', subjectTypes: ['character', 'group', 'place'], objectTypes: null, needsValue: true },
      { pred: 'owes', subjectTypes: ['character', 'group'], objectTypes: ['character', 'group'], needsValue: true },
      { pred: 'promised', subjectTypes: ['character'], objectTypes: ['character'], needsValue: true },
      { pred: 'event', subjectTypes: ['character', 'place', 'item', 'group', 'concept'], objectTypes: null, needsValue: true },
      { pred: 'world_fact', subjectTypes: ['item', 'place', 'group', 'concept'], objectTypes: null, needsValue: true },
    ];
    const formatMsgOption = (m: MsgRow): string =>
      `t${m.turn} #${m.position} (${m.name || m.role}) ${(m.preview ?? '').slice(0, 48)}`;
    const seenMsgIds = new Set(msgs.map((m) => m.host_logical_id));
    const msgSel = el('select', { 'aria-label': L('fa.msg') }, ...msgs.map((m) =>
      el('option', { value: m.host_logical_id, text: formatMsgOption(m) })));

    // Past-turn jump (PHASE-77): load messages from any earlier turn and prepend/select in msgSel.
    const turnInput = el('input', {
      type: 'number',
      min: 0,
      step: 1,
      class: 'fact-turn-input',
      placeholder: L('fa.turn_placeholder'),
      'aria-label': L('fa.turn_label'),
    });
    const turnLoad = el('button', { type: 'button', class: 'mini fact-turn-load', text: L('fa.turn_load') });
    const turnMsg = el('span', { class: 'msg' });
    const loadPastTurn = async () => {
      const raw = turnInput.value.trim();
      const n = Number(raw);
      if (raw === '' || !Number.isInteger(n) || n < 0) {
        say(turnMsg, L('fa.turn_invalid'), 'err');
        return;
      }
      turnLoad.disabled = true;
      say(turnMsg, L('act.working'));
      try {
        const rows = await deps.api<MsgRow[]>(
          'GET',
          `/v1/conversations/${conversation}/messages?turn=${n}`,
          undefined,
          15_000,
        );
        if (!Array.isArray(rows) || !rows.length) {
          say(turnMsg, L('fa.turn_empty', { n }), 'warn');
          return;
        }
        const toPrepend: HTMLOptionElement[] = [];
        for (const m of rows) {
          if (seenMsgIds.has(m.host_logical_id)) continue;
          seenMsgIds.add(m.host_logical_id);
          toPrepend.push(el('option', { value: m.host_logical_id, text: formatMsgOption(m) }));
        }
        if (toPrepend.length) msgSel.prepend(...toPrepend);
        msgSel.value = rows[0]!.host_logical_id;
        say(turnMsg, L('fa.turn_loaded', { n, c: rows.length }), 'ok');
      } catch (error) {
        say(turnMsg, errorText(lang, error), 'err');
      } finally {
        turnLoad.disabled = false;
      }
    };
    turnLoad.addEventListener('click', () => void loadPastTurn());
    turnInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); void loadPastTurn(); }
    });
    const turnRow = el('div', { class: 'fact-turn-row' },
      el('span', { class: 'muted', text: L('fa.turn_label') }),
      turnInput,
      turnLoad,
      turnMsg);

    // Dynamic entity autocomplete datalists filtered by subject/object type (PHASE-77).
    const dlBase = `nmos-fa-${++factAddDlSeq}`;
    const subjList = el('datalist', { id: `${dlBase}-subj` });
    const objList = el('datalist', { id: `${dlBase}-obj` });
    const hidList = el('datalist', { id: `${dlBase}-hid` });

    const entityNamesForType = (type: string): string[] => {
      const seen = new Set<string>();
      const out: string[] = [];
      const add = (raw: string | null | undefined) => {
        const v = (raw ?? '').trim();
        if (v && !seen.has(v)) { seen.add(v); out.push(v); }
      };
      for (const e of entities) {
        if (type && e.type !== type) continue;
        add(e.name);
        if (Array.isArray(e.names)) for (const n of e.names) add(n);
        if (Array.isArray(e.aliases)) {
          for (const a of e.aliases) { add(a.name); add(a.other); }
        }
      }
      return out;
    };
    const fillDatalist = (list: HTMLDataListElement, names: string[]) => {
      list.replaceChildren(...names.map((n) => el('option', { value: n })));
    };
    fillDatalist(hidList, entityNamesForType('character'));

    const predSel = el('select', { 'aria-label': L('fa.pred') }, ...preds.map((spec) =>
      el('option', { value: spec.pred, text: L(`fp.${spec.pred}` as StringKey) })));
    const subjTypeSel = el('select', { 'aria-label': L('fa.subj_type') });
    const objTypeSel = el('select', { 'aria-label': L('fa.obj_type') });
    const subj = el('input', { type: 'text', list: subjList.id, placeholder: L('fa.subj'), 'aria-label': L('fa.subj') });
    const obj = el('input', { type: 'text', list: objList.id, placeholder: L('fa.obj'), 'aria-label': L('fa.obj') });
    const val = el('input', { type: 'text', placeholder: L('fa.val'), 'aria-label': L('fa.val') });
    const hid = el('input', { type: 'text', list: hidList.id, placeholder: L('fa.hidden'), 'aria-label': L('fa.hidden') });
    const currentSpec = (): FactPredSpec => preds.find((x) => x.pred === predSel.value) ?? preds[0]!;
    const syncEntityLists = () => {
      const spec = currentSpec();
      const sType = subjTypeSel.value || spec.subjectTypes[0] || '';
      fillDatalist(subjList, entityNamesForType(sType));
      const oType = spec.objectTypes && spec.objectTypes.length ? (objTypeSel.value || spec.objectTypes[0] || '') : '';
      fillDatalist(objList, oType ? entityNamesForType(oType) : []);
    };
    const syncPredFields = () => {
      const spec = currentSpec();
      const prevSubj = subjTypeSel.value;
      subjTypeSel.replaceChildren(...spec.subjectTypes.map((t) =>
        el('option', { value: t, text: L(`et.${t}` as StringKey) })));
      subjTypeSel.value = spec.subjectTypes.includes(prevSubj) ? prevSubj : spec.subjectTypes[0]!;
      subjTypeSel.style.display = spec.subjectTypes.length > 1 ? '' : 'none';
      const hasObj = spec.objectTypes !== null && spec.objectTypes.length > 0;
      obj.style.display = hasObj ? '' : 'none';
      if (hasObj && spec.objectTypes) {
        const prevObj = objTypeSel.value;
        objTypeSel.replaceChildren(...spec.objectTypes.map((t) =>
          el('option', { value: t, text: L(`et.${t}` as StringKey) })));
        objTypeSel.value = spec.objectTypes.includes(prevObj) ? prevObj : spec.objectTypes[0]!;
        objTypeSel.style.display = spec.objectTypes.length > 1 ? '' : 'none';
      } else {
        objTypeSel.replaceChildren();
        objTypeSel.style.display = 'none';
      }
      val.style.display = spec.needsValue ? '' : 'none';
      syncEntityLists();
    };
    predSel.addEventListener('change', syncPredFields);
    subjTypeSel.addEventListener('change', syncEntityLists);
    objTypeSel.addEventListener('change', syncEntityLists);
    syncPredFields();
    const save = el('button', { class: 'primary', text: L('save') });
    const cancel = el('button', { text: L('cancel') });
    const formMsg = el('div', { class: 'msg' });
    cancel.addEventListener('click', () => { factAddCard.style.display = 'none'; });
    save.addEventListener('click', async () => {
      const s = subj.value.trim();
      if (!s) return void say(formMsg, L('fa.need_subj'), 'err');
      const spec = currentSpec();
      const o = spec.objectTypes ? obj.value.trim() || null : null;
      const v = spec.needsValue ? val.value.trim() || null : null;
      const hidden = hid.value.split(',').map((x) => x.trim()).filter(Boolean);
      const fact: Record<string, unknown> = {
        predicate: spec.pred, subject: s, subject_type: subjTypeSel.value || spec.subjectTypes[0]!,
        ...(o && spec.objectTypes ? { object: o, object_type: objTypeSel.value || spec.objectTypes[0]! } : {}),
        ...(v ? { value: v } : {}),
        ...(hidden.length ? { hidden_from: hidden } : {}),
      };
      save.disabled = true;
      say(formMsg, L('act.working'));
      try {
        await deps.api('POST', `/v1/conversations/${conversation}/repairs`,
          { kind: 'fact_add', item: msgSel.value, fact }, 15_000);
        factAddCard.replaceChildren();
        factAddCard.style.display = 'none';
        say(actionMsg, L('rp.done'), 'ok');
        await ctx.showInspector();
      } catch (error) {
        say(formMsg, errorText(lang, error), 'err');
        save.disabled = false;
      }
    });
    factAddCard.replaceChildren(el('b', { text: L('fa.title') }),
      el('div', { class: 'row' }, msgSel), turnRow, el('div', { class: 'row' }, predSel, subjTypeSel),
      el('div', { class: 'row' }, subj, objTypeSel, obj), el('div', { class: 'row' }, val, hid),
      subjList, objList, hidList,
      el('div', { class: 'btns' }, save, cancel), formMsg);
  }

  /** Said once in the entity note card after the refresh that follows a save or delete. */
  let noteSaid: { entity: string; key: StringKey } | null = null;
  /** The entity reference note card (PHASE-70, ADR 0096), shown for all 5 entity types unless excluded from memory. */
  function showNote(conversation: string, entity: string, entities: PinRow[] | null): void {
    const row = entities?.find((e) => e.id === entity);
    const said = noteSaid?.entity === entity ? noteSaid.key : null;
    noteSaid = null;
    if (!row || row.excluded === 'memory') {
      noteCard.style.display = 'none';
      noteCard.replaceChildren();
      return;
    }
    const existing = row.note?.text ?? '';
    const area = el('textarea', { maxlength: String(NOTE_MAX_CHARS), rows: '3',
      placeholder: L('en.placeholder'), 'aria-label': L('en.title', { n: row.name }) });
    area.value = existing;
    const counter = el('span', { text: L('en.count', { n: normNote(existing).length, max: NOTE_MAX_CHARS }) });
    area.addEventListener('input', () => {
      counter.textContent = L('en.count', { n: normNote(area.value).length, max: NOTE_MAX_CHARS });
    });
    const save = el('button', { class: 'primary', text: L('save') });
    const btns = el('div', { class: 'btns' }, save);
    const msg = el('div', { class: 'msg', role: 'status' });
    if (said) say(msg, L(said), 'ok');
    save.addEventListener('click', async () => {
      const cleaned = normNote(area.value);
      if (!cleaned) {
        say(msg, L('en.empty'), 'err');
        return void area.focus();
      }
      if (cleaned.length > NOTE_MAX_CHARS) {
        say(msg, L('en.too_long', { max: NOTE_MAX_CHARS }), 'err');
        return void area.focus();
      }
      save.disabled = true;
      say(msg, L('act.working'));
      try {
        await deps.api('POST', `/v1/conversations/${conversation}/repairs`,
          { kind: 'entity_note', item: entity, new_value: cleaned }, 15_000);
        noteSaid = { entity, key: 'en.saved' };
        say(msg, L('en.saved'), 'ok');
        await ctx.showInspector();
      } catch (error) {
        say(msg, errorText(lang, error), 'err');
        save.disabled = false;
      }
    });
    if (row.note?.id) {
      const noteId = row.note.id;
      const del = el('button', { class: 'danger', text: L('en.delete') });
      del.addEventListener('click', async () => {
        del.disabled = true;
        save.disabled = true;
        say(msg, L('act.working'));
        try {
          await deps.api('POST', `/v1/conversations/${conversation}/repairs/${noteId}/remove`, {}, 15_000);
          noteSaid = { entity, key: 'en.removed' };
          say(msg, L('en.removed'), 'ok');
          await ctx.showInspector();
        } catch (error) {
          say(msg, errorText(lang, error), 'err');
          del.disabled = false;
          save.disabled = false;
        }
      });
      btns.append(del);
    }
    noteCard.replaceChildren(el('h2', { text: L('en.title', { n: row.name }) }),
      el('p', { class: 'sub', text: L('en.sub') }), area, el('div', { class: 'note-meta' }, counter, btns), msg);
    noteCard.style.display = '';
  }

  /** Said once in the pin card after the refresh that follows a pin or an unpin of that entity. */
  let pinSaid: { entity: string; key: StringKey } | null = null;
  /** The pin switch (ADR 0087), for a character that is not the persona and not excluded (an exclusion wins). A list
   *  from a sidecar older than pins has no `pinned` anywhere: the switch is off and simply pins. */
  function showPin(conversation: string, entity: string, entities: PinRow[] | null): void {
    const row = entities?.find((e) => e.id === entity);
    const said = pinSaid?.entity === entity ? pinSaid.key : null;
    pinSaid = null;
    if (!row || row.type !== 'character' || row.persona || row.excluded) {
      pinCard.style.display = 'none';
      pinCard.replaceChildren();
      return;
    }
    const pinned = typeof row.pinned === 'string' && row.pinned ? row.pinned : null;
    const box = el('input', { type: 'checkbox' });
    box.checked = pinned !== null;
    const msg = el('div', { class: 'msg', role: 'status' });
    if (said) say(msg, L(said), 'ok');
    box.addEventListener('change', async () => {
      const on = box.checked;
      box.disabled = true;
      say(msg, '');
      try {
        if (on) await deps.api('POST', `/v1/conversations/${conversation}/repairs`, { kind: 'entity_pin', item: entity }, 15_000);
        else if (pinned) await deps.api('POST', `/v1/conversations/${conversation}/repairs/${pinned}/remove`, {}, 15_000);
        pinSaid = { entity, key: on ? 'pin.done' : 'pin.undone' };
        say(msg, L(pinSaid.key), 'ok');
        await ctx.showInspector();
      } catch (error) {
        box.checked = !on;  // nothing changed: the switch says so
        say(msg, errorText(lang, error), 'err');
      } finally {
        box.disabled = false;
      }
    });
    pinCard.replaceChildren(el('h2', { text: L('pin.title', { n: row.name }) }), el('p', { class: 'sub', text: L('pin.sub') }),
      el('label', { class: 'check' }, box, el('span', { text: L('pin.toggle') })), msg);
    pinCard.style.display = '';
  }

  function showLinks(conversation: string, entity: string, entities: EntityRow[]): void {
    const choices = linkChoices(entities, entity);
    if (!choices) {
      linkCard.style.display = 'none';
      return;
    }
    const { self, others } = choices;
    const entityDest = (eid: string) =>
      ctx.getInspectorPath().startsWith('/v1/views/') ? `/v1/views/c/${conversation}/person/${eid}` : `/v1/inspector/c/${conversation}/e/${eid}`;
    const msg = el('div', { class: 'msg' });
    const rows: HTMLElement[] = [];
    for (const link of self.links ?? []) {
      const undo = el('button', { text: L('link.remove') });
      const spot = el('div');
      const base = `/v1/conversations/${conversation}/entity-links/${link.id}`;
      undo.addEventListener('click', () => void withPreview(spot, undo, `${base}/remove/preview`, {}, 'pv.confirm_undo',
        async (expect, reextract) => {
          await deps.api('POST', `${base}/remove`, { expect }, 15_000);  // a 409 here re-previews the undo
          // The undo is made: from here on nothing may look like a stale undo (Copilot review of step 4).
          let failed: unknown = null;
          let queued = 0;
          if (reextract) {
            try {
              queued = (await deps.api<{ turns: number[] }>('POST', `${base}/reextract`, { turns: reextract }, 15_000))
                .turns.length;
            } catch (error) { failed = error; }
          }
          try {
            const now = await deps.api<EntityRow[]>('GET', `/v1/conversations/${conversation}/entities`, undefined, 15_000);
            const next = entityNamed(now, self.type, self.name);
            if (next && next.id !== entity) ctx.go(entityDest(next.id));
            else await ctx.showInspector();
          } catch { /* the undo stands; the page reports a failing sidecar itself */ }
          if (failed && reextract) {
            say(actionMsg, L('pv.reextract_failed', { e: errorText(lang, failed) }), 'err');
            const retry = el('button', { class: 'mini', text: L('pv.retry') });
            retry.addEventListener('click', async () => {
              retry.disabled = true;
              try {
                const r = await deps.api<{ turns: number[] }>('POST', `${base}/reextract`, { turns: reextract }, 15_000);
                say(actionMsg, L('pv.reextracted', { n: r.turns.length }), 'ok');
              } catch (error) {
                say(actionMsg, L('pv.reextract_failed', { e: errorText(lang, error) }), 'err');
                actionMsg.append(' ', retry);
                retry.disabled = false;
              }
            });
            actionMsg.append(' ', retry);
          } else {
            say(actionMsg, reextract ? `${L('link.removed')} ${L('pv.reextracted', { n: queued })}` : L('link.removed'), 'ok');
          }
        }));
      rows.push(el('div', { class: 'btns' }, el('span', { text: `${link.name} = ${link.same_as}` }), undo), spot);
    }
    const card: (Node | string)[] = [el('h2', { text: L('link.title') }), el('p', { class: 'sub', text: L('link.sub') }), ...rows];
    const splits: HTMLElement[] = [];
    for (const alias of splitChoices(self)) {
      const split = el('button', { text: L('split.do') });
      const spot = el('div');
      const body = { kind: 'name_split', item: alias.name, other: alias.other, entity_type: self.type };
      split.addEventListener('click', () => void withPreview(spot, split, `/v1/conversations/${conversation}/repairs/preview`,
        body, 'pv.confirm_split', async (expect) => {
          await deps.api('POST', `/v1/conversations/${conversation}/repairs`, { ...body, expect }, 15_000);
          const now = await deps.api<EntityRow[]>('GET', `/v1/conversations/${conversation}/entities`, undefined, 15_000);
          const next = entityNamed(now, self.type, self.name);
          say(actionMsg, L('split.done', { a: alias.name, b: alias.other }), 'ok');
          if (next && next.id !== entity) ctx.go(entityDest(next.id));
          else await ctx.showInspector();
        }));
      splits.push(el('div', { class: 'btns' }, el('span', { text: `${alias.name} ~ ${alias.other}` }), split), spot);
    }
    if (others.length) {
      const pick = el('select', { 'aria-label': L('link.pick') },
        ...others.map((e) => el('option', { value: e.name, text: `${e.name} (${e.mentions})` })));
      const join = el('button', { text: L('link.join') });
      const spot = el('div');
      const path = `/v1/conversations/${conversation}/entity-links`;
      join.addEventListener('click', () => {
        const body = { entity_type: self.type, name: self.name, same_as: pick.value };
        void withPreview(spot, join, `${path}/preview`, body, 'pv.confirm_join', async (expect) => {
          const r = await deps.api<{ entity: EntityRow | null }>('POST', path, { ...body, expect }, 15_000);
          say(actionMsg, L('link.done', { a: body.name, b: body.same_as }), 'ok');
          if (r.entity && r.entity.id !== entity) ctx.go(entityDest(r.entity.id));
          else await ctx.showInspector();
        });
      });
      pick.addEventListener('change', () => { preview.next(spot); spot.replaceChildren(); join.disabled = false; });
      card.push(el('div', { class: 'row' }, field(L('link.pick'), pick), el('div', { class: 'btns' }, join)), spot);
    } else {
      card.push(el('div', { class: 'muted', text: L('link.none') }));
    }
    if (splits.length) card.push(el('h2', { text: L('split.title') }), el('p', { class: 'sub', text: L('split.sub') }), ...splits);
    linkCard.replaceChildren(...card, msg);
    linkCard.style.display = '';
  }

  /** An entity's page's cards, from one list of the chat's entities: the pin switch and the joins. */
  async function showEntityCards(conversation: string, entity: string, load: number): Promise<void> {
    let entities: PinRow[] | null;
    try {
      const rows = await deps.api<PinRow[]>('GET', `/v1/conversations/${conversation}/entities`, undefined, 15_000);
      entities = Array.isArray(rows) ? rows : null;
    } catch {
      entities = null; // the page itself already reports a failing sidecar
    }
    if (load !== ctx.getLoads()) return;
    showNote(conversation, entity, entities);
    showPin(conversation, entity, entities);
    showLinks(conversation, entity, entities ?? []);
  }

  return {
    bulkBar,
    toastEl,
    repairControls,
    resetClosers: () => { closers = new Map(); },
    bindBulkMarks,
    buildFactAdd,
    showEntityCards,
    clearPicked: () => {
      picked.clear();
      updateBulk();
    },
    cleanup: () => {
      hideToast();
      closers.clear();
      bulkGroups.clear();
      picked.clear();
      bulkPicked.clear();
    },
  };
}
