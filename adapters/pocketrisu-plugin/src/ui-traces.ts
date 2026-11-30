// Trace X-Ray, recent-20 request switcher, Placed-vs-Excluded ledger, and 1-click zero-cost /replay diff (PHASE-77).
// Layer 1 module: imports ONLY ./ui-dom among ./ui* (zero sibling ui-* or ./ui imports).

import type { Lang, StringKey } from './i18n';
import { localTime } from './inspector';
import { el, errorText, say, type Localizer, type PanelDeps } from './ui-dom';

export interface TraceSummary {
  id: string;
  created_at?: string | null;
  query?: string | null;
  freshness?: string | null;
  policy?: string | null;
  budget_tokens?: number | null;
  token_estimate?: number | null;
  placed_count?: number | null;
  dropped_count?: number | null;
  candidates?: number | null;
  selected?: number | null;
  excluded?: number | null;
  latency_ms?: Record<string, unknown> | null;
  recall_options?: Record<string, unknown> | null;
}

export interface TraceLine {
  kind?: string;
  ref?: Record<string, unknown> | null;
  turn?: number | null;
  tok?: number | null;
  placed?: boolean;
  why?: string | null;
  label?: string | null;
  text?: string | null;
  content?: string | null;
  echoed?: boolean;
  echo?: number;
  possible_leak?: boolean;
}

export interface TraceDetail {
  id: string;
  created_at?: string | null;
  query?: string | null;
  freshness?: string | null;
  policy?: string | null;
  budget_tokens?: number | null;
  token_estimate?: number | null;
  latency_ms?: Record<string, unknown> | null;
  recall_options?: Record<string, unknown> | null;
  lines?: TraceLine[] | null;
}

export interface TraceAudit {
  trace?: string;
  policy?: string | null;
  budget_tokens?: number | null;
  tokens?: number | null;
  summary?: {
    offered?: number;
    placed?: number;
    reply?: string;
    placed_echoed?: number;
    unplaced_echoed?: number;
    possible_leaks?: number;
  } | null;
  lines?: TraceLine[] | null;
}

export interface TraceReplayResult {
  trace?: string;
  status: string;
  policy?: string | null;
  recorded_policy?: string | null;
  budget_tokens?: number | null;
  tokens?: number | null;
  text?: string | null;
  lines?: TraceLine[] | null;
  reproduced?: boolean;
  notes?: string[] | null;
  vectors?: string | null;
}

export interface TracesContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  container: HTMLElement;
}

export interface TracesController {
  show(conversationId: string): Promise<void>;
  cancel(): void;
}

const REPLAY_POLICIES = ['packet-v22', 'packet-v21', 'packet-v20', 'packet-v19', 'packet-v18', 'packet-v16'] as const;
const REPLAY_NORMALIZERS = ['clean-v4', 'clean-v3'] as const;

const WHY_MAP: Record<string, { key: StringKey; tone: string }> = {
  placed: { key: 'xray.why_placed', tone: 'b-free' },
  budget: { key: 'xray.why_budget', tone: 'b-warn' },
  repeats: { key: 'xray.why_repeats', tone: '' },
  restates: { key: 'xray.why_restates', tone: '' },
  below_floor: { key: 'xray.why_below_floor', tone: 'b-warn' },
  resting: { key: 'xray.why_resting', tone: 'b-info' },
  state_cap: { key: 'xray.why_state_cap', tone: 'b-warn' },
  story_cap: { key: 'xray.why_story_cap', tone: 'b-warn' },
  cast_cap: { key: 'xray.why_cast_cap', tone: 'b-warn' },
  gone_cap: { key: 'xray.why_gone_cap', tone: '' },
  in_cast: { key: 'xray.why_in_cast', tone: '' },
  withheld: { key: 'xray.why_withheld', tone: 'b-danger' },
  secret: { key: 'xray.why_secret', tone: 'b-danger' },
};

function num(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null;
}

function str(v: unknown): string {
  return typeof v === 'string' ? v : '';
}

function lineText(line: TraceLine): string {
  return str(line.text) || str(line.content);
}

/** Stable provenance key for placed-line diffing, matching sidecar `audit.py:_key`. */
function lineKey(line: TraceLine): string {
  const kind = str(line.kind) || 'line';
  if (line.ref && typeof line.ref === 'object') {
    const entries = Object.entries(line.ref).sort(([a], [b]) => a.localeCompare(b));
    if (entries.length) return `${kind}:${JSON.stringify(entries)}`;
  }
  return `${kind}:${line.turn ?? ''}:${lineText(line).trim()}`;
}

function formatMsShort(ms: number): string {
  return ms >= 100 ? String(Math.round(ms)) : String(Math.round(ms * 10) / 10);
}

function formatDelta(delta: number): string {
  return delta > 0 ? `+${delta}` : String(delta);
}

function reasonBadge(L: Localizer, line: TraceLine): HTMLElement {
  const rawWhy = line.placed ? 'placed' : (line.label === 'hidden' ? 'secret' : (str(line.why) || 'withheld'));
  const mapped = WHY_MAP[rawWhy];
  const label = mapped ? L(mapped.key) : rawWhy;
  const cls = mapped?.tone ? `badge xray-why ${mapped.tone}` : 'badge xray-why';
  return el('span', { class: cls, 'data-why': rawWhy, text: label });
}

export function createTracesController(ctx: TracesContext): TracesController {
  const { deps, lang, L, container } = ctx;
  let listRound = 0;
  let detailRound = 0;
  let replayRound = 0;

  function cancel(): void {
    listRound += 1;
    detailRound += 1;
    replayRound += 1;
  }

  function renderDiff(
    spot: HTMLElement,
    origLines: TraceLine[],
    origTokens: number,
    replay: TraceReplayResult,
  ): void {
    if (replay.status !== 'ok') {
      spot.replaceChildren(el('div', { class: 'msg warn', text: L('xray.replay_status', { status: replay.status }) }));
      return;
    }
    const origPlaced = origLines.filter((l) => Boolean(l.placed));
    const repPlaced = (Array.isArray(replay.lines) ? replay.lines : []).filter((l) => Boolean(l.placed));
    const origKeys = new Set(origPlaced.map(lineKey));
    const repKeys = new Set(repPlaced.map(lineKey));
    const added = repPlaced.filter((l) => !origKeys.has(lineKey(l)));
    const removed = origPlaced.filter((l) => !repKeys.has(lineKey(l)));
    const repTokens = num(replay.tokens) ?? 0;
    const delta = repTokens - origTokens;

    const headPills: HTMLElement[] = [
      el('span', {
        class: 'xray-diff-summary',
        text: L('xray.replay_summary', {
          pol: replay.policy ?? '—',
          tok: repTokens,
          delta: formatDelta(delta),
          add: added.length,
          del: removed.length,
        }),
      }),
    ];
    if (typeof replay.reproduced === 'boolean') {
      headPills.push(el('span', {
        class: `badge ${replay.reproduced ? 'b-free' : 'b-warn'}`,
        text: L(replay.reproduced ? 'xray.replay_reproduced' : 'xray.replay_not_reproduced'),
      }));
    }
    if (replay.vectors) {
      headPills.push(el('span', { class: 'badge b-info', text: `vec:${replay.vectors}` }));
    }
    const notes = Array.isArray(replay.notes) ? replay.notes.filter((n) => typeof n === 'string' && n.trim()) : [];
    for (const note of notes) {
      headPills.push(el('span', { class: 'badge', text: note }));
    }

    const diffList = el('div', { class: 'xray-diff-list' });
    if (!added.length && !removed.length) {
      diffList.append(el('div', { class: 'muted', text: L('xray.replay_same') }));
    } else {
      for (const line of added) {
        const tok = num(line.tok);
        diffList.append(el('div', { class: 'xray-diff-row diff-add' },
          el('span', { class: 'xray-diff-sign', text: '+' }),
          el('span', { class: 'badge xray-kind', text: str(line.kind) || 'line' }),
          ...(tok !== null ? [el('span', { class: 'xray-tok', text: `${tok}t` })] : []),
          el('span', { class: 'xray-line-text', text: lineText(line) })));
      }
      for (const line of removed) {
        const tok = num(line.tok);
        diffList.append(el('div', { class: 'xray-diff-row diff-del' },
          el('span', { class: 'xray-diff-sign', text: '−' }),
          el('span', { class: 'badge xray-kind', text: str(line.kind) || 'line' }),
          ...(tok !== null ? [el('span', { class: 'xray-tok', text: `${tok}t` })] : []),
          el('span', { class: 'xray-line-text', text: lineText(line) })));
      }
    }

    spot.replaceChildren(el('div', { class: 'xray-diff-head' }, ...headPills), diffList);
  }

  async function loadDetail(detailHost: HTMLElement, summary: TraceSummary): Promise<void> {
    const myRound = ++detailRound;
    replayRound += 1;
    detailHost.replaceChildren(el('div', { class: 'card muted', text: L('xray.loading') }));

    let detail: TraceDetail;
    let auditData: TraceAudit | null = null;
    try {
      const tid = encodeURIComponent(summary.id);
      const [det, aud] = await Promise.all([
        deps.api<TraceDetail>('GET', `/v1/trace/${tid}`, undefined, 15_000),
        deps.api<TraceAudit>('GET', `/v1/trace/${tid}/audit`, undefined, 15_000).catch(() => null),
      ]);
      detail = det;
      auditData = aud;
    } catch (error) {
      if (myRound !== detailRound) return;
      detailHost.replaceChildren(el('div', { class: 'card err', text: errorText(lang, error) }));
      return;
    }
    if (myRound !== detailRound || !detailHost.isConnected) return;

    const opts = (detail.recall_options ?? summary.recall_options ?? {}) as Record<string, unknown>;
    const lat = (detail.latency_ms ?? summary.latency_ms ?? {}) as Record<string, unknown>;
    const lines: TraceLine[] = Array.isArray(auditData?.lines) && auditData.lines.length
      ? auditData.lines
      : (Array.isArray(detail.lines) ? detail.lines : []);

    const policy = str(detail.policy) || str(summary.policy) || '—';
    const normalizer = str(opts.normalizer) || 'clean-v3';
    const intent = str(opts.intent);
    const twoHop = num(opts.two_hop_added) ?? 0;
    const hasRerank = 'rerank_used' in opts;
    const rerankUsed = Boolean(opts.rerank_used);
    const usedTok = num(detail.token_estimate) ?? num(auditData?.tokens) ?? num(summary.token_estimate) ?? 0;
    const budgetTok = num(detail.budget_tokens) ?? num(auditData?.budget_tokens) ?? num(summary.budget_tokens) ?? 0;
    const fitsAt = num(lat.fits_at);
    const pct = budgetTok > 0 ? Math.min(100, Math.max(0, Math.round((usedTok / budgetTok) * 100))) : 0;

    // 1. Summary header card
    const metaBadges: HTMLElement[] = [
      el('span', { class: 'badge b-llm', text: policy }),
      el('span', { class: 'badge b-info', text: normalizer }),
    ];
    if (intent) metaBadges.push(el('span', { class: 'badge', text: L('xray.intent', { v: intent }) }));
    if (twoHop > 0) metaBadges.push(el('span', { class: 'badge b-free', text: L('xray.two_hop', { n: twoHop }) }));
    if (hasRerank) {
      metaBadges.push(el('span', {
        class: `badge ${rerankUsed ? 'b-free' : ''}`,
        text: L(rerankUsed ? 'xray.rerank_on' : 'xray.rerank_off'),
      }));
    }

    const barFill = el('div', { class: `xray-bar-fill${pct >= 95 ? ' high' : ''}` });
    barFill.style.width = `${pct}%`;
    const tokMeta: HTMLElement[] = [
      el('span', { text: L('xray.tokens', { used: usedTok, budget: budgetTok || '—' }) }),
    ];
    if (fitsAt !== null && fitsAt > budgetTok) {
      tokMeta.push(el('span', { class: 'warn', text: L('xray.fits_at', { n: fitsAt }) }));
    }
    const tokBar = el('div', { class: 'xray-tok-bar' },
      el('div', { class: 'xray-tok-meta' }, ...tokMeta),
      el('div', { class: 'xray-bar-track' }, barFill));

    const latSpecs: readonly [StringKey, number | null][] = [
      ['xray.lat_lexical', num(lat.lexical)],
      ['xray.lat_keywords', num(lat.keywords)],
      ['xray.lat_embed', num(lat.embed_wait) ?? num(lat.embed)],
      ['xray.lat_rerank', num(lat.rerank) ?? num(opts.rerank_ms)],
      ['xray.lat_quote', num(lat.quote_route)],
      ['xray.lat_total', num(lat.sidecar_total)],
    ];
    const latPills = el('div', { class: 'xray-lat-pills' },
      ...latSpecs
        .filter(([, v]) => v !== null)
        .map(([k, v]) => el('span', { class: 'pill', text: L(k, { ms: formatMsShort(v as number) }) })));

    const queryText = str(detail.query) || str(summary.query);
    const summaryCard = el('div', { class: 'card xray-summary' },
      el('div', { class: 'xray-badges' }, ...metaBadges),
      ...(queryText ? [el('div', { class: 'xray-query', text: queryText })] : []),
      tokBar,
      ...(latPills.childElementCount ? [latPills] : []));

    // 2. Placed vs Excluded ledger card
    const placedCount = lines.filter((l) => Boolean(l.placed)).length;
    const excludedCount = lines.length - placedCount;
    let activeFilter: 'all' | 'placed' | 'excluded' = 'all';

    const btnAll = el('button', { type: 'button', class: 'filter-chip on', 'data-xray-filter': 'all', text: L('xray.filter_all', { n: lines.length }) });
    const btnPlaced = el('button', { type: 'button', class: 'filter-chip', 'data-xray-filter': 'placed', text: L('xray.filter_placed', { n: placedCount }) });
    const btnExcluded = el('button', { type: 'button', class: 'filter-chip', 'data-xray-filter': 'excluded', text: L('xray.filter_excluded', { n: excludedCount }) });
    const filterBtns = [btnAll, btnPlaced, btnExcluded];
    const ledgerList = el('div', { class: 'xray-ledger-list' });

    const renderLedger = () => {
      for (const b of filterBtns) b.classList.toggle('on', b.dataset.xrayFilter === activeFilter);
      const visible = lines.filter((l) => (
        activeFilter === 'all' ? true : activeFilter === 'placed' ? Boolean(l.placed) : !l.placed
      ));
      if (!visible.length) {
        ledgerList.replaceChildren(el('div', { class: 'muted', text: L('xray.ledger_empty') }));
        return;
      }
      ledgerList.replaceChildren(...visible.map((line) => {
        const tok = num(line.tok);
        const turn = num(line.turn);
        const chips: HTMLElement[] = [
          el('span', { class: 'badge xray-kind', text: str(line.kind) || 'line' }),
          reasonBadge(L, line),
        ];
        if (turn !== null) chips.push(el('span', { class: 'xray-tok', text: `t${turn}` }));
        if (tok !== null) chips.push(el('span', { class: 'xray-tok', text: `${tok} tok` }));
        if (line.echoed) chips.push(el('span', { class: 'badge b-free', text: L('xray.echoed') }));
        if (line.possible_leak) chips.push(el('span', { class: 'badge b-danger', text: L('xray.leak') }));
        return el('div', { class: `xray-line${line.placed ? ' placed' : ' excluded'}` },
          el('div', { class: 'xray-line-meta' }, ...chips),
          el('div', { class: 'xray-line-text', text: lineText(line) }));
      }));
    };
    btnAll.addEventListener('click', () => { activeFilter = 'all'; renderLedger(); });
    btnPlaced.addEventListener('click', () => { activeFilter = 'placed'; renderLedger(); });
    btnExcluded.addEventListener('click', () => { activeFilter = 'excluded'; renderLedger(); });
    renderLedger();

    const ledgerCard = el('div', { class: 'card xray-ledger' },
      el('div', { class: 'xray-sec-head' },
        el('h2', { text: L('xray.ledger_title') }),
        el('div', { class: 'filter-chips' }, btnAll, btnPlaced, btnExcluded)),
      ledgerList);

    // 3. 1-Click Zero-Cost /replay Diff card
    const polSel = el('select', { class: 'xray-replay-policy', 'aria-label': L('xray.replay_policy') },
      ...REPLAY_POLICIES.map((p) => el('option', { value: p, text: p })));
    polSel.value = (REPLAY_POLICIES as readonly string[]).includes(policy) ? policy : 'packet-v22';
    const normSel = el('select', { class: 'xray-replay-norm', 'aria-label': L('xray.replay_norm') },
      ...REPLAY_NORMALIZERS.map((n) => el('option', { value: n, text: n })));
    normSel.value = (REPLAY_NORMALIZERS as readonly string[]).includes(normalizer) ? normalizer : 'clean-v4';
    const budgetIn = el('input', {
      type: 'number',
      min: 0,
      max: 20000,
      step: 100,
      class: 'xray-replay-budget',
      placeholder: budgetTok ? String(budgetTok) : L('xray.replay_budget'),
      'aria-label': L('xray.replay_budget'),
    });
    const runBtn = el('button', { type: 'button', class: 'primary mini xray-replay-btn', text: L('xray.replay_btn') });
    const replayMsg = el('div', { class: 'msg' });
    const diffSpot = el('div', { class: 'xray-diff-spot' });

    runBtn.addEventListener('click', async () => {
      const rRound = ++replayRound;
      runBtn.disabled = true;
      say(replayMsg, L('xray.replay_running'));
      diffSpot.replaceChildren();
      const params = [`policy=${encodeURIComponent(polSel.value)}`, `normalizer=${encodeURIComponent(normSel.value)}`];
      const rawBudget = budgetIn.value.trim();
      if (rawBudget !== '') {
        const b = Number(rawBudget);
        if (Number.isInteger(b) && b >= 0 && b <= 20000) params.push(`budget=${b}`);
      }
      try {
        const res = await deps.api<TraceReplayResult>(
          'GET',
          `/v1/trace/${encodeURIComponent(summary.id)}/replay?${params.join('&')}`,
          undefined,
          15_000,
        );
        if (rRound !== replayRound || !diffSpot.isConnected) return;
        say(replayMsg, '');
        renderDiff(diffSpot, lines, usedTok, res);
      } catch (error) {
        if (rRound !== replayRound || !diffSpot.isConnected) return;
        say(replayMsg, errorText(lang, error), 'err');
      } finally {
        if (rRound === replayRound) runBtn.disabled = false;
      }
    });

    const replayCard = el('div', { class: 'card xray-replay' },
      el('h2', { text: L('xray.replay_title') }),
      el('div', { class: 'xray-replay-bar' }, polSel, normSel, budgetIn, runBtn),
      replayMsg,
      diffSpot);

    detailHost.replaceChildren(summaryCard, ledgerCard, replayCard);
  }

  async function show(conversationId: string): Promise<void> {
    const myRound = ++listRound;
    detailRound += 1;
    replayRound += 1;
    container.replaceChildren(el('div', { class: 'card muted', text: L('xray.loading') }));

    let rows: TraceSummary[];
    try {
      const res = await deps.api<TraceSummary[]>(
        'GET',
        `/v1/conversations/${encodeURIComponent(conversationId)}/traces?limit=20`,
        undefined,
        15_000,
      );
      rows = Array.isArray(res) ? res : [];
    } catch (error) {
      if (myRound !== listRound) return;
      container.replaceChildren(el('div', { class: 'card err', text: errorText(lang, error) }));
      return;
    }
    if (myRound !== listRound || !container.isConnected) return;

    if (!rows.length) {
      container.replaceChildren(el('div', { class: 'card muted', text: L('xray.empty') }));
      return;
    }

    const detailHost = el('div', { class: 'xray-detail' });
    const rowBtns: HTMLButtonElement[] = [];

    const selectTrace = (idx: number) => {
      for (let i = 0; i < rowBtns.length; i += 1) {
        rowBtns[i]!.classList.toggle('on', i === idx);
        rowBtns[i]!.setAttribute('aria-pressed', i === idx ? 'true' : 'false');
      }
      const chosen = rows[idx];
      if (chosen) void loadDetail(detailHost, chosen);
    };

    const listEl = el('div', { class: 'xray-recent-list' });
    rows.forEach((tr, idx) => {
      const opts = (tr.recall_options ?? {}) as Record<string, unknown>;
      const lat = (tr.latency_ms ?? {}) as Record<string, unknown>;
      const when = tr.created_at ? (localTime(tr.created_at, lang)?.text ?? '') : '';
      const q = (str(tr.query) || L('xray.no_query')).replace(/\s+/g, ' ').trim();
      const snippet = q.length > 68 ? `${q.slice(0, 68)}…` : q;
      const vecMode = str(lat.vector_mode);
      const intent = str(opts.intent);
      const twoHop = num(opts.two_hop_added) ?? 0;
      const tokText = `${num(tr.token_estimate) ?? 0}/${num(tr.budget_tokens) ?? '—'}t`;

      const badges: HTMLElement[] = [];
      if (tr.policy) badges.push(el('span', { class: 'badge b-llm', text: tr.policy }));
      badges.push(el('span', { class: 'badge', text: tokText }));
      if (vecMode) {
        badges.push(el('span', {
          class: `badge ${vecMode === 'on' ? 'b-free' : vecMode.startsWith('fallback') ? 'b-warn' : ''}`,
          text: `vec:${vecMode}`,
        }));
      }
      if (intent && intent !== 'default') badges.push(el('span', { class: 'badge b-info', text: intent }));
      if (twoHop > 0) badges.push(el('span', { class: 'badge b-free', text: L('xray.two_hop', { n: twoHop }) }));

      const btn = el('button', {
        type: 'button',
        class: `xray-row${idx === 0 ? ' on' : ''}`,
        'data-trace-id': tr.id,
        'aria-pressed': idx === 0 ? 'true' : 'false',
      },
      el('div', { class: 'xray-row-main' },
        ...(when ? [el('span', { class: 'xray-row-time', text: when })] : []),
        el('span', { class: 'xray-row-q', text: snippet })),
      el('div', { class: 'xray-row-badges' }, ...badges));
      btn.addEventListener('click', () => selectTrace(idx));
      rowBtns.push(btn);
      listEl.append(btn);
    });

    const pickerCard = el('div', { class: 'card xray-picker' },
      el('h2', { text: L('xray.title') }),
      el('p', { class: 'sub', text: L('xray.sub') }),
      el('div', { class: 'xray-recent-label muted', text: L('xray.recent') }),
      listEl);

    container.replaceChildren(el('div', { class: 'xray-shell' }, pickerCard, detailHost));
    selectTrace(0);
  }

  return { show, cancel };
}
