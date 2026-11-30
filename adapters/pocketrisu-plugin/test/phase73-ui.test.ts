// @vitest-environment happy-dom
// PHASE-73 W0-4: Plugin UX bug fixes (Escape cancel, H15 copy fallback + Notes section copy,
// restoreLegacyActions factAddButton, mobile footer/top/toast layout, switchSlot other-chat guard,
// and graph.ts mobile vertical scroll escape).

import { afterEach, describe, expect, it, vi } from 'vitest';
import { createChatSwitch } from '../src/chatoff';
import { drawGraph, type Graph } from '../src/graph';
import { copyText } from '../src/notes';
import { openPanel, type PanelDeps } from '../src/ui';

const CID = '0190f3a4-1b2c-7d3e-8f40-123456789abc';
const CID2 = '0190f3a4-1b2c-7d3e-8f40-123456789def';
const settle = async () => { for (let i = 0; i < 8; i += 1) await new Promise((r) => setTimeout(r, 0)); };
const panel = () => document.getElementById('nmos-panel')!;

const EXPLORE_WITH_REPAIR = `<div class="v v-doc v-explore">`
  + `<div class="v-exp-toolbar-slot"></div>`
  + `<div class="v-sec" id="s-facts" data-cat="facts"><h2 class="v-h2">Facts<span class="v-n">1</span></h2>`
  + `<div class="v-exp-list"><div class="v-card v-exp-card" data-cat="facts">`
  + `<div class="v-card-main">Hana lives at North Harbor</div>`
  + `<details class="v-edit" open><summary>Edit</summary><div class="v-edit-body">`
  + `<span class="rp" data-repair="fact_correct:101:value"></span>`
  + `</div></details></div></div></div></div>`;

function makeDeps(opts: { hostChat?: string; currentHubCid?: string; hubCalls?: string[] } = {}) {
  const hostChat = opts.hostChat ?? 'host-chat-1';
  const d: PanelDeps = {
    api: async <T>(method, path) => {
      if (path.startsWith('/v1/views/hub')) opts.hubCalls?.push(path);
      if (path === '/v1/views/style') return { css: '.nmos .v{font-size:16px}' } as T;
      if (path.startsWith('/v1/views/hub')) {
        const useCid = path.includes(CID2) ? CID2 : (opts.currentHubCid ?? CID);
        const name = useCid === CID2 ? 'Other Chat' : 'Harbor';
        return {
          html: `<div class="v v-hub">${name}</div>`,
          conversation: useCid,
          meta: {
            conv: { id: useCid, name, turns: 10 },
            working: { state: 'ok', queued: 0, failed: 0 },
            attention: 0,
            chats: [
              { id: CID, name: 'Harbor', turns: 10 },
              { id: CID2, name: 'Other Chat', turns: 4 },
            ],
          },
        } as T;
      }
      if (path.startsWith('/v1/views/chats')) {
        return {
          html: `<div class="v"><a href="/views/hub?conversation=${CID}">Harbor</a>`
            + `<a href="/views/hub?conversation=${CID2}">Other Chat</a></div>`,
        } as T;
      }
      if (path.startsWith(`/v1/views/c/${CID}/memory`)) return { html: '<div class="v v-doc">Memory</div>' } as T;
      if (path.startsWith(`/v1/views/c/${CID}/explore`)) return { html: EXPLORE_WITH_REPAIR } as T;
      if (path.startsWith(`/v1/views/c/${CID}/working`)) return { html: '<div class="v v-doc">Working</div>' } as T;
      if (path.startsWith(`/v1/conversations/${CID}/coverage`)) {
        return { extraction: { compiled: 5, eligible: 5 }, embeddings: { embedded: 5, eligible: 5 } } as T;
      }
      if (path.startsWith(`/v1/conversations/${CID2}/coverage`)) {
        return { extraction: { compiled: 2, eligible: 2 }, embeddings: { embedded: 2, eligible: 2 } } as T;
      }
      if (path.endsWith('/entities')) return [{ id: 'e1', type: 'character', name: 'Hana', names: ['Hana'], mentions: 3 }] as T;
      if (path.endsWith('/memory-mode')) return { strict: false, narrator: null, characters: [] } as T;
      if (path.endsWith('/replies-only')) return { on: false } as T;
      if (path.endsWith('/carry')) return { in_force: null, removed: [] } as T;
      if (path.endsWith('/notes/prompt')) return { prompt: '' } as T;
      if (path.endsWith('/notes') && method === 'POST') {
        return {
          sections: [
            { kind: 'standing', label: 'Standing', text: 'Hana <-> Mina: allies', made: 'rules' },
          ],
          text: '## Standing\nHana <-> Mina: allies',
        } as T;
      }
      if (path.includes('/messages')) {
        return [{ host_logical_id: 'm1', turn: 1, position: 0, role: 'user', name: 'User', preview: 'Hello' }] as T;
      }
      if (path === '/v1/conversations' || path.startsWith('/v1/conversations?')) {
        return [
          { id: CID, host_chat_ref: hostChat, host_character_name: 'Hana', title: 'Harbor', message_count: 10 },
          { id: CID2, host_chat_ref: 'other-chat-2', host_character_name: 'Mina', title: 'Other Chat', message_count: 4 },
        ] as T;
      }
      if (path === '/v1/config') {
        return {
          llm: { url: '', model: '', api_key_set: false, json_mode: true, extra_body: null, no_temperature: false },
          embeddings: { url: '', model: '', api_key_set: false },
          rerank: { url: '', model: '', api_key_set: false, timeout_ms: 400 },
          recall: { top_k: 6, threshold: 0.3, facts_limit: 20, events_limit: 6, threads_limit: 6, packet_policy: 'packet-v21', rest_after: 2, pin_at_mentions: true },
          extraction: { backfill: 10, target_chars: 6000, on_output: false },
          canon: { facts: false },
          parsers: { rules: [], version: 'v0' },
          presets: [],
        } as T;
      }
      if (path.includes('/status/candidates') || path === '/v1/worker/status') throw new Error('404');
      return {} as T;
    },
    status: async () => ({
      enabled: true, sidecarUrl: 'http://127.0.0.1:8790', language: 'en',
      connected: true, version: '0.7.0', features: { views: true, map: true, map_graph: false }, last: null,
    }),
    getArg: async (k) => (k === 'language' ? 'en' : ''),
    setArg: async () => {},
    show: async () => {},
    hide: async () => {},
    hud: { enable: async () => 'unsupported', disable: async () => {}, problem: () => null, background: () => {} },
    chat: createChatSwitch({ getArg: async () => '', setArg: async () => {}, currentChatId: async () => hostChat }),
    download: async () => 0,
  };
  return d;
}

afterEach(() => {
  document.body.replaceChildren();
  document.head.replaceChildren();
  vi.restoreAllMocks();
});

describe('PHASE-73 W0-4 plugin UX fixes', () => {
  it('Escape cancels an open .rpform or factAddCard without closing the panel', async () => {
    const hide = vi.fn(async () => {});
    const deps = makeDeps();
    deps.hide = hide;
    await openPanel(deps, 'status');
    await settle();

    // Open Memory -> Explorer
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="explore"]')!.click();
    await settle();

    // 1) Open an inline repair form (.rpform), press Escape -> form removed, panel stays open
    const rpBtn = panel().querySelector<HTMLButtonElement>('button.rp-btn')!;
    expect(rpBtn).toBeTruthy();
    rpBtn.click();
    await settle();
    expect(panel().querySelector('.rpform')).toBeTruthy();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await settle();
    expect(panel().querySelector('.rpform')).toBeNull();
    expect(hide).not.toHaveBeenCalled();

    // 2) Open factAddCard (+ Add fact), press Escape -> card closes, panel stays open
    const addBtn = Array.from(panel().querySelectorAll<HTMLButtonElement>('button'))
      .find((b) => b.textContent?.includes('Add fact') || b.className.includes('fact-add'))!;
    expect(addBtn).toBeTruthy();
    addBtn.click();
    await settle();
    const factForm = Array.from(panel().querySelectorAll<HTMLElement>('.card'))
      .find((c) => c.style.display !== 'none' && c.querySelector('select[aria-label]'));
    expect(factForm).toBeTruthy();
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    await settle();
    expect(factForm!.style.display).toBe('none');
    expect(hide).not.toHaveBeenCalled();
  });

  it('copyText falls back to document.execCommand("copy") when clipboard API rejects (H15)', async () => {
    const box = document.createElement('textarea');
    box.value = 'copied via execCommand';
    document.body.appendChild(box);
    const origExec = (document as unknown as { execCommand?: (cmd: string) => boolean }).execCommand;
    const execSpy = vi.fn(() => true);
    (document as unknown as { execCommand: (cmd: string) => boolean }).execCommand = execSpy;
    try {
      const ok = await copyText(box, { writeText: vi.fn(async () => { throw new Error('blocked in iframe'); }) });
      expect(ok).toBe(true);
      expect(execSpy).toHaveBeenCalledWith('copy');
    } finally {
      (document as unknown as { execCommand?: (cmd: string) => boolean }).execCommand = origExec;
    }
  });

  it('restoreLegacyActions keeps factAddButton mounted after visiting Settings -> This Chat', async () => {
    await openPanel(makeDeps());
    await settle();

    // Visit Settings -> This Chat, then return to Memory -> Explorer
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="settings"]')!.click();
    await settle();
    const chatSub = panel().querySelector<HTMLButtonElement>('button.group[data-group="chat"]')!;
    chatSub.click();
    await settle();

    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="memory"]')!.click();
    await settle();
    panel().querySelector<HTMLButtonElement>('.mem-subtabs button[data-memsub="explore"]')!.click();
    await settle();

    const addBtn = Array.from(panel().querySelectorAll<HTMLButtonElement>('button'))
      .find((b) => b.textContent?.includes('Add fact') || b.className.includes('fact-add'));
    expect(addBtn, 'factAddButton must survive Settings -> This Chat -> Memory roundtrip').toBeTruthy();
  });

  it('mobile CSS keeps .bar, .has-bar .nmos-top-btn, and .nmos-toast clear of .nmos-bottomnav and toggles has-bar', async () => {
    await openPanel(makeDeps());
    await settle();

    const css = Array.from(document.head.querySelectorAll('style')).map((s) => s.textContent ?? '').join('\n');
    expect(css).toContain('.nmos.shell-on .bar');
    expect(css).toContain('.nmos.shell-on.has-bar .nmos-top-btn');
    expect(css).toContain('.nmos.shell-on .nmos-toast');

    // Home/Memory should not have has-bar; Settings should toggle has-bar on.
    expect(panel().classList.contains('has-bar')).toBe(false);
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="settings"]')!.click();
    await settle();
    expect(panel().classList.contains('has-bar')).toBe(true);
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="home"]')!.click();
    await settle();
    expect(panel().classList.contains('has-bar')).toBe(false);
  });

  it('hides switchSlot in Settings -> This Chat when viewing a non-host conversation', async () => {
    // Open panel on host chat (CID), then switch to CID2 via top chat picker so hostChatConversation !== actionConversation
    await openPanel(makeDeps(), 'status');
    await settle();

    const picker = panel().querySelector<HTMLButtonElement>('.chat-btn')!;
    expect(picker).toBeTruthy();
    picker.click();
    await settle();
    const opt2 = Array.from(panel().querySelectorAll<HTMLButtonElement>('.chat-opt'))
      .find((b) => b.textContent?.includes('Other Chat'));
    expect(opt2).toBeTruthy();
    opt2!.click();
    await settle();

    // Open Settings -> This Chat while viewing CID2 (different from host chat CID)
    panel().querySelector<HTMLButtonElement>('.nmos-nav button[data-nav="settings"]')!.click();
    await settle();
    const chatSub = panel().querySelector<HTMLButtonElement>('button.group[data-group="chat"]')!;
    chatSub.click();
    await settle();

    // The per-chat off switch applies to the active host chat only; the other-chat banner renders instead!
    const sw = panel().querySelector('.chat-switch');
    expect(sw, 'switchSlot must not render for a non-host conversation').toBeNull();
  });

  it('graph.ts lets single-finger touch scroll vertically without panning, while mouse drag still pans', () => {
    const host = document.createElement('div');
    document.body.appendChild(host);
    const g: Graph = {
      nodes: [
        { id: 'n1', name: 'Hana', kind: 'character', lead: true, entity: CID, x: 100, y: 100 },
        { id: 'n2', name: 'Mina', kind: 'character', lead: false, entity: CID2, x: 260, y: 160 },
      ],
      edges: [{ a: 'n1', b: 'n2', kind: 'tie', mark: 'story' }],
      suspects: [],
      focus: null,
      everyone: false,
      capped: false,
      words: { legend: '', fit: 'Fit', all: 'All', fewer: 'Fewer', tap: 'Tap', ties: 'ties', left: 'left' },
    };
    drawGraph(host, g, vi.fn(), vi.fn());
    const svg = host.querySelector('svg')!;
    expect(svg).toBeTruthy();
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 300, right: 400, bottom: 300, x: 0, y: 0, toJSON: () => ({}) });
    const vbBefore = svg.getAttribute('viewBox');

    const mkPtr = (type: string, opts: { pointerId: number; pointerType: string; clientX: number; clientY: number }) => {
      const ev = new Event(type, { bubbles: true, cancelable: true }) as PointerEvent;
      Object.defineProperties(ev, {
        pointerId: { value: opts.pointerId },
        pointerType: { value: opts.pointerType },
        clientX: { value: opts.clientX },
        clientY: { value: opts.clientY },
        button: { value: 0 },
      });
      return ev;
    };

    const setCapture = vi.fn();
    (svg as unknown as { setPointerCapture: (id: number) => void }).setPointerCapture = setCapture;

    // 1) Single-finger touch drag -> must NOT capture pointer and must NOT pan viewBox
    svg.dispatchEvent(mkPtr('pointerdown', { pointerId: 1, pointerType: 'touch', clientX: 100, clientY: 100 }));
    svg.dispatchEvent(mkPtr('pointermove', { pointerId: 1, pointerType: 'touch', clientX: 100, clientY: 180 }));
    svg.dispatchEvent(mkPtr('pointerup', { pointerId: 1, pointerType: 'touch', clientX: 100, clientY: 180 }));
    expect(setCapture).not.toHaveBeenCalled();
    expect(svg.getAttribute('viewBox')).toBe(vbBefore);

    // 2) Mouse drag -> DOES pan viewBox
    svg.dispatchEvent(mkPtr('pointerdown', { pointerId: 2, pointerType: 'mouse', clientX: 100, clientY: 100 }));
    svg.dispatchEvent(mkPtr('pointermove', { pointerId: 2, pointerType: 'mouse', clientX: 160, clientY: 140 }));
    svg.dispatchEvent(mkPtr('pointerup', { pointerId: 2, pointerType: 'mouse', clientX: 160, clientY: 140 }));
    expect(svg.getAttribute('viewBox')).not.toBe(vbBefore);
  });
});
