// Phase 75 (`W1-2` Perf + `W2-1` Plugin): parallel IPC, K36 canon prefilter & snapshot cache,
// iOS low-memory manifest fingerprint cache, capability-gated Suffix-Delta sync, K59 `memory_rev`,
// and `onOutput`/`outputSync` cleanup.

import { afterEach, describe, expect, it, vi } from 'vitest';
import * as canonMod from '../src/canon';
import { canonTexts, heldKeys, heldKeysPrepared, prepareHeldCanon, type CanonText, type HostCard,
  type HostLoreEntry } from '../src/canon';
import { normalizeText } from '../src/canonical';
import { createAdapter, REVALIDATE_AFTER_MS, type HostPort, type HttpResult, type Settings } from '../src/core';
import { createRisuHud, risuChatSwitch, risuHost } from '../src/host';
import { createManifestBuilder, MAX_CACHED_ENTRIES } from '../src/manifest';
import { isTextPart } from '../src/placement';
import { hasPacket } from '../src/prompt';
import type { HostChat, HostMessage, PromptMessage } from '../src/types';

const PACKET_A = '<NarrativeMemory version="0" source="nmos">\n  <Excerpt turn="0" speaker="user">lantern alpha</Excerpt>\n</NarrativeMemory>';
const PACKET_B = '<NarrativeMemory version="0" source="nmos">\n  <Excerpt turn="0" speaker="user">lantern beta</Excerpt>\n</NarrativeMemory>';

const settle = async (ticks = 15) => {
  for (let i = 0; i < ticks; i++) await new Promise((r) => setTimeout(r, 0));
};

afterEach(() => {
  delete (globalThis as { risuai?: unknown }).risuai;
  vi.restoreAllMocks();
});

// ---------------------------------------------------------------------------
// Part 1: host.ts — Parallelize Safe Serial IPC Calls
// ---------------------------------------------------------------------------
describe('Part 1: host.ts parallelized IPC', () => {
  it('risuHost.settings() dispatches all 11 getArgument calls concurrently and never caches across calls', async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const seenKeys: string[] = [];
    const resolvers: (() => void)[] = [];
    let urlValue = 'http://127.0.0.1:8790';

    (globalThis as { risuai?: unknown }).risuai = {
      getArgument: (key: string) => new Promise<string | number | undefined>((resolve) => {
        seenKeys.push(key);
        inFlight++;
        if (inFlight > maxInFlight) maxInFlight = inFlight;
        resolvers.push(() => {
          inFlight--;
          const values: Record<string, string | number> = {
            inject_position: 'end',
            inject_role: 'user',
            sidecar_url: urlValue,
            route: 'auto',
            auth_token: 'tok-1',
            disabled: 0,
            reserved_memory_tokens: 2048,
            deadline_ms: 4500,
            language: 'en',
            disabled_chats: 'c-off',
            trim_old_turns: 1,
            keep_recent_turns: 24,
          };
          resolve(values[key]);
        });
      }),
    };

    const pending = risuHost.settings();
    // All 12 IPC calls must already be in flight before a single one resolves.
    expect(maxInFlight).toBe(12);
    expect(seenKeys).toHaveLength(12);
    while (resolvers.length) resolvers.shift()!();
    const s1 = await pending;
    expect(s1).toMatchObject({
      sidecarUrl: 'http://127.0.0.1:8790',
      route: 'direct',
      authToken: 'tok-1',
      enabled: true,
      reservedMemoryTokens: 2048,
      deadlineMs: 4500,
      injectPosition: 'end',
      injectRole: 'user',
      language: 'en',
      offChats: ['c-off'],
      trimOldTurns: true,
      keepRecentTurns: 24,
    });

    // Second call must NOT be cached: updated URL/route is picked up fresh.
    urlValue = 'http://192.168.1.5:8790';
    const pending2 = risuHost.settings();
    expect(resolvers).toHaveLength(12);
    while (resolvers.length) resolvers.shift()!();
    const s2 = await pending2;
    expect(s2.sidecarUrl).toBe('http://192.168.1.5:8790');
    expect(s2.route).toBe('server');
  });

  it('risuHost.currentChat() parallelizes character & chat index reads before getChatFromIndex', async () => {
    let inFlight = 0;
    let maxInFlight = 0;
    const resolvers: (() => void)[] = [];
    const getChat = vi.fn(async (ci: number, ch: number) => ({ id: `chat-${ci}-${ch}`, message: [] }));

    (globalThis as { risuai?: unknown }).risuai = {
      getCurrentCharacterIndex: () => new Promise<number>((resolve) => {
        inFlight++;
        maxInFlight = Math.max(maxInFlight, inFlight);
        resolvers.push(() => { inFlight--; resolve(3); });
      }),
      getCurrentChatIndex: () => new Promise<number>((resolve) => {
        inFlight++;
        maxInFlight = Math.max(maxInFlight, inFlight);
        resolvers.push(() => { inFlight--; resolve(7); });
      }),
      getChatFromIndex: getChat,
    };

    const pending = risuHost.currentChat();
    expect(maxInFlight).toBe(2);
    expect(getChat).not.toHaveBeenCalled();
    while (resolvers.length) resolvers.shift()!();
    const chat = await pending;
    expect(getChat).toHaveBeenCalledWith(3, 7);
    expect(chat?.id).toBe('chat-3-7');
  });

  it('createRisuHud position() parallelizes index reads while risuChatSwitch.currentChatId() stays serial', async () => {
    // 1) risuChatSwitch short-circuits on characterIndex < 0 (never calls getCurrentChatIndex)
    const getChatIndex = vi.fn(async () => 0);
    (globalThis as { risuai?: unknown }).risuai = {
      getCurrentCharacterIndex: async () => -1,
      getCurrentChatIndex: getChatIndex,
      getArgument: async () => '',
    };
    expect(await risuChatSwitch.current()).toEqual({ id: null, off: false });
    expect(getChatIndex).not.toHaveBeenCalled();

    // 2) createRisuHud position() calls both indices concurrently
    let inFlight = 0;
    let maxInFlight = 0;
    const releaseIndices: (() => void)[] = [];
    const mkEl = () => ({
      remove: async () => {},
      appendChild: async () => {},
      addClass: async () => {},
      setStyleAttribute: async () => {},
      setStyle: async () => {},
      setTextContent: async () => {},
      setInnerHTML: async () => {},
      getBoundingClientRect: async () => ({ left: 0, top: 0, right: 10, bottom: 10 }),
      addEventListener: async () => 'l1',
      removeEventListener: async () => {},
    });
    (globalThis as { risuai?: unknown }).risuai = {
      getArgument: async (k: string) => (k === 'hud' ? 1 : 'en'),
      getRootDocument: async () => ({
        querySelector: async () => mkEl(),
        createElement: async () => mkEl(),
      }),
      getCurrentCharacterIndex: () => new Promise<number>((resolve) => {
        inFlight++;
        maxInFlight = Math.max(maxInFlight, inFlight);
        releaseIndices.push(() => { inFlight--; resolve(1); });
      }),
      getCurrentChatIndex: () => new Promise<number>((resolve) => {
        inFlight++;
        maxInFlight = Math.max(maxInFlight, inFlight);
        releaseIndices.push(() => { inFlight--; resolve(2); });
      }),
    };
    const hud = createRisuHud({ coverage: async () => ({}), openPanel: () => {} });
    hud.event({ type: 'request-end', outcome: 'injected', chars: 50, conversationId: 'conv-hud' });
    await vi.waitFor(() => expect(releaseIndices.length).toBe(2));
    expect(maxInFlight).toBe(2);
    while (releaseIndices.length) releaseIndices.shift()!();
    hud.dispose();
  });
});

// ---------------------------------------------------------------------------
// Part 2: canon.ts & core.ts — K36 Lorebook Prefilter & Snapshot Cache
// ---------------------------------------------------------------------------
describe('Part 2: canon.ts O(1) scope index, Bloom prefilter parity & core.ts canon snapshot cache', () => {
  /** Naive reference implementation of `heldKeys` matching pre-Phase-75 semantics. */
  function naiveHeldKeys(canon: CanonText[], prompt: PromptMessage[]): string[] {
    const textOf = (content: unknown): string => (typeof content === 'string' ? content
      : Array.isArray(content) ? content.filter(isTextPart).map((part) => part.text).join('\n') : '');
    const all = normalizeText(prompt.map((m) => textOf(m?.content)).join('\n'));
    const character = canon.find((c) => c.key === 'card:name')?.text.trim();
    const persona = canon.find((c) => c.key === 'persona')?.metadata.name;
    const user = typeof persona === 'string' && persona.trim() ? persona.trim() : undefined;
    const named = (value: string) =>
      value.replace(/\{\{\s*(char|bot|user)\s*\}\}/gi, (m, which: string) => (which.toLowerCase() === 'user' ? user : character) ?? m);
    return canon.filter((c) => {
      if (c.key === 'card:name') return false;
      const whole = normalizeText(named(c.text)).trim();
      if (all.includes(whole)) return true;
      const lines = whole.split('\n').map((l) => l.trim()).filter((l) => l.length >= 12 && !l.includes('{{'));
      return lines.length >= 2 && lines.filter((l) => all.includes(l)).length >= 0.8 * lines.length;
    }).map((c) => c.key);
  }

  it('canonTexts() O(1) scope index matches exact same(a, b) semantics across 200+ entries', () => {
    const localRef: HostLoreEntry = { id: 'loc-ref', key: 'a', comment: 'c', content: 'local by ref' };
    const localById: HostLoreEntry = { id: 'loc-id', key: 'x', comment: 'y', content: 'old content' };
    const localByTriple: HostLoreEntry = { key: 'triple-k', comment: 'triple-c', content: 'triple content' };
    const localBlankId: HostLoreEntry = { id: '', key: 'blank-1', comment: 'b1', content: 'blank id one' };
    const globalEntries: HostLoreEntry[] = Array.from({ length: 120 }, (_, i) => ({
      id: `g-${i}`, key: `gk${i}`, comment: `gc${i}`, content: `Global lorebook content entry #${i}`,
    }));
    const lore: HostLoreEntry[] = [
      localRef,
      { id: 'loc-id', key: 'different', comment: 'different', content: 'matched by id' },
      { id: 'other-id', key: 'triple-k', comment: 'triple-c', content: 'triple content' }, // matches local by triple despite different id
      { id: '', key: 'blank-2', comment: 'b2', content: 'blank id two' }, // empty id must NOT match localBlankId
      ...globalEntries.map((g) => ({ ...g })),
      ...Array.from({ length: 100 }, (_, i) => ({
        id: `m-${i}`, key: `mk${i}`, comment: `mc${i}`, content: `Module lore entry #${i}`,
      })),
    ];
    const card: HostCard = { name: 'Hana', globalLore: globalEntries };
    const chat: HostChat = { id: 'c1', message: [], localLore: [localRef, localById, localByTriple, localBlankId] };
    const out = canonTexts(card, chat, lore, null);
    const byKey = new Map(out.map((t) => [t.key, t.metadata.scope]));

    expect(byKey.get('lore:loc-ref')).toBe('chat');
    expect(byKey.get('lore:loc-id')).toBe('chat');
    expect(byKey.get('lore:other-id')).toBe('chat');
    // Blank id with distinct key/comment/content must NOT inherit 'chat' scope -> falls through to 'module'
    const blankTwo = out.find((t) => t.text === 'blank id two');
    expect(blankTwo?.metadata.scope).toBe('module');
    expect(byKey.get('lore:g-0')).toBe('character');
    expect(byKey.get('lore:g-119')).toBe('character');
    expect(byKey.get('lore:m-0')).toBe('module');
    expect(byKey.get('lore:m-99')).toBe('module');
  });

  it('heldKeys() and heldKeysPrepared() are 100% bit-for-bit identical to naive heldKeys across 220 diverse entries', () => {
    const entries: CanonText[] = [
      { key: 'card:name', text: '하나', metadata: { field: 'name' } },
      { key: 'persona', text: '타쿠미는 항구 신문의 기자다.', metadata: { name: '타쿠미' } },
      // Short entries of lengths 1..5 (tests Bloom <3 bypass and len=3/4/5 trigram probe bounds!)
      { key: 'lore:len1', text: 'A', metadata: {} },
      { key: 'lore:len2', text: 'AB', metadata: {} },
      { key: 'lore:len3', text: 'XYZ', metadata: {} },
      { key: 'lore:len4', text: 'WXYZ', metadata: {} },
      { key: 'lore:len5', text: 'VWXYZ', metadata: {} },
      { key: 'lore:len3-miss', text: 'QQQ', metadata: {} },
      { key: 'lore:len4-miss', text: 'QQQQ', metadata: {} },
      // Macro expansion
      { key: 'lore:macro', text: '{{char}}는 {{user}}와 함께 등대 계단을 올랐다.', metadata: {} },
      // Multi-line 4/5 = 0.8 (exact threshold hit!)
      {
        key: 'lore:lines-4of5',
        text: [
          '첫 번째 문장은 항구의 오래된 종탑에 관한 기록이다.',
          '두 번째 문장은 새벽 안개 속에서 울리는 기적 소리다.',
          '세 번째 문장은 등대지기가 남긴 낡은 일지의 내용이다.',
          '네 번째 문장은 바다 너머 등불이 꺼지지 않는 이유다.',
          '다섯 번째 문장은 프롬프트에 없는 빠진 줄이다.',
        ].join('\n'),
        metadata: {},
      },
      // Multi-line 3/5 = 0.6 (below threshold -> miss!)
      {
        key: 'lore:lines-3of5',
        text: [
          '라인 하나는 프롬프트 본문 안에 정확히 들어있다.',
          '라인 둘도 프롬프트 본문 안에 정확히 들어있다.',
          '라인 셋도 프롬프트 본문 안에 정확히 들어있다.',
          '라인 넷은 프롬프트에 전혀 존재하지 않는 문장이다.',
          '라인 다섯도 프롬프트에 전혀 존재하지 않는 문장이다.',
        ].join('\n'),
        metadata: {},
      },
      // Embedded substring inside a longer line (misses promptLines Set, MUST hit via Bloom + includes!)
      {
        key: 'lore:embedded',
        text: [
          '임베드 첫 줄은 앞뒤에 다른 텍스트가 붙어서 들어간다.',
          '임베드 둘째 줄도 앞뒤에 괄호와 접두사가 붙어 들어간다.',
          '{{random::A::B}} 매크로 줄은 무시된다.',
        ].join('\n'),
        metadata: {},
      },
      // Surrogate pairs / emoji
      { key: 'lore:emoji', text: '🏮 등대지기 하나와 ⚓ 항구의 비밀 약속', metadata: {} },
    ];
    // Add 210 more lorebook entries (some active, most inactive)
    for (let i = 0; i < 210; i++) {
      entries.push({
        key: `lore:bulk-${i}`,
        text: i % 15 === 0
          ? `활성화된 로어북 항목 번호 ${i}: 항구 창고 열쇠의 위치와 기록.\n두 번째 줄 항목 번호 ${i}: 자정이 되면 종이 세 번 울린다.`
          : `비활성 로어북 항목 번호 ${i}: 이 텍스트는 프롬프트 어디에도 등장하지 않는다 #${i * 7}.`,
        metadata: {},
      });
    }

    const activeBulkText = entries
      .filter((e) => e.key.startsWith('lore:bulk-') && Number(e.key.slice(10)) % 15 === 0)
      .map((e) => e.text)
      .join('\n');

    const prompt: PromptMessage[] = [
      {
        role: 'system',
        content: [
          '타쿠미는 항구 신문의 기자다.',
          'Prefix: A AB XYZ WXYZ VWXYZ',
          '하나는 타쿠미와 함께 등대 계단을 올랐다.',
          '첫 번째 문장은 항구의 오래된 종탑에 관한 기록이다.',
          '두 번째 문장은 새벽 안개 속에서 울리는 기적 소리다.',
          '세 번째 문장은 등대지기가 남긴 낡은 일지의 내용이다.',
          '네 번째 문장은 바다 너머 등불이 꺼지지 않는 이유다.',
          '라인 하나는 프롬프트 본문 안에 정확히 들어있다.',
          '라인 둘도 프롬프트 본문 안에 정확히 들어있다.',
          '라인 셋도 프롬프트 본문 안에 정확히 들어있다.',
          '<<접두사>> 임베드 첫 줄은 앞뒤에 다른 텍스트가 붙어서 들어간다. <<접미사>>',
          '[설명] 임베드 둘째 줄도 앞뒤에 괄호와 접두사가 붙어 들어간다. [끝]',
          '🏮 등대지기 하나와 ⚓ 항구의 비밀 약속',
        ].join('\n'),
      },
      {
        role: 'user',
        content: [{ type: 'text', text: activeBulkText }],
      },
    ];

    const expected = naiveHeldKeys(entries, prompt);
    const actual = heldKeys(entries, prompt);
    const preparedActual = heldKeysPrepared(prepareHeldCanon(entries), prompt, entries.length);

    expect(actual).toEqual(expected);
    expect(preparedActual).toEqual(expected);
    expect(actual).toContain('lore:embedded');
    expect(actual).toContain('lore:lines-4of5');
    expect(actual).not.toContain('lore:lines-3of5');
    expect(actual).toContain('lore:len1');
    expect(actual).toContain('lore:len3');
    expect(actual).toContain('lore:len4');
    expect(actual).toContain('lore:len5');
    expect(actual).not.toContain('lore:len3-miss');
    expect(actual).toContain('lore:emoji');

    // Empty / tiny prompt (< 3 chars) parity check too
    expect(heldKeys(entries, [{ role: 'user', content: 'AB' }])).toEqual(naiveHeldKeys(entries, [{ role: 'user', content: 'AB' }]));
    expect(heldKeys(entries, [{ role: 'user', content: '' }])).toEqual(naiveHeldKeys(entries, [{ role: 'user', content: '' }]));
  });

  it('observeCanon caches exact snapshots across unchanged turns and invalidates on every tracked field', async () => {
    let currentCard: HostCard = {
      name: '하나', desc: '하나는 항구 마을 등대지기의 딸이다.', personality: '밝다.', scenario: '항구',
      firstMessage: '첫 인사', alternateGreetings: ['둘째 인사'],
    };
    let currentLore: HostLoreEntry[] = Array.from({ length: 20 }, (_, i) => ({
      id: `l-${i}`, key: `k${i}`, secondkey: '', comment: `c${i}`, content: `로어북 항목 내용 ${i}`, mode: 'normal', alwaysActive: false,
    }));
    let currentChat: HostChat = {
      id: 'chat-canon', note: '원본 노트', fmIndex: -1,
      localLore: [{ id: 'loc-1', key: 'lk', secondkey: '', comment: 'lc', content: '로컬 로어 내용', mode: 'normal', alwaysActive: false }],
      message: [{ role: 'user', chatId: 'u0', data: '등대는 어디 있어?' }],
    };
    let currentPersonas = { personas: [{ id: 'p1', name: '타쿠미', personaPrompt: '기자다.' }], selected: 0 };

    const canonTextsSpy = vi.spyOn(canonMod, 'canonTexts');
    const canonHashSpy = vi.spyOn(canonMod, 'canonHash');
    const canonManifestIdSpy = vi.spyOn(canonMod, 'canonManifestId');

    const promptOf = (extra: string): PromptMessage[] => [
      { role: 'system', content: `${currentCard.desc}\n${extra}` },
      { role: 'user', content: '등대는 어디 있어?' },
    ];

    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 2000, injectPosition: 'before_last_user', route: 'direct', language: 'ko',
      }),
      currentChat: async () => structuredClone(currentChat),
      card: async () => currentCard,
      lorebook: async () => structuredClone(currentLore),
      personas: async () => structuredClone(currentPersonas),
      request: async (_m, url) => {
        if (url.endsWith('/v1/sync/reconcile')) {
          return { status: 200, json: { conversation_id: 'conv-c', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1' } };
        }
        if (url.endsWith('/v1/sync/canon')) return { status: 200, json: { needed: [] } };
        return { status: 200, json: { freshness: 'fresh', packet: { text: '' } } };
      },
      warn: () => {}, debug: () => {}, now: () => performance.now(),
    };

    const adapter = createAdapter(host);
    adapter.warmPersonas();
    await settle();

    // Turn 1: card starts loading in background
    await adapter.beforeRequest(promptOf('t1'), 'model');
    await settle();
    // Turn 2: card is loaded -> builds full canon snapshot and populates cache
    await adapter.beforeRequest(promptOf('t2'), 'model');
    await settle();
    const textsAfterT2 = canonTextsSpy.mock.calls.length;
    const hashAfterT2 = canonHashSpy.mock.calls.length;
    const manifestAfterT2 = canonManifestIdSpy.mock.calls.length;

    // Turn 3 (exact same canon inputs, different prompt): MUST hit canon cache (0 canonTexts/canonHash/canonManifestId calls!)
    await adapter.beforeRequest(promptOf('t3'), 'model');
    expect(canonTextsSpy.mock.calls.length).toBe(textsAfterT2);
    expect(canonHashSpy.mock.calls.length).toBe(hashAfterT2);
    expect(canonManifestIdSpy.mock.calls.length).toBe(manifestAfterT2);

    // Partial miss: edit 1 lore entry content -> only 1 new canonHash call, 19 unchanged entries reused!
    currentLore = currentLore.map((e, i) => (i === 5 ? { ...e, content: '수정된 로어북 항목 내용 5' } : e));
    await adapter.beforeRequest(promptOf('t4'), 'model');
    expect(canonTextsSpy.mock.calls.length).toBe(textsAfterT2 + 1);
    expect(canonHashSpy.mock.calls.length).toBe(hashAfterT2 + 1);
    expect(canonManifestIdSpy.mock.calls.length).toBe(manifestAfterT2 + 1);

    // Every single tracked field invalidates cache
    const mutations: [string, () => void][] = [
      ['chat.note', () => { currentChat = { ...currentChat, note: '바뀐 노트' }; }],
      ['chat.fmIndex', () => { currentChat = { ...currentChat, fmIndex: 0 }; }],
      ['lore.alwaysActive', () => { currentLore = currentLore.map((e, i) => (i === 0 ? { ...e, alwaysActive: true } : e)); }],
      ['lore.secondkey', () => { currentLore = currentLore.map((e, i) => (i === 0 ? { ...e, secondkey: 'sec' } : e)); }],
      ['lore.mode', () => { currentLore = currentLore.map((e, i) => (i === 0 ? { ...e, mode: 'constant' } : e)); }],
      ['localLore.comment', () => { currentChat = { ...currentChat, localLore: [{ ...currentChat.localLore![0]!, comment: 'lc2' }] }; }],
    ];
    let prevManifests = canonManifestIdSpy.mock.calls.length;
    for (const [label, mutate] of mutations) {
      mutate();
      await adapter.beforeRequest(promptOf(`mut-${label}`), 'model');
      expect(canonManifestIdSpy.mock.calls.length, label).toBe(prevManifests + 1);
      prevManifests++;
    }
    adapter.dispose();
  });

  it('prepare() overlaps host.lorebook() safely after offChats/hasPacket/turn guards and ignores late rejections', async () => {
    const order: string[] = [];
    let releaseLore!: () => void;
    const loreGate = new Promise<HostLoreEntry[]>((r) => { releaseLore = () => r([]); });
    const chat: HostChat = { id: 'chat-ov', message: [{ role: 'user', chatId: 'u0', data: 'Where is the key?' }] };
    const prompt: PromptMessage[] = [{ role: 'system', content: 'sys' }, { role: 'user', content: 'Where is the key?' }];

    const lorebook = vi.fn(() => {
      order.push('lorebook-start');
      return loreGate;
    });
    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 2000, injectPosition: 'before_last_user', route: 'direct', language: 'ko',
      }),
      currentChat: async () => chat,
      lorebook,
      request: async (_m, url) => {
        order.push(`http:${url.replace('http://sidecar', '')}`);
        if (url.endsWith('/v1/sync/reconcile')) {
          return { status: 200, json: { conversation_id: 'c1', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1' } };
        }
        return { status: 200, json: { freshness: 'fresh', packet: { text: PACKET_A } } };
      },
      warn: () => {}, debug: () => {}, now: () => performance.now(),
    };

    const adapter = createAdapter(host);
    // 1) turn < 0 -> NEVER calls lorebook
    await adapter.beforeRequest([{ role: 'user', content: 'unrelated message' }], 'model');
    expect(lorebook).not.toHaveBeenCalled();

    // 2) valid turn -> lorebook starts immediately (overlapped with manifest/key hashing), before HTTP sync
    const pending = adapter.beforeRequest(structuredClone(prompt), 'model');
    await vi.waitFor(() => expect(order).toEqual(['lorebook-start']));
    releaseLore();
    const out = await pending;
    expect(hasPacket(out)).toBe(true);
    expect(order[0]).toBe('lorebook-start');

    // 3) Late lorebook rejection does NOT trigger unhandledRejection
    const unhandled = vi.fn();
    process.on('unhandledRejection', unhandled);
    host.lorebook = () => Promise.reject(new Error('late lorebook error'));
    await adapter.beforeRequest(structuredClone(prompt), 'model');
    await settle();
    process.off('unhandledRejection', unhandled);
    expect(unhandled).not.toHaveBeenCalled();
  });
});

// ---------------------------------------------------------------------------
// Part 3: manifest.ts — iOS Low-Memory Bounded Fingerprint Cache
// ---------------------------------------------------------------------------
describe('Part 3: manifest.ts low-memory 128-bit fingerprint cache', () => {
  it('detects 1-char edits anywhere in huge messages, keeps hashes exact, and exports MAX_CACHED_ENTRIES = 30_000', async () => {
    expect(MAX_CACHED_ENTRIES).toBe(30_000);
    const build = createManifestBuilder();
    const pad = 'x'.repeat(20_000);
    const chat: HostChat = {
      id: 'giant',
      message: Array.from({ length: 50 }, (_, i) => ({
        role: i % 2 === 0 ? 'user' : 'char',
        chatId: `m-${i}`,
        data: `${i}:${pad}:end`,
      })),
    };

    const cold = await build(structuredClone(chat), null);
    expect(cold.hashed).toBe(50);
    const warm = await build(structuredClone(chat), null);
    expect(warm.hashed).toBe(0);

    // 1-char edit at start, middle, and end of a 20,000-char string
    for (const [label, mut] of [
      ['start', (s: string) => `Y${s.slice(1)}`],
      ['middle', (s: string) => `${s.slice(0, 10_000)}Z${s.slice(10_001)}`],
      ['end', (s: string) => `${s.slice(0, -1)}!`],
    ] as const) {
      const prevHash = (await build(structuredClone(chat), null)).request.messages[25]!.revision_hash;
      chat.message[25]!.data = mut(chat.message[25]!.data);
      const next = await build(structuredClone(chat), null);
      expect(next.hashed, label).toBe(1);
      expect(next.request.messages[25]!.revision_hash, label).not.toBe(prevHash);
    }

    // data-only edit when swipes differs from data (`hasDiffData` branch)
    chat.message[10] = { role: 'char', chatId: 'm-10', swipes: ['swipe-text'], swipeId: 0, data: undefined as unknown as string };
    expect((await build(structuredClone(chat), null)).hashed).toBe(1);
    expect((await build(structuredClone(chat), null)).hashed).toBe(0);
    chat.message[10] = { role: 'char', chatId: 'm-10', swipes: ['swipe-text'], swipeId: 0, data: 'swipe-text' };
    expect((await build(structuredClone(chat), null)).hashed).toBe(1);
  });
});

// ---------------------------------------------------------------------------
// Part 4: core.ts — Capability-Gated Suffix-Delta Sync Client
// ---------------------------------------------------------------------------
describe('Part 4: core.ts capability-gated Suffix-Delta sync', () => {
  function makeMessages(n: number): HostMessage[] {
    return Array.from({ length: n }, (_, i) => ({
      role: i % 2 === 0 ? 'user' : 'char',
      chatId: `m${i}`,
      data: `Message number ${i} about the silver lantern at the harbor.`,
    }));
  }

  function promptFor(messages: HostMessage[]): PromptMessage[] {
    const lastUser = [...messages].reverse().find((m) => m.role === 'user')!;
    return [
      { role: 'system', content: 'narrator' },
      { role: 'user', content: lastUser.data },
    ];
  }

  it('stays 100% full-manifest when sidecar omits head_length, and enables Suffix-Delta (noop, append, truncate, tail edit) once head_length is returned', async () => {
    let chat: HostChat = { id: 'chat-delta', name: 'Harbor', message: makeMessages(5) }; // u,c,u,c,u
    const calls: { path: string; body: any }[] = [];
    let advertiseHeadLength = false;
    let commitSeq = 0;

    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 3000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
      }),
      currentChat: async () => structuredClone(chat),
      request: async (_m, url, body) => {
        const path = url.replace('http://sidecar', '');
        calls.push({ path, body });
        if (path === '/v1/sync/reconcile') {
          const isDelta = 'delta_messages' in body;
          const totalLen = isDelta ? body.delta_start + body.delta_messages.length : body.messages.length;
          if (!isDelta && commitSeq === 0) {
            return {
              status: 200,
              json: {
                conversation_id: 'conv-d', status: 'needs_bodies', active_commit: null, manifest_hash: 'mh0',
                needed_bodies: body.messages.map((m: any) => ({ host_logical_id: m.host_logical_id, revision_hash: m.revision_hash })),
              },
            };
          }
          if (isDelta && body.delta_messages.length > 0) {
            return {
              status: 200,
              json: {
                conversation_id: 'conv-d', status: 'needs_bodies', active_commit: null, manifest_hash: `mh-${commitSeq + 1}`,
                needed_bodies: body.delta_messages.map((m: any) => ({ host_logical_id: m.host_logical_id, revision_hash: m.revision_hash })),
              },
            };
          }
          commitSeq++;
          return {
            status: 200,
            json: {
              conversation_id: 'conv-d', status: isDelta && body.delta_start === body.base_length ? 'noop' : 'applied',
              active_commit: `cm-${commitSeq}`, manifest_hash: `mh-${commitSeq}`,
              ...(advertiseHeadLength ? { head_length: totalLen } : {}),
            },
          };
        }
        if (path === '/v1/sync/bodies') {
          commitSeq++;
          const tr = body.then_reconcile;
          const totalLen = 'delta_messages' in tr ? tr.delta_start + tr.delta_messages.length : tr.messages.length;
          return {
            status: 200,
            json: {
              ok: true,
              reconcile: {
                conversation_id: 'conv-d', status: 'applied',
                active_commit: `cm-${commitSeq}`, manifest_hash: `mh-${commitSeq}`,
                ...(advertiseHeadLength ? { head_length: totalLen } : {}),
              },
            },
          };
        }
        if (path === '/v1/retrieve') {
          return { status: 200, json: { freshness: 'fresh', packet: { text: PACKET_A } } };
        }
        return { status: 200, json: {} };
      },
      warn: () => {}, debug: () => {}, now: () => performance.now(),
    };

    const adapter = createAdapter(host);

    // 1) Legacy sidecar (no head_length) -> always full messages
    await adapter.beforeRequest(promptFor(chat.message), 'model');
    expect('messages' in calls[0]!.body).toBe(true);
    expect('delta_messages' in calls[0]!.body).toBe(false);

    chat = { ...chat, message: [...chat.message, { role: 'char', chatId: 'm5', data: 'Reply 5' }, { role: 'user', chatId: 'm6', data: 'User 6' }] };
    calls.length = 0;
    advertiseHeadLength = true; // sidecar now advertises head_length on this full sync!
    await adapter.beforeRequest(promptFor(chat.message), 'model');
    expect('messages' in calls[0]!.body).toBe(true);
    expect(calls[0]!.body.messages).toHaveLength(7);

    // 2) Pure append (7 -> 9): sends delta omitting `messages`, both on /reconcile and /bodies then_reconcile!
    chat = { ...chat, message: [...chat.message, { role: 'char', chatId: 'm7', data: 'Reply 7' }, { role: 'user', chatId: 'm8', data: 'User 8' }] };
    calls.length = 0;
    await adapter.beforeRequest(promptFor(chat.message), 'model');
    const recAppend = calls.find((c) => c.path === '/v1/sync/reconcile')!.body;
    expect('messages' in recAppend).toBe(false);
    expect(recAppend.base_length).toBe(7);
    expect(recAppend.delta_start).toBe(7);
    expect(recAppend.delta_messages.map((m: any) => m.host_logical_id)).toEqual(['m7', 'm8']);
    expect(recAppend.chat_name).toBe('Harbor');
    const bodiesAppend = calls.find((c) => c.path === '/v1/sync/bodies')!.body;
    expect('messages' in bodiesAppend.then_reconcile).toBe(false);
    expect(bodiesAppend.then_reconcile.delta_messages.map((m: any) => m.host_logical_id)).toEqual(['m7', 'm8']);

    // 3) Noop (same 9 messages, different prompt shape so cache misses): delta_start === 9, delta_messages === []
    calls.length = 0;
    await adapter.beforeRequest([{ role: 'system', content: 'narrator' }, { role: 'system', content: 'extra' }, { role: 'user', content: 'User 8' }], 'model');
    const recNoop = calls.find((c) => c.path === '/v1/sync/reconcile')!.body;
    expect('messages' in recNoop).toBe(false);
    expect(recNoop.base_length).toBe(9);
    expect(recNoop.delta_start).toBe(9);
    expect(recNoop.delta_messages).toEqual([]);

    // 4) H14 tail truncation (9 -> 7): use a fresh system prompt so we test sync (not step 1's cached 7-msg packet)
    chat = { ...chat, message: chat.message.slice(0, 7) };
    calls.length = 0;
    await adapter.beforeRequest([{ role: 'system', content: 'narrator-trunc' }, { role: 'system', content: 'x' }, { role: 'user', content: 'User 6' }], 'model');
    const recTrunc = calls.find((c) => c.path === '/v1/sync/reconcile')!.body;
    expect('messages' in recTrunc).toBe(false);
    expect(recTrunc.base_length).toBe(9);
    expect(recTrunc.delta_start).toBe(7);
    expect(recTrunc.delta_messages).toEqual([]);

    // 5) Tail swipe_count edit (same revision_hash, different swipe_count): detected by sameManifestEntry
    chat = { ...chat, message: chat.message.map((m, i) => (i === 6 ? { ...m, swipes: ['a', 'b'] } : m)) };
    calls.length = 0;
    await adapter.beforeRequest([
      { role: 'system', content: 'swipe-check' },
      { role: 'system', content: 'y' },
      { role: 'system', content: 'z' },
      { role: 'user', content: 'User 6' },
    ], 'model');
    const recSwipe = calls.find((c) => c.path === '/v1/sync/reconcile')!.body;
    expect('messages' in recSwipe).toBe(false);
    expect(recSwipe.delta_start).toBe(6);
    expect(recSwipe.delta_messages).toHaveLength(1);
    expect(recSwipe.delta_messages[0].swipe_count).toBe(2);

    // 6) Panel mutation (`api('POST', ...)`) clears syncedHeads -> next sync sends full manifest
    await adapter.api('POST', '/v1/conversations/conv-d/rebuild', {});
    calls.length = 0;
    await adapter.beforeRequest(promptFor(chat.message), 'model');
    expect('messages' in calls[0]!.body).toBe(true);
    expect('delta_messages' in calls[0]!.body).toBe(false);
  });

  it('retries exactly once with full manifest on need_full_manifest (/reconcile & /bodies) and HTTP 422 downgrade', async () => {
    let chat: HostChat = { id: 'chat-fb', message: makeMessages(3) };
    const calls: { path: string; body: any }[] = [];
    let mode: 'normal' | 'need_full_reconcile' | 'need_full_forever' | 'need_full_bodies' | 'http_422' = 'normal';

    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 3000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
      }),
      currentChat: async () => structuredClone(chat),
      request: async (_m, url, body) => {
        const path = url.replace('http://sidecar', '');
        calls.push({ path, body });
        if (path === '/v1/sync/reconcile') {
          const isDelta = 'delta_messages' in body;
          if (isDelta && mode === 'http_422') {
            return { status: 422, json: { detail: 'messages field required' } };
          }
          if (isDelta && (mode === 'need_full_reconcile' || mode === 'need_full_forever')) {
            return { status: 200, json: { conversation_id: 'c-fb', status: 'need_full_manifest', active_commit: 'cm', manifest_hash: 'mh' } };
          }
          if (!isDelta && mode === 'need_full_forever') {
            return { status: 200, json: { conversation_id: 'c-fb', status: 'need_full_manifest', active_commit: 'cm', manifest_hash: 'mh' } };
          }
          if (isDelta && mode === 'need_full_bodies') {
            return {
              status: 200,
              json: {
                conversation_id: 'c-fb', status: 'needs_bodies', active_commit: null, manifest_hash: 'mh-b',
                needed_bodies: body.delta_messages.map((m: any) => ({ host_logical_id: m.host_logical_id, revision_hash: m.revision_hash })),
              },
            };
          }
          const len = isDelta ? body.delta_start + body.delta_messages.length : body.messages.length;
          return {
            status: 200,
            json: {
              conversation_id: 'c-fb', status: 'applied', active_commit: `cm-${len}`, manifest_hash: `mh-${len}`,
              ...(mode === 'http_422' ? {} : { head_length: len }),
            },
          };
        }
        if (path === '/v1/sync/bodies') {
          return {
            status: 200,
            json: {
              ok: true,
              reconcile: { conversation_id: 'c-fb', status: 'need_full_manifest', active_commit: 'cm', manifest_hash: 'mh' },
            },
          };
        }
        if (path === '/v1/retrieve') {
          return { status: 200, json: { freshness: 'fresh', packet: { text: PACKET_A } } };
        }
        return { status: 404, json: null };
      },
      warn: () => {}, debug: () => {}, now: () => performance.now(),
    };

    const appendTurn = (n: number) => {
      chat = {
        ...chat,
        message: [
          ...chat.message,
          { role: 'char', chatId: `m${n}`, data: `Character reply turn ${n} beside the old harbor lantern.` },
          { role: 'user', chatId: `m${n + 1}`, data: `User question turn ${n + 1} about the bronze harbor key?` },
        ],
      };
    };

    const adapter = createAdapter(host);
    // Warm syncedHeads (length 3)
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);

    // 1) need_full_manifest on /reconcile -> retries once with full messages and succeeds
    mode = 'need_full_reconcile';
    appendTurn(3);
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);
    const recs1 = calls.filter((c) => c.path === '/v1/sync/reconcile');
    expect(recs1).toHaveLength(2);
    expect('delta_messages' in recs1[0]!.body).toBe(true);
    expect('messages' in recs1[1]!.body).toBe(true);

    // 2) need_full_manifest on /bodies final chunk -> sends 1 full /reconcile (bodies already stored), succeeds
    mode = 'need_full_bodies';
    appendTurn(5);
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);
    expect(calls.map((c) => c.path)).toEqual(['/v1/sync/reconcile', '/v1/sync/bodies', '/v1/sync/reconcile', '/v1/retrieve']);
    expect('delta_messages' in calls[0]!.body).toBe(true);
    expect('messages' in calls[2]!.body).toBe(true);

    // 3) Double need_full_manifest -> never loops > 1 retry, fails open cleanly
    mode = 'need_full_forever';
    appendTurn(7);
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(false);
    expect(calls.filter((c) => c.path === '/v1/sync/reconcile')).toHaveLength(2);

    // Re-warm syncedHeads, then simulate sidecar downgrade (HTTP 422 on delta)
    mode = 'normal';
    appendTurn(9);
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);

    mode = 'http_422';
    appendTurn(11);
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);
    const recs422 = calls.filter((c) => c.path === '/v1/sync/reconcile');
    expect(recs422).toHaveLength(2);
    expect('delta_messages' in recs422[0]!.body).toBe(true);
    expect('messages' in recs422[1]!.body).toBe(true);

    // Subsequent sync after HTTP 422 downgrade goes straight to full manifest (0 wasted 422s)
    appendTurn(13);
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(promptFor(chat.message), 'model'))).toBe(true);
    const recsAfter = calls.filter((c) => c.path === '/v1/sync/reconcile');
    expect(recsAfter).toHaveLength(1);
    expect('messages' in recsAfter[0]!.body).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// Part 5: core.ts — K59 `memory_rev` Cache Invalidation & `onOutput`/`outputSync` Cleanup
// ---------------------------------------------------------------------------
describe('Part 5: K59 memory_rev invalidation & onOutput/outputSync cleanup', () => {
  const baseChat: HostChat = {
    id: 'chat-k59',
    message: [
      { role: 'user', chatId: 'u0', data: 'The lantern is hidden in the old archive.' },
      { role: 'char', chatId: 'c0', data: 'Noted.' },
      { role: 'user', chatId: 'u1', data: 'Where did we hide the lantern?' },
    ],
  };
  const basePrompt: PromptMessage[] = [
    { role: 'system', content: 'narrator' },
    { role: 'user', content: 'Where did we hide the lantern?' },
  ];

  it('H2 retries make 0 extra HTTP calls; aged & post-onOutput hits actively revalidate via /memory-rev', async () => {
    let now = 1_000;
    let serverRev = 'rev-1';
    let serverPacket = PACKET_A;
    const calls: { method: string; path: string }[] = [];

    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 3000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
      }),
      currentChat: async () => structuredClone(baseChat),
      request: async (method, url) => {
        const path = url.replace('http://sidecar', '');
        calls.push({ method, path });
        if (path === '/v1/sync/reconcile') {
          return { status: 200, json: { conversation_id: 'conv-59', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1', head_length: 3, memory_rev: serverRev } };
        }
        if (path === '/v1/retrieve') {
          return { status: 200, json: { freshness: 'fresh', packet: { text: serverPacket }, memory_rev: serverRev } };
        }
        if (path === '/v1/conversations/conv-59/memory-rev') {
          return { status: 200, json: { memory_rev: serverRev } };
        }
        if (path === '/v1/output') {
          return { status: 202, json: { accepted: true, memory_rev: serverRev } };
        }
        return { status: 404, json: null };
      },
      warn: () => {}, debug: () => {}, now: () => now,
    };

    const adapter = createAdapter(host);

    // 1) Initial fetch populates cache with memoryRev = 'rev-1'
    const out1 = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(JSON.stringify(out1)).toContain('lantern alpha');
    expect(calls.map((c) => c.path)).toEqual(['/v1/sync/reconcile', '/v1/retrieve']);

    // 2) H2 retry 7 ms later (before onOutput and < REVALIDATE_AFTER_MS) -> ZERO HTTP calls!
    now += 7;
    calls.length = 0;
    const out2 = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(JSON.stringify(out2)).toContain('lantern alpha');
    expect(calls).toEqual([]);

    // 3) After REVALIDATE_AFTER_MS (10s), unchanged rev -> 1 lightweight GET /memory-rev, 0 reconcile/retrieve
    now += REVALIDATE_AFTER_MS;
    calls.length = 0;
    const out3 = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(JSON.stringify(out3)).toContain('lantern alpha');
    expect(calls).toEqual([{ method: 'GET', path: '/v1/conversations/conv-59/memory-rev' }]);

    // Immediately after revalidation, checkedAt was refreshed -> +100ms makes 0 HTTP calls
    now += 100;
    calls.length = 0;
    await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(calls).toEqual([]);

    // 4) Browser edit bumps serverRev to 'rev-2' -> after 10s, /memory-rev sees mismatch -> fresh sync + retrieve!
    serverRev = 'rev-2';
    serverPacket = PACKET_B;
    now += REVALIDATE_AFTER_MS;
    calls.length = 0;
    const out4 = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(JSON.stringify(out4)).toContain('lantern beta');
    expect(calls.map((c) => c.path)).toEqual(['/v1/conversations/conv-59/memory-rev', '/v1/sync/reconcile', '/v1/retrieve']);

    // 5) onOutput sets afterOutput = true -> even +50ms later, cache hit actively revalidates /memory-rev
    //    (first with unchanged rev -> reuses cache; then with changed rev -> fetches fresh)
    adapter.onOutput({ chat: structuredClone(baseChat), messageIndex: 1 });
    await settle();
    now += 50;
    calls.length = 0;
    await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(calls).toEqual([{ method: 'GET', path: '/v1/conversations/conv-59/memory-rev' }]);

    // 6) Passive invalidation via /v1/output returning a newer memory_rev
    serverRev = 'rev-3';
    serverPacket = PACKET_A;
    adapter.onOutput({ chat: structuredClone(baseChat), messageIndex: 1 });
    await settle();
    now += 50;
    calls.length = 0;
    const out6 = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(JSON.stringify(out6)).toContain('lantern alpha');
    // Dropped passively on /v1/output -> goes directly to sync + retrieve (no /memory-rev probe needed!)
    expect(calls.map((c) => c.path)).toEqual(['/v1/sync/reconcile', '/v1/retrieve']);
  });

  it('passive /coverage memory_rev invalidates cache even when counts stay identical, and /memory-rev 404 fails open and disables probe', async () => {
    let now = 1_000;
    let serverRev = 'rev-1';
    let memRevStatus = 200;
    const calls: string[] = [];

    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 3000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
      }),
      currentChat: async () => structuredClone(baseChat),
      request: async (_m, url) => {
        const path = url.replace('http://sidecar', '');
        calls.push(path);
        if (path === '/v1/sync/reconcile') {
          return { status: 200, json: { conversation_id: 'conv-cov', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1', memory_rev: serverRev } };
        }
        if (path === '/v1/retrieve') {
          return { status: 200, json: { freshness: 'fresh', packet: { text: PACKET_A }, memory_rev: serverRev } };
        }
        if (path === '/v1/conversations/conv-cov/coverage') {
          return { status: 200, json: { memory_rev: serverRev } };
        }
        if (path === '/v1/conversations/conv-cov/memory-rev') {
          if (memRevStatus === 404) return { status: 404, json: { detail: 'Not Found' } };
          return { status: 200, json: { memory_rev: serverRev } };
        }
        return { status: 404, json: null };
      },
      warn: () => {}, debug: () => {}, now: () => now,
    };

    const adapter = createAdapter(host);
    await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    // /coverage with same memory_rev (no memoryMark fields): cache stays warm
    await adapter.api('GET', '/v1/conversations/conv-cov/coverage');
    calls.length = 0;
    await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(calls).toEqual([]);

    // /coverage with changed memory_rev (e.g. repair/entity-link with identical counts): drops cache!
    serverRev = 'rev-2';
    await adapter.api('GET', '/v1/conversations/conv-cov/coverage');
    calls.length = 0;
    await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(calls).toEqual(['/v1/sync/reconcile', '/v1/retrieve']);

    // /memory-rev returning 404 Not Found -> fails open (serves cached packet) and remembers unsupported
    memRevStatus = 404;
    now += REVALIDATE_AFTER_MS;
    calls.length = 0;
    const outFailOpen = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(hasPacket(outFailOpen)).toBe(true);
    expect(calls).toEqual(['/v1/conversations/conv-cov/memory-rev']);

    // Next aged hit makes 0 /memory-rev calls (unsupported remembered)
    now += REVALIDATE_AFTER_MS;
    calls.length = 0;
    expect(hasPacket(await adapter.beforeRequest(structuredClone(basePrompt), 'model'))).toBe(true);
    expect(calls).toEqual([]);
  });

  it('does not cache a retrieved packet when knownMemoryRev advances while /v1/retrieve is in flight', async () => {
    let releaseRetrieve!: () => void;
    const gate = new Promise<void>((r) => { releaseRetrieve = r; });
    let holdFirst = true;
    let retrieveCount = 0;
    const host: HostPort = {
      settings: async () => ({
        sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
        deadlineMs: 3000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
      }),
      currentChat: async () => structuredClone(baseChat),
      request: async (_m, url) => {
        const path = url.replace('http://sidecar', '');
        if (path === '/v1/sync/reconcile') {
          return { status: 200, json: { conversation_id: 'conv-race', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1', memory_rev: 'rev-1' } };
        }
        if (path === '/v1/retrieve') {
          retrieveCount++;
          if (holdFirst) { holdFirst = false; await gate; }
          return { status: 200, json: { freshness: 'fresh', packet: { text: retrieveCount === 1 ? PACKET_A : PACKET_B }, memory_rev: retrieveCount === 1 ? 'rev-1' : 'rev-2' } };
        }
        if (path === '/v1/conversations/conv-race/coverage') {
          return { status: 200, json: { memory_rev: 'rev-2' } };
        }
        return { status: 404, json: null };
      },
      warn: () => {}, debug: () => {}, now: () => 1000,
    };

    const adapter = createAdapter(host);
    const inFlight = adapter.beforeRequest(structuredClone(basePrompt), 'model');
    await vi.waitFor(() => expect(retrieveCount).toBe(1));
    // External /coverage advances memory_rev to 'rev-2' while /v1/retrieve is still running with 'rev-1'
    await adapter.api('GET', '/v1/conversations/conv-race/coverage');
    releaseRetrieve();
    expect(JSON.stringify(await inFlight)).toContain('lantern alpha');

    // Stale 'rev-1' packet must NOT have been cached -> next request fetches fresh 'rev-2'
    const next = await adapter.beforeRequest(structuredClone(basePrompt), 'model');
    expect(retrieveCount).toBe(2);
    expect(JSON.stringify(next)).toContain('lantern beta');
  });

  it('onOutput extracts tail message synchronously (releases arg.chat immediately) and outputSync checks O(1) guards without host.card()', async () => {
    const timers: { run: () => void; ms: number; cleared: boolean }[] = [];
    const posts: { path: string; body: any }[] = [];
    let releaseSettings!: () => void;
    let holdSettings = false;
    const cardSpy = vi.fn(async (): Promise<HostCard | null> => ({ name: 'Sera' }));
    const charNameSpy = vi.fn(async () => 'Sera');

    const replied: HostChat = {
      id: 'chat-out',
      message: [
        { role: 'user', chatId: 'u0', data: 'Old message 0' },
        { role: 'char', chatId: 'c0', data: 'Old reply 0' },
        { role: 'user', chatId: 'u1', data: 'Ask lantern?' },
        { role: 'char', chatId: 'c1', data: 'Final reply text', generationInfo: { generationId: 'gen-c1' } },
      ],
    };
    let currentChat: HostChat = structuredClone(replied);

    const host: HostPort = {
      settings: async () => {
        if (holdSettings) await new Promise<void>((r) => { releaseSettings = r; });
        return {
          sidecarUrl: 'http://sidecar', authToken: '', enabled: true, reservedMemoryTokens: 600,
          deadlineMs: 2000, injectPosition: 'before_last_user', route: 'direct', language: 'en',
        };
      },
      currentChat: async () => currentChat,
      card: cardSpy,
      characterName: charNameSpy,
      request: async (_m, url, body) => {
        const path = url.replace('http://sidecar', '');
        posts.push({ path, body });
        if (path === '/v1/config') return { status: 200, json: { extraction: { on_output: true } } };
        if (path === '/v1/sync/reconcile') {
          return { status: 200, json: { conversation_id: 'conv-o', status: 'noop', active_commit: 'cm1', manifest_hash: 'mh1', head_length: 4 } };
        }
        if (path === '/v1/output') return { status: 202, json: { accepted: true } };
        return { status: 200, json: {} };
      },
      warn: () => {}, debug: () => {}, now: () => performance.now(),
    };

    const adapter = createAdapter(host, undefined, {
      setTimer: (run, ms) => { const t = { run, ms, cleared: false }; timers.push(t); return t; },
      clearTimer: (h) => { (h as { cleared: boolean }).cleared = true; },
      setRefreshTimer: () => ({}),
    });
    adapter.warmConfig();
    await settle();
    posts.length = 0;

    // 1) Mutate arg.chat immediately after synchronous onOutput() while host.settings() is still pending:
    //    because tail fields were extracted synchronously, /v1/output still posts the exact captured tail message!
    holdSettings = true;
    const mutableArgChat = structuredClone(replied);
    adapter.onOutput({ chat: mutableArgChat, messageIndex: 3 });
    mutableArgChat.message.length = 0; // simulate GC / reuse of arg.chat before settings() resolves
    mutableArgChat.id = 'wiped';
    holdSettings = false;
    releaseSettings();
    await settle();

    const outPost = posts.find((p) => p.path === '/v1/output')!.body;
    expect(outPost.chat_id).toBe('chat-out');
    expect(outPost.host_logical_id).toBe('c1');
    expect(outPost.generation_id).toBe('gen-c1');
    expect(typeof outPost.revision_hash).toBe('string');
    expect(outPost.revision_hash).toMatch(/^[0-9a-f]{64}$/);
    expect(timers.filter((t) => !t.cleared)).toHaveLength(1);

    // 2) outputSync checks O(1) guard (isStreaming) BEFORE scanning messages!
    let index0Read = false;
    const streamingChat: HostChat = {
      id: 'chat-out',
      isStreaming: true,
      message: [
        Object.defineProperty({ role: 'user', data: 'x' }, 'chatId', { get: () => { index0Read = true; return 'u0'; }, enumerable: true }) as HostMessage,
        { role: 'char', chatId: 'c1', data: 'streaming' },
      ],
    };
    currentChat = streamingChat;
    timers.filter((t) => !t.cleared).forEach((t) => { t.cleared = true; t.run(); });
    await settle();
    expect(index0Read).toBe(false);
    expect(posts.filter((p) => p.path === '/v1/sync/reconcile')).toHaveLength(0);
    expect(cardSpy).not.toHaveBeenCalled();

    // 3) Valid outputSync reverse-scans from the end (finds c1 at tail without touching index 0's chatId)
    //    AND NEVER calls host.card() or host.characterName()!
    adapter.onOutput({ chat: structuredClone(replied), messageIndex: 3 });
    await settle();
    let headChatIdReads = 0;
    const trackedChat: HostChat = {
      id: 'chat-out',
      message: [
        Object.defineProperty({ role: 'user', data: 'Old message 0' }, 'chatId', {
          get: () => { headChatIdReads++; return 'u0'; }, enumerable: true,
        }) as HostMessage,
        replied.message[1]!,
        replied.message[2]!,
        replied.message[3]!,
      ],
    };
    currentChat = trackedChat;
    timers.filter((t) => !t.cleared).forEach((t) => { t.cleared = true; t.run(); });
    await settle();

    expect(posts.filter((p) => p.path === '/v1/sync/reconcile')).toHaveLength(1);
    expect(cardSpy).not.toHaveBeenCalled();
    expect(charNameSpy).not.toHaveBeenCalled();
    // Reverse scan found c1 at index 3 in 1 step; only buildManifest read index 0's chatId (not the replyId guard).
    expect(headChatIdReads).toBeGreaterThan(0);
    adapter.dispose();
  });
});
