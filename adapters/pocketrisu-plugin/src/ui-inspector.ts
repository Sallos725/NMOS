// Inspector page enhancement, memory map graph, lazy timelines, mark details, and scroll/tab restoration
// extracted from ui.ts (PHASE-74 W2-5).

import { drawGraph, parseGraph } from './graph';
import type { Lang, StringKey } from './i18n';
import {
  inspectorApiPath, inspectorConversation, localTime, markDetail, placeMarks,
  repairAction, safeFragment, sectionTarget, type RepairAction,
} from './inspector';
import {
  el, errorText,
  type InspectorTabCtrl, type Localizer, type PanelDeps, type Place,
} from './ui-dom';

export interface InspectorRepairHooks {
  resetClosers(): void;
  repairControls(action: RepairAction): Node[];
  bindBulkMarks(page: DocumentFragment): void;
  buildFactAdd(conversation: string): Promise<void>;
}

export interface InspectorHelpersContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  root: HTMLElement;
  inspectorBody: HTMLElement;
  factAddCard: HTMLElement;
  repairs: InspectorRepairHooks;
  getInspectorPath(): string;
  isGraphOn(): boolean;
  scrollPanelTop(top?: number): void;
  go(path: string, section?: string | null): void;
}

export interface InspectorHelpers {
  place(): Place;
  restore(at: Place): void;
  enhance(page: DocumentFragment): void;
  loadGraph(box: HTMLElement, note: HTMLElement, everyone: boolean): Promise<void>;
  loadTimeline(box: HTMLElement, span: string): Promise<void>;
  showMark(mark: Element): void;
  focusTab(sectionId: string): boolean;
  selectTabSection(sectionId: string): boolean;
  resetTabCtrl(): void;
}

export function createInspectorHelpers(ctx: InspectorHelpersContext): InspectorHelpers {
  const { deps, lang, L, root, inspectorBody, factAddCard, repairs } = ctx;
  let inspectorTabCtrl: InspectorTabCtrl | null = null;
  interface ExploreFilterState {
    activeCat: string;
    query: string;
    selectedWho: string;
    includeCanon: boolean;
  }
  const exploreState = new Map<string, ExploreFilterState>();
  let exploreSearchTimer: ReturnType<typeof setTimeout> | null = null;
  const clearExploreTimer = () => {
    if (exploreSearchTimer !== null) {
      clearTimeout(exploreSearchTimer);
      exploreSearchTimer = null;
    }
  };

  function place(): Place {
    const open = Array.from(inspectorBody.querySelectorAll<HTMLDetailsElement>('details[id]')).filter((d) => d.open);
    return { path: ctx.getInspectorPath(), scroll: root.scrollTop, open: open.map((d) => d.id),
      tab: inspectorTabCtrl ? inspectorTabCtrl.getState() : null };
  }

  function restore(at: Place): void {
    if (inspectorTabCtrl && at.tab) {
      inspectorTabCtrl.setState(at.tab);
      if (at.tab === '__all__') {
        for (const d of Array.from(inspectorBody.querySelectorAll<HTMLDetailsElement>('details[id]'))) d.open = at.open.includes(d.id);
      }
    } else {
      for (const d of Array.from(inspectorBody.querySelectorAll<HTMLDetailsElement>('details[id]'))) d.open = at.open.includes(d.id);
    }
    root.scrollTop = at.scroll;
  }

  async function loadGraph(box: HTMLElement, note: HTMLElement, everyone: boolean): Promise<void> {
    const from = ctx.getInspectorPath();
    const conv = /^\/v1\/views\/c\/[^/]+\/map(?:\?|$)/.test(from) ? inspectorConversation(from) : null;
    if (!conv) return void box.replaceWith(note);
    const focus = /\?focus=([0-9a-f-]{36})$/i.exec(from)?.[1];
    box.replaceChildren(el('div', { class: 'muted', text: L('insp.loading') }));
    try {
      const query = [focus ? `focus=${focus}` : '', everyone ? 'all=1' : '', lang === 'en' ? 'lang=en' : ''].filter(Boolean).join('&');
      const raw = await deps.api<unknown>('GET', `/v1/views/c/${conv}/map/graph${query ? `?${query}` : ''}`, undefined, 15_000);
      if (!box.isConnected || ctx.getInspectorPath() !== from) return; // the reader moved on
      const graph = parseGraph(raw);
      if (!graph?.edges.length) return void box.replaceWith(note);
      drawGraph(box, graph, (entity) => ctx.go(`/v1/views/c/${conv}/map?focus=${entity}`), (all) => void loadGraph(box, note, all), {
        labels: {
          search: L('graph.search'),
          zoomIn: L('graph.zoom_in'),
          zoomOut: L('graph.zoom_out'),
          filterAll: L('graph.filter_all'),
          filterSetting: L('graph.filter_setting'),
          filterStory: L('graph.filter_story'),
          filterChanged: L('graph.filter_changed'),
          filterSplit: L('graph.filter_split'),
          openPerson: L('graph.open_person'),
          focusPerson: L('graph.focus_person'),
          noTies: L('graph.no_ties'),
        },
        openPerson: (entity) => ctx.go(`/v1/views/c/${conv}/person/${entity}`),
      });
    } catch {
      if (box.isConnected) box.replaceWith(note); // the lines below hold the same
    }
  }

  async function loadTimeline(box: HTMLElement, span: string): Promise<void> {
    const from = ctx.getInspectorPath();
    box.dataset.state = 'loading';
    box.replaceChildren(el('div', { class: 'muted', text: L('insp.loading') }));
    try {
      // the status window's lanes (PHASE-39) are their own part; every other lazy box is the cast's timeline
      const asked = box.classList.contains('tl-status') ? 'part=status' : 'part=timeline';
      const query = [asked, span ? `span=${span}` : '', lang === 'en' ? 'lang=en' : ''].filter(Boolean).join('&');
      const r = await deps.api<{ html: string }>('GET', `${from}?${query}`, undefined, 15_000);
      if (!box.isConnected || ctx.getInspectorPath() !== from) return; // the reader moved on
      const part = safeFragment(r.html);
      placeMarks(part);
      box.replaceChildren(part);
      box.dataset.state = 'loaded';
    } catch (error) {
      if (!box.isConnected) return;
      delete box.dataset.state; // opening the section again retries
      box.replaceChildren(el('div', { class: 'card err', text: errorText(lang, error) }));
    }
  }

  // A tapped mark shows its detail right under its lane; one detail at a time, replaced, never piled up.
  function showMark(mark: Element): void {
    const timeline = mark.closest('.tl');
    const row = mark.closest('.tl-row');
    if (!timeline || !row) return;
    timeline.querySelector('.tl-card')?.remove();
    if (mark.classList.contains('sel')) return void mark.classList.remove('sel'); // a second tap closes it
    for (const on of Array.from(timeline.querySelectorAll('.sel'))) on.classList.remove('sel');
    mark.classList.add('sel');
    row.after(markDetail(mark, { canon: L('tl.canon'), owner: L('tl.owner') }));
  }

  /** Adapt a page to the panel: times in the viewer's zone, the character links as a drop-down. */
  function enhance(page: DocumentFragment): void {
    const inspectorPath = ctx.getInspectorPath();
    clearExploreTimer();
    repairs.resetClosers();
    inspectorTabCtrl = null;
    // The chat list's search box (PHASE-52 D7): the sidecar marks where; the sanitizer keeps no input of its own.
    for (const slot of Array.from(page.querySelectorAll('.v-filter'))) {
      const box = el('input', { type: 'search', placeholder: L('chats.search'), 'aria-label': L('chats.search') });
      box.addEventListener('input', () => {
        const q = box.value.trim().toLowerCase();
        for (const row of Array.from(inspectorBody.querySelectorAll<HTMLElement>('.v-chat'))) {
          row.style.display = !q || (row.textContent ?? '').toLowerCase().includes(q) ? '' : 'none';
        }
      });
      slot.append(box);
    }
    // Story document search & open-thread kind filter (#4): injected client-side so sanitizer stays untouched.
    if (inspectorPath.includes('/memory')) {
      const docMain = page.querySelector<HTMLElement>('.v-doc-main') ?? page.querySelector<HTMLElement>('.v-doc');
      if (docMain) {
        const docInput = el('input', { type: 'search', placeholder: L('mem.search_doc'), 'aria-label': L('mem.search_doc') });
        const emptyNote = el('p', { class: 'v-note doc-search-empty', style: 'display:none', text: L('mem.search_empty') });
        const searchBar = el('div', { class: 'doc-search-bar' }, docInput, emptyNote);
        let threadKind = 'all';
        const applyDocFilter = () => {
          const q = docInput.value.trim().toLowerCase();
          const active = q.length > 0 || threadKind !== 'all';
          let visibleSecs = 0;
          for (const sec of Array.from(inspectorBody.querySelectorAll<HTMLElement>('.v-sec'))) {
            const isOpenSec = sec.id === 's-open';
            for (const det of Array.from(sec.querySelectorAll<HTMLDetailsElement>('details.v-more'))) {
              if (active) {
                if (!('wasOpen' in det.dataset)) det.dataset.wasOpen = det.open ? '1' : '0';
                det.open = true;
              } else if ('wasOpen' in det.dataset) {
                det.open = det.dataset.wasOpen === '1';
                delete det.dataset.wasOpen;
              }
            }
            const rows = Array.from(sec.querySelectorAll<HTMLElement>('.v-line, .v-ev'));
            if (!rows.length) {
              const show = !q || (sec.textContent ?? '').toLowerCase().includes(q);
              sec.style.display = show ? '' : 'none';
              if (show) visibleSecs += 1;
              continue;
            }
            let shownRows = 0;
            for (const row of rows) {
              const textOk = !q || (row.textContent ?? '').toLowerCase().includes(q);
              const kindOk = !isOpenSec || threadKind === 'all' || !!row.querySelector(`.v-tag.k-${threadKind}`);
              const show = textOk && kindOk;
              row.style.display = show ? '' : 'none';
              if (show) shownRows += 1;
            }
            const showSec = shownRows > 0 || (!active && !isOpenSec);
            sec.style.display = showSec ? '' : 'none';
            if (showSec) visibleSecs += 1;
          }
          emptyNote.style.display = active && visibleSecs === 0 ? '' : 'none';
        };
        docInput.addEventListener('input', applyDocFilter);
        docMain.prepend(searchBar);
        const openSec = page.querySelector<HTMLElement>('#s-open');
        if (openSec) {
          const kinds = (['promise', 'goal', 'threat', 'question', 'debt'] as const)
            .filter((k) => openSec.querySelector(`.v-tag.k-${k}`));
          if (kinds.length > 1) {
            const chips = el('div', { class: 'filter-chips' });
            const btns: HTMLButtonElement[] = [];
            for (const k of ['all', ...kinds] as const) {
              const b = el('button', { type: 'button', class: `filter-chip${k === 'all' ? ' on' : ''}`,
                'data-th-kind': k, text: L(`mem.filter_${k}` as StringKey) });
              b.addEventListener('click', () => {
                threadKind = k;
                for (const x of btns) x.classList.toggle('on', x.dataset.thKind === k);
                applyDocFilter();
              });
              btns.push(b);
              chips.append(b);
            }
            const h2 = openSec.querySelector('.v-h2');
            if (h2) h2.after(chips); else openSec.prepend(chips);
          }
        }
      }
    }
    // PHASE-69 S1 + PHASE-77: Memory Explorer interactive toolbar (persistent filters, cached haystack, adaptive debounce).
    if (inspectorPath.includes('/explore')) {
      const slot = page.querySelector<HTMLElement>('.v-exp-toolbar-slot');
      const cards = Array.from(page.querySelectorAll<HTMLElement>('.v-exp-card'));
      const sections = Array.from(page.querySelectorAll<HTMLElement>('.v-sec[data-cat]'));
      if (slot) {
        const CATS = ['facts', 'pairs', 'threads', 'epistemic', 'items', 'entities', 'canon'] as const;
        const DEBOUNCE_CARD_THRESHOLD = 40;
        const DEBOUNCE_MS = 140;
        const convId = inspectorConversation(inspectorPath);
        const whoCounts = new Map<string, number>();
        const cardHaystack = new WeakMap<HTMLElement, string>();
        const cardWho = new WeakMap<HTMLElement, Set<string>>();
        let canonCount = 0;
        let nonCanonStoryCount = 0;
        for (const c of cards) {
          cardHaystack.set(c, (c.textContent ?? '').toLowerCase());
          const isCanon = c.getAttribute('data-canon') === '1';
          if (isCanon) canonCount += 1;
          else if (['facts', 'pairs', 'items'].includes(c.getAttribute('data-cat') ?? '')) nonCanonStoryCount += 1;
          const rawWho = c.getAttribute('data-who') ?? '';
          const whoSet = new Set<string>();
          for (const w of rawWho.split('|')) {
            const name = w.trim();
            if (name) {
              whoSet.add(name);
              whoCounts.set(name, (whoCounts.get(name) ?? 0) + 1);
            }
          }
          cardWho.set(c, whoSet);
        }
        const presentCats = CATS.filter((k) => cards.some((c) => c.getAttribute('data-cat') === k));
        const saved = convId ? exploreState.get(convId) : undefined;
        let activeCat = saved && (saved.activeCat === 'all' || (presentCats as readonly string[]).includes(saved.activeCat))
          ? saved.activeCat : 'all';
        let includeCanon = saved ? saved.includeCanon : (canonCount > 0 && nonCanonStoryCount === 0);
        const catBtns = new Map<string, HTMLButtonElement>();
        const chipsRow = el('div', { class: 'filter-chips' });
        for (const k of ['all', ...presentCats] as const) {
          const btn = el('button', { type: 'button', class: `filter-chip${k === activeCat ? ' on' : ''}`,
            'data-exp-cat': k, text: L(`exp.cat_${k}` as StringKey) });
          btn.addEventListener('click', () => {
            activeCat = k;
            for (const [ck, b] of catBtns) b.classList.toggle('on', ck === k);
            applyExploreFilter();
            if (root.scrollTop > 220) ctx.scrollPanelTop(0);
          });
          catBtns.set(k, btn);
          chipsRow.append(btn);
        }
        const searchInput = el('input', { type: 'search', placeholder: L('exp.search'), 'aria-label': L('exp.search') });
        if (saved?.query) searchInput.value = saved.query;
        const controls = el('div', { class: 'exp-controls' }, searchInput);
        const whoNames = Array.from(whoCounts.entries())
          .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
          .map(([name]) => name);
        let whoSelect: HTMLSelectElement | null = null;
        if (whoNames.length) {
          whoSelect = el('select', { class: 'exp-who', 'aria-label': L('exp.who_label') },
            el('option', { value: '', text: L('exp.who_all') }),
            ...whoNames.map((name) => el('option', { value: name, text: name })));
          if (saved?.selectedWho && whoNames.includes(saved.selectedWho)) whoSelect.value = saved.selectedWho;
          whoSelect.addEventListener('change', () => applyExploreFilter());
          controls.append(whoSelect);
        }
        if (canonCount > 0) {
          const canonBtn = el('button', { type: 'button',
            class: `filter-chip exp-canon-toggle${includeCanon ? ' on' : ''}`,
            text: L('exp.include_canon', { n: canonCount }) });
          canonBtn.addEventListener('click', () => {
            includeCanon = !includeCanon;
            canonBtn.classList.toggle('on', includeCanon);
            applyExploreFilter();
          });
          controls.append(canonBtn);
        }
        if (convId) {
          const addBtn = el('button', { type: 'button', class: 'primary mini exp-add', text: L('exp.add_fact') });
          addBtn.addEventListener('click', () => {
            if (factAddCard.style.display !== 'none') {
              factAddCard.style.display = 'none';
              return;
            }
            factAddCard.style.display = '';
            void repairs.buildFactAdd(convId);
            factAddCard.scrollIntoView({ block: 'nearest' });
          });
          controls.append(addBtn);
        }
        const emptyNote = el('div', { class: 'exp-empty', style: 'display:none', text: L('exp.empty') });
        const toolbar = el('div', { class: 'exp-toolbar' }, chipsRow, controls);
        slot.replaceChildren(toolbar, emptyNote);

        const applyExploreFilter = () => {
          clearExploreTimer();
          const q = searchInput.value.trim().toLowerCase();
          const selectedWho = whoSelect?.value ?? '';
          if (convId) {
            exploreState.set(convId, { activeCat, query: searchInput.value, selectedWho, includeCanon });
          }
          const perCat = new Map<string, number>();
          let totalMatchingAll = 0;
          let visibleTotal = 0;
          for (const card of cards) {
            const cat = card.getAttribute('data-cat') ?? '';
            const isCanon = card.getAttribute('data-canon') === '1';
            const whoOk = !selectedWho || (cardWho.get(card)?.has(selectedWho) ?? false);
            const textOk = !q || (cardHaystack.get(card) ?? '').includes(q);
            const canonOkForAll = includeCanon || !isCanon;
            if (whoOk && textOk && (cat === 'canon' || canonOkForAll)) {
              perCat.set(cat, (perCat.get(cat) ?? 0) + 1);
              totalMatchingAll += 1;
            }
            const catOk = activeCat === 'all' || cat === activeCat;
            const canonOk = activeCat === 'canon' || includeCanon || !isCanon;
            const show = catOk && canonOk && whoOk && textOk;
            card.style.display = show ? '' : 'none';
            if (show) visibleTotal += 1;
          }
          for (const [k, btn] of catBtns) {
            const n = k === 'all' ? totalMatchingAll : (perCat.get(k) ?? 0);
            btn.textContent = `${L(`exp.cat_${k}` as StringKey)} (${n})`;
          }
          for (const sec of sections) {
            const cat = sec.getAttribute('data-cat') ?? '';
            const secCards = cards.filter((c) => c.getAttribute('data-cat') === cat);
            const shown = secCards.filter((c) => c.style.display !== 'none').length;
            const catOk = activeCat === 'all' || cat === activeCat;
            const hasActiveFilter = q.length > 0 || selectedWho.length > 0 || activeCat !== 'all';
            sec.style.display = catOk && (shown > 0 || (!hasActiveFilter && secCards.length === 0)) ? '' : 'none';
            const badge = sec.querySelector('.v-h2 .v-n');
            if (badge) badge.textContent = String(shown);
          }
          emptyNote.style.display = cards.length > 0 && visibleTotal === 0 ? '' : 'none';
        };
        searchInput.addEventListener('input', () => {
          if (cards.length < DEBOUNCE_CARD_THRESHOLD || searchInput.value.trim() === '') {
            applyExploreFilter();
            return;
          }
          clearExploreTimer();
          exploreSearchTimer = setTimeout(() => {
            exploreSearchTimer = null;
            applyExploreFilter();
          }, DEBOUNCE_MS);
        });
        searchInput.addEventListener('keydown', (e) => {
          if (e.key === 'Enter') applyExploreFilter();
        });
        applyExploreFilter();
      }
    }
    // Model calls log filter (#1): All / Failed only chips above the calls table.
    if (inspectorPath.startsWith('/v1/inspector/calls')) {
      const tbl = page.querySelector('table');
      const rows = tbl ? Array.from(tbl.querySelectorAll<HTMLTableRowElement>('tbody tr')) : [];
      if (tbl && rows.length) {
        let fails = 0;
        for (const tr of rows) {
          const outcome = (tr.children[2]?.textContent ?? '').trim().toLowerCase();
          const isOk = outcome === 'ok' || outcome === '성공';
          if (!isOk) { tr.classList.add('call-fail'); fails += 1; }
        }
        const allBtn = el('button', { type: 'button', class: 'filter-chip on', text: L('calls.filter_all', { n: rows.length }) });
        const failBtn = el('button', { type: 'button', class: 'filter-chip', text: L('calls.filter_fail', { n: fails }) });
        const setFailOnly = (only: boolean) => {
          allBtn.classList.toggle('on', !only);
          failBtn.classList.toggle('on', only);
          for (const tr of rows) tr.style.display = only && !tr.classList.contains('call-fail') ? 'none' : '';
        };
        allBtn.addEventListener('click', () => setFailOnly(false));
        failBtn.addEventListener('click', () => setFailOnly(true));
        tbl.before(el('div', { class: 'filter-chips' }, allBtn, failBtn));
      }
    }
    // The timeline is asked for only when its section is opened, so a chat page never holds it unasked (an iPhone's
    // Safari reloads a page under memory pressure; PHASE-32 step 3). The listener goes with the page it is on.
    for (const box of Array.from(page.querySelectorAll<HTMLElement>('details > .tl-lazy'))) {
      const section = box.parentElement as HTMLDetailsElement;
      section.addEventListener('toggle', () => {
        if (section.open && !box.dataset.state) void loadTimeline(box, '');
      });
    }
    // PHASE-72 S2: Raw Inspector section tabs (turns p.toc + details[id^="s-"] into single-section tabs + Show-all toggle).
    const toc = page.querySelector<HTMLElement>('p.toc');
    const detailSecs = Array.from(page.querySelectorAll<HTMLDetailsElement>('details[id^="s-"]'));
    if (toc && detailSecs.length >= 2) {
      const secById = new Map(detailSecs.map((d) => [d.id, d]));
      const tocLinks = Array.from(toc.querySelectorAll<HTMLAnchorElement>('a')).filter((a) => {
        const sid = sectionTarget(a.getAttribute('href'));
        return Boolean(sid && secById.has(sid));
      });
      if (tocLinks.length >= 2) {
        const defaultOpen = new Set(detailSecs.filter((d) => d.open).map((d) => d.id));
        let showAll = false;
        let activeId = (detailSecs.find((d) => d.open) ?? detailSecs[0])!.id;
        const toggleBtn = el('button', { type: 'button', class: 'mini toc-all' });
        toc.classList.add('insp-tabs');
        toc.setAttribute('role', 'tablist');
        for (const a of tocLinks) a.setAttribute('role', 'tab');
        toc.replaceChildren(...tocLinks, toggleBtn);
        const triggerLazy = (d: HTMLDetailsElement) => {
          const lazyBox = d.querySelector<HTMLElement>(':scope > .tl-lazy');
          if (lazyBox && !lazyBox.dataset.state) void loadTimeline(lazyBox, '');
        };
        const renderTabs = () => {
          for (const d of detailSecs) {
            if (showAll) {
              d.style.display = '';
              d.open = defaultOpen.has(d.id) || d.id === activeId;
            } else {
              const on = d.id === activeId;
              d.style.display = on ? '' : 'none';
              if (on) {
                d.open = true;
                triggerLazy(d);
              }
            }
          }
          for (const a of tocLinks) {
            const on = !showAll && sectionTarget(a.getAttribute('href')) === activeId;
            a.classList.toggle('on', on);
            a.setAttribute('aria-selected', on ? 'true' : 'false');
          }
          toggleBtn.textContent = L(showAll ? 'insp.tab_one' : 'insp.tab_all');
          toggleBtn.classList.toggle('on', showAll);
          toggleBtn.setAttribute('aria-pressed', showAll ? 'true' : 'false');
        };
        toggleBtn.addEventListener('click', () => {
          showAll = !showAll;
          renderTabs();
        });
        inspectorTabCtrl = {
          getState: () => (showAll ? '__all__' : activeId),
          setState: (state) => {
            if (state === '__all__') {
              showAll = true;
            } else if (secById.has(state)) {
              showAll = false;
              activeId = state;
            }
            renderTabs();
          },
          focus: (sectionId) => {
            if (!secById.has(sectionId)) return false;
            activeId = sectionId;
            renderTabs();
            return true;
          },
          selectSection: (sectionId) => {
            if (showAll || !secById.has(sectionId)) return false;
            activeId = sectionId;
            renderTabs();
            const secEl = secById.get(sectionId)!;
            const secTop = secEl.getBoundingClientRect().top;
            const tocBot = toc.getBoundingClientRect().bottom;
            if (secTop < tocBot) ctx.scrollPanelTop(Math.max(0, root.scrollTop + secTop - tocBot - 10));
            return true;
          },
        };
        renderTabs();
      }
    }
    // The memory map's drawing (PHASE-55 step 6): drawn here from data, in place of the note that sends a reader to a
    // browser for it; asked for after the page shows, so the lines never wait on it.
    const note = ctx.isGraphOn() ? page.querySelector<HTMLElement>('.v-graph-note') : null;
    if (note) {
      const box = el('div', { class: 'v-graph panel' });
      note.replaceWith(box);
      void loadGraph(box, note, false);
    }
    for (const spot of Array.from(page.querySelectorAll('span.rp[data-repair]'))) {
      const action = repairAction(spot.getAttribute('data-repair'));
      if (!action) continue;
      spot.replaceChildren(...repairs.repairControls(action));
      if (action.kind === 'fact_retract' && spot.closest('#s-facts') && !spot.closest('details.fold')
          && !spot.closest('[data-canon="1"]')
          && !spot.parentElement?.querySelector('[data-repair^="fact_hidden:"]')) {
        const hid = el('span', { class: 'rp' });
        hid.replaceChildren(...repairs.repairControls({ kind: 'fact_hidden', item: action.item, extra: null }));
        spot.after(hid);
      }
    }
    // PHASE-71 S4: group populated repair buttons in Raw Inspector table cells into a dedicated action row below text/chips.
    for (const td of Array.from(page.querySelectorAll('td'))) {
      const rps = Array.from(td.children).filter(
        (c): c is HTMLElement => c.matches('span.rp') && c.childElementCount > 0,
      );
      if (!rps.length) continue;
      const hasContent = Array.from(td.childNodes).some((n) => (
        (n.nodeType === 3 && (n.textContent ?? '').trim().length > 0)
        || (n.nodeType === 1 && !(n as Element).matches('span.rp, span.rq'))
      ));
      const bar = el('div', { class: hasContent ? 'rp-bar has-sep' : 'rp-bar' });
      bar.append(...rps);
      td.append(bar);
    }
    repairs.bindBulkMarks(page);
    for (const span of Array.from(page.querySelectorAll('span.ts[title]'))) {
      const shown = localTime(span.getAttribute('title') ?? '', lang);
      if (!shown) continue;
      span.textContent = shown.text;
      span.setAttribute('title', shown.title);
    }
    const who = page.querySelector('p.who');
    if (!who) return;
    const name = who.querySelector('span')?.textContent ?? '';
    const picker = el('select', { 'aria-label': name });
    for (const choice of Array.from(who.querySelectorAll('a, b'))) {
      const path = choice.tagName === 'B' ? inspectorPath : inspectorApiPath(choice.getAttribute('href'));
      if (path) picker.append(el('option', { value: path, text: choice.textContent ?? '', selected: choice.tagName === 'B' }));
    }
    picker.addEventListener('change', () => ctx.go(picker.value));
    who.replaceChildren(el('span', { class: 'muted', text: name }), picker);
  }

  return {
    place,
    restore,
    enhance,
    loadGraph,
    loadTimeline,
    showMark,
    focusTab: (sectionId) => inspectorTabCtrl?.focus(sectionId) ?? false,
    selectTabSection: (sectionId) => inspectorTabCtrl?.selectSection(sectionId) ?? false,
    resetTabCtrl: () => {
      clearExploreTimer();
      inspectorTabCtrl = null;
    },
  };
}
