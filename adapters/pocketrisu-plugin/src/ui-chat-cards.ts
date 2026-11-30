// Status tab, worker cards, chat switch/usage, memory-mode, replies-only, status-windows,
// and per-chat maintenance actions extracted from ui.ts (PHASE-74 W2-5).

import { budgetAdvice } from './budget';
import { PLUGIN_BUILD } from './build';
import type { StatusInfo } from './core';
import { deadlineAdvice, formatMs } from './deadline';
import { DEFAULT_RESERVED_TOKENS } from './form';
import type { Lang, StringKey } from './i18n';
import type { Method } from './restore';
import { coverageLine, trimStatusLine } from './trimtext';
import {
  el, errorText, field, fixFor, say,
  type CutInfo, type Localizer, type MemoryMode, type PanelDeps, type StatusCandidates,
} from './ui-dom';
import { usageText, type UsageTotal } from './usage';
import {
  isWorkerDismissed, loadWorkerDismissal, saveWorkerDismissal, workerDismissalOf, workerLines,
  type WorkerDismissal, type WorkerStatus,
} from './workertext';

export interface ChatCardsContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  statusView: HTMLElement;
  modeCard: HTMLElement;
  statusCard: HTMLElement;
  actionMsg: HTMLElement;
  isViewsOn(): boolean;
  getLoads(): number;
  getActionConversation(): string | null;
  onOpenSettings(): void;
  onGoConnection(): void;
  onGoModels(): void;
  onOpenCalls(): void;
  onShowInspector(path?: string): Promise<void>;
  onDeleteDone(): void;
  onExportChat(button: HTMLButtonElement, conversation: string): Promise<void>;
  onToggleNotes(conversation: string): void;
  onToggleFactAdd(conversation: string): void;
}

export interface HomeWorkerCardOptions {
  rawWorker: unknown;
  homeQuickBar: HTMLElement;
  status: StatusInfo | null;
  cid: string | null;
  isHomeVisible(): boolean;
  onRefresh(): void;
  onUpdateStatusPill(s: StatusInfo | null, working?: { state: string; failed: number }): void;
}

export interface ChatCardsController {
  actions: HTMLElement;
  fetchWorkerStatus(): Promise<unknown>;
  onboardingCard(): HTMLElement;
  refreshStatus(): Promise<void>;
  appendHomeWorkerCard(opts: HomeWorkerCardOptions): void;
  stopWorkerAuto(): void;
  chatCard(enabled: boolean, connected: boolean, onChanged?: () => void): Promise<HTMLElement>;
  showMode(conversation: string, load: number): Promise<void>;
  showStatusWindows(conversation: string, load: number): Promise<void>;
  restoreLegacyActions(): void;
  syncPageActions(page: DocumentFragment, conversation: string | null): void;
  resetPageActions(): void;
  disarm(): void;
  retryFrom(conversation: string | null): Promise<void>;
  buildMaintenanceCard(cid: string): HTMLElement;
  cleanup(): void;
}

export function createChatCards(ctx: ChatCardsContext): ChatCardsController {
  const { deps, lang, L, statusView, modeCard, statusCard, actionMsg } = ctx;
  let usageRound = 0; // a refresh or another chat's card makes an older answer stale
  let workerRound = 0; // the same for the "Model work" card
  let workerAutoOn = false;
  let workerAutoTimer: ReturnType<typeof setInterval> | null = null;

  function stopWorkerAuto(): void {
    if (workerAutoTimer !== null) { clearInterval(workerAutoTimer); workerAutoTimer = null; }
  }

  // In-memory fallback for dismissed worker warnings if storage is unavailable in a sandboxed iframe.
  const workerDismissMem = new Map<string, WorkerDismissal>();
  function getWorkerDismissal(scope: string): WorkerDismissal | null {
    return workerDismissMem.get(scope) ?? loadWorkerDismissal(scope);
  }
  function setWorkerDismissal(scope: string, d: WorkerDismissal | null): void {
    if (d) workerDismissMem.set(scope, d);
    else workerDismissMem.delete(scope);
    saveWorkerDismissal(scope, d);
  }

  async function fetchWorkerStatus(): Promise<unknown> {
    try {
      return await deps.api<unknown>('GET', '/v1/worker/status', undefined, 5000);
    } catch {
      return null;
    }
  }

  function onboardingCard(): HTMLElement {
    const goConn = el('button', { class: 'primary mini', text: L('onboard.step1_btn') });
    goConn.addEventListener('click', () => ctx.onGoConnection());
    const goModels = el('button', { class: 'mini', text: L('onboard.step2_btn') });
    goModels.addEventListener('click', () => ctx.onGoModels());
    return el('div', { class: 'onboard-card' },
      el('h2', { text: L('onboard.title') }),
      el('p', { class: 'sub', text: L('onboard.sub') }),
      el('div', { class: 'onboard-step' },
        el('div', {}, el('b', { text: L('onboard.step1') }), el('div', { class: 'sub', style: 'margin:2px 0 0', text: L('onboard.step1_sub') })),
        goConn),
      el('div', { class: 'onboard-step' },
        el('div', {}, el('b', { text: L('onboard.step2') }), el('div', { class: 'sub', style: 'margin:2px 0 0', text: L('onboard.step2_sub') })),
        goModels),
      el('div', { class: 'onboard-step' },
        el('div', {}, el('b', { text: L('onboard.step3') }), el('div', { class: 'sub', style: 'margin:2px 0 0', text: L('onboard.step3_sub') })),
        el('span', { class: 'badge', text: L('onboard.waiting') })));
  }

  /** "Model work" (PHASE-61 S5): the queue, recent outcomes and the last model error; null when absent or invalid. */
  function buildWorkerCard(raw: unknown, scope: string): HTMLElement | null {
    const { level, lines } = workerLines(lang, raw);
    if (!lines.length) return null;
    const ws = raw as WorkerStatus;
    const dismissed = level === 'trouble' && isWorkerDismissed(ws, getWorkerDismissal(scope));
    const effLevel = dismissed ? (ws.queued_total + ws.running > 0 ? 'working' : 'idle') : level;
    const errorLine = ws.last_error && effLevel === 'trouble' ? lines.length - 1 : -1;
    const card = el('div', { class: 'card' }, el('h2', { text: L('worker.title') }),
      ...lines.map((text, i) => el('div', { class: i === errorLine ? 'warn' : 'muted', text })));
    if (effLevel === 'trouble') {
      const dismissBtn = el('button', { class: 'mini ghost', text: L('worker.dismiss') });
      dismissBtn.addEventListener('click', () => {
        setWorkerDismissal(scope, workerDismissalOf(ws));
        card.remove();
      });
      card.append(el('p', { class: 'btns' }, dismissBtn));
    }
    return card;
  }

  /** Live Worker card (#1): surface queued/failing model work directly on Home without delaying the hub. */
  function appendHomeWorkerCard(opts: HomeWorkerCardOptions): void {
    const { rawWorker, homeQuickBar, status: s, cid } = opts;
    const wShown = workerLines(lang, rawWorker);
    const workerScope = s?.sidecarUrl ?? '';
    const ws = rawWorker as WorkerStatus;
    const dismissed = wShown.lines.length > 0 && wShown.level === 'trouble'
      && isWorkerDismissed(ws, getWorkerDismissal(workerScope));
    const effLevel = dismissed ? (ws.queued_total + ws.running > 0 ? 'working' : 'idle') : wShown.level;
    if (wShown.lines.length && (effLevel === 'working' || effLevel === 'trouble')) {
      const errIdx = ws.last_error && effLevel === 'trouble' ? wShown.lines.length - 1 : -1;
      const autoBtn = el('button', { class: `mini${workerAutoOn ? ' primary' : ''}`,
        text: L(workerAutoOn ? 'worker.auto_on' : 'worker.auto_off') });
      autoBtn.addEventListener('click', () => {
        workerAutoOn = !workerAutoOn;
        if (workerAutoOn) {
          stopWorkerAuto();
          workerAutoTimer = setInterval(() => {
            if (opts.isHomeVisible()) opts.onRefresh();
            else stopWorkerAuto();
          }, 5000);
        } else stopWorkerAuto();
        autoBtn.classList.toggle('primary', workerAutoOn);
        autoBtn.textContent = L(workerAutoOn ? 'worker.auto_on' : 'worker.auto_off');
      });
      const callsBtn = el('button', { class: 'mini', text: L('worker.open_calls') });
      callsBtn.addEventListener('click', () => ctx.onOpenCalls());
      const actBtns: HTMLElement[] = [callsBtn];
      if (effLevel === 'trouble') {
        if (cid && (ws.dead_recent > 0 || ws.retrying > 0)) {
          const retry = el('button', { class: 'primary mini', text: L('act.retry') });
          retry.addEventListener('click', () => void retryFrom(cid));
          actBtns.unshift(retry);
        }
        const modelsBtn = el('button', { class: 'mini', text: L('worker.open_models') });
        modelsBtn.addEventListener('click', () => ctx.onGoModels());
        const dismissBtn = el('button', { class: 'mini ghost', 'data-worker-dismiss': '1', text: L('worker.dismiss') });
        dismissBtn.addEventListener('click', () => {
          setWorkerDismissal(workerScope, workerDismissalOf(ws));
          opts.onUpdateStatusPill(s);
          opts.onRefresh();
        });
        actBtns.push(modelsBtn, dismissBtn);
      }
      const wCard = el('div', { class: `worker-home${effLevel === 'trouble' ? ' trouble' : ''}` },
        el('div', { class: 'worker-home-head' },
          el('span', { class: 'worker-home-title' },
            el('span', { class: `dot ${effLevel === 'trouble' ? 'warn' : 'ok'}` }),
            el('span', { text: L('worker.title') })),
          el('div', { style: 'display:flex;gap:6px;flex-wrap:wrap' }, autoBtn, ...actBtns)),
        el('div', { class: 'worker-home-lines' },
          ...wShown.lines.map((line, i) => el('div', { class: i === errIdx ? 'warn' : 'muted', text: line }))));
      homeQuickBar.append(wCard);
      if (effLevel === 'trouble') opts.onUpdateStatusPill(s, { state: 'failed', failed: ws.dead_recent + ws.retrying });
    } else {
      stopWorkerAuto();
    }
  }

  /** What this chat's memory cost in NMOS's own model calls (PHASE-17 Q4), and the facts a re-extraction dropped
   * (PHASE-22 Q6). Nothing when the sidecar does not know the chat or does not answer: the card is about the switch. */
  async function usageLine(hostChatId: string): Promise<HTMLElement | null> {
    try {
      const chats = await deps.api<{ id: string; host_chat_ref: string }[]>('GET',
        `/v1/conversations?host=pocketrisu&host_chat_ref=${encodeURIComponent(hostChatId)}`, undefined, 5000);
      const chat = chats.find((c) => c.host_chat_ref === hostChatId);
      if (!chat) return null;
      const cov = await deps.api<{ usage?: { total?: UsageTotal }; dropped?: number }>('GET',
        `/v1/conversations/${encodeURIComponent(chat.id)}/coverage?usage=true`, undefined, 5000);
      const lines = [cov.usage?.total ? el('div', { class: 'muted', text: usageText(cov.usage.total, lang) }) : null,
        // the facts a re-extraction dropped (PHASE-22 Q6), when there are any
        typeof cov.dropped === 'number' && cov.dropped > 0
          ? el('div', { class: 'muted', text: L('chat.dropped', { n: cov.dropped }) }) : null].filter((x): x is HTMLDivElement => x !== null);
      return lines.length ? el('div', {}, ...lines) : null;
    } catch {
      return null;
    }
  }

  /** "This chat": whether NMOS is on for the chat open now, and the switch. */
  async function chatCard(enabled: boolean, connected: boolean, onChanged?: () => void): Promise<HTMLElement> {
    const card = el('div', { class: 'card' }, el('h2', { text: L('chat.title') }));
    let state;
    try {
      state = await deps.chat.current();
    } catch (error) {
      card.append(el('div', { class: 'err', text: errorText(lang, error) }));
      return card;
    }
    if (state.id === null) {
      card.append(el('div', { class: 'muted', text: L('chat.none') }));
      return card;
    }
    const id = state.id;
    const off = state.off;
    const flip = el('button', { class: off ? 'primary' : '', text: L(off ? 'chat.turn_on' : 'chat.turn_off') });
    const msg = el('div', { class: 'msg' });
    flip.addEventListener('click', async () => {
      flip.disabled = true;
      try {
        await deps.chat.set(id, !off);
        await refreshStatus();
        onChanged?.();
      } catch (error) { flip.disabled = false; say(msg, errorText(lang, error), 'err'); }
    });
    card.append(el('div', { class: off ? 'line warn' : 'line' }, el('span', { class: off ? 'dot warn' : 'dot ok' }),
      el('span', { text: L(off ? 'chat.off' : 'chat.on') })),
    el('p', { class: 'sub', text: L(off ? 'chat.off_sub' : 'chat.on_sub') }), el('div', { class: 'btns' }, flip), msg);
    // What this chat's memory cost (PHASE-17 Q4) arrives after the card: the switch is never kept waiting for it.
    if (connected) {
      const shownFor = ++usageRound;
      void usageLine(id).then((spent) => {
        if (spent && shownFor === usageRound && card.isConnected) card.insertBefore(spent, card.querySelector('p.sub'));
      });
    }
    // The global switch wins (ADR 0048 §5): say so rather than show this chat as working.
    if (!enabled) card.insertBefore(el('div', { class: 'line warn' }, el('span', { class: 'dot warn' }),
      el('span', { text: L('chat.all_off') })), card.children[1] ?? null);
    return card;
  }

  async function refreshStatus(): Promise<void> {
    statusView.replaceChildren(el('div', { class: 'card muted', text: L('status.checking') }));
    const round = ++workerRound;
    const workerReq = fetchWorkerStatus(); // asked beside health check; synchronous and async failures stay caught
    const s = await deps.status();
    const base = s.sidecarUrl.replace(/\/+$/, '');
    const conn = el('div', { class: 'card' }, el('h2', { text: L('status.sidecar') }));
    if (s.connected) {
      conn.append(el('div', { class: 'line' }, el('span', { class: 'dot ok' }),
        el('span', { text: `${L('status.connected')} · NMOS ${s.version ?? ''}` })),
      el('div', { class: 'mono muted', text: base }));
      // A plugin from another build than the sidecar's (ADR 0037): features on one side are missing on the other.
      if (s.pluginExpected && s.pluginExpected !== PLUGIN_BUILD) {
        // The matching file, saved as the archives are (H21): a server-routed sidecar has no browser path to it (F26).
        const get = el('button', { class: 'mini', text: L('status.plugin_file') });
        const got = el('div', { class: 'msg' });
        get.addEventListener('click', async () => {
          get.disabled = true;
          try {
            await deps.download('/v1/plugin/nmos-pocketrisu.js', 'nmos-pocketrisu.js');
            say(got, L('status.plugin_saved', { name: 'nmos-pocketrisu.js' }), 'ok');
          } catch (error) {
            say(got, errorText(lang, error), 'err');
          } finally {
            get.disabled = false;
          }
        });
        conn.append(el('div', { class: 'line warn' }, el('span', { class: 'dot warn' }),
          el('span', { text: L('status.plugin_mismatch', { mine: PLUGIN_BUILD, theirs: s.pluginExpected }) })),
        el('div', { class: 'btns' }, get), got);
      } else if (s.pluginExpected) {
        conn.append(el('div', { class: 'muted', text: L('status.plugin_ok', { b: PLUGIN_BUILD }) }));
      }
      // No request since load: normal before the first message, a denied permission after it (a hint only).
      if (s.enabled && !s.last) conn.append(el('div', { class: 'muted', text: L('status.no_requests') }));
    } else {
      conn.append(el('div', { class: 'line' }, el('span', { class: 'dot err' }),
        el('span', { class: 'err', text: `${L('status.unreachable')}: ${base}` })),
      el('div', { class: 'muted', text: s.error ?? '' }), el('p', { class: 'sub', text: L(fixFor(s.error)) }));
    }
    if (!s.enabled) conn.append(el('div', { class: 'line warn' }, el('span', { class: 'dot warn' }),
      el('span', { text: L('status.memory_off') })));

    const features = el('div', { class: 'card' }, el('h2', { text: L('status.features') }));
    const pills = el('div', { class: 'pills' });
    for (const [key, name] of [['state', 'feature.state'], ['extraction', 'feature.extraction'], ['vectors', 'feature.vectors']] as const) {
      const on = Boolean(s.features?.[key]);
      pills.append(el('span', { class: on ? 'pill on' : 'pill', text: `${L(name)} ${on ? L('on') : L('off')}` }));
    }
    if (s.connected && (s.policy || s.normalizer)) {
      pills.append(el('span', { class: 'pill on engine-badge', text: [s.policy, s.normalizer].filter(Boolean).join(' · ') }));
    }
    features.append(s.connected ? pills : el('div', { class: 'muted', text: '—' }));

    const lastCard = el('div', { class: 'card' }, el('h2', { text: L('status.last') }));
    if (s.last) {
      const kind = s.last.outcome === 'injected' ? 'ok' : s.last.outcome === 'failed' ? 'err' : 'muted';
      const what = s.last.outcome === 'injected' ? L('outcome.injected', { n: s.last.packetChars })
        : s.last.outcome === 'nothing-relevant' ? L('outcome.nothing')
        : s.last.outcome === 'skipped' ? L('outcome.skipped') : L('outcome.failed');
      lastCard.append(el('div', { class: 'line' }, el('span', { class: `dot ${kind}` }), el('span', { text: what })),
        el('div', { class: 'muted', text: `${L('status.ago', { n: Math.round((Date.now() - s.last.at) / 1000) })} · ${s.last.ms}ms` }));
      // Old-dialogue trimming (PHASE-60 S1 "Shown"): what was left out, or why nothing was. Never mono (Korean text).
      const trimmed = trimStatusLine(lang, s.last.trim);
      if (trimmed !== null) lastCard.append(el('div', { class: 'muted', text: trimmed }));
      // How far memory has got (PHASE-60 S1): only when the sidecar said so; never mono (Korean text).
      const recorded = coverageLine(lang, s.last.coverage);
      if (recorded !== null) lastCard.append(el('div', { class: 'muted', text: recorded }));
      if (s.last.packet) lastCard.append(el('details', { class: 'help' },
        el('summary', { text: L('status.packet') }), el('pre', { class: 'packet', text: s.last.packet })));
      if (s.last.error) lastCard.append(el('div', { class: 'mono muted', text: s.last.error }));
    } else {
      lastCard.append(el('div', { class: 'muted', text: L('status.none') }));
    }

    const cards: HTMLElement[] = [conn, features, lastCard];
    // No Web Crypto on this page: every request is skipped, so it comes first (pre-0.4.0 audit F24).
    if (s.insecure) cards.unshift(el('div', { class: 'card err' }, el('div', { text: L('status.insecure') })));
    // A long chat that runs out of time gets no memory at all (fail open), silently: say it first, with
    // the value to set, and warn before it happens (owner decision on audit A-09).
    const advice = deadlineAdvice(s.last);
    if (advice) {
      const open = el('button', { text: L('deadline.open_settings') });
      open.addEventListener('click', () => ctx.onOpenSettings());
      const took = advice.tookMs === null ? '' : L('deadline.took', { n: formatMs(advice.tookMs) });
      const text = advice.level === 'over'
        ? L('deadline.over', { d: formatMs(advice.deadlineMs), took, s: formatMs(advice.suggestMs) })
        : L('deadline.near', { d: formatMs(advice.deadlineMs), n: formatMs(advice.tookMs ?? 0), s: formatMs(advice.suggestMs) });
      cards.unshift(el('div', { class: 'card' },
        el('h2', { class: advice.level === 'over' ? 'err' : 'warn', text: L(`deadline.${advice.level}.title`) }),
        el('p', { class: 'sub', text }), el('div', { class: 'btns' }, open)));
    }
    // Memory the budget left out (ADR 0036): say how much, and offer the budget that holds it all.
    const current = Number(await deps.getArg('reserved_memory_tokens')) || DEFAULT_RESERVED_TOKENS;
    const budget = budgetAdvice(s.last, current);
    if (budget) {
      const apply = el('button', { class: 'primary', text: L('budget.apply', { n: budget.suggest }) });
      const msg = el('div', { class: 'msg' });
      apply.addEventListener('click', async () => {
        apply.disabled = true;
        try {
          await deps.setArg('reserved_memory_tokens', budget.suggest);
          say(msg, L('budget.applied', { n: budget.suggest, d: budget.suggest - current }), 'ok');
        } catch (error) { apply.disabled = false; say(msg, errorText(lang, error), 'err'); }
      });
      const text = L(budget.all ? 'budget.text' : 'budget.text_more', { m: budget.offered, c: budget.cut, b: budget.budget,
        s: budget.suggest, d: budget.suggest - current });
      cards.splice(1, 0, el('div', { class: 'card' }, el('h2', { class: 'warn', text: L('budget.title', { c: budget.cut }) }),
        el('p', { class: 'sub', text }), el('div', { class: 'btns' }, apply), msg));
    }
    // Recall without vectors (PHASE-15 Q5, K34): on the owner's production 70 % of requests were, silently.
    if (s.last?.vectors === 'fallback') {
      cards.splice(1, 0, el('div', { class: 'card' }, el('h2', { class: 'warn', text: L('vectors.title') }),
        el('p', { class: 'sub', text: L('vectors.text') })));
    }
    const problem = deps.hud.problem();
    if (Number(await deps.getArg('hud')) !== 1) {
      const turnOn = el('button', { text: L('hud.enable') });
      const msg = el('div', { class: 'msg' });
      turnOn.addEventListener('click', async () => {
        turnOn.disabled = true;
        const result = await deps.hud.enable();
        if (result === 'on') return void refreshStatus();
        turnOn.disabled = false;
        say(msg, L(result === 'denied' ? 'hud.denied' : 'hud.unsupported'), 'warn');
      });
      cards.push(el('div', { class: 'card' }, el('h2', { text: L('hud.title') }),
        el('div', { class: 'muted', text: L('hud.hint') }), el('div', { class: 'btns' }, turnOn), msg));
    } else if (problem) {
      cards.push(el('div', { class: 'card' }, el('h2', { text: L('hud.title') }),
        el('div', { class: 'warn', text: L('hud.broken', { e: problem }) })));
    }
    // This chat first (ADR 0048): the switch is what the owner opened the panel for, often from the sidebar.
    cards.unshift(await chatCard(s.enabled, s.connected));
    if (!s.connected && !ctx.isViewsOn()) cards.unshift(onboardingCard());
    const refresh = el('button', { text: L('refresh') });
    refresh.addEventListener('click', () => void refreshStatus());
    statusView.replaceChildren(...cards, el('div', { class: 'btns' }, refresh));
    void workerReq.then((raw) => {
      const card = buildWorkerCard(raw, s.sidecarUrl);
      if (card && s.connected && round === workerRound && conn.isConnected) conn.after(card);
    });
  }

  /** "Remember AI replies only" (PHASE-48 S1, step 2): set at once, nothing queued, and undone at once; none on an
   * older sidecar. */
  async function repliesOnly(conversation: string): Promise<Node[]> {
    let on: boolean;
    try {
      on = (await deps.api<{ on: boolean }>('GET', `/v1/conversations/${conversation}/replies-only`, undefined, 15_000)).on;
    } catch {
      return [];
    }
    const box = el('input', { type: 'checkbox', 'aria-label': L('ro.title') });
    box.checked = on;
    const msg = el('div', { class: 'msg' });
    box.addEventListener('change', async () => {
      box.disabled = true;
      try {
        const r = await deps.api<{ on: boolean }>('PUT', `/v1/conversations/${conversation}/replies-only`,
          { on: box.checked }, 15_000);
        box.checked = r.on;
        say(msg, L(r.on ? 'ro.on' : 'ro.off'), 'ok');
      } catch (error) {
        box.checked = !box.checked;
        say(msg, errorText(lang, error), 'err');
      } finally { box.disabled = false; }
    });
    return [el('div', { class: 'check' }, box, el('span', { text: L('ro.title') })),
      el('p', { class: 'sub', text: L('ro.sub') }), msg];
  }

  async function showMode(conversation: string, load: number): Promise<void> {
    let mode: MemoryMode;
    try {
      mode = await deps.api<MemoryMode>('GET', `/v1/conversations/${conversation}/memory-mode`, undefined, 15_000);
    } catch {
      modeCard.style.display = 'none'; // an older sidecar has no memory mode
      return;
    }
    if (load !== ctx.getLoads()) return;
    const strict = el('input', { type: 'checkbox' });
    strict.checked = mode.strict;
    const narrators: [string, string][] = [['', L('mode.narrator_none')], ['{{user}}', L('mode.narrator_user')],
      ...mode.characters.map((n): [string, string] => [n, n])];
    if (mode.narrator && !narrators.some(([v]) => v === mode.narrator)) narrators.push([mode.narrator, mode.narrator]);
    const narrator = el('select', { 'aria-label': L('mode.narrator') },
      ...narrators.map(([value, text]) => el('option', { value, text })));
    narrator.value = mode.narrator ?? '';
    const save = el('button', { class: 'primary', text: L('mode.save') });
    const msg = el('div', { class: 'msg' });
    save.addEventListener('click', async () => {
      save.disabled = true;
      try {
        const r = await deps.api<MemoryMode>('PUT', `/v1/conversations/${conversation}/memory-mode`,
          { strict: strict.checked, narrator: narrator.value || null }, 15_000);
        say(msg, L('mode.saved', { s: L(r.strict ? 'mode.on' : 'mode.off'), n: r.narrator ?? L('mode.narrator_none') }), 'ok');
      } catch (error) { say(msg, errorText(lang, error), 'err'); } finally { save.disabled = false; }
    });
    modeCard.replaceChildren(el('h2', { text: L('mode.title') }), el('p', { class: 'sub', text: L('mode.sub') }),
      el('div', { class: 'check' }, strict, el('span', { text: L('mode.strict') })),
      el('p', { class: 'sub', text: L('mode.strict_sub') }),
      el('div', { class: 'row' }, field(L('mode.narrator'), narrator)), el('p', { class: 'sub', text: L('mode.narrator_sub') }),
      el('div', { class: 'btns' }, save), msg, ...await repliesOnly(conversation));
    modeCard.style.display = '';
  }

  /** This chat's status windows (PHASE-43 S3): what was found by its shape, tracked on the owner's confirmation (Q1)
   *  for the card (Q2), with pins (Q3). Only this chat: every card's rules stay under Settings, folded. */
  async function showStatusWindows(conversation: string, load: number): Promise<void> {
    let found: StatusCandidates;
    try {
      found = await deps.api<StatusCandidates>('GET', `/v1/conversations/${conversation}/status/candidates`, undefined, 15_000);
    } catch {
      statusCard.style.display = 'none'; // an older sidecar finds no windows
      return;
    }
    if (load !== ctx.getLoads()) return;
    if (!found || !Array.isArray(found.candidates)) { statusCard.style.display = 'none'; return; }
    const msg = el('div', { class: 'msg', role: 'status' });
    const card = found.card;
    const cardLabel = found.card_name || card || '';
    const act = async (button: HTMLButtonElement, method: Method, path: string, body: unknown, done: string) => {
      button.disabled = true;
      try {
        await deps.api(method, path, body, 30_000);
        await showStatusWindows(conversation, load);
        say(statusCard.querySelector('.msg') as HTMLElement, done, 'ok');
      } catch (error) { say(msg, errorText(lang, error), 'err'); button.disabled = false; }
    };
    const rows = found.candidates.map((c) => {
      const preview = c.keys.slice(0, 8).map((k) => `${k}: ${c.values[k] ?? ''}`).join(' · ')
        + (c.keys.length > 8 ? ' …' : '');
      const head = el('div', { class: 'line' }, el('span', { class: `dot ${c.tracked ? 'ok' : 'muted'}` }),
        el('span', { text: L(c.tracked ? 'sw.tracked' : 'sw.found', { n: c.keys.length, c: c.count }) }));
      const box = el('div', { class: 'sw-window' }, head, el('div', { class: 'sub', text: preview }));
      if (!card) return box;
      if (!c.tracked) {
        const track = el('button', { class: 'primary', text: L('sw.track') });
        track.addEventListener('click', () => void act(track, 'POST', '/v1/parsers/card/track',
          { card, conversation_id: conversation, keys: c.keys }, L('sw.tracked_now', { card: cardLabel })));
        box.append(el('div', { class: 'btns' }, track));
        return box;
      }
      const pins = c.keys.map((k) => {
        const box = el('input', { type: 'checkbox', value: k });
        box.checked = found.pins.includes(k);
        return el('label', { class: 'check' }, box, el('span', { text: `📌 ${k}` }));
      });
      const savePins = el('button', { text: L('sw.save_pins') });
      savePins.addEventListener('click', () => void act(savePins, 'PUT', '/v1/parsers/card/pins', {
        card, conversation_id: conversation,
        keys: pins.map((p) => p.querySelector('input') as HTMLInputElement).filter((i) => i.checked).map((i) => i.value),
      }, L('sw.pins_saved')));
      const buttons = el('div', { class: 'btns' }, savePins);
      if (c.rule_id) {
        const untrack = el('button', { text: L('sw.untrack') });
        untrack.addEventListener('click', () => void act(untrack, 'POST', '/v1/parsers/card/untrack',
          { card, conversation_id: conversation, rule_id: c.rule_id }, L('sw.untracked')));
        buttons.append(untrack);
      } else {
        box.append(el('p', { class: 'sub', text: L('sw.by_rule') }));
      }
      box.append(el('p', { class: 'sub', text: L('sw.pins_sub') }), el('div', { class: 'pins' }, ...pins), buttons);
      return box;
    });
    statusCard.replaceChildren(el('h2', { text: L('sw.title') }),
      el('p', { class: 'sub', text: card ? L('sw.sub', { card: cardLabel }) : L('sw.no_card') }),
      ...(rows.length ? rows : [el('p', { class: 'muted', text: L('sw.none') })]), msg);
    statusCard.style.display = '';
  }

  // --- per-chat maintenance actions (D22, ADR 0009, PHASE-62 S3) ------------------------------
  const historyButton = el('button', { text: L('act.history') });
  // Only on a page that shows failed work (the sidecar marks it `has-failed`, owner 2026-10-14): it runs those again.
  const retryButton = el('button', { text: L('act.retry'), style: 'display:none' });
  // PHASE-62 S3: only where the sidecar reports turns an earlier cap read in part (a page's `has-cut`, the chat page's
  // own question): it reads those again, whole, and nothing else. The counts and the token range are the sidecar's.
  const cutButton = el('button', { text: L('act.cut'), style: 'display:none' });
  const cutSummaries = el('input', { type: 'checkbox' });
  const cutSummariesText = el('span');
  const cutSummariesLabel = el('label', { class: 'sub', style: 'display:none' }, cutSummaries, cutSummariesText);
  let cutInfo: CutInfo | null = null;
  const rebuildButton = el('button', { text: L('act.rebuild') });
  const deleteButton = el('button', { text: L('act.delete') });
  const exportButton = el('button', { text: L('exp.chat') });
  const notesButton = el('button', { text: L('notes.open') });
  const factAddButton = el('button', { text: L('rp.fact_add') });
  const actions = el('div', {}, el('div', { class: 'btns' }, retryButton, historyButton, cutButton, cutSummariesLabel, rebuildButton,
    exportButton, notesButton, factAddButton, deleteButton),
    el('details', { class: 'sub help' }, el('summary', { text: L('act.help') }), el('p', { text: L('act.sub') })));
  const legacyActionBtns = actions.firstElementChild as HTMLElement;

  function restoreLegacyActions(): void {
    if (historyButton.parentElement !== legacyActionBtns || factAddButton.parentElement !== legacyActionBtns) {
      legacyActionBtns.replaceChildren(retryButton, historyButton, cutButton, cutSummariesLabel, rebuildButton, exportButton,
        notesButton, factAddButton, deleteButton);
    }
  }

  // Destructive actions take two clicks: the first arms the button for 6 s.
  const confirmable: [HTMLButtonElement, StringKey, string][] = [
    [rebuildButton, 'act.rebuild', 'primary'], [deleteButton, 'act.delete', 'danger'], [cutButton, 'act.cut', 'primary']];
  let armed: HTMLButtonElement | null = null;
  let armTimer = 0;
  function disarm(): void {
    window.clearTimeout(armTimer);
    armed = null;
    for (const [button, label] of confirmable) {
      button.textContent = L(label);
      button.className = '';
    }
  }
  function confirmed(button: HTMLButtonElement, confirm: StringKey, cls: string): boolean {
    if (armed === button) {
      disarm();
      return true;
    }
    disarm();
    armed = button;
    button.textContent = L(confirm);
    button.className = cls;
    armTimer = window.setTimeout(disarm, 6000);
    return false;
  }
  function actionError(error: unknown): string {
    return /HTTP 409/.test(error instanceof Error ? error.message : String(error)) ? L('act.off') : errorText(lang, error);
  }
  interface ActionResult { queued: { extract?: number; embed?: number }; discarded?: number }
  const count = (n: number) => n.toLocaleString('en-US');

  /** Show or hide "read the cut turns again" with what the sidecar counted (PHASE-62 S3). */
  function showCut(info: CutInfo | null): void {
    cutInfo = info && info.turns + info.windows > 0 ? info : null;
    if (armed === cutButton) disarm();
    cutButton.style.display = cutInfo ? '' : 'none';
    cutSummariesLabel.style.display = cutInfo && cutInfo.windows > 0 ? '' : 'none';
    if (!cutInfo || cutInfo.windows === 0) cutSummaries.checked = false;
    if (cutInfo) cutSummariesText.textContent = ' ' + L('act.cut_summaries', { w: cutInfo.windows, low: count(cutInfo.slow), high: count(cutInfo.shigh) });
  }
  interface CutView { extract?: { turns?: number; input_tokens?: number[] }; summarize?: { windows?: number; input_tokens?: number[] } }
  /** Ask the sidecar what the action would read for this chat; an older sidecar has no such route and shows nothing. */
  async function loadCut(conversation: string): Promise<CutInfo | null> {
    let info: CutInfo | null = null;
    try {
      const r = await deps.api<CutView>('GET', `/v1/conversations/${conversation}/cut-turns`);
      const e = r.extract ?? {}, s = r.summarize ?? {};
      info = { turns: Number(e.turns) || 0, windows: Number(s.windows) || 0,
        low: Number(e.input_tokens?.[0]) || 0, high: Number(e.input_tokens?.[1]) || 0,
        slow: Number(s.input_tokens?.[0]) || 0, shigh: Number(s.input_tokens?.[1]) || 0 };
    } catch { info = null; }
    if (ctx.getActionConversation() === conversation) showCut(info);
    return cutInfo;
  }

  cutButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    const info = cutInfo;
    if (!conversation || !info) return;
    const both = cutSummaries.checked && info.windows > 0;
    if (armed !== cutButton) {  // two clicks: each turn is a model call, so the first says what it would read
      disarm();
      armed = cutButton;
      cutButton.textContent = both
        ? L('act.cut_confirm_sum', { n: info.turns, w: info.windows, low: count(info.low + info.slow), high: count(info.high + info.shigh) })
        : L('act.cut_confirm', { n: info.turns, low: count(info.low), high: count(info.high) });
      cutButton.className = 'primary';
      armTimer = window.setTimeout(disarm, 6000);
      return;
    }
    disarm();
    cutButton.disabled = true;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<{ queued: { extract?: number; summarize?: number } }>('POST',
        `/v1/conversations/${conversation}/read-cut`, { summaries: both }, 30_000);
      const tCount = r.queued.extract ?? 0, sCount = r.queued.summarize ?? 0;
      say(actionMsg, tCount + sCount ? L('act.cut_done', { t: tCount, s: sCount }) : L('act.history_none'), 'ok');
      if (tCount + sCount) deps.hud.background(conversation);
      await loadCut(conversation);
      await ctx.onShowInspector();
    } catch (error) { say(actionMsg, actionError(error), 'err'); } finally { cutButton.disabled = false; }
  });
  retryButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    if (!conversation) return;
    disarm();
    retryButton.disabled = true;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<{ retried?: Record<string, number> }>('POST',
        `/v1/conversations/${conversation}/retry-failed`, {}, 30_000);
      const n = Object.values(r.retried ?? {}).reduce((a, b) => a + (Number(b) || 0), 0);
      say(actionMsg, n ? L('act.retry_done', { n }) : L('act.retry_none'), 'ok');
      if (n) deps.hud.background(conversation);
      await ctx.onShowInspector();
    } catch (error) { say(actionMsg, actionError(error), 'err'); } finally { retryButton.disabled = false; }
  });
  historyButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    if (!conversation) return;
    disarm();
    historyButton.disabled = true;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<ActionResult>('POST', `/v1/conversations/${conversation}/extract-history`, {}, 30_000);
      const n = (r.queued.extract ?? 0) + (r.queued.embed ?? 0);
      say(actionMsg, n ? L('act.history_done', { t: r.queued.extract ?? 0, m: r.queued.embed ?? 0 }) : L('act.history_none'), 'ok');
      if (n) deps.hud.background(conversation);
      await ctx.onShowInspector();
    } catch (error) { say(actionMsg, actionError(error), 'err'); } finally { historyButton.disabled = false; }
  });
  rebuildButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    // Two clicks: the chat's facts disappear until they are extracted again.
    if (!conversation || !confirmed(rebuildButton, 'act.rebuild_confirm', 'primary')) return;
    rebuildButton.disabled = true;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<ActionResult>('POST', `/v1/conversations/${conversation}/rebuild`, {}, 30_000);
      say(actionMsg, L('act.rebuild_done', { d: r.discarded ?? 0, t: r.queued.extract ?? 0 }), 'ok');
      deps.hud.background(conversation);
      await ctx.onShowInspector();
    } catch (error) { say(actionMsg, actionError(error), 'err'); } finally { rebuildButton.disabled = false; }
  });
  deleteButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    // Two clicks: everything NMOS recorded for this chat is deleted and cannot be restored (ADR 0009).
    if (!conversation || !confirmed(deleteButton, 'act.delete_confirm', 'danger')) return;
    deleteButton.disabled = true;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<{ deleted: { messages?: number } }>('POST', `/v1/conversations/${conversation}/delete`, {}, 60_000);
      ctx.onDeleteDone();
      await ctx.onShowInspector('/v1/inspector');
      say(actionMsg, L('act.delete_done', { m: r.deleted.messages ?? 0 }), 'ok');
    } catch (error) { say(actionMsg, errorText(lang, error), 'err'); } finally { deleteButton.disabled = false; }
  });
  notesButton.addEventListener('click', () => {
    const conversation = ctx.getActionConversation();
    if (conversation) ctx.onToggleNotes(conversation);
  });
  factAddButton.addEventListener('click', () => {
    const conversation = ctx.getActionConversation();
    if (conversation) ctx.onToggleFactAdd(conversation);
  });
  exportButton.addEventListener('click', async () => {
    const conversation = ctx.getActionConversation();
    if (conversation) await ctx.onExportChat(exportButton, conversation);
  });

  /** Run a chat's failed jobs again from the working screen (PHASE-52 D5), as today's Retry failed does. */
  async function retryFrom(conversation: string | null): Promise<void> {
    if (!conversation) return;
    say(actionMsg, L('act.working'));
    try {
      const r = await deps.api<{ retried?: Record<string, number> }>('POST',
        `/v1/conversations/${conversation}/retry-failed`, {}, 30_000);
      const n = Object.values(r.retried ?? {}).reduce((a, b) => a + (Number(b) || 0), 0);
      say(actionMsg, n ? L('act.retry_done', { n }) : L('act.retry_none'), 'ok');
      if (n) deps.hud.background(conversation);
      await ctx.onShowInspector();
    } catch (error) { say(actionMsg, actionError(error), 'err'); }
  }

  function buildMaintenanceCard(cid: string): HTMLElement {
    const maintRow = (titleText: string, desc: StringKey, badgeKey: StringKey, badgeCls: string, btn: HTMLButtonElement, danger = false) =>
      el('div', { class: `maint-row${danger ? ' danger-row' : ''}` },
        el('div', { class: 'maint-info' },
          el('div', { class: 'maint-title' }, el('span', { text: titleText }), el('span', { class: `badge ${badgeCls}`, text: L(badgeKey) })),
          el('div', { class: 'maint-desc', text: L(desc) })),
        btn);

    const maintRows: HTMLElement[] = [];
    if (retryButton.style.display !== 'none') {
      maintRows.push(maintRow(L('act.retry'), 'set.act_retry_desc', 'set.badge_llm', 'b-llm', retryButton));
    }
    // PHASE-62 S3: a row for "read the cut turns again", filled once the sidecar says this chat has cut turns
    const cutSlot = el('div', { style: 'display:none' });
    void loadCut(cid).then((info) => {
      if (!info || !cutSlot.isConnected || ctx.getActionConversation() !== cid) return;
      cutSlot.replaceChildren(el('div', { class: 'maint-row' },
        el('div', { class: 'maint-info' },
          el('div', { class: 'maint-title' }, el('span', { text: L('act.cut') }), el('span', { class: 'badge b-llm', text: L('set.badge_llm') })),
          el('div', { class: 'maint-desc', text: L('set.act_cut_desc', { n: info.turns, low: count(info.low), high: count(info.high) }) }),
          cutSummariesLabel),
        cutButton));
      cutSlot.style.display = '';
    });
    maintRows.push(
      maintRow(L('act.history'), 'set.act_history_desc', 'set.badge_llm', 'b-llm', historyButton),
      cutSlot,
      maintRow(L('act.rebuild'), 'set.act_rebuild_desc', 'set.badge_warn', 'b-warn', rebuildButton),
      maintRow(L('exp.chat'), 'set.act_export_desc', 'set.badge_local', 'b-free', exportButton),
      maintRow(L('act.delete'), 'set.act_delete_desc', 'set.badge_danger', 'b-danger', deleteButton, true),
    );
    return el('div', { class: 'card' },
      el('h2', { text: L('set.maint_title') }),
      el('p', { class: 'sub', text: L('set.maint_sub') }),
      el('div', { class: 'maint-list' }, ...maintRows),
      actionMsg);
  }

  return {
    actions,
    fetchWorkerStatus,
    onboardingCard,
    refreshStatus,
    appendHomeWorkerCard,
    stopWorkerAuto,
    chatCard,
    showMode,
    showStatusWindows,
    restoreLegacyActions,
    syncPageActions(page, conversation) {
      retryButton.style.display = page.querySelector('.has-failed') ? '' : 'none';
      if (page.querySelector('.has-cut') && conversation) void loadCut(conversation);
      else showCut(null);
    },
    resetPageActions() {
      retryButton.style.display = 'none';
      showCut(null);
    },
    disarm,
    retryFrom,
    buildMaintenanceCard,
    cleanup() {
      window.clearTimeout(armTimer);
      stopWorkerAuto();
    },
  };
}
