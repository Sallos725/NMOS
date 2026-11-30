// NMOS panel, rendered inside the plugin's own sandboxed iframe (full screen): status, inspector and
// settings tabs. Plugin-side settings are PocketRisu plugin args. The sidecar saves model/recall settings
// together; status rules have a separate explicit card-bound Apply (PHASE-39 amendment 2).

import { budgetAdvice } from './budget';
import { PLUGIN_BUILD } from './build';
import type { StatusInfo } from './core';
import { deadlineAdvice, formatMs } from './deadline';
import { DEFAULT_RESERVED_TOKENS } from './form';
import type { PanelTarget } from './hud';
import { langOf, t, type Lang, type StringKey } from './i18n';
import { icon, type IconName } from './icons';
import { inspectorApiPath, inspectorConversation, inspectorEntity, placeMarks, safeFragment, sectionTarget } from './inspector';
import { routeFor } from './route';
import { createCarryPins } from './ui-carry';
import { createChatCards } from './ui-chat-cards';
import {
  archiveName, createPreviewTracker, el, errorText, repairIcon, repairTone, say,
  type HubChatItem, type HubMeta, type HudControl, type MemorySub,
  type PanelDeps, type Place, type PrimaryTab, type Tab,
} from './ui-dom';
import { createInspectorHelpers } from './ui-inspector';
import { createNotesController } from './ui-notes';
import { buildOrphansCard } from './ui-orphans';
import { createRepairsController } from './ui-repairs';
import { buildExportCard, buildRestoreCard, exportTo } from './ui-restore';
import { createSettingsController } from './ui-settings';
import { CSS } from './ui-styles';
import { createTracesController } from './ui-traces';

export type { HudControl, PanelDeps, Tab };
export { archiveName, repairIcon, repairTone };

let current: { root: HTMLElement; select(tab: Tab, target?: PanelTarget): void } | null = null;

/** Open the NMOS panel on `tab` (or switch tabs / jump to a HUD target if it is already open). */
export async function openPanel(deps: PanelDeps, tab: Tab, target?: PanelTarget): Promise<void> {
  if (current && document.body.contains(current.root)) {
    current.select(tab, target);
    await deps.show();
    return;
  }
  if (!document.getElementById('nmos-style')) document.head.append(el('style', { id: 'nmos-style', text: CSS }));
  const lang = langOf(await deps.getArg('language'));
  current = await render(deps, lang, tab, target);
  await deps.show();
}

async function render(deps: PanelDeps, lang: Lang, tab: Tab, initialTarget?: PanelTarget):
  Promise<{ root: HTMLElement; select(tab: Tab, target?: PanelTarget): void }> {
  const L = (key: StringKey, vars?: Record<string, string | number>) => t(lang, key, vars);
  const root = el('div', { class: 'nmos', id: 'nmos-panel' });
  const wrap = el('div', { class: 'wrap' });
  root.append(wrap);

  // --- header: title, language, close, tabs ---------------------------------------------------
  const language = el('select', { 'aria-label': L('language') },
    el('option', { value: 'ko', text: '한국어' }), el('option', { value: 'en', text: 'English' }));
  language.value = lang;
  const close = el('button', { text: L('close') });
  const tabStatus = el('button', { text: L('tab.status') });
  const tabInspector = el('button', { text: L('tab.inspector') });
  const tabSettings = el('button', { text: L('tab.settings') });
  const title = el('h1', { text: L('title') });
  const legacyHeader = el('header', {}, title, language, close);
  const tabs = el('nav', { class: 'tabs' }, tabStatus, tabInspector, tabSettings);
  wrap.append(legacyHeader, tabs);
  const statusView = el('div');
  const inspectorView = el('div');
  const notesStudioView = el('div', { style: 'display:none' });
  const settingsView = el('div');
  wrap.append(statusView, inspectorView, notesStudioView, settingsView);
  let shown: Tab = tab;

  // --- shared panel state ---------------------------------------------------------------------
  let dirtyReady = false;
  let viewsOn = false; // the sidecar has the new screens (PHASE-52): hub first, settings in groups
  let mapOn = false; // and the memory map (PHASE-55): the hub and the memory document lead to it when asked
  let graphOn = false; // and its drawing as data, drawn here (PHASE-55 step 6)
  let inspectorPath = '/v1/inspector';
  let shownPath: string | null = null; // the page on screen, once it has loaded
  let loads = 0; // the latest load wins: an answer to an older one is dropped
  let actionConversation: string | null = null;
  let hubConversation: string | null = null; // the chat the hub is about (PHASE-52), from its answer
  let activePrimary: PrimaryTab = 'home';
  let activeMemSub: MemorySub = 'story';
  let activeDiagMode: 'traces' | 'working' | 'calls' | 'raw' = 'working';
  let activeChatId: string | null = null;
  let hostConversationId: string | null = null;
  let unlockedChatId: string | null = null;
  let activeChatName = '';
  let attentionCount = 0;
  let lastMeta: HubMeta | null = null;
  let lastConnected = true;
  let lastStatusKind: 'ok' | 'warn' | 'err' | '' = 'ok';
  let knownChats: HubChatItem[] = [];
  let chatPopOpen = false;
  let closing = false;
  const visited: Place[] = [];
  const navButtons = new Map<PrimaryTab, HTMLButtonElement[]>();
  const attnBadges: HTMLSpanElement[] = [];
  const settingsDirtyDots: HTMLSpanElement[] = [];
  const preview = createPreviewTracker();

  // --- inspector tab chrome & containers ------------------------------------------------------
  // The sidecar's own inspector pages, shown in place: the plugin frame cannot open a tab (H15).
  // Links are handled here; following one would navigate the plugin frame itself.
  const topBtn = el('button', {
    type: 'button',
    class: 'nmos-top-btn',
    'aria-label': L('nav.top'),
    title: L('nav.top'),
  }, icon('arrowUp', 15), el('span', { text: 'Top' }));
  const updateTopBtn = () => { topBtn.classList.toggle('show', root.scrollTop > 280); };
  const scrollPanelTop = (top = 0) => {
    if (typeof root.scrollTo === 'function') root.scrollTo({ top, behavior: 'smooth' });
    else root.scrollTop = top;
    if (top === 0) updateTopBtn();
  };
  root.addEventListener('scroll', updateTopBtn, { passive: true });
  topBtn.addEventListener('click', () => scrollPanelTop(0));

  const inspectorBody = el('div', { class: 'insp' });
  const inspectorBack = el('button', { text: L('insp.back') });
  const inspectorRefresh = el('button', { text: L('refresh') });
  const inspectorAddress = el('p', { class: 'sub mono' });
  const notesCard = el('div', { class: 'card', style: 'display:none' });
  const factAddCard = el('div', { class: 'card', style: 'display:none' });
  const actionMsg = el('div', { class: 'msg' });
  const linkCard = el('div', { class: 'card', style: 'display:none' });
  const noteCard = el('div', { class: 'card note-card', style: 'display:none' });
  const pinCard = el('div', { class: 'card', style: 'display:none' });
  const modeCard = el('div', { class: 'card', style: 'display:none' });
  const statusCard = el('div', { id: 'nmos-status-windows', class: 'card', style: 'display:none' });
  const inspbar = el('div', { class: 'btns inspbar' }, inspectorBack, inspectorRefresh);
  const homeQuickBar = el('div', { class: 'home-quick', style: 'display:none' });
  const memSubBar = el('div', { class: 'mem-subbar', style: 'display:none' });
  const chatPage = el('div', { 'data-group': 'chat', style: 'display:none' });

  // --- feature module controllers -------------------------------------------------------------
  const notes = createNotesController({ deps, lang, L, notesCard });
  const traces = createTracesController({ deps, lang, L, container: inspectorBody });

  const repairs = createRepairsController({
    deps, lang, L, preview, actionMsg, factAddCard, linkCard, noteCard, pinCard,
    getInspectorPath: () => inspectorPath,
    getLoads: () => loads,
    showInspector: () => showInspector(),
    go,
  });

  const chatCards = createChatCards({
    deps, lang, L, statusView, modeCard, statusCard, actionMsg,
    isViewsOn: () => viewsOn,
    getLoads: () => loads,
    getActionConversation: () => actionConversation,
    onOpenSettings: () => select('settings'),
    onGoConnection: () => {
      if (viewsOn) { selectPrimary('settings'); settings.openGroup('connection'); } else select('settings');
    },
    onGoModels: () => {
      if (viewsOn) { selectPrimary('settings'); settings.openGroup('models'); } else select('settings');
    },
    onOpenCalls: () => openDiag('calls'),
    onShowInspector: (path) => showInspector(path),
    onDeleteDone: () => { visited.length = 0; },
    onExportChat: (btn, conversation) => exportTo(deps, lang, L, btn, actionMsg, `/v1/archive?conversation=${conversation}`, 'chat'),
    onToggleNotes: (conversation) => {
      if (notesCard.style.display !== 'none') return void (notesCard.style.display = 'none');
      if (!notesCard.childElementCount) notes.buildNotes(conversation);
      notesCard.style.display = '';
    },
    onToggleFactAdd: (conversation) => {
      if (factAddCard.style.display !== 'none') return void (factAddCard.style.display = 'none');
      factAddCard.style.display = '';
      void repairs.buildFactAdd(conversation);
    },
  });

  const inspector = createInspectorHelpers({
    deps, lang, L, root, inspectorBody, factAddCard, repairs,
    getInspectorPath: () => inspectorPath,
    isGraphOn: () => graphOn,
    scrollPanelTop,
    go,
  });

  const carryPins = createCarryPins({
    deps, lang, L, preview,
    getActionConversation: () => actionConversation,
    getKnownChats: () => knownChats,
    setKnownChats: (chats) => { knownChats = chats; },
  });

  inspectorView.append(inspbar, homeQuickBar, memSubBar, chatCards.actions, actionMsg, notesCard, factAddCard,
    repairs.bulkBar, modeCard, statusCard, noteCard, pinCard, linkCard, inspectorBody, inspectorAddress);

  const settings = createSettingsController({
    deps, lang, L, settingsView, statusView, chatPage,
    isViewsOn: () => viewsOn,
    isDirtyReady: () => dirtyReady,
    getSettingsDirtyDots: () => settingsDirtyDots,
    refreshStatus: () => chatCards.refreshStatus(),
    showChatPage,
  });

  settingsView.append(
    buildExportCard(deps, lang, L),
    buildRestoreCard(deps, lang, L),
    buildOrphansCard({
      deps, lang, L,
      onConversationsRemoved(removed) {
        knownChats = knownChats.filter((c) => !removed.has(c.id));
        if (activeChatId && removed.has(activeChatId)) {
          activeChatId = null;
          activeChatName = '';
          unlockedChatId = null;
          updateChatLabel();
        }
        if (hubConversation && removed.has(hubConversation)) hubConversation = null;
        if (hostConversationId && removed.has(hostConversationId)) hostConversationId = null;
        if (unlockedChatId && removed.has(unlockedChatId)) unlockedChatId = null;
        visited.length = 0;
      },
    }),
  );
  root.append(settings.bar);

  // --- inspector navigation & page loader -----------------------------------------------------
  let pendingSection: string | null = null;
  function go(path: string, section: string | null = null): void {
    pendingSection = section;
    if (path === inspectorPath && !section) return void showInspector();
    if (shownPath) visited.push(inspector.place());
    if (visited.length > 30) visited.shift();
    void showInspector(path);
  }

  async function showInspector(path = inspectorPath, at?: Place): Promise<void> {
    traces.cancel();
    const load = ++loads;
    const again = path === shownPath; // a refresh keeps the reader's place and open sections
    const keep = at ?? (again ? inspector.place() : undefined);
    inspectorPath = path;
    inspectorBack.style.display = visited.length ? '' : 'none';
    const conversation = inspectorConversation(path);
    if (conversation) {
      hubConversation = conversation;
      if (conversation !== activeChatId) unlockedChatId = null;
      activeChatId = conversation;
    }
    if (conversation !== actionConversation) {
      actionConversation = conversation;
      notesCard.replaceChildren(); // another chat's sections never stay on screen
      notesCard.style.display = 'none';
      factAddCard.replaceChildren();
      factAddCard.style.display = 'none';
      notes.resetFor();
      say(actionMsg, '');
      chatCards.disarm();
      repairs.clearPicked();
    }
    // The new screens (PHASE-52/59) keep their actions where the design puts them: not today's row on top.
    const isView = path.startsWith('/v1/views/');
    const attentionMode = viewsOn && pendingSection === 's-attention';
    const rawInspector = Boolean(conversation && !isView && !attentionMode);
    if (rawInspector) {
      chatCards.restoreLegacyActions();
      if (actionMsg.parentElement !== inspectorView) chatCards.actions.after(actionMsg);
      if (modeCard.parentElement !== inspectorView) repairs.bulkBar.after(modeCard, statusCard);
    }
    chatCards.actions.style.display = rawInspector ? '' : 'none';
    const shownEntity = inspectorEntity(path);
    if (!shownEntity) { linkCard.style.display = 'none'; pinCard.style.display = 'none'; noteCard.style.display = 'none'; }
    if (!again && !rawInspector && !path.includes('/explore')) { factAddCard.style.display = 'none'; }
    if (!rawInspector || shownEntity) { modeCard.style.display = 'none'; statusCard.style.display = 'none'; }
    if (viewsOn) syncShellForPath(path);
    if (again) {
      inspectorBody.classList.add('busy'); // the old page stays until the new one is there
    } else {
      shownPath = null;
      inspectorBody.replaceChildren(el('div', { class: 'card muted', text: L('insp.loading') }));
      pinCard.style.display = 'none';  // another page's switch never acts on the page that is loading
      noteCard.style.display = 'none';
    }
    // Only a sidecar the browser reaches itself can be opened in a tab; a server-routed one (Docker
    // name, LAN address behind HTTPS) is reachable from the PocketRisu server only.
    const base = ((await deps.getArg('sidecar_url')) || 'http://127.0.0.1:8790').replace(/\/+$/, '');
    const direct = routeFor(base, await deps.getArg('route')) === 'direct';
    inspectorAddress.textContent = direct ? L('insp.browser', { url: `${base}/inspector${lang === 'en' ? '?lang=en' : ''}` }) : '';
    const isExploreOrAttn = Boolean(conversation && /^\/v1\/views\/c\/[^/]+\/(explore|attention)(?:\?|$)/.test(path));
    const fallbackToRaw = () => {
      if (!conversation) return false;
      pendingSection = path.includes('/attention') ? 's-attention' : null;
      void showInspector(`/v1/inspector/c/${conversation}`, at);
      return true;
    };
    try {
      // A chat's and a character's page get a closed timeline section, filled when it is opened (PHASE-32 step 3), and
      // a chat's page one for its status window (PHASE-39); a sidecar without them ignores the ask.
      const wantRich = isView && (path.includes('/memory') || path.includes('/person/'));
      const query = [conversation ? 'timeline=lazy&status=lazy' : '', isView && mapOn ? 'map=1' : '',
        wantRich ? 'rich=1' : '', lang === 'en' ? 'lang=en' : ''].filter(Boolean).join('&');
      const r = await deps.api<{ html?: string; conversation?: string | null; meta?: HubMeta }>('GET',
        `${path}${query ? `${path.includes('?') ? '&' : '?'}${query}` : ''}`, undefined, 15_000);
      if (load !== loads) return;
      if (isExploreOrAttn && typeof r?.html !== 'string') {
        if (fallbackToRaw()) return;
      }
      if (path.startsWith('/v1/views/hub')) {
        hubConversation = r.conversation ?? null;
        if (hubConversation && !path.includes('conversation=')) hostConversationId = hubConversation;
        if (hubConversation) activeChatId = hubConversation;
        if (viewsOn) applyHubMeta(r.meta);
      }
      const page = safeFragment(r.html ?? '');
      placeMarks(page); // a person's circles (PHASE-52 D4)
      inspector.enhance(page);
      chatCards.syncPageActions(page, conversation);
      inspectorBody.replaceChildren(page);
      shownPath = path;
      const focusSec = pendingSection;
      pendingSection = null;
      if (focusSec) {
        inspector.focusTab(focusSec);
        const target = inspectorBody.querySelector<HTMLElement>(`#${focusSec}`);
        if (target) {
          if (target instanceof HTMLDetailsElement) target.open = true;
          target.scrollIntoView({ block: 'start' });
        } else if (keep) inspector.restore(keep);
        else root.scrollTop = 0;
      } else if (keep) inspector.restore(keep);
      else root.scrollTop = 0;
      updateTopBtn();
      if (viewsOn) syncShellForPath(path);
      if (shownEntity) void repairs.showEntityCards(shownEntity.conversation, shownEntity.entity, load);
      else if (conversation && !isView && !attentionMode) {
        void chatCards.showMode(conversation, load);
        void chatCards.showStatusWindows(conversation, load);
      }
    } catch (error) {
      if (load !== loads) return;
      if (isExploreOrAttn && /(?:HTTP\s+404|\b404\b)/i.test(String((error as Error)?.message ?? error))) {
        if (fallbackToRaw()) return;
      }
      shownPath = null;
      chatCards.resetPageActions();
      pinCard.style.display = 'none';
      noteCard.style.display = 'none';
      inspectorBody.replaceChildren(el('div', { class: 'card err', text: errorText(lang, error) }));
    } finally {
      if (load === loads) inspectorBody.classList.remove('busy');
    }
  }

  inspectorBody.addEventListener('click', (event) => {
    const clicked = event.target instanceof Element ? event.target : null;
    const act = clicked?.closest('[data-act]')?.getAttribute('data-act');
    if (act) {
      event.preventDefault();
      return void doAct(act);
    }
    // A line of a new screen shows its repair when tapped (PHASE-52 D2), not on every line at once.
    const row = clicked?.closest('.v-line');
    if (row && !clicked?.closest('a, button, select, input, textarea, label, .rp')) return void row.classList.toggle('open');
    const choice = clicked?.closest('.tl-span[data-span]');
    const box = choice?.closest<HTMLElement>('.tl-lazy');
    if (choice && box) return void inspector.loadTimeline(box, choice.getAttribute('data-span') ?? '');
    const mark = clicked?.closest('.tl [data-v]');
    if (mark) return inspector.showMark(mark);
    const link = clicked ? clicked.closest('a') : null;
    if (!link) return;
    event.preventDefault();
    const href = link.getAttribute('href');
    const section = sectionTarget(href);
    const path = inspectorApiPath(href);
    if (!path || path === inspectorPath) {
      if (section && inspector.selectTabSection(section)) return;
      const target = section ? inspectorBody.querySelector<HTMLElement>(`#${section}`) : null;
      if (target) {
        if (target instanceof HTMLDetailsElement) target.open = true;
        target.scrollIntoView({ block: 'start', behavior: 'smooth' });
        return;
      }
    }
    if (path) go(path, section);
  });
  inspectorBack.addEventListener('click', () => {
    const at = visited.pop();
    if (at) void showInspector(at.path, at);
  });
  inspectorRefresh.addEventListener('click', () => void showInspector());

  // --- closing, language, lifecycle -----------------------------------------------------------
  let onDocClick: ((e: MouseEvent) => void) | null = null;
  let onDocKey: ((e: KeyboardEvent) => void) | null = null;
  function cleanupPanel(): void {
    traces.cancel();
    chatCards.cleanup();
    notes.clearTimer();
    settings.clearModalCancel();
    if (onDocClick) document.removeEventListener('click', onDocClick);
    if (onDocKey) document.removeEventListener('keydown', onDocKey);
    repairs.cleanup();
    inspector.resetTabCtrl();
    knownChats = [];
    lastMeta = null;
    unlockedChatId = null;
  }
  function shut(): void {
    cleanupPanel();
    root.remove();
    current = null;
    void deps.hide();
  }
  close.addEventListener('click', () => {
    if (closing) return;
    if (!settings.dirty().length && !settings.parserDirty()) return shut();
    closing = true;
    const saveClose = el('button', { class: 'primary', text: L('save_and_close') });
    const discard = el('button', { text: L('discard_and_close') });
    const cancel = el('button', { text: L('cancel') });
    const restore = (refresh = true) => { closing = false; settings.restoreBar(refresh); };
    saveClose.addEventListener('click', async () => {
      saveClose.disabled = true;
      if (await settings.saveAll()) shut(); else restore(false);
    });
    discard.addEventListener('click', shut);
    cancel.addEventListener('click', () => restore());
    select('settings');
    // A status draft must be applied by its own button, never by Save-and-close.
    settings.bar.replaceChildren(el('span', { class: 'text warn', text: L(settings.parserDirty() ? 'rules.close_draft' : 'close_unsaved') }),
      cancel, discard, ...(settings.parserDirty() ? [] : [saveClose]));
  });

  language.addEventListener('change', async () => {
    if (settings.dirty().length || settings.parserDirty()) {
      language.value = lang;
      select('settings');
      settings.update({ text: L('lang_unsaved'), kind: 'warn' });
      return;
    }
    const next = langOf(language.value);
    await deps.setArg('language', next);
    cleanupPanel();
    root.remove();
    current = await render(deps, next, shown);
  });

  // --- PHASE-59 persistent shell controls -----------------------------------------------------
  let chatBtnLabel: HTMLSpanElement | null = null;
  let chatPop: HTMLElement | null = null;
  let chatSearchInput: HTMLInputElement | null = null;
  let chatListEl: HTMLElement | null = null;
  let statusPill: HTMLButtonElement | null = null;

  function setPrimaryNav(next: PrimaryTab): void {
    activePrimary = next;
    for (const [k, btns] of navButtons.entries()) {
      for (const b of btns) b.classList.toggle('on', k === next);
    }
  }

  function updateAttentionBadges(n: number): void {
    attentionCount = Math.max(0, n);
    for (const badge of attnBadges) {
      badge.textContent = attentionCount > 99 ? '99+' : String(attentionCount);
      badge.style.display = attentionCount > 0 ? '' : 'none';
    }
    const subBadge = memSubBar.querySelector<HTMLElement>('.mem-attn-badge');
    if (subBadge) {
      subBadge.textContent = String(attentionCount);
      subBadge.style.display = attentionCount > 0 ? '' : 'none';
    }
  }

  function updateChatLabel(): void {
    if (!chatBtnLabel) return;
    chatBtnLabel.textContent = activeChatName || L('shell.no_chat');
  }

  function updateStatusPill(s?: StatusInfo | null, meta?: HubMeta | null): void {
    if (!statusPill) return;
    let kind: 'ok' | 'warn' | 'err' | '' = '';
    let key: StringKey = 'shell.status_ok';
    if (s && !s.connected) {
      kind = 'err'; key = 'shell.status_err';
    } else if (s && !s.enabled) {
      kind = ''; key = 'shell.status_off';
    } else if (meta?.working?.state === 'failed' || (meta?.working?.failed ?? 0) > 0) {
      kind = 'err'; key = 'shell.status_warn';
    } else if (meta?.working?.state === 'working' || (meta?.working?.queued ?? 0) > 0) {
      kind = 'warn'; key = 'shell.status_working';
    } else if ((meta?.attention ?? attentionCount) > 0) {
      kind = 'warn'; key = 'shell.status_warn';
    } else {
      kind = 'ok'; key = 'shell.status_ok';
    }
    if (s) lastConnected = s.connected;
    lastStatusKind = kind;
    statusPill.className = `status-pill${kind ? ` ${kind}` : ''}`;
    statusPill.replaceChildren(
      el('span', { class: `dot${kind ? ` ${kind}` : ''}` }),
      el('span', { class: 'st-txt', text: L(key) }),
    );
  }

  function applyHubMeta(meta: HubMeta | undefined): void {
    if (!meta) return;
    lastMeta = meta;
    if (meta.conv) {
      if (meta.conv.id !== activeChatId) unlockedChatId = null;
      activeChatId = meta.conv.id;
      activeChatName = meta.conv.name;
      updateChatLabel();
    }
    if (typeof meta.attention === 'number') updateAttentionBadges(meta.attention);
    if (Array.isArray(meta.chats) && meta.chats.length) knownChats = meta.chats;
    void deps.status().then((s) => updateStatusPill(s, meta)).catch(() => updateStatusPill(null, meta));
  }

  function renderChatOptions(filter = ''): void {
    if (!chatListEl) return;
    const q = filter.trim().toLowerCase();
    const items = knownChats.filter((c) => !q || c.name.toLowerCase().includes(q)
      || (c.character ?? '').toLowerCase().includes(q) || (c.title ?? '').toLowerCase().includes(q));
    if (!items.length) {
      chatListEl.replaceChildren(el('div', { class: 'muted', style: 'padding:8px;font-size:13px', text: L('shell.chats_empty') }));
      return;
    }
    chatListEl.replaceChildren(...items.map((c) => {
      const isActive = c.id === (activeChatId ?? hubConversation);
      const opt = el('button', { class: `chat-opt${isActive ? ' on' : ''}`, 'data-chat-id': c.id },
        el('span', { style: 'overflow:hidden;text-overflow:ellipsis;white-space:nowrap', text: c.name }),
        el('span', { class: 'chat-meta', text: typeof c.turns === 'number' ? `${c.turns}t` : (isActive ? '✓' : '') }));
      opt.addEventListener('click', () => {
        closeChatPop();
        void switchActiveChat(c);
      });
      return opt;
    }));
  }

  function closeChatPop(): void {
    chatPopOpen = false;
    if (chatPop) chatPop.style.display = 'none';
  }

  async function openChatPop(): Promise<void> {
    if (!chatPop) return;
    chatPopOpen = !chatPopOpen;
    chatPop.style.display = chatPopOpen ? '' : 'none';
    if (!chatPopOpen) return;
    renderChatOptions(chatSearchInput?.value ?? '');
    chatSearchInput?.focus();
    try {
      const rows = await deps.api<{ id: string; host_character_name?: string | null; title?: string | null; message_count?: number }[]>(
        'GET', '/v1/conversations?host=pocketrisu', undefined, 5000);
      if (Array.isArray(rows) && rows.length) {
        knownChats = rows.map((r) => {
          const ch = (r.host_character_name ?? '').trim();
          const ti = (r.title ?? '').trim();
          const name = ch && ti && ti !== ch ? `${ch} · ${ti}` : (ch || ti || r.id.slice(0, 8));
          return { id: r.id, name, character: ch, title: ti, turns: typeof r.message_count === 'number' ? r.message_count : undefined };
        });
        const cur = knownChats.find((c) => c.id === (activeChatId ?? hubConversation));
        if (cur && !activeChatName) { activeChatName = cur.name; updateChatLabel(); }
        if (chatPopOpen) renderChatOptions(chatSearchInput?.value ?? '');
      }
    } catch { /* keep cached meta.chats if sidecar call fails */ }
  }

  async function switchActiveChat(chat: HubChatItem): Promise<void> {
    if (chat.id !== activeChatId) unlockedChatId = null;
    activeChatId = chat.id;
    hubConversation = chat.id;
    activeChatName = chat.name;
    updateChatLabel();
    if (activePrimary === 'home') {
      visited.length = 0;
      const base = await hubPath(chat.id);
      inspectorPath = base;
      void showInspector(base);
    } else if (activePrimary === 'memory') {
      if (activeMemSub === 'diag' && activeDiagMode === 'traces') openDiag('traces');
      else openMemorySub(activeMemSub, false);
    } else if (activePrimary === 'notes') {
      notes.resetFor();
      openNotesStudio(chat.id);
    } else if (activePrimary === 'settings' && settings.getCurrentGroup() === 'chat') {
      showChatPage();
    }
  }

  function otherChatBanner(): HTMLElement | null {
    if (!hostConversationId || !activeChatId || activeChatId === hostConversationId) return null;
    const back = el('button', { class: 'primary mini', text: L('home.back_host') });
    back.addEventListener('click', () => {
      unlockedChatId = null;
      activeChatId = hostConversationId;
      hubConversation = hostConversationId;
      const found = knownChats.find((c) => c.id === hostConversationId);
      if (found) activeChatName = found.name;
      updateChatLabel();
      if (activePrimary === 'settings' && settings.getCurrentGroup() === 'chat') showChatPage();
      else void goHome();
    });
    return el('div', { class: 'other-chat-banner' },
      el('div', {},
        el('b', { text: L('home.other_chat_title', { name: activeChatName || activeChatId.slice(0, 8) }) }),
        el('div', { class: 'chat-strip-sub', text: L('home.other_chat_sub') })),
      back);
  }

  function openDiag(mode: 'traces' | 'working' | 'calls' | 'raw'): void {
    const cid = activeChatId ?? hubConversation;
    activeDiagMode = mode;
    traces.cancel();
    notesStudioView.style.display = 'none';
    settingsView.style.display = 'none';
    statusView.style.display = 'none';
    inspectorView.style.display = '';
    settings.bar.style.display = 'none';
    shown = 'inspector';
    root.classList.add('wide');
    setPrimaryNav('memory');
    homeQuickBar.style.display = 'none';
    memSubBar.style.display = '';
    chatCards.stopWorkerAuto();
    renderMemSubBar('diag', mode);
    if (mode === 'calls') { go('/v1/inspector/calls'); return; }
    if (!cid) {
      inspbar.style.display = 'none';
      inspectorBody.replaceChildren(el('div', { class: 'card muted', text: L('mem.no_chat') }));
      return;
    }
    if (mode === 'traces') {
      loads += 1;
      shownPath = null;
      inspectorPath = `/v1/conversations/${cid}/traces`;
      inspbar.style.display = 'none';
      chatCards.actions.style.display = 'none';
      factAddCard.style.display = 'none';
      notesCard.style.display = 'none';
      linkCard.style.display = 'none';
      noteCard.style.display = 'none';
      pinCard.style.display = 'none';
      modeCard.style.display = 'none';
      statusCard.style.display = 'none';
      inspectorAddress.textContent = '';
      void traces.show(cid);
      return;
    }
    go(mode === 'raw' ? `/v1/inspector/c/${cid}` : `/v1/views/c/${cid}/working`);
  }

  /** Inline Home quick bar: other-chat banner, onboarding (disconnected), This Chat ON/OFF, live Worker card, advisories. */
  let quickRound = 0;
  async function refreshHomeQuick(): Promise<void> {
    if (!viewsOn) return;
    const round = ++quickRound;
    const items: HTMLElement[] = [];
    const workerReq = chatCards.fetchWorkerStatus();
    let s: StatusInfo | null = null;
    try { s = await deps.status(); } catch { s = null; }
    if (round !== quickRound) return;
    updateStatusPill(s, lastMeta);
    const other = otherChatBanner();
    if (other) items.push(other);
    if (s && !s.connected) {
      items.push(chatCards.onboardingCard());
    }
    try {
      const state = await deps.chat.current();
      if (round !== quickRound) return;
      if (state.id !== null) {
        const id = state.id;
        const off = state.off;
        const allOff = s ? !s.enabled : false;
        const flip = el('button', { class: off ? 'primary' : '', text: L(off ? 'chat.turn_on' : 'chat.turn_off') });
        const msg = el('div', { class: 'msg' });
        flip.addEventListener('click', async () => {
          flip.disabled = true;
          try {
            await deps.chat.set(id, !off);
            const nextHub = await hubPath(activeChatId ?? undefined);
            inspectorPath = nextHub;
            void showInspector(nextHub);
            void refreshHomeQuick();
          } catch (error) { flip.disabled = false; say(msg, errorText(lang, error), 'err'); }
        });
        const badgeText = allOff ? L('home.all_off_badge') : L(off ? 'home.chat_off_badge' : 'home.chat_on_badge');
        const strip = el('div', { class: `chat-strip${off || allOff ? ' off' : ''}` },
          el('div', { class: 'chat-strip-info' },
            el('span', { class: `dot ${off || allOff ? 'warn' : 'ok'}` }),
            el('div', {},
              el('div', { class: 'chat-strip-title', text: `${L('chat.title')} · ${badgeText}` }),
              el('div', { class: 'chat-strip-sub', text: allOff ? L('chat.all_off') : L(off ? 'chat.off_sub' : 'chat.on_sub') }),
              msg)),
          flip);
        items.push(strip);
      }
    } catch { /* host chat state unavailable */ }
    if (s) {
      if (s.insecure) {
        items.unshift(el('div', { class: 'adv-card err' }, el('div', {}, el('b', { class: 'err', text: L('status.insecure') }))));
      }
      if (s.connected && s.pluginExpected && s.pluginExpected !== PLUGIN_BUILD) {
        const get = el('button', { type: 'button', class: 'mini primary', text: L('status.plugin_file') });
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
        items.unshift(el('div', { class: 'adv-card plugin-mismatch' },
          el('div', {},
            el('b', { class: 'warn', text: L('status.plugin_mismatch', { mine: PLUGIN_BUILD, theirs: s.pluginExpected }) }),
            got),
          get));
      }
      if (s.connected && (s.policy || s.normalizer)) {
        const engineText = [s.policy, s.normalizer].filter(Boolean).join(' · ');
        items.push(el('div', { class: 'engine-row' },
          el('span', { class: 'engine-badge', title: L('home.engine_badge') },
            icon('cpu', 13), el('span', { text: engineText }))));
      }
      const advice = deadlineAdvice(s.last);
      if (advice) {
        const open = el('button', { class: 'mini', text: L('deadline.open_settings') });
        open.addEventListener('click', () => { selectPrimary('settings'); settings.openGroup('connection'); });
        const took = advice.tookMs === null ? '' : L('deadline.took', { n: formatMs(advice.tookMs) });
        const text = advice.level === 'over'
          ? L('deadline.over', { d: formatMs(advice.deadlineMs), took, s: formatMs(advice.suggestMs) })
          : L('deadline.near', { d: formatMs(advice.deadlineMs), n: formatMs(advice.tookMs ?? 0), s: formatMs(advice.suggestMs) });
        items.push(el('div', { class: `adv-card${advice.level === 'over' ? ' err' : ''}` },
          el('div', {}, el('b', { class: advice.level === 'over' ? 'err' : 'warn', text: L(`deadline.${advice.level}.title`) }),
            el('p', { text })), open));
      }
      const curTokens = Number(await deps.getArg('reserved_memory_tokens')) || DEFAULT_RESERVED_TOKENS;
      if (round !== quickRound) return;
      const budget = budgetAdvice(s.last, curTokens);
      if (budget) {
        const apply = el('button', { class: 'primary mini', text: L('budget.apply', { n: budget.suggest }) });
        const bmsg = el('div', { class: 'msg' });
        apply.addEventListener('click', async () => {
          apply.disabled = true;
          try {
            await deps.setArg('reserved_memory_tokens', budget.suggest);
            say(bmsg, L('budget.applied', { n: budget.suggest, d: budget.suggest - curTokens }), 'ok');
          } catch (error) { apply.disabled = false; say(bmsg, errorText(lang, error), 'err'); }
        });
        const text = L(budget.all ? 'budget.text' : 'budget.text_more', { m: budget.offered, c: budget.cut, b: budget.budget,
          s: budget.suggest, d: budget.suggest - curTokens });
        items.push(el('div', { class: 'adv-card' },
          el('div', {}, el('b', { class: 'warn', text: L('budget.title', { c: budget.cut }) }), el('p', { text }), bmsg), apply));
      }
      if (s.last?.vectors === 'fallback') {
        items.push(el('div', { class: 'adv-card' },
          el('div', {}, el('b', { class: 'warn', text: L('vectors.title') }), el('p', { text: L('vectors.text') }))));
      }
    }
    homeQuickBar.replaceChildren(...items);
    const rawWorker = await workerReq;
    if (round !== quickRound || !homeQuickBar.isConnected || homeQuickBar.style.display === 'none') return;
    chatCards.appendHomeWorkerCard({
      rawWorker,
      homeQuickBar,
      status: s,
      cid: activeChatId ?? hubConversation,
      isHomeVisible: () => activePrimary === 'home' && homeQuickBar.style.display !== 'none',
      onRefresh: () => void refreshHomeQuick(),
      onUpdateStatusPill: (st, working) => updateStatusPill(st, working ? { ...(lastMeta ?? {}), working } : lastMeta),
    });
  }

  function renderMemSubBar(sub: MemorySub, diagMode: 'traces' | 'working' | 'calls' | 'raw' = 'working'): void {
    activeMemSub = sub;
    if (sub === 'diag') activeDiagMode = diagMode;
    const defs: { key: MemorySub; label: StringKey; ic: IconName; hide?: boolean }[] = [
      { key: 'story', label: 'mem.story', ic: 'book' },
      { key: 'explore', label: 'mem.explore', ic: 'search' },
      { key: 'attention', label: 'mem.attention', ic: 'alert' },
      { key: 'map', label: 'mem.map', ic: 'map', hide: !mapOn },
      { key: 'diag', label: 'mem.diag', ic: 'terminal' },
    ];
    const tabsRow = el('div', { class: 'mem-subtabs' });
    for (const d of defs) {
      if (d.hide) continue;
      const children: (Node | string)[] = [icon(d.ic, 14), L(d.label)];
      if (d.key === 'attention') {
        const badge = el('span', { class: 'nav-badge mem-attn-badge', text: String(attentionCount),
          style: attentionCount > 0 ? '' : 'display:none' });
        children.push(badge);
      }
      const btn = el('button', { class: sub === d.key ? 'on' : '', 'data-memsub': d.key }, ...children);
      btn.addEventListener('click', () => openMemorySub(d.key));
      tabsRow.append(btn);
    }
    const subHead = el('div', { class: 'mem-subhead' },
      el('p', { class: 'mem-subtext', text: L(`mem.${sub}_sub` as StringKey) }));
    if (sub === 'diag') {
      const cid = activeChatId ?? hubConversation;
      const bXray = el('button', { class: diagMode === 'traces' ? 'on' : '', 'data-diag': 'traces', text: L('mem.diag_xray') });
      const bWork = el('button', { class: diagMode === 'working' ? 'on' : '', 'data-diag': 'working', text: L('mem.diag_working') });
      const bCalls = el('button', { class: diagMode === 'calls' ? 'on' : '', 'data-diag': 'calls', text: L('mem.diag_calls') });
      const bRaw = el('button', { class: diagMode === 'raw' ? 'on' : '', 'data-diag': 'raw', text: L('mem.diag_raw') });
      bXray.addEventListener('click', () => openDiag('traces'));
      bWork.addEventListener('click', () => { if (cid) openDiag('working'); });
      bCalls.addEventListener('click', () => openDiag('calls'));
      bRaw.addEventListener('click', () => { if (cid) openDiag('raw'); });
      subHead.append(el('div', { class: 'diag-toggle' }, bXray, bWork, bCalls, bRaw));
    }
    memSubBar.replaceChildren(tabsRow, subHead);
  }

  function openMemorySub(sub: MemorySub, pushHistory = true): void {
    activeMemSub = sub;
    const cid = activeChatId ?? hubConversation;
    notesStudioView.style.display = 'none';
    settingsView.style.display = 'none';
    statusView.style.display = 'none';
    inspectorView.style.display = '';
    settings.bar.style.display = 'none';
    shown = 'inspector';
    root.classList.add('wide');
    setPrimaryNav('memory');
    homeQuickBar.style.display = 'none';
    memSubBar.style.display = '';
    chatCards.stopWorkerAuto();
    renderMemSubBar(sub, 'working');
    if (!cid) {
      inspbar.style.display = 'none';
      inspectorBody.replaceChildren(el('div', { class: 'card muted', text: L('mem.no_chat') }));
      return;
    }
    const target = sub === 'story' ? `/v1/views/c/${cid}/memory`
      : sub === 'explore' ? `/v1/views/c/${cid}/explore`
      : sub === 'attention' ? `/v1/views/c/${cid}/attention`
      : sub === 'map' ? `/v1/views/c/${cid}/map`
      : `/v1/views/c/${cid}/working`;
    if (pushHistory) go(target, null);
    else {
      pendingSection = null;
      void showInspector(target);
    }
  }

  function openNotesStudio(conversation: string | null): void {
    traces.cancel();
    const cid = conversation ?? activeChatId ?? hubConversation;
    inspectorView.style.display = 'none';
    settingsView.style.display = 'none';
    statusView.style.display = 'none';
    notesStudioView.style.display = '';
    settings.bar.style.display = 'none';
    root.classList.add('wide');
    setPrimaryNav('notes');
    if (!cid) {
      notesStudioView.replaceChildren(el('div', { class: 'card muted', text: L('notes.no_chat') }));
      return;
    }
    if (notes.getFor() !== cid || !notesStudioView.childElementCount) {
      notes.buildNotes(cid, notesStudioView, true);
    }
  }

  function syncShellForPath(path: string): void {
    if (!viewsOn) return;
    if (path.startsWith('/v1/views/hub')) {
      setPrimaryNav('home');
      homeQuickBar.style.display = '';
      memSubBar.style.display = 'none';
      inspbar.style.display = visited.length ? '' : 'none';
      void refreshHomeQuick();
      return;
    }
    if (path.startsWith('/v1/views/chats')) {
      setPrimaryNav('home');
      homeQuickBar.style.display = 'none';
      memSubBar.style.display = 'none';
      inspbar.style.display = '';
      return;
    }
    homeQuickBar.style.display = 'none';
    chatCards.stopWorkerAuto();
    if (shown !== 'inspector') return;
    setPrimaryNav('memory');
    memSubBar.style.display = '';
    const isPerson = /\/(person|e)\//.test(path);
    inspbar.style.display = visited.length || isPerson ? '' : 'none';
    if (path.includes('/memory')) renderMemSubBar('story', 'working');
    else if (path.includes('/explore')) renderMemSubBar('explore', 'working');
    else if (path.includes('/attention')) renderMemSubBar('attention', 'working');
    else if (path.includes('/map')) renderMemSubBar('map', 'working');
    else if (path.includes('/working')) renderMemSubBar('diag', 'working');
    else if (path.startsWith('/v1/inspector/calls')) renderMemSubBar('diag', 'calls');
    else if (path.startsWith('/v1/inspector/c/')) {
      const isAttn = pendingSection === 's-attention' || activeMemSub === 'attention';
      renderMemSubBar(isAttn ? 'attention' : 'diag', isAttn ? 'working' : 'raw');
    } else {
      renderMemSubBar(activeMemSub, 'working');
    }
  }

  function selectPrimary(next: PrimaryTab): void {
    if (!viewsOn) {
      select(next === 'settings' ? 'settings' : next === 'home' ? 'status' : 'inspector');
      return;
    }
    closeChatPop();
    if (next === 'home') {
      void goHome();
      return;
    }
    if (next === 'memory') {
      openMemorySub(activeMemSub);
      return;
    }
    if (next === 'notes') {
      openNotesStudio(activeChatId ?? hubConversation);
      return;
    }
    select('settings');
  }

  function buildShell(): void {
    root.classList.add('shell-on');
    legacyHeader.style.display = 'none';
    tabs.style.display = 'none';

    const brand = el('button', { class: 'nmos-brand', 'aria-label': L('nav.home') },
      el('span', { class: 'nmos-logo' }, icon('brand', 18)),
      el('span', { text: 'NMOS' }));
    brand.addEventListener('click', () => selectPrimary('home'));

    chatBtnLabel = el('span', { class: 'chat-lbl', text: L('shell.no_chat') });
    const chatBtn = el('button', { class: 'chat-btn', 'aria-label': L('shell.switch_chat') },
      icon('chat', 14), chatBtnLabel, icon('chevronDown', 14));
    chatSearchInput = el('input', { type: 'search', placeholder: L('shell.search_chat'), 'aria-label': L('shell.search_chat') });
    chatSearchInput.addEventListener('input', () => renderChatOptions(chatSearchInput?.value ?? ''));
    chatListEl = el('div', { class: 'chat-list' });
    const allChatsBtn = el('button', { class: 'mini ghost', text: L('shell.chats_all') });
    allChatsBtn.addEventListener('click', () => {
      closeChatPop();
      notesStudioView.style.display = 'none';
      settingsView.style.display = 'none';
      statusView.style.display = 'none';
      inspectorView.style.display = '';
      settings.bar.style.display = 'none';
      shown = 'inspector';
      go('/v1/views/chats');
    });
    chatPop = el('div', { class: 'chat-pop', style: 'display:none' },
      chatSearchInput, chatListEl, el('div', { class: 'chat-pop-foot' }, allChatsBtn));
    const chatPicker = el('div', { class: 'chat-picker' }, chatBtn, chatPop);
    chatBtn.addEventListener('click', (e) => { e.stopPropagation(); void openChatPop(); });
    chatPop.addEventListener('click', (e) => e.stopPropagation());

    const makeNavBtn = (key: PrimaryTab, ic: IconName, labelKey: StringKey, mobile = false): HTMLButtonElement => {
      const children: (Node | string)[] = [icon(ic, mobile ? 18 : 15), el('span', { text: L(labelKey) })];
      if (key === 'memory') {
        const badge = el('span', { class: 'nav-badge', text: '0', style: 'display:none' });
        attnBadges.push(badge);
        children.push(badge);
      }
      if (key === 'settings') {
        const dot = el('span', { class: 'dirty-dot', style: 'display:none' });
        settingsDirtyDots.push(dot);
        children.push(dot);
      }
      const btn = el('button', { 'data-nav': key }, ...children);
      btn.addEventListener('click', () => selectPrimary(key));
      const list = navButtons.get(key) ?? [];
      list.push(btn);
      navButtons.set(key, list);
      return btn;
    };

    const topNav = el('nav', { class: 'nmos-nav', 'aria-label': 'NMOS' },
      makeNavBtn('home', 'home', 'nav.home'),
      makeNavBtn('memory', 'book', 'nav.memory'),
      makeNavBtn('notes', 'feather', 'nav.notes'),
      makeNavBtn('settings', 'sliders', 'nav.settings'));

    const bottomNav = el('nav', { class: 'nmos-bottomnav', 'aria-label': 'NMOS' },
      makeNavBtn('home', 'home', 'nav.home', true),
      makeNavBtn('memory', 'book', 'nav.memory', true),
      makeNavBtn('notes', 'feather', 'nav.notes', true),
      makeNavBtn('settings', 'sliders', 'nav.settings', true));

    statusPill = el('button', { type: 'button', class: 'status-pill', title: L('shell.status_tip') },
      el('span', { class: 'dot' }), el('span', { class: 'st-txt', text: L('shell.status_ok') }));
    statusPill.addEventListener('click', () => {
      closeChatPop();
      if (!lastConnected) { selectPrimary('settings'); settings.openGroup('connection'); return; }
      openDiag(lastStatusKind === 'err' || lastStatusKind === 'warn' ? 'calls' : 'working');
    });
    close.className = 'nmos-close ghost';
    close.replaceChildren(icon('close', 16));
    close.setAttribute('aria-label', L('close'));
    close.setAttribute('title', L('close'));

    const topbar = el('div', { class: 'nmos-topbar' },
      el('div', { class: 'nmos-topbar-in' },
        brand, chatPicker, topNav,
        el('div', { class: 'nmos-top-right' }, statusPill, language, close)));

    root.prepend(topbar);
    root.append(bottomNav);

    onDocClick = () => { if (chatPopOpen) closeChatPop(); };
    onDocKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      if (settings.cancelModal()) return;
      if (chatPopOpen) { closeChatPop(); return; }
      const rpCancel = inspectorBody.querySelector<HTMLButtonElement>('.rpform button:not(.primary), .rp-note-form button:not(.primary)');
      if (rpCancel) { rpCancel.click(); return; }
      if (factAddCard.style.display !== 'none') {
        factAddCard.style.display = 'none';
        return;
      }
      if (closing) { settings.bar.querySelector<HTMLButtonElement>('button')?.click(); return; }
      close.click();
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKey);
  }

  function select(next: Tab): void {
    if (next !== 'inspector') traces.cancel();
    shown = next;
    notesStudioView.style.display = 'none';
    if (viewsOn && next === 'settings') {
      setPrimaryNav('settings');
      settings.openGroup(settings.getCurrentGroup());
    }
    const views: [Tab, HTMLElement, HTMLElement][] = [
      ['status', statusView, tabStatus], ['inspector', inspectorView, tabInspector], ['settings', settingsView, tabSettings]];
    for (const [name, view, button] of views) {
      view.style.display = name === next ? '' : 'none';
      button.className = name === next ? 'on' : '';
    }
    settings.bar.style.display = next === 'settings' ? '' : 'none';
    root.classList.toggle('has-bar', next === 'settings');
    root.classList.toggle('wide', viewsOn || next === 'inspector');
    updateTopBtn();
    if (next === 'status') void chatCards.refreshStatus();
    if (next === 'inspector') void showInspector();
  }
  tabStatus.addEventListener('click', () => select('status'));
  tabInspector.addEventListener('click', () => select('inspector'));
  tabSettings.addEventListener('click', () => select('settings'));

  /** What a hub block asks the plugin to do itself (PHASE-52 D1, PHASE-59): settings, backup, Author's Note studio. */
  function doAct(act: string): void {
    if (act === 'settings' || act === 'backup') {
      if (act === 'backup') settings.setCurrentGroup('backup');
      select('settings');
      if (act === 'backup') settings.openGroup('backup');
      return;
    }
    if (act === 'retry') return void chatCards.retryFrom(inspectorConversation(inspectorPath));
    if (act === 'notes') {
      const cid = activeChatId ?? hubConversation;
      if (viewsOn) {
        openNotesStudio(cid);
      } else if (cid) {
        notesCard.replaceChildren();
        notes.buildNotes(cid);
        notesCard.style.display = '';
        notesCard.scrollIntoView({ block: 'start' });
      }
    }
  }
  /** The hub again, for the chat open in the host now (PHASE-52/59): from the brand, Home tab, or settings. */
  async function goHome(): Promise<void> {
    visited.length = 0;
    inspectorPath = await hubPath();
    select('inspector');
  }

  /** This chat's tools in one place (PHASE-52 D6, PHASE-59 D5, PHASE-77 scope lock): ON/OFF switch, memory mode, status windows, and risk-badged maintenance. */
  function showChatPage(): void {
    const cid = activeChatId ?? hubConversation;
    if (!cid) {
      chatPage.replaceChildren(el('div', { class: 'card muted', text: L('grp.chat_none') }));
      return;
    }
    actionConversation = cid;
    chatCards.disarm();
    const other = otherChatBanner();
    const isOther = Boolean(other);
    const switchSlot = el('div');
    if (!other) {
      void deps.status().then((s) => chatCards.chatCard(s.enabled, s.connected, () => {
        if (shown === 'settings' && settings.getCurrentGroup() === 'chat' && actionConversation === cid) showChatPage();
      })).then((card) => {
        if (switchSlot.isConnected && actionConversation === cid) switchSlot.replaceChildren(card);
      }).catch(() => {});
    }
    const maintCard = chatCards.buildMaintenanceCard(cid);
    const pinsCard = el('div', { class: 'card' }, el('h2', { text: L('pins.title') }), el('p', { class: 'sub', text: L('pin.sub') }));
    const carryCard = el('div', { class: 'card', style: 'display:none' });
    const cardsWrap = el('div', { class: 'chat-cards-wrap' }, modeCard, statusCard, pinsCard, carryCard, maintCard);

    type LockableCtrl = HTMLButtonElement | HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement;
    const applyScopeLock = (locked: boolean) => {
      cardsWrap.classList.toggle('scope-locked', locked);
      if (locked) cardsWrap.setAttribute('inert', '');
      else cardsWrap.removeAttribute('inert');
      const ctrls = cardsWrap.querySelectorAll<LockableCtrl>('button, input, select, textarea');
      for (const ctrl of Array.from(ctrls)) {
        if (locked) {
          if (!ctrl.disabled) {
            ctrl.disabled = true;
            ctrl.dataset.scopeDisabled = '1';
          }
        } else if (ctrl.dataset.scopeDisabled === '1') {
          ctrl.disabled = false;
          delete ctrl.dataset.scopeDisabled;
        }
      }
    };
    const blockWhenLocked = (e: Event) => {
      if (!cardsWrap.classList.contains('scope-locked')) return;
      e.preventDefault();
      e.stopImmediatePropagation();
    };
    for (const ev of ['click', 'change', 'input', 'submit'] as const) {
      cardsWrap.addEventListener(ev, blockWhenLocked, true);
    }

    const headerNodes: HTMLElement[] = [];
    if (other) {
      headerNodes.push(other);
      const chatLabel = activeChatName || cid.slice(0, 8);
      const lockNotice = el('div', { class: 'scope-lock' });
      const renderLockBanner = () => {
        const locked = unlockedChatId !== cid;
        lockNotice.className = `scope-lock ${locked ? 'locked' : 'unlocked'}`;
        const toggleBtn = el('button', {
          type: 'button',
          class: locked ? 'mini primary scope-lock-btn' : 'mini scope-lock-btn',
          text: L(locked ? 'chat.scope_unlock' : 'chat.scope_relock'),
        });
        toggleBtn.addEventListener('click', () => {
          unlockedChatId = locked ? cid : null;
          renderLockBanner();
        });
        if (locked) {
          lockNotice.replaceChildren(
            el('div', { class: 'scope-lock-body' },
              el('div', { class: 'scope-lock-title' }, icon('lock', 14), el('b', { text: L('chat.scope_locked_title', { name: chatLabel }) })),
              el('div', { class: 'chat-strip-sub', text: L('chat.scope_locked_sub') })),
            toggleBtn);
        } else {
          lockNotice.replaceChildren(
            el('div', { class: 'scope-lock-body' },
              el('div', { class: 'chat-strip-sub', text: L('chat.scope_unlocked', { name: chatLabel }) })),
            toggleBtn);
        }
        applyScopeLock(locked);
      };
      renderLockBanner();
      headerNodes.push(lockNotice);
    } else {
      applyScopeLock(false);
      headerNodes.push(switchSlot);
    }

    chatPage.replaceChildren(...headerNodes, cardsWrap);
    const syncLateLock = () => {
      if (isOther && cardsWrap.isConnected && actionConversation === cid) {
        applyScopeLock(unlockedChatId !== cid);
      }
    };
    void carryPins.showPins(cid, pinsCard).finally(syncLateLock);
    void carryPins.showCarry(cid, carryCard).finally(syncLateLock);
    void chatCards.showMode(cid, loads).finally(syncLateLock);
    void chatCards.showStatusWindows(cid, loads).finally(syncLateLock);
  }

  /** The hub for the chat open in the host (PHASE-52/59): or an explicit chat picked in the top switcher. */
  async function hubPath(explicitConversation?: string): Promise<string> {
    let chat: string | null = null;
    let off = false;
    let allOff = false;
    try { ({ id: chat, off } = await deps.chat.current()); } catch { /* the hub says it does not know the chat */ }
    try { allOff = !(await deps.status()).enabled; } catch { /* the hub says nothing about the switch */ }
    const q = [
      explicitConversation ? `conversation=${encodeURIComponent(explicitConversation)}`
        : (chat ? `chat=${encodeURIComponent(chat)}` : ''),
      off ? 'off=true' : '',
      allOff ? 'all_off=true' : '',
      viewsOn ? 'compact=1' : '',
    ].filter(Boolean).join('&');
    return `/v1/views/hub${q ? `?${q}` : ''}`;
  }

  /** The sidecar's stylesheet for its screens, once per page; one that could load anything is refused. */
  async function viewsStyle(): Promise<void> {
    if (document.getElementById('nmos-views-style')) return;
    try {
      const r = await deps.api<{ css?: unknown }>('GET', '/v1/views/style', undefined, 5000);
      if (typeof r.css === 'string' && !/@import|url\s*\(/i.test(r.css)) {
        document.head.append(el('style', { id: 'nmos-views-style', text: r.css }));
      }
    } catch { /* the pages still read without it */ }
  }

  function applyTarget(target?: PanelTarget): boolean {
    if (!target) return false;
    if (target === 'connection') {
      select('settings');
      if (viewsOn) settings.openGroup('connection');
      return true;
    }
    if (!viewsOn) {
      select('status');
      return true;
    }
    if (target === 'calls') {
      openDiag('calls');
      return true;
    }
    if (target === 'working') {
      if (activeChatId ?? hubConversation) {
        openDiag('working');
      } else {
        select('inspector');
        void showInspector(inspectorPath).then(() => {
          if (activeChatId ?? hubConversation) openDiag('working');
        });
      }
      return true;
    }
    return false;
  }

  function selectWithTarget(next: Tab, target?: PanelTarget): void {
    if (applyTarget(target)) return;
    select(next);
  }

  root.append(repairs.toastEl, topBtn);
  document.body.append(root);
  // A sidecar with the new screens (PHASE-52/59) opens on its unified shell + hub; an older one keeps legacy tabs.
  try {
    const features = (await deps.status()).features;
    viewsOn = !!features?.views;
    mapOn = viewsOn && !!features?.map;
    graphOn = mapOn && !!features?.map_graph;
  } catch { viewsOn = false; }
  if (viewsOn) {
    await viewsStyle();
    inspectorPath = await hubPath();
    if (tab === 'status') tab = 'inspector';
    buildShell();
    settings.groupSettings();
  }
  dirtyReady = true;
  if (!applyTarget(initialTarget)) select(tab);
  await settings.loadAll();
  settings.syncDirtyDots();
  return { root, select: selectWithTarget };
}
