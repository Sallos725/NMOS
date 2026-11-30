// @vitest-environment happy-dom
// PHASE-77 Track B (Plugin UI): Trace X-Ray & /replay diff, Settings 2-tier collapse / Reranker Test / combined
// timeout guard, This Chat scope lock, Explorer filter persistence & 140ms debounce, Home mismatch & engine badges,
// fact_add entity autocomplete & past-turn jump, and 3-layer UI DAG / 7-export / zero-XSS static invariants.

import { readdirSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { PLUGIN_BUILD } from '../src/build';
import { createChatSwitch } from '../src/chatoff';
import { createAdapter, type HostPort } from '../src/core';
import { combinedTimeoutTooLong } from '../src/form';
import * as uiMod from '../src/ui';
import { openPanel, type PanelDeps } from '../src/ui';

const CID = '0190f3a4-1b2c-7d3e-8f40-123456789abc';
const CID2 = '0190f3a4-1b2c-7d3e-8f40-123456789def';
const T1 = '0190f3a4-1b2c-7d3e-8f40-aaaaaaaaaaa1';
const T2 = '0190f3a4-1b2c-7d3e-8f40-aaaaaaaaaaa2';
const settle = async () => { for (let i = 0; i < 10; i += 1) await new Promise((r) => setTimeout(r, 0)); };
const panel = () => document.getElementById('nmos-panel')!;

const EXPLORE_SMALL = `<div class="v v-doc v-explore">`
  + `<div class="v-exp-toolbar-slot"></div>`
  + `<div class="v-sec" id="s-facts" data-cat="facts"><h2 class="v-h2">Facts<span class="v-n">2</span></h2>`
  + `<div class="v-exp-list">`
  + `<div class="v-card v-exp-card" data-cat="facts" data-who="Hana"><div class="v-card-main">Hana guards the harbor gate</div></div>`
  + `<div class="v-card v-exp-card" data-cat="facts" data-who="Hana" data-canon="1"><div class="v-card-main">Hana canon lighthouse keeper</div></div>`
  + `</div></div>`
  + `<div class="v-sec" id="s-pairs" data-cat="pairs"><h2 class="v-h2">Relationships<span class="v-n">2</span></h2>`
  + `<div class="v-exp-list">`
  + `<div class="v-card v-exp-card" data-cat="pairs" data-who="Hana|Kaito"><div class="v-card-main">Hana &amp; Kaito childhood friends</div></div>`
  + `<div class="v-card v-exp-card" data-cat="pairs" data-who="Mina|Kaito"><div class="v-card-main">Mina &amp; Kaito trade rivals</div></div>`
  + `</div></div></div>`;

function buildLargeExplore(n: number): string {
  const cards: string[] = [];
  for (let i = 0; i < n; i += 1) {
    const label = i === 42 ? 'Needle emerald compass at dock 7' : `Ordinary harbor log entry #${i}`;
    cards.push(`<div class="v-card v-exp-card" data-cat="facts" data-who="Hana"><div class="v-card-main">${label}</div></div>`);
  }
  return `<div class="v v-doc v-explore"><div class="v-exp-toolbar-slot"></div>`
    + `<div class="v-sec" id="s-facts" data-cat="facts"><h2 class="v-h2">Facts<span class="v-n">${n}</span>`
    + `<span class="v-tag k-warn v-trunc">${n}/500</span></h2>`
    + `<div class="v-exp-list">${cards.join('')}</div></div></div>`;
}

interface MockOpts {
  lang?: 'ko' | 'en';
  exploreHtml?: string;
  auditFail?: boolean;
  pluginExpected?: string | null;
  policy?: string | null;
  normalizer?: string | null;
  rerankTestResp?: { ok: boolean; ms: number; scores?: number[]; error?: string };
  entitiesFail?: boolean;
  turnMessages?: Record<number, { host_logical_id: string; turn: number; position: number; role: string; name: string | null; preview: string }[]>;
}

function makeDeps(opts: MockOpts = {}) {
  const calls: [string, string, unknown?][] = [];
  const downloads: [string, string][] = [];
  const args: Record<string, string> = {
    language: opts.lang ?? 'en',
    sidecar_url: 'http://127.0.0.1:8790',
    deadline_ms: '3000',
  };
  let cfg = {
    llm: { url: 'https://openrouter.ai/api/v1', model: 'm1', api_key_set: true, json_mode: true, extra_body: {}, no_temperature: false },
    embeddings: { url: 'https://emb.example/v1', model: 'e1', api_key_set: true, query_instruction: '', max_chunks: 8 },
    rerank: { url: 'https://rr.example/v1', model: 'bge-rerank', timeout_ms: 600, format: 'standard', key_set: true, configured: true },
    recall: { threshold: 0.3, vector_min_sim: 0.35, embed_timeout_ms: 1200, top_k: 6, facts_limit: 12, pin_at_mentions: true, packet_policy: 'packet-v22' },
    extraction: { backfill: 20, summaries: true, canon_facts: true, on_output: false },
    parsers: { rules: null, source: 'none', active_rules: 0, errors: [] as string[], spec: { rules: [] }, presets: [] },
  };
  const tracesList = [
    {
      id: T1,
      created_at: '2026-11-30T10:00:00Z',
      query: 'Where did Hana hide the silver watch?',
      freshness: 'fresh',
      policy: 'packet-v22',
      budget_tokens: 4000,
      token_estimate: 1420,
      placed_count: 3,
      dropped_count: 2,
      candidates: 14,
      selected: 3,
      excluded: 1,
      latency_ms: { lexical: 4.2, keywords: 2.1, embed_wait: 185, rerank: 92, quote_route: 1.5, sidecar_total: 310, vector_mode: 'on', fits_at: 4800 },
      recall_options: { normalizer: 'clean-v4', intent: 'forensic', two_hop_added: 2, rerank_used: true },
    },
    {
      id: T2,
      created_at: '2026-11-30T09:50:00Z',
      query: 'How does Mina feel about Kaito?',
      freshness: 'fresh',
      policy: 'packet-v21',
      budget_tokens: 3000,
      token_estimate: 900,
      placed_count: 2,
      dropped_count: 0,
      candidates: 8,
      selected: 2,
      excluded: 0,
      latency_ms: { lexical: 3.0, vector_mode: 'fallback', sidecar_total: 42 },
      recall_options: { normalizer: 'clean-v3', rerank_used: false },
    },
  ];
  const trace1Lines = [
    { kind: 'fact', ref: { id: 10 }, turn: 4, tok: 35, placed: true, why: 'placed', text: 'Hana hid the silver watch under the dock plank', echoed: true },
    { kind: 'excerpt', ref: { id: 20 }, turn: 6, tok: 120, placed: true, why: 'placed', text: 'At midnight she tucked the watch away.' },
    { kind: 'excerpt', ref: { id: 21 }, turn: 2, tok: 95, placed: false, why: 'budget', text: 'Earlier tea conversation at the pier' },
    { kind: 'fact', ref: { id: 11 }, turn: 5, tok: 28, placed: false, why: 'below_floor', text: 'Harbor bell rings at noon' },
    { kind: 'secret', ref: { id: 12 }, turn: 7, tok: 40, placed: false, why: 'withheld', label: 'hidden', text: 'Kaito secretly copied the key' },
  ];
  const trace2Lines = [
    { kind: 'fact', ref: { id: 30 }, turn: 8, tok: 30, placed: true, why: 'placed', text: 'Mina distrusts Kaito after the trade dispute' },
  ];

  const d: PanelDeps = {
    api: async <T>(method, path, body) => {
      calls.push([method, path, body]);
      if (path === '/v1/views/style') return { css: '.nmos .v{font-size:16px}' } as T;
      if (path.startsWith('/v1/views/hub')) {
        const useCid = path.includes(CID2) ? CID2 : CID;
        const name = useCid === CID2 ? 'Mina · Market' : 'Hana · Harbor';
        return {
          html: `<div class="v v-hub">${name}</div>`,
          conversation: useCid,
          meta: {
            conv: { id: useCid, name, turns: 12 },
            working: { state: 'ok', queued: 0, failed: 0 },
            attention: 0,
            chats: [
              { id: CID, name: 'Hana · Harbor', turns: 12 },
              { id: CID2, name: 'Mina · Market', turns: 5 },
            ],
          },
        } as T;
      }
      if (path.startsWith(`/v1/views/c/${CID}/explore`)) return { html: opts.exploreHtml ?? EXPLORE_SMALL } as T;
      if (path.startsWith(`/v1/views/c/${CID}/memory`)) return { html: '<div class="v v-doc">Memory</div>' } as T;
      if (path.startsWith(`/v1/views/c/${CID}/working`)) return { html: '<div class="v v-doc">Working</div>' } as T;
      if (path === `/v1/conversations/${CID}/traces?limit=20`) return tracesList as T;
      if (path === `/v1/trace/${T1}`) {
        return {
          id: T1,
          query: tracesList[0]!.query,
          policy: 'packet-v22',
          budget_tokens: 4000,
          token_estimate: 1420,
          latency_ms: tracesList[0]!.latency_ms,
          recall_options: tracesList[0]!.recall_options,
          lines: trace1Lines.map(({ echoed: _e, ...rest }) => rest),
        } as T;
      }
      if (path === `/v1/trace/${T1}/audit`) {
        if (opts.auditFail) throw new Error('/v1/trace -> HTTP 500: audit failed');
        return {
          trace: T1,
          policy: 'packet-v22',
          budget_tokens: 4000,
          tokens: 1420,
          lines: trace1Lines,
        } as T;
      }
      if (path === `/v1/trace/${T2}`) {
        return {
          id: T2,
          query: tracesList[1]!.query,
          policy: 'packet-v21',
          budget_tokens: 3000,
          token_estimate: 900,
          latency_ms: tracesList[1]!.latency_ms,
          recall_options: tracesList[1]!.recall_options,
          lines: trace2Lines,
        } as T;
      }
      if (path === `/v1/trace/${T2}/audit`) {
        return { trace: T2, policy: 'packet-v21', budget_tokens: 3000, tokens: 900, lines: trace2Lines } as T;
      }
      if (path.startsWith(`/v1/trace/${T1}/replay`)) {
        return {
          trace: T1,
          status: 'ok',
          policy: 'packet-v21',
          budget_tokens: 2000,
          tokens: 1280,
          text: 'replayed packet',
          reproduced: false,
          notes: ['normalizer changed', 'budget changed'],
          vectors: 'off',
          lines: [
            { kind: 'fact', ref: { id: 10 }, turn: 4, tok: 35, placed: true, why: 'placed', text: 'Hana hid the silver watch under the dock plank' },
            { kind: 'fact', ref: { id: 99 }, turn: 3, tok: 45, placed: true, why: 'placed', text: 'Old dock key kept by Harbormaster' },
          ],
        } as T;
      }
      if (path === '/v1/config' && method === 'GET') return cfg as T;
      if (path === '/v1/config' && method === 'PUT') {
        const b = (body ?? {}) as Record<string, unknown>;
        if ('recall_top_k' in b) cfg = { ...cfg, recall: { ...cfg.recall, top_k: Number(b.recall_top_k) } };
        if ('embed_timeout_ms' in b) cfg = { ...cfg, recall: { ...cfg.recall, embed_timeout_ms: Number(b.embed_timeout_ms) } };
        if ('rerank_timeout_ms' in b) cfg = { ...cfg, rerank: { ...cfg.rerank, timeout_ms: Number(b.rerank_timeout_ms) } };
        return { ...cfg, queued_jobs: 0 } as T;
      }
      if (path === '/v1/config/test' && method === 'POST') {
        return (opts.rerankTestResp ?? { ok: true, ms: 48, scores: [0.91, 0.12] }) as T;
      }
      if (path === '/v1/config/preview') return { model_change: false, queued: {} } as T;
      if (path.endsWith('/entities')) {
        if (opts.entitiesFail) throw new Error('500 entities down');
        return [
          { id: 'e1', type: 'character', name: 'Hana', names: ['Hana', 'Harbor Hana'], mentions: 10, aliases: [{ name: 'Hana', other: 'Hana-san', turn: 1 }] },
          { id: 'e2', type: 'character', name: 'Kaito', names: ['Kaito'], mentions: 6, aliases: [] },
          { id: 'e3', type: 'item', name: 'Silver Watch', names: ['Silver Watch'], mentions: 4, aliases: [] },
          { id: 'e4', type: 'group', name: 'Harbor Guild', names: ['Harbor Guild'], mentions: 3, aliases: [] },
          { id: 'e5', type: 'place', name: 'North Pier', names: ['North Pier'], mentions: 5, aliases: [] },
        ] as T;
      }
      if (path.includes('/messages?turn=')) {
        const m = /turn=(\d+)/.exec(path);
        const turn = m ? Number(m[1]) : -1;
        return (opts.turnMessages?.[turn] ?? []) as T;
      }
      if (path.endsWith('/messages?limit=40')) {
        return [
          { host_logical_id: 'm12', turn: 12, position: 12, role: 'char', name: 'Hana', preview: 'Latest dock message.' },
        ] as T;
      }
      if (path.endsWith('/repairs') && method === 'POST') return { repair: { id: 'r1' }, applied: true } as T;
      if (path.endsWith('/memory-mode')) return { strict: false, narrator: null, characters: ['Hana', 'Mina'] } as T;
      if (path.endsWith('/replies-only')) return { on: false } as T;
      if (path.endsWith('/carry')) return { in_force: null, removed: [] } as T;
      if (path.startsWith('/v1/conversations?')) {
        return [
          { id: CID, host_chat_ref: 'host-chat-1', host_character_name: 'Hana', title: 'Harbor', message_count: 12 },
          { id: CID2, host_chat_ref: 'other-chat-2', host_character_name: 'Mina', title: 'Market', message_count: 5 },
        ] as T;
      }
      if (path.includes('/status/candidates') || path === '/v1/worker/status') throw new Error('404');
      return {} as T;
    },
    status: async () => ({
      enabled: true,
      sidecarUrl: 'http://127.0.0.1:8790',
      language: opts.lang ?? 'en',
      connected: true,
      version: '0.8.0',
      features: { state: true, extraction: true, vectors: true, views: true, map: true, map_graph: false },
      last: null,
      pluginExpected: opts.pluginExpected !== undefined ? opts.pluginExpected : PLUGIN_BUILD,
      policy: opts.policy !== undefined ? opts.policy : 'packet-v22',
      normalizer: opts.normalizer !== undefined ? opts.normalizer : 'clean-v4',
    }),
    getArg: async (k) => args[k] ?? '',
    setArg: async (k, v) => { args[k] = String(v); },
    show: async () => {},
    hide: async () => {},
    hud: { enable: async () => 'unsupported', disable: async () => {}, problem: () => null, background: () => {} },
    chat: createChatSwitch({ getArg: async () => '', setArg: async () => {}, currentChatId: async () => 'host-chat-1' }),
    download: async (path, name) => { downloads.push([path, name]); return 1024; },
  };
  return { d, calls, downloads, args };
}

afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
  document.head.replaceChildren();
  vi.restoreAllMocks();
});

describe('PHASE-77 Track B: Trace X-Ray, Settings UX, Scope Lock, Explorer, Home Badges, fact_add & DAG', () => {
  it('renders Trace X-Ray recent-20 switcher, Placed vs Excluded ledger, and 1-click zero-cost /replay diff', async () => {
    const { d, calls } = makeDeps();
    await openPanel(d, 'status');
    await settle();

    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="diag"]')!.click();
    await settle();
    const xrayBtn = panel().querySelector<HTMLButtonElement>('.diag-toggle button[data-diag="traces"]')!;
    expect(xrayBtn).toBeTruthy();
    xrayBtn.click();
    await settle();

    // Recent-20 rows rendered and first trace auto-selected
    const rows = panel().querySelectorAll<HTMLButtonElement>('.xray-row');
    expect(rows).toHaveLength(2);
    expect(rows[0]!.classList.contains('on')).toBe(true);
    expect(rows[0]!.textContent).toContain('Where did Hana hide the silver watch?');
    expect(rows[0]!.textContent).toContain('packet-v22');
    expect(rows[0]!.textContent).toContain('2-Hop +2');

    // Summary header metrics & latency pills
    const summary = panel().querySelector('.xray-summary')!;
    expect(summary.textContent).toContain('packet-v22');
    expect(summary.textContent).toContain('clean-v4');
    expect(summary.textContent).toContain('Intent: forensic');
    expect(summary.textContent).toContain('2-Hop +2');
    expect(summary.textContent).toContain('Rerank ON');
    expect(summary.textContent).toContain('Tokens 1420 / 4000');
    expect(summary.textContent).toContain('Fits all at ~4800 tok');
    expect(summary.textContent).toContain('Lexical 4.2ms');
    expect(summary.textContent).toContain('Embed 185ms');
    expect(summary.textContent).toContain('Rerank 92ms');

    // Placed vs Excluded filterable ledger & reason pills
    expect(panel().querySelectorAll('.xray-line')).toHaveLength(5);
    expect(panel().textContent).toContain('Echoed');
    expect(panel().querySelector('.xray-why[data-why="budget"]')?.textContent).toBe('Budget cap');
    expect(panel().querySelector('.xray-why[data-why="below_floor"]')?.textContent).toBe('Below floor');
    expect(panel().querySelector('.xray-why[data-why="secret"]')?.textContent).toBe('Secret withheld');

    panel().querySelector<HTMLButtonElement>('button[data-xray-filter="placed"]')!.click();
    expect(panel().querySelectorAll('.xray-line')).toHaveLength(2);
    panel().querySelector<HTMLButtonElement>('button[data-xray-filter="excluded"]')!.click();
    expect(panel().querySelectorAll('.xray-line')).toHaveLength(3);

    // 1-click zero-cost /replay diff
    const polSel = panel().querySelector<HTMLSelectElement>('.xray-replay-policy')!;
    const normSel = panel().querySelector<HTMLSelectElement>('.xray-replay-norm')!;
    const budgetIn = panel().querySelector<HTMLInputElement>('.xray-replay-budget')!;
    polSel.value = 'packet-v21';
    normSel.value = 'clean-v3';
    budgetIn.value = '2000';
    panel().querySelector<HTMLButtonElement>('.xray-replay-btn')!.click();
    await settle();

    expect(calls.some(([m, p]) => m === 'GET' && p === `/v1/trace/${T1}/replay?policy=packet-v21&normalizer=clean-v3&budget=2000`)).toBe(true);
    expect(panel().querySelector('.xray-diff-summary')?.textContent).toContain('-140');
    expect(panel().querySelector('.xray-diff-summary')?.textContent).toContain('+1 added / -1 removed');
    expect(panel().querySelectorAll('.diff-add')).toHaveLength(1);
    expect(panel().querySelector('.diff-add')?.textContent).toContain('Old dock key kept by Harbormaster');
    expect(panel().querySelectorAll('.diff-del')).toHaveLength(1);
    expect(panel().querySelector('.diff-del')?.textContent).toContain('At midnight she tucked the watch away.');
    expect(panel().querySelector('.xray-diff-head')?.textContent).toContain('Differs from original');
    expect(panel().querySelector('.xray-diff-head')?.textContent).toContain('normalizer changed');

    // Switch to 2nd trace
    rows[1]!.click();
    await settle();
    expect(rows[1]!.classList.contains('on')).toBe(true);
    expect(panel().querySelector('.xray-summary')?.textContent).toContain('Mina feel about Kaito');
  });

  it('degrades gracefully in Trace X-Ray when /audit fails', async () => {
    const { d } = makeDeps({ auditFail: true });
    await openPanel(d, 'status');
    await settle();
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="diag"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.diag-toggle button[data-diag="traces"]')!.click();
    await settle();

    expect(panel().querySelectorAll('.xray-line')).toHaveLength(5);
    expect(panel().textContent).toContain('Hana hid the silver watch under the dock plank');
  });

  it('validates combinedTimeoutTooLong unit edge cases and wires Settings 2-tier collapse, Reranker Test, and live/save timeout warnings', async () => {
    // Unit checks for combinedTimeoutTooLong
    expect(combinedTimeoutTooLong(1200, 600, true, 3000)).toBe(false);
    expect(combinedTimeoutTooLong(1900, 600, true, 3000)).toBe(false);
    expect(combinedTimeoutTooLong(2000, 600, true, 3000)).toBe(true);
    expect(combinedTimeoutTooLong(2000, 600, false, 3000)).toBe(false);
    expect(combinedTimeoutTooLong(2600, 0, false, 3000)).toBe(true);
    expect(combinedTimeoutTooLong(0, 0, false, 3000)).toBe(false);
    expect(combinedTimeoutTooLong(2000, 600, true, 0)).toBe(true); // defaults to 3000

    const { d, calls } = makeDeps();
    await openPanel(d, 'settings');
    await settle();

    // 2-tier collapse: .adv-fold exists inside LLM and Recall tuning, inputs mounted and dirty-tracked
    const folds = panel().querySelectorAll<HTMLDetailsElement>('details.adv-fold');
    expect(folds.length).toBeGreaterThanOrEqual(2);
    expect(Array.from(folds).every((f) => !f.open)).toBe(true);

    // Edit topK inside collapsed Recall tuning adv-fold -> dirty tracking still activates Save
    panel().querySelector<HTMLButtonElement>('.groups button[data-group="memory"]')!.click();
    await settle();
    const topK = panel().querySelector<HTMLInputElement>('details.adv-fold input[type="number"][max="20"]')!;
    expect(topK).toBeTruthy();
    topK.value = '8';
    topK.dispatchEvent(new Event('input', { bubbles: true }));
    const saveBtn = panel().querySelector<HTMLButtonElement>('.bar button.primary')!;
    expect(saveBtn.disabled).toBe(false);

    // Reranker Test button in Models group
    panel().querySelector<HTMLButtonElement>('.groups button[data-group="models"]')!.click();
    await settle();
    const rerankTestBtn = panel().querySelector<HTMLButtonElement>('button.rerank-test')!;
    expect(rerankTestBtn).toBeTruthy();
    rerankTestBtn.click();
    await settle();

    const testCall = calls.find(([m, p]) => m === 'POST' && p === '/v1/config/test');
    expect(testCall).toBeTruthy();
    expect(testCall![2]).toEqual({
      kind: 'rerank',
      rerank_url: 'https://rr.example/v1',
      rerank_model: 'bge-rerank',
      rerank_api_key: undefined,
      rerank_timeout_ms: 600,
      rerank_format: 'standard',
    });
    const rerankCard = rerankTestBtn.closest('.card')!;
    const rerankMsgEl = rerankCard.querySelector('.btns + .msg')!;
    expect(rerankMsgEl.textContent).toContain('Connected (48ms)');
    expect(rerankMsgEl.textContent).toContain('0.91, 0.12');

    // Combined timeout guard: live inline warning in both rerankCard & tune card + save bar warning
    const rerankWaitInput = rerankCard.querySelector<HTMLInputElement>('input[type="number"]')!;
    rerankWaitInput.value = '1500'; // 1200 + 1500 = 2700 > 3000 - 500 (2500)
    rerankWaitInput.dispatchEvent(new Event('input', { bubbles: true }));
    const rrWarn = panel().querySelector<HTMLElement>('.rerank-timeout-warn')!;
    const tuneWarn = panel().querySelector<HTMLElement>('.tune-timeout-warn')!;
    expect(rrWarn.style.display).not.toBe('none');
    expect(rrWarn.textContent).toContain('2700ms');
    expect(tuneWarn.style.display).not.toBe('none');

    // Saving emits combined timeout warning in save bar
    saveBtn.click();
    await settle();
    expect(panel().querySelector('.bar .text')?.textContent).toContain('2700ms');
    expect(panel().querySelector('.bar .text')?.classList.contains('warn')).toBe(true);
  });

  it('locks Settings -> This Chat mutation controls when viewing a non-host chat, unlocks explicitly, and re-locks on switch', async () => {
    const { d, calls } = makeDeps();
    await openPanel(d, 'status');
    await settle();

    // Switch to non-host chat CID2 via top chat picker
    panel().querySelector<HTMLButtonElement>('.chat-btn')!.click();
    await settle();
    Array.from(panel().querySelectorAll<HTMLButtonElement>('.chat-opt'))
      .find((b) => b.textContent?.includes('Mina · Market'))!.click();
    await settle();

    // Open Settings -> This Chat
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="settings"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('button.group[data-group="chat"]')!.click();
    await settle();

    // Preserves Phase 73: switchSlot hidden
    expect(panel().querySelector('.chat-switch')).toBeNull();
    // Scope lock active
    const lockEl = panel().querySelector<HTMLElement>('.scope-lock')!;
    expect(lockEl.classList.contains('locked')).toBe(true);
    const wrap = panel().querySelector<HTMLElement>('.chat-cards-wrap')!;
    expect(wrap.classList.contains('scope-locked')).toBe(true);
    expect(wrap.hasAttribute('inert')).toBe(true);

    // Controls inside locked cards (including async-loaded modeCard) are disabled
    const modeSaveBtn = Array.from(wrap.querySelectorAll<HTMLButtonElement>('button'))
      .find((b) => b.textContent === 'Save')!;
    expect(modeSaveBtn).toBeTruthy();
    expect(modeSaveBtn.disabled).toBe(true);
    const callsBefore = calls.length;
    modeSaveBtn.click();
    await settle();
    expect(calls.length).toBe(callsBefore);

    // Explicitly unlock for CID2
    lockEl.querySelector<HTMLButtonElement>('.scope-lock-btn')!.click();
    expect(lockEl.classList.contains('unlocked')).toBe(true);
    expect(wrap.classList.contains('scope-locked')).toBe(false);
    expect(wrap.hasAttribute('inert')).toBe(false);
    expect(modeSaveBtn.disabled).toBe(false);

    // Switching away and back resets lock to locked
    panel().querySelector<HTMLButtonElement>('.chat-btn')!.click();
    await settle();
    Array.from(panel().querySelectorAll<HTMLButtonElement>('.chat-opt'))
      .find((b) => b.textContent?.includes('Hana · Harbor'))!.click();
    await settle();
    expect(panel().querySelector('.scope-lock')).toBeNull();

    panel().querySelector<HTMLButtonElement>('.chat-btn')!.click();
    await settle();
    Array.from(panel().querySelectorAll<HTMLButtonElement>('.chat-opt'))
      .find((b) => b.textContent?.includes('Mina · Market'))!.click();
    await settle();
    expect(panel().querySelector('.scope-lock')?.classList.contains('locked')).toBe(true);
    expect(panel().querySelector('.chat-cards-wrap')?.classList.contains('scope-locked')).toBe(true);
  });

  it('persists Explorer filters across reload and debounces search by 140ms on 50-card Explorer', async () => {
    // 1. Filter persistence across reload
    const { d } = makeDeps();
    await openPanel(d, 'status');
    await settle();
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="explore"]')!.click();
    await settle();

    panel().querySelector<HTMLButtonElement>('.exp-toolbar [data-exp-cat="pairs"]')!.click();
    panel().querySelector<HTMLButtonElement>('.exp-canon-toggle')!.click();
    const whoSel = panel().querySelector<HTMLSelectElement>('select.exp-who')!;
    whoSel.value = 'Hana';
    whoSel.dispatchEvent(new Event('change'));
    const searchIn = panel().querySelector<HTMLInputElement>('.exp-controls input[type="search"]')!;
    searchIn.value = 'childhood';
    searchIn.dispatchEvent(new Event('input'));

    const visibleNow = () => Array.from(panel().querySelectorAll<HTMLElement>('.v-exp-card'))
      .filter((c) => c.style.display !== 'none');
    expect(visibleNow()).toHaveLength(1);

    // Trigger refresh (same as after a repair) -> filters persist!
    panel().querySelector<HTMLButtonElement>('.inspbar button:last-child')!.click();
    await settle();
    expect(panel().querySelector('.exp-toolbar [data-exp-cat="pairs"]')?.classList.contains('on')).toBe(true);
    expect(panel().querySelector('.exp-canon-toggle')?.classList.contains('on')).toBe(true);
    expect(panel().querySelector<HTMLSelectElement>('select.exp-who')?.value).toBe('Hana');
    expect(panel().querySelector<HTMLInputElement>('.exp-controls input[type="search"]')?.value).toBe('childhood');
    expect(visibleNow()).toHaveLength(1);

    document.body.replaceChildren();
    document.head.replaceChildren();

    // 2. 140ms debounce on 50-card Explorer
    const large = makeDeps({ exploreHtml: buildLargeExplore(50) });
    await openPanel(large.d, 'status');
    await settle();
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="explore"]')!.click();
    await settle();

    vi.useFakeTimers();
    const bigSearch = panel().querySelector<HTMLInputElement>('.exp-controls input[type="search"]')!;
    expect(visibleNow()).toHaveLength(50);

    bigSearch.value = 'emerald compass';
    bigSearch.dispatchEvent(new Event('input'));
    // Still 50 before 140ms elapses
    vi.advanceTimersByTime(100);
    expect(visibleNow()).toHaveLength(50);
    // Filtered after 140ms
    vi.advanceTimersByTime(45);
    expect(visibleNow()).toHaveLength(1);
    expect(visibleNow()[0]!.textContent).toContain('Needle emerald compass');

    // Immediate flush on empty clear
    bigSearch.value = '';
    bigSearch.dispatchEvent(new Event('input'));
    expect(visibleNow()).toHaveLength(50);

    // Immediate flush on Enter
    bigSearch.value = 'emerald compass';
    bigSearch.dispatchEvent(new Event('input'));
    expect(visibleNow()).toHaveLength(50);
    bigSearch.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(visibleNow()).toHaveLength(1);
  });

  it('surfaces Home version-mismatch warning + download button, active packet-v22 · clean-v4 engine badge, and parses /v1/health onto StatusInfo', async () => {
    // 1. Core StatusInfo parses policy & normalizer from /v1/health
    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://127.0.0.1:8790', authToken: '', enabled: true, reservedMemoryTokens: 4000,
        deadlineMs: 3000, injectPosition: 'system', route: 'direct', language: 'en',
      }),
      currentChat: async () => null,
      request: async () => ({
        status: 200,
        json: { version: '0.8.0', features: { views: true }, policy: 'packet-v22', normalizer: 'clean-v4', plugin: { expected: 'deadbeef1234' } },
      }),
      warn: () => {},
      debug: () => {},
      now: () => 1000,
    };
    const st = await createAdapter(host).status();
    expect(st.policy).toBe('packet-v22');
    expect(st.normalizer).toBe('clean-v4');
    expect(st.pluginExpected).toBe('deadbeef1234');

    // 2. Home version-mismatch banner + download button + active engine badge
    const { d, downloads } = makeDeps({ pluginExpected: '9999aaaa0000', policy: 'packet-v22', normalizer: 'clean-v4' });
    await openPanel(d, 'status');
    await settle();

    const mismatch = panel().querySelector<HTMLElement>('.home-quick .plugin-mismatch')!;
    expect(mismatch).toBeTruthy();
    expect(mismatch.textContent).toContain('9999aaaa0000');
    const dlBtn = mismatch.querySelector<HTMLButtonElement>('button')!;
    dlBtn.click();
    await settle();
    expect(downloads).toContainEqual(['/v1/plugin/nmos-pocketrisu.js', 'nmos-pocketrisu.js']);
    expect(mismatch.textContent).toContain('Saved nmos-pocketrisu.js');

    const engineBadge = panel().querySelector<HTMLElement>('.home-quick .engine-badge')!;
    expect(engineBadge).toBeTruthy();
    expect(engineBadge.textContent).toBe('packet-v22 · clean-v4');

    // Legacy Status card under Settings -> Connection also displays engine badge pill
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="settings"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.groups button[data-group="connection"]')!.click();
    await settle();
    expect(panel().querySelector('.pills .engine-badge')?.textContent).toBe('packet-v22 · clean-v4');
  });

  it('wires fact_add type-filtered entity datalists and past-turn message jump (?turn=N)', async () => {
    const { d, calls } = makeDeps({
      turnMessages: {
        3: [{ host_logical_id: 'm3', turn: 3, position: 3, role: 'char', name: 'Hana', preview: 'Found the watch at pier 3.' }],
        9: [],
      },
    });
    await openPanel(d, 'status');
    await settle();
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="explore"]')!.click();
    await settle();

    panel().querySelector<HTMLButtonElement>('.exp-add')!.click();
    await settle();

    const predSel = panel().querySelector<HTMLSelectElement>('select[aria-label="Predicate"]')!;
    const subjTypeSel = panel().querySelector<HTMLSelectElement>('select[aria-label="Subject type"]')!;
    const subjInput = panel().querySelector<HTMLInputElement>('input[aria-label="Subject"]')!;
    const objInput = panel().querySelector<HTMLInputElement>('input[aria-label="Object (optional)"]')!;
    const hidInput = panel().querySelector<HTMLInputElement>('input[aria-label="Hidden from (comma-separated, optional)"]')!;

    const optionsOf = (input: HTMLInputElement) => {
      const dlId = input.getAttribute('list');
      const dl = dlId ? document.getElementById(dlId) : null;
      return dl ? Array.from(dl.querySelectorAll('option')).map((o) => o.value) : [];
    };

    // Default predicate (has_status, character): subj & hid have characters + aliases
    expect(optionsOf(subjInput)).toEqual(['Hana', 'Harbor Hana', 'Hana-san', 'Kaito']);
    expect(optionsOf(hidInput)).toEqual(['Hana', 'Harbor Hana', 'Hana-san', 'Kaito']);
    expect(optionsOf(objInput)).toEqual([]);

    // Switch to possesses (character|group -> item)
    predSel.value = 'possesses';
    predSel.dispatchEvent(new Event('change'));
    expect(optionsOf(objInput)).toEqual(['Silver Watch']);
    subjTypeSel.value = 'group';
    subjTypeSel.dispatchEvent(new Event('change'));
    expect(optionsOf(subjInput)).toEqual(['Harbor Guild']);

    // Past-turn jump: empty turn warns
    const turnIn = panel().querySelector<HTMLInputElement>('.fact-turn-input')!;
    const turnBtn = panel().querySelector<HTMLButtonElement>('.fact-turn-load')!;
    turnIn.value = '9';
    turnBtn.click();
    await settle();
    expect(panel().querySelector('.fact-turn-row .msg')?.textContent).toContain('No messages found at turn t9');

    // Past-turn jump: valid turn 3 prepends & selects m3, then Save submits item: 'm3'
    turnIn.value = '3';
    turnBtn.click();
    await settle();
    const msgSel = panel().querySelector<HTMLSelectElement>('select[aria-label="Source message"]')!;
    expect(msgSel.value).toBe('m3');
    expect(calls.some(([m, p]) => m === 'GET' && p === `/v1/conversations/${CID}/messages?turn=3`)).toBe(true);

    subjInput.value = 'Harbor Guild';
    objInput.value = 'Silver Watch';
    Array.from(panel().querySelectorAll<HTMLButtonElement>('.card button.primary'))
      .find((b) => b.textContent === 'Save')!.click();
    await settle();
    expect(calls.some(([m, p, b]) => (
      m === 'POST' && p.endsWith('/repairs')
      && (b as { kind?: string; item?: string })?.kind === 'fact_add'
      && (b as { item?: string })?.item === 'm3'
    ))).toBe(true);
  });

  it('enforces the 3-layer zero-cycle ui*.ts DAG, exact 7 public exports of ui.ts, and zero unsafe DOM/dialog sinks', () => {
    const srcDir = resolve(process.cwd(), 'src');
    const uiFiles = readdirSync(srcDir).filter((f) => /^ui.*\.ts$/.test(f)).sort();
    expect(uiFiles).toContain('ui-traces.ts');
    expect(uiFiles).toContain('ui-dom.ts');
    expect(uiFiles).toContain('ui-styles.ts');
    expect(uiFiles).toContain('ui.ts');

    const L0 = new Set(['ui-dom.ts', 'ui-styles.ts']);
    const L2 = new Set(['ui.ts']);
    const importRe = /from\s+['"](\.\/ui[^'"]*)['"]/g;
    const stripComments = (src: string) => src
      .replace(/\/\*[\s\S]*?\*\//g, '')
      .replace(/\/\/[^\n]*/g, '');

    for (const file of uiFiles) {
      const raw = readFileSync(resolve(srcDir, file), 'utf8');
      const code = stripComments(raw);
      const uiImports = Array.from(code.matchAll(importRe), (m) => m[1]!);

      if (L0.has(file)) {
        expect(uiImports, `${file} (L0) must not import any ./ui*`).toEqual([]);
      } else if (!L2.has(file)) {
        for (const target of uiImports) {
          expect(target, `${file} (L1) may only import ./ui-dom among ./ui*`).toBe('./ui-dom');
        }
      } else {
        // L2 (ui.ts) must not self-import
        expect(uiImports).not.toContain('./ui');
      }

      // Security invariant: zero unsafe HTML/dialog sinks anywhere in src/ui*.ts
      expect(code, `${file} contains innerHTML`).not.toMatch(/\.innerHTML\b/);
      expect(code, `${file} contains outerHTML`).not.toMatch(/\.outerHTML\b/);
      expect(code, `${file} contains insertAdjacentHTML`).not.toMatch(/\.insertAdjacentHTML\b/);
      expect(code, `${file} contains document.write`).not.toMatch(/document\.write\b/);
      expect(code, `${file} contains native alert/confirm/prompt`).not.toMatch(/(?:^|[^.\w$])(?:alert|confirm|prompt)\s*\(/);
    }

    // Exact 7 public exports of ui.ts: 4 runtime + 3 type-only
    expect(Object.keys(uiMod).sort()).toEqual(['archiveName', 'openPanel', 'repairIcon', 'repairTone']);
    const uiSrc = readFileSync(resolve(srcDir, 'ui.ts'), 'utf8');
    expect(uiSrc).toMatch(/export\s+type\s*\{\s*HudControl\s*,\s*PanelDeps\s*,\s*Tab\s*\}/);
    expect(uiSrc).toMatch(/export\s*\{\s*archiveName\s*,\s*repairIcon\s*,\s*repairTone\s*\}/);
    expect(uiSrc).toMatch(/export\s+async\s+function\s+openPanel\b/);
  });
});
