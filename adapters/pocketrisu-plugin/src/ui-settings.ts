// Settings form cards, status parser rules, save/load/dirty tracking, model-change modal,
// and 2-column group layout extracted from ui.ts (PHASE-74 W2-5).

import { bodyOf, EFFORTS, effortOf, isOpenRouter, showBody, withEffort } from './extrabody';
import {
  combinedTimeoutTooLong, configBody, connArgs, DEFAULT_DEADLINE_MS, DEFAULT_EMBED_MAX_CHUNKS,
  DEFAULT_KEEP_RECENT_TURNS, DEFAULT_RERANK_TIMEOUT_MS, DEFAULT_RESERVED_TOKENS, dirtySections,
  EMBED_CHUNK_CHARS, EMBED_WAIT_MARGIN_MS, embedChunkChars, embedWaitTooLong, endpointForKey, fillProject,
  isVertexEndpoint, MAX_DEADLINE_MS, MAX_EMBED_MAX_CHUNKS, MAX_KEEP_RECENT_TURNS, MAX_RERANK_TIMEOUT_MS,
  MIN_EMBED_MAX_CHUNKS, MIN_KEEP_RECENT_TURNS, MIN_RERANK_TIMEOUT_MS, modelChange, PANEL_MAX_RESERVED_TOKENS,
  presetUrl, serviceAccountProject, trimArgs, VERTEX_URL, type FormValues, type Section,
} from './form';
import type { Lang, StringKey } from './i18n';
import { icon, type IconName } from './icons';
import { parserBindings, parserDraft, presetRules, type ParserPreset } from './parser-form';
import {
  el, EMBED_PRESETS, errorText, field, GROUPS, LLM_PRESETS, PARSER_EXAMPLE, presetIndex, say,
  SECTION_TITLE, type Group, type Localizer, type PanelDeps, type Preset, type ServerConfig,
} from './ui-dom';

export interface SettingsContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  settingsView: HTMLElement;
  statusView: HTMLElement;
  chatPage: HTMLElement;
  isViewsOn(): boolean;
  isDirtyReady(): boolean;
  getSettingsDirtyDots(): HTMLSpanElement[];
  refreshStatus(): Promise<void>;
  showChatPage(): void;
}

export interface SettingsController {
  bar: HTMLElement;
  dirty(): Section[];
  parserDirty(): boolean;
  update(message?: { text: string; kind: 'ok' | 'err' | 'warn' | 'muted' }): void;
  restoreBar(refresh?: boolean): void;
  loadAll(): Promise<void>;
  saveAll(): Promise<boolean>;
  syncDirtyDots(): void;
  groupSettings(): void;
  openGroup(group: Group): void;
  getCurrentGroup(): Group;
  setCurrentGroup(group: Group): void;
  cancelModal(): boolean;
  clearModalCancel(): void;
}

const SECTION_TO_GROUP: Record<Section, Group> = {
  conn: 'connection', llm: 'models', emb: 'models', rerank: 'models', tune: 'memory', trim: 'memory',
};

const GROUP_ICONS: Record<Group, IconName> = {
  chat: 'chat', connection: 'plug', models: 'cpu', memory: 'database', rules: 'shield', display: 'eye', backup: 'archive',
};

export function createSettingsController(ctx: SettingsContext): SettingsController {
  const { deps, lang, L, settingsView, statusView, chatPage } = ctx;
  let currentGroup: Group = 'chat';
  let activeModalCancel: (() => void) | null = null;

  // --- settings in 2-column groups (PHASE-59 D5): containers built early so syncDirtyDots can read groupList ---
  const groupList = el('div', { class: 'groups' });
  const settingsPane = el('div', { class: 'settings-pane' });
  const settingsShell = el('div', { class: 'settings-shell' }, groupList, settingsPane);

  // --- settings tab: progress display (applied at once: it may ask PocketRisu for a permission) --
  const hudBox = el('input', { type: 'checkbox' });
  const hudMsg = el('div', { class: 'msg' });
  hudBox.addEventListener('change', async () => {
    hudBox.disabled = true;
    try {
      if (!hudBox.checked) {
        await deps.hud.disable();
        return say(hudMsg, L('hud.off'), 'muted');
      }
      const result = await deps.hud.enable();
      hudBox.checked = result === 'on';
      if (result === 'on') say(hudMsg, L('hud.on'), 'ok');
      else say(hudMsg, L(result === 'denied' ? 'hud.denied' : 'hud.unsupported'), 'warn');
    } catch (error) {
      say(hudMsg, errorText(lang, error), 'err');
    } finally {
      hudBox.disabled = false;
    }
  });
  settingsView.append(el('div', { class: 'card' },
    el('h2', { text: L('hud.title') }), el('p', { class: 'sub', text: L('hud.sub') }),
    el('div', { class: 'check' }, hudBox, el('span', { text: L('hud.toggle') })), hudMsg));

  // --- settings tab: fields ---------------------------------------------------------------------
  const url = el('input', { spellcheck: 'false' });
  const route = el('select', {}, ...['auto', 'direct', 'server'].map((v) => el('option', { value: v, text: v })));
  const injectRole = el('select', {},
    el('option', { value: 'system', text: L('conn.inject_role_system') }),
    el('option', { value: 'user', text: L('conn.inject_role_user') }));
  const enabled = el('input', { type: 'checkbox' });
  const reserved = el('input', { type: 'number', min: 100, max: PANEL_MAX_RESERVED_TOKENS });
  const deadline = el('input', { type: 'number', min: 200, max: MAX_DEADLINE_MS, step: 100 });
  const token = el('input', { type: 'password', placeholder: L('conn.token_placeholder'), autocomplete: 'off' });
  let install: string | null = null;  // what the sidecar says it is (`bundle`): the Ollama preset's address
  settingsView.append(el('div', { class: 'card' },
    el('h2', { text: L('conn.title') }), el('p', { class: 'sub', text: L('conn.sub') }),
    field(L('conn.url'), url), field(L('conn.token'), token),
    el('div', { class: 'row' }, field(L('conn.route'), route), field(L('conn.inject_role'), injectRole), field(L('conn.budget'), reserved), field(L('conn.deadline'), deadline)),
    el('div', { class: 'check' }, enabled, el('span', { text: L('conn.enabled') })),
    el('p', { class: 'sub', text: L('conn.hint') }), el('p', { class: 'sub', text: L('conn.inject_role_hint') }), el('p', { class: 'sub', text: L('conn.deadline_hint') })));

  function modelSection(kind: 'llm' | 'embeddings', title: StringKey, sub: StringKey, presets: Preset[],
    onPreset?: (p: Preset) => void, extra?: { nodes: Node[]; test(): Record<string, unknown> | null }) {
    const preset = el('select', {}, ...presets.map((p, i) => el('option', { value: String(i),
      text: p.label.includes('.') ? L(p.label as StringKey) : p.label })));
    const endpoint = el('input', { placeholder: 'https://…/v1', spellcheck: 'false' });
    const model = el('input', { placeholder: L(kind === 'llm' ? 'model.llm_placeholder' : 'model.emb_placeholder'), spellcheck: 'false' });
    const list = el('select', { style: 'display:none' });
    const key = el('input', { type: 'password', placeholder: L('model.key_placeholder'), autocomplete: 'off' });
    const msg = el('div', { class: 'msg' });
    const load = el('button', { text: L('model.load') });
    const test = el('button', { text: L('model.test') });
    // Vertex only (ADR 0022 amendment 1): pick the service-account key file instead of pasting it. LLM section only,
    // since the sidecar refuses a JSON key for embeddings.
    const keyFile = el('input', { type: 'file', accept: '.json,application/json', style: 'display:none' });
    const pickKey = el('button', { text: L('model.key_file'), style: 'display:none' });
    const syncPickKey = () => {
      pickKey.style.display = kind === 'llm' && isVertexEndpoint(endpoint.value) ? '' : 'none';
    };
    pickKey.addEventListener('click', () => keyFile.click());
    keyFile.addEventListener('change', async () => {
      const file = keyFile.files?.[0];
      keyFile.value = '';  // picking the same file again fires `change` again
      if (!file) return;
      let text: string;
      try { text = (await file.text()).trim(); } catch (error) { return say(msg, errorText(lang, error), 'err'); }
      const project = serviceAccountProject(text);
      if (!project) return say(msg, L('model.key_file_bad'), 'err');
      const vertexModel = presets.find((p) => p.url === VERTEX_URL)?.model;
      key.value = text;
      endpoint.value = endpointForKey(endpoint.value, text);
      preset.value = String(presetIndex(presets, endpoint.value));
      if (!model.value.trim().startsWith('google/') && vertexModel) model.value = vertexModel;
      update();
      say(msg, L('model.key_file_ok', { project }), 'ok');
      load.click();  // the file is all a Vertex user needs to give: list the models right away
    });
    preset.addEventListener('change', () => {
      const p = presets[Number(preset.value)] as Preset;
      if (p.url !== 'custom') endpoint.value = fillProject(presetUrl(p.url, install), key.value);
      if (p.model) model.value = p.model;
      if (!p.url) model.value = '';
      say(msg, p.hint ? L(p.hint) : p.url.includes('{project}') ? L('model.vertex_hint') : '');
      onPreset?.(p);
      syncPickKey();
      update();
    });
    endpoint.addEventListener('input', syncPickKey);
    key.addEventListener('input', () => { endpoint.value = fillProject(endpoint.value, key.value); });
    list.addEventListener('change', () => { model.value = list.value; update(); });
    load.addEventListener('click', async () => {
      say(msg, L('model.loading'));
      try {
        const r = await deps.api<{ ok: boolean; models: string[]; error?: string }>('POST', '/v1/config/models',
          { kind, url: endpoint.value.trim(), api_key: key.value.trim() || undefined });
        if (!r.ok) return say(msg, L('model.list_failed', { e: r.error ?? '' }), 'err');
        list.replaceChildren(el('option', { value: '', text: L('model.pick', { n: r.models.length }) }),
          ...r.models.map((m) => el('option', { value: m, text: m })));
        list.style.display = '';
        say(msg, L('model.found', { n: r.models.length }), 'ok');
      } catch (error) { say(msg, errorText(lang, error), 'err'); }
    });
    test.addEventListener('click', async () => {
      const more = extra ? extra.test() : {};  // what the requests carry, as in the form (PHASE-61 S4)
      if (!more) return say(msg, L('extra.invalid'), 'err');
      test.disabled = true;
      say(msg, L('model.testing'));
      try {
        const r = await deps.api<{ ok: boolean; ms: number; dimensions?: number; error?: string }>('POST', '/v1/config/test',
          { kind, url: endpoint.value.trim(), model: model.value.trim(), api_key: key.value.trim() || undefined, ...more });
        say(msg, r.ok ? L('model.test_ok', { ms: r.ms }) + (r.dimensions ? L('model.dims', { n: r.dimensions }) : '')
          : L('model.test_failed', { e: r.error ?? '' }), r.ok ? 'ok' : 'err');
      } catch (error) { say(msg, errorText(lang, error), 'err'); } finally { test.disabled = false; }
    });
    settingsView.append(el('div', { class: 'card' },
      el('h2', { text: L(title) }), el('p', { class: 'sub', text: L(sub) }),
      field(L('model.provider'), preset), field(L('model.endpoint'), endpoint),
      field(L('model.model'), model), list, field(L('model.key'), key), ...(extra?.nodes ?? []),
      el('div', { class: 'btns' }, pickKey, load, test), keyFile, msg));
    return {
      values: () => ({ url: endpoint.value, model: model.value, key: key.value }),
      fill(cfg: { url: string; model: string; api_key_set: boolean }) {
        preset.value = String(presetIndex(presets, cfg.url));
        endpoint.value = cfg.url;
        model.value = cfg.model;
        key.value = '';
        key.placeholder = L(cfg.api_key_set ? 'model.key_saved' : 'model.key_placeholder');
        syncPickKey();
      },
    };
  }

  // What the extraction model's requests carry (PHASE-61 S4, ADR 0088): one stored body, and the effort dropdown as a
  // view of it; hidden when the sidecar does not report `llm.extra_body`.
  let extraKnown = false;
  const extraText = el('textarea', { rows: 4, spellcheck: 'false', placeholder: '{}', style: 'min-height:96px',
    'aria-label': L('extra.body') });
  const extraErr = el('div', { class: 'msg err', text: L('extra.invalid'), style: 'display:none' });
  const effortCustom = el('option', { value: 'custom', text: L('extra.custom') });  // in the list only while custom
  const effort = el('select', { 'aria-label': L('extra.effort') }, el('option', { value: '', text: '—' }),
    ...EFFORTS.map((e) => el('option', { value: e, text: e })));
  const effortRow = el('div', {}, field(L('extra.effort'), effort), el('p', { class: 'sub', text: L('extra.effort_sub') }));
  const noTemp = el('input', { type: 'checkbox' });
  const extraFold = el('details', { class: 'adv-fold' },
    el('summary', { text: L('set.adv_llm') }),
    el('div', { class: 'adv-fold-body' },
      field(L('extra.body'), extraText), extraErr,
      el('p', { class: 'sub', text: L('extra.body_sub') }), effortRow,
      el('div', { class: 'check' }, noTemp, el('span', { text: L('extra.no_temp') })),
      el('p', { class: 'sub', text: L('extra.no_temp_sub') })));
  const extraBox = el('div', { style: 'display:none' }, extraFold);
  // On `input` too: a browser fires it before `change`, and the settings view's own `input` listener runs `update`,
  // whose `syncExtra` would set the dropdown back from the text before `change` ever saw the choice.
  const writeEffort = (): void => {
    if (effort.value !== 'custom') extraText.value = withEffort(extraText.value, effort.value || null);
  };
  effort.addEventListener('input', writeEffort);
  effort.addEventListener('change', writeEffort);
  /** The dropdown follows the text and the address; called from `update`, since loads and presets set them without an event. */
  function syncExtra(): void {
    extraBox.style.display = extraKnown ? '' : 'none';
    effortRow.style.display = isOpenRouter(llm.values().url) ? '' : 'none';
    const s = effortOf(extraText.value);
    if (s.state === 'custom') effort.append(effortCustom); else effortCustom.remove();
    effort.value = s.state === 'value' ? s.effort : s.state === 'custom' ? 'custom' : '';
    effort.disabled = s.state === 'invalid';
    extraErr.style.display = s.state === 'invalid' ? '' : 'none';
    if (s.state === 'invalid') extraFold.open = true;
  }
  const extraValues = () => (extraKnown ? { extra: extraText.value, noTemp: noTemp.checked } : {});
  const llm = modelSection('llm', 'llm.title', 'llm.sub', LLM_PRESETS, undefined, { nodes: [extraBox], test: () => {
    if (!extraKnown) return {};
    const body = bodyOf(extraText.value);
    return body && { extra_body: body, no_temperature: noTemp.checked };
  } });
  // Similarity scores differ by embedding model, so a preset measured with its own bar brings it (AGE-40).
  const emb = modelSection('embeddings', 'emb.title', 'emb.sub', EMBED_PRESETS,
    (p) => { if (p.minSim !== undefined) minSim.value = String(p.minSim); });

  // Optional reranker (PHASE-60 S5, ADR 0084; PHASE-77: connection Test button + combined timeout guard).
  let rerankKnown = false;
  let rerankFormat = 'standard';
  const rerankUrl = el('input', { placeholder: 'https://…/v1', spellcheck: 'false' });
  const rerankModel = el('input', { placeholder: L('rerank.model_placeholder'), spellcheck: 'false' });
  const rerankKey = el('input', { type: 'password', placeholder: L('model.key_placeholder'), autocomplete: 'off' });
  const rerankTimeout = el('input', { type: 'number', min: MIN_RERANK_TIMEOUT_MS, max: MAX_RERANK_TIMEOUT_MS, step: 50 });
  const rerankDot = el('span', { class: 'dot' });
  const rerankStateText = el('span', { text: L('rerank.off') });
  const rerankState = el('div', { class: 'line muted' }, rerankDot, rerankStateText);
  const rerankTimeoutWarn = el('div', { class: 'msg warn rerank-timeout-warn', style: 'display:none' });
  const rerankTest = el('button', { type: 'button', class: 'rerank-test', text: L('rerank.test') });
  const rerankMsg = el('div', { class: 'msg' });
  rerankTest.addEventListener('click', async () => {
    const rUrl = rerankUrl.value.trim();
    const rModel = rerankModel.value.trim();
    if (!rUrl || !rModel) return say(rerankMsg, L('rerank.need_url_model'), 'warn');
    rerankTest.disabled = true;
    say(rerankMsg, L('rerank.testing'));
    try {
      const parsedTimeout = Number(rerankTimeout.value.trim());
      const r = await deps.api<{ ok: boolean; ms: number; scores?: number[]; error?: string }>('POST', '/v1/config/test', {
        kind: 'rerank',
        rerank_url: rUrl,
        rerank_model: rModel,
        rerank_api_key: rerankKey.value.trim() || undefined,
        rerank_timeout_ms: Number.isFinite(parsedTimeout) && parsedTimeout > 0 ? parsedTimeout : DEFAULT_RERANK_TIMEOUT_MS,
        rerank_format: rerankFormat,
      });
      if (r.ok) {
        const scoresText = Array.isArray(r.scores) && r.scores.length
          ? L('rerank.test_scores', { s: r.scores.map((x) => Number(x).toFixed(2)).join(', ') })
          : '';
        say(rerankMsg, L('rerank.test_ok', { ms: r.ms }) + scoresText, 'ok');
      } else {
        say(rerankMsg, L('rerank.test_failed', { e: r.error ?? '' }), 'err');
      }
    } catch (error) {
      say(rerankMsg, errorText(lang, error), 'err');
    } finally {
      rerankTest.disabled = false;
    }
  });
  const rerankCard = el('div', { class: 'card', style: 'display:none' },
    el('h2', { text: L('rerank.title') }),
    rerankState,
    el('p', { class: 'sub', text: L('rerank.sub') }),
    field(L('rerank.url'), rerankUrl),
    field(L('model.model'), rerankModel),
    field(L('model.key'), rerankKey),
    field(L('rerank.timeout'), rerankTimeout),
    rerankTimeoutWarn,
    el('div', { class: 'btns' }, rerankTest),
    rerankMsg);
  settingsView.append(rerankCard);
  const rerank = {
    values: () => ({ url: rerankUrl.value, model: rerankModel.value, key: rerankKey.value, timeout: rerankTimeout.value }),
    fill(cfg: ServerConfig['rerank']): void {
      rerankKnown = Boolean(cfg);
      rerankFormat = cfg?.format || 'standard';
      if (cfg) {
        rerankUrl.value = cfg.url;
        rerankModel.value = cfg.model;
        rerankKey.value = '';
        rerankKey.placeholder = L(cfg.key_set ? 'model.key_saved' : 'model.key_placeholder');
        rerankTimeout.value = String(cfg.timeout_ms);
        rerankState.className = cfg.configured ? 'line ok' : 'line muted';
        rerankDot.className = cfg.configured ? 'dot ok' : 'dot';
        rerankStateText.textContent = L(cfg.configured ? 'rerank.on' : 'rerank.off');
      } else {
        rerankUrl.value = '';
        rerankModel.value = '';
        rerankKey.value = '';
        rerankKey.placeholder = L('model.key_placeholder');
        rerankTimeout.value = '';
        rerankState.className = 'line muted';
        rerankDot.className = 'dot';
        rerankStateText.textContent = L('rerank.off');
      }
      rerankCard.style.display = rerankKnown && (!ctx.isViewsOn() || currentGroup === 'models') ? '' : 'none';
    },
  };

  const threshold = el('input', { type: 'number', step: 0.05, min: 0.05, max: 1 });
  const minSim = el('input', { type: 'number', step: 0.01, min: 0, max: 1 });
  const embedWait = el('input', { type: 'number', step: 100, min: 100, max: 5000 });  // NMOS_EMBED_TIMEOUT_MS (K34)
  const topK = el('input', { type: 'number', min: 0, max: 20 });
  const factsLimit = el('input', { type: 'number', min: 0, max: 30 });
  const backfill = el('input', { type: 'number', min: 0, max: 5000 });
  const summaries = el('input', { type: 'checkbox' });  // scene summaries and the story so far (ADR 0042, 0043)
  const canonFacts = el('input', { type: 'checkbox' });  // facts read from the canon (ADR 0047)
  const pinAt = el('input', { type: 'checkbox', disabled: true });  // @name in a message pins a character for that reply (ADR 0087)
  let pinAtKnown = false;  // the sidecar reported the setting: an older one refuses the key
  // Extract a reply about 20 s after it instead of when it is answered (PHASE-67): the plugin syncs after a reply only then.
  const extractOnOutput = el('input', { type: 'checkbox', disabled: true });
  let extractOnOutputKnown = false;  // likewise
  // Chunks embedded per message (ADR 0062): how much of a long message semantic search reaches, beside extraction's cap.
  const embedChunks = el('input', { type: 'number', min: MIN_EMBED_MAX_CHUNKS, max: MAX_EMBED_MAX_CHUNKS, step: 1,
    disabled: true });
  let embedChunksKnown = false;  // likewise: a sidecar that does not report it keeps it in NMOS_EMBED_MAX_CHUNKS
  const embedChunksHint = el('p', { class: 'sub' });
  const showEmbedChunks = (): void => {
    const chars = embedChunkChars(embedChunks.value);
    embedChunksHint.textContent = !embedChunksKnown ? L('tune.embed_chunks_fixed')
      : chars === null ? L('tune.embed_chunks_range', { min: MIN_EMBED_MAX_CHUNKS, max: MAX_EMBED_MAX_CHUNKS })
        : L('tune.embed_chunks_hint', { n: embedChunks.value.trim(), chars: chars.toLocaleString('en-US'),
          d: DEFAULT_EMBED_MAX_CHUNKS, dchars: (DEFAULT_EMBED_MAX_CHUNKS * EMBED_CHUNK_CHARS).toLocaleString('en-US') });
  };
  embedChunks.addEventListener('input', showEmbedChunks);
  showEmbedChunks();
  const tuneTimeoutWarn = el('div', { class: 'msg warn tune-timeout-warn', style: 'display:none' });
  const recallAdvFold = el('details', { class: 'adv-fold' },
    el('summary', { text: L('set.adv_recall') }),
    el('div', { class: 'adv-fold-body' },
      el('div', { class: 'row' }, field(L('tune.threshold'), threshold), field(L('tune.min_sim'), minSim)),
      el('div', { class: 'row' }, field(L('tune.embed_chunks'), embedChunks)), embedChunksHint,
      el('div', { class: 'row' }, field(L('tune.top_k'), topK), field(L('tune.facts'), factsLimit), field(L('tune.backfill'), backfill)),
      el('div', { class: 'check' }, pinAt, el('span', { text: L('tune.pin_at') })),
      el('p', { class: 'sub', text: L('tune.pin_at_hint') })));
  settingsView.append(el('div', { class: 'card' },
    el('h2', { text: L('tune.title') }), el('p', { class: 'sub', text: L('tune.sub') }),
    el('div', { class: 'row' }, field(L('tune.embed_wait'), embedWait)),
    el('p', { class: 'sub', text: L('tune.embed_wait_hint') }),
    tuneTimeoutWarn,
    el('div', { class: 'check' }, summaries, el('span', { text: L('tune.summaries') })),
    el('p', { class: 'sub', text: L('tune.summaries_hint') }),
    el('div', { class: 'check' }, canonFacts, el('span', { text: L('tune.canon_facts') })),
    el('p', { class: 'sub', text: L('tune.canon_facts_hint') }),
    el('div', { class: 'check' }, extractOnOutput, el('span', { text: L('tune.extract_on_output') })),
    el('p', { class: 'sub', text: L('tune.extract_on_output_hint') }),
    recallAdvFold));

  // Leaving out old dialogue (PHASE-60 S1, ADR 0083): two plugin args, saved on their own, never in the sidecar update.
  const trimOn = el('input', { type: 'checkbox' });
  const trimKeep = el('input', { type: 'number', min: MIN_KEEP_RECENT_TURNS, max: MAX_KEEP_RECENT_TURNS, step: 1 });
  trimKeep.value = String(DEFAULT_KEEP_RECENT_TURNS);
  // Without summaries the sidecar never moves the cut (`no_summaries`): said while both boxes say so, in words.
  const trimWarn = el('div', { class: 'warn', text: L('trimset.needs_summaries'), style: 'display:none' });
  const syncTrimWarn = (): void => { trimWarn.style.display = trimOn.checked && !summaries.checked ? '' : 'none'; };
  settingsView.append(el('div', { class: 'card' },
    el('h2', { text: L('trimset.title') }), el('p', { class: 'sub', text: L('trimset.sub') }),
    el('div', { class: 'check' }, trimOn, el('span', { text: L('trimset.on') })),
    field(L('trimset.keep'), trimKeep), trimWarn));

  // Status drafts have their own Apply; the general Save never reads or resets these controls.
  const rules = el('textarea', { id: 'nmos-parser-draft', spellcheck: 'false', 'aria-label': L('rules.draft'),
    placeholder: L('rules.none') });
  const parserTarget = el('input', { id: 'nmos-parser-target', list: 'nmos-parser-cards',
    'aria-label': L('rules.target'), placeholder: L('rules.choose_target') });
  const parserCards = el('datalist', { id: 'nmos-parser-cards' });
  const parserActive = el('div', { id: 'nmos-parser-active', class: 'sub', style: 'white-space:pre-line' });
  const parserStored = el('pre', {});
  const parserPreview = el('p', { id: 'nmos-parser-preview', class: 'sub' });
  const parserMessage = el('div', { class: 'msg', role: 'status' });
  const parserApply = el('button', { id: 'nmos-parser-apply', text: L('rules.apply') });
  const parserClear = el('button', { text: L('rules.prepare_disable') });
  const parserFile = el('input', { id: 'nmos-parser-file', type: 'file', accept: '.json,application/json', style: 'display:none' });
  const parserPick = el('button', { text: L('rules.import') });
  const parserPreset = el('select', { id: 'nmos-parser-preset', 'aria-label': L('rules.preset') });
  const parserName = el('input', { id: 'nmos-parser-name', 'aria-label': L('rules.preset_name') });
  const parserSavePreset = el('button', { id: 'nmos-parser-save-preset', text: L('rules.save_preset') });
  const parserRemovePreset = el('button', { id: 'nmos-parser-remove-preset', text: L('rules.remove_preset') });
  const example = el('button', { text: L('rules.example') });
  let parserSupported = false;
  let parserBusy = false;
  let parserPresets: ParserPreset[] = [];
  let appliedDraft = '';
  let appliedTarget = '';
  const knownCards = new Set<string>();
  const parserDirty = () => rules.value !== appliedDraft || parserTarget.value !== appliedTarget;

  // --- settings tab: one save bar ---------------------------------------------------------------
  const barText = el('span', { class: 'text muted' });
  const revert = el('button', { text: L('revert') });
  const save = el('button', { class: 'primary', text: L('save') });
  const bar = el('div', { class: 'bar' }, barText, revert, save);

  function values(): FormValues {
    return {
      conn: { url: url.value, route: route.value, enabled: enabled.checked, reserved: reserved.value, deadline: deadline.value,
        token: token.value, injectRole: injectRole.value },
      llm: { ...llm.values(), ...extraValues() }, emb: emb.values(), rerank: rerank.values(),
      tune: { threshold: threshold.value, minSim: minSim.value, embedWait: embedWait.value, topK: topK.value,
        facts: factsLimit.value, backfill: backfill.value, summaries: summaries.checked, canonFacts: canonFacts.checked,
        pinAt: pinAt.checked, embedChunks: embedChunks.value, extractOnOutput: extractOnOutput.checked },
      trim: { on: trimOn.checked, keep: trimKeep.value },
    };
  }
  let baseline: FormValues = values();
  const dirty = () => dirtySections(baseline, values());

  function syncDirtyDots(): void {
    if (!ctx.isDirtyReady()) return;
    const groups = new Set<Group>(dirty().map((s) => SECTION_TO_GROUP[s]));
    if (parserDirty()) groups.add('rules');
    for (const btn of Array.from(groupList.querySelectorAll<HTMLButtonElement>('button[data-group]'))) {
      const dot = btn.querySelector<HTMLElement>('.dirty-dot');
      if (dot) dot.style.display = groups.has(btn.dataset.group as Group) ? '' : 'none';
    }
    for (const dot of ctx.getSettingsDirtyDots()) dot.style.display = groups.size ? '' : 'none';
  }

  function updateParser(): void {
    const parsed = parserDraft(rules.value);
    const target = parserTarget.value.trim();
    parserApply.disabled = parserBusy || !parserSupported || !target || !parsed.ok;
    parserApply.textContent = L(parsed.ok && parsed.rules.length === 0 ? 'rules.disable' : 'rules.apply');
    parserSavePreset.disabled = parserBusy || !parserSupported || !parserName.value.trim() || !parsed.ok;
    parserRemovePreset.disabled = parserBusy || !parserSupported || !parserPreset.value;
    parserPreview.textContent = !target ? L('rules.choose_target') : !parsed.ok
      ? L(parsed.error === 'blank' ? 'rules.blank' : parsed.error === 'json' ? 'rules.invalid_json' : 'rules.invalid_shape')
      : L('rules.preview', { card: target, n: parsed.rules.length });
    syncDirtyDots();
  }

  function fillParsers(cfg: ServerConfig): void {
    parserSupported = cfg.parsers.spec !== undefined && Array.isArray(cfg.parsers.presets);
    const spec = cfg.parsers.spec ?? cfg.parsers.rules;
    const bindings = parserBindings(spec);
    const notes = bindings.cards.map(({ name, count }) => L('rules.binding', { card: name, n: count }));
    if (bindings.unbound) notes.push(L('rules.unbound', { n: bindings.unbound }));
    if (!notes.length) notes.push(L('rules.no_active'));
    if (!parserSupported) notes.push(L('rules.upgrade'));
    notes.push(...cfg.parsers.errors);
    parserActive.textContent = notes.join('\n');
    parserStored.textContent = JSON.stringify(spec ?? { rules: [] }, null, 2);
    for (const { name } of bindings.cards) knownCards.add(name);
    parserCards.replaceChildren(...[...knownCards].sort().map((name) => el('option', { value: name })));
    parserPresets = cfg.parsers.presets ?? [];
    const selected = parserPreset.value;
    parserPreset.replaceChildren(el('option', { value: '', text: L('rules.choose_preset') }),
      ...parserPresets.map((p) => el('option', { value: p.name, text: p.name })));
    parserPreset.value = parserPresets.some((p) => p.name === selected) ? selected : '';
    updateParser();
  }

  parserPick.addEventListener('click', () => parserFile.click());
  parserFile.addEventListener('change', async () => {
    const file = parserFile.files?.[0];
    parserFile.value = '';
    if (!file) return;
    try {
      rules.value = await file.text();
      parserPreset.value = '';
      say(parserMessage, L('rules.loaded'));
      updateParser();
    } catch (error) { say(parserMessage, errorText(lang, error), 'err'); }
  });
  parserPreset.addEventListener('change', () => {
    const chosen = parserPresets.find((p) => p.name === parserPreset.value);
    if (chosen) { rules.value = JSON.stringify({ rules: chosen.rules }, null, 2); parserName.value = chosen.name; }
    updateParser();
  });
  for (const control of [rules, parserTarget, parserName]) control.addEventListener('input', updateParser);
  example.addEventListener('click', () => { rules.value = JSON.stringify(PARSER_EXAMPLE, null, 2); updateParser(); });
  parserClear.addEventListener('click', () => { rules.value = JSON.stringify({ rules: [] }, null, 2); updateParser(); });
  parserApply.addEventListener('click', async () => {
    const parsed = parserDraft(rules.value);
    const card = parserTarget.value.trim();
    if (parserBusy || !parserSupported || !card || !parsed.ok) return;
    const draft = rules.value;
    const target = parserTarget.value;
    parserBusy = true; updateParser();
    try {
      const cfg = await deps.api<ServerConfig>('PUT', '/v1/parsers/card', { card, rules: parsed.rules });
      fillParsers(cfg);
      appliedDraft = draft; appliedTarget = target;
      say(parserMessage, L('rules.applied', { card, n: parsed.rules.length }), 'ok');
    } catch (error) { say(parserMessage, errorText(lang, error), 'err'); }
    finally { parserBusy = false; updateParser(); }
  });
  async function savePresets(next: ParserPreset[], selected: string): Promise<void> {
    if (parserBusy || !parserSupported) return;
    parserBusy = true; updateParser();
    try {
      const cfg = await deps.api<ServerConfig>('PUT', '/v1/config', { parser_presets: next });
      fillParsers(cfg);
      parserPreset.value = selected;
      say(parserMessage, L('rules.preset_saved'), 'ok');
    } catch (error) { say(parserMessage, errorText(lang, error), 'err'); }
    finally { parserBusy = false; updateParser(); }
  }
  parserSavePreset.addEventListener('click', () => {
    const parsed = parserDraft(rules.value);
    const name = parserName.value.trim();
    if (!parsed.ok || !name) return;
    void savePresets([...parserPresets.filter((p) => p.name !== name), { name, rules: presetRules(parsed.rules) }], name);
  });
  parserRemovePreset.addEventListener('click', () => {
    const name = parserPreset.value;
    if (name) void savePresets(parserPresets.filter((p) => p.name !== name), '');
  });
  // PHASE-43 S3: a chat's status window is set up on its own Inspector page; here every card's rules, folded, and the
  // hand-written rules under advanced.
  settingsView.append(el('div', { class: 'card' },
    el('h2', { text: L('rules.title') }), el('p', { class: 'sub', text: L('rules.where') }),
    el('details', {}, el('summary', { text: L('rules.all_cards') }), parserActive,
      el('details', {}, el('summary', { text: L('rules.stored') }), parserStored)),
    el('details', {}, el('summary', { text: L('rules.advanced') }), el('p', { class: 'sub', text: L('rules.scope') }),
      field(L('rules.target'), parserTarget), parserCards,
      el('div', { class: 'btns' }, parserPick, example), parserFile,
      field(L('rules.preset'), parserPreset), field(L('rules.draft'), rules),
      el('p', { class: 'sub', text: L('rules.sub') }),
      field(L('rules.preset_name'), parserName), el('div', { class: 'btns' }, parserSavePreset, parserRemovePreset),
      parserPreview, el('div', { class: 'btns' }, parserApply, parserClear)), parserMessage));
  updateParser();

  function timeoutWarning(v: FormValues): { text: string; combined: boolean } {
    const ew = Number(v.tune.embedWait.trim());
    const ewNum = v.tune.embedWait.trim() !== '' && Number.isFinite(ew) && ew > 0 ? ew : 0;
    const rrOn = rerankKnown && Boolean(v.rerank.url.trim() && v.rerank.model.trim());
    const rw = Number(v.rerank.timeout.trim());
    const rwNum = v.rerank.timeout.trim() !== '' && Number.isFinite(rw) && rw > 0 ? rw : 0;
    const dlRaw = Number(v.conn.deadline.trim());
    const dl = Number.isFinite(dlRaw) && dlRaw > 0 ? dlRaw : DEFAULT_DEADLINE_MS;
    if (rrOn && combinedTimeoutTooLong(ewNum, rwNum, true, dl)) {
      return {
        text: L('tune.combined_tight', { e: ewNum, r: rwNum, sum: ewNum + rwNum, d: dl, max: Math.max(0, dl - EMBED_WAIT_MARGIN_MS) }),
        combined: true,
      };
    }
    if (embedWaitTooLong(v.tune.embedWait, v.conn.deadline)) {
      return {
        text: L('tune.embed_wait_tight', { w: v.tune.embedWait.trim(), d: v.conn.deadline.trim() || String(DEFAULT_DEADLINE_MS) }),
        combined: false,
      };
    }
    return { text: '', combined: false };
  }

  function syncTimeoutWarn(): void {
    const warn = timeoutWarning(values());
    tuneTimeoutWarn.textContent = warn.text;
    tuneTimeoutWarn.style.display = warn.text ? '' : 'none';
    rerankTimeoutWarn.textContent = warn.combined ? warn.text : '';
    rerankTimeoutWarn.style.display = warn.combined ? '' : 'none';
  }

  function update(message?: { text: string; kind: 'ok' | 'err' | 'warn' | 'muted' }): void {
    const d = dirty();
    syncTrimWarn();  // here, since loading and saving set the boxes without an event
    syncExtra();
    syncTimeoutWarn();
    syncDirtyDots();
    save.disabled = d.length === 0;
    revert.disabled = d.length === 0;
    if (message) say(barText, message.text, message.kind);
    else if (d.length) say(barText, L('unsaved', { s: d.map((s) => L(SECTION_TITLE[s])).join(', ') }), 'warn');
    else say(barText, '', 'muted');
  }
  settingsView.addEventListener('input', () => update());
  settingsView.addEventListener('change', () => update());

  async function loadConn(): Promise<void> {
    url.value = (await deps.getArg('sidecar_url')) || 'http://127.0.0.1:8790';
    route.value = (await deps.getArg('route')) || 'auto';
    injectRole.value = (await deps.getArg('inject_role')) === 'user' ? 'user' : 'system';
    enabled.checked = Number(await deps.getArg('disabled')) !== 1;
    reserved.value = String(Number(await deps.getArg('reserved_memory_tokens')) || DEFAULT_RESERVED_TOKENS);
    deadline.value = String(Number(await deps.getArg('deadline_ms')) || DEFAULT_DEADLINE_MS);
    token.value = (await deps.getArg('auth_token')) || '';
    hudBox.checked = Number(await deps.getArg('hud')) === 1;
  }

  /** The trimming args as `host.ts` reads them: on only at 1, the recent turns kept within 4..200 (16 when unset). */
  async function loadTrim(): Promise<void> {
    const stored = trimArgs({ on: Number(await deps.getArg('trim_old_turns')) === 1,
      keep: String((await deps.getArg('keep_recent_turns')) ?? '') });
    trimOn.checked = stored.trim_old_turns === 1;
    trimKeep.value = String(stored.keep_recent_turns);
  }

  function fillServer(cfg: ServerConfig): void {
    install = cfg.install ?? null;
    llm.fill(cfg.llm); emb.fill(cfg.embeddings); rerank.fill(cfg.rerank);
    extraKnown = typeof cfg.llm.extra_body === 'object' && cfg.llm.extra_body !== null;
    extraText.value = extraKnown ? showBody(cfg.llm.extra_body as Record<string, unknown>) : '';
    noTemp.checked = cfg.llm.no_temperature === true;
    threshold.value = String(cfg.recall.threshold);
    minSim.value = String(cfg.recall.vector_min_sim);
    embedWait.value = cfg.recall.embed_timeout_ms === undefined ? '' : String(cfg.recall.embed_timeout_ms);
    embedWait.disabled = cfg.recall.embed_timeout_ms === undefined;  // a sidecar older than the setting
    topK.value = String(cfg.recall.top_k);
    factsLimit.value = String(cfg.recall.facts_limit);
    backfill.value = String(cfg.extraction.backfill);
    summaries.checked = cfg.extraction.summaries !== false;
    canonFacts.checked = cfg.extraction.canon_facts !== false;
    pinAtKnown = typeof cfg.recall.pin_at_mentions === 'boolean';
    pinAt.checked = cfg.recall.pin_at_mentions === true;
    pinAt.disabled = !pinAtKnown;  // a sidecar older than the setting: nothing to show, nothing sent
    embedChunksKnown = typeof cfg.embeddings.max_chunks === 'number';
    embedChunks.value = embedChunksKnown ? String(cfg.embeddings.max_chunks) : '';
    embedChunks.disabled = !embedChunksKnown;  // likewise
    extractOnOutputKnown = typeof cfg.extraction.on_output === 'boolean';
    extractOnOutput.checked = cfg.extraction.on_output === true;
    extractOnOutput.disabled = !extractOnOutputKnown;  // likewise
    showEmbedChunks();
    fillParsers(cfg);
  }

  async function loadAll(): Promise<void> {
    await loadConn();
    await loadTrim();
    try { fillServer(await deps.api<ServerConfig>('GET', '/v1/config', undefined, 5000)); } catch { /* the status tab shows why */ }
    baseline = values();
    update();
    void deps.api<{ host_character_name?: string | null }[]>('GET', '/v1/conversations?host=pocketrisu', undefined, 5000)
      .then((chats) => {
        if (!Array.isArray(chats)) return;
        for (const c of chats) if (c.host_character_name?.trim()) knownCards.add(c.host_character_name.trim());
        parserCards.replaceChildren(...[...knownCards].sort().map((name) => el('option', { value: name })));
      }).catch(() => {});
  }

  /** What a save that changes the extraction model would queue, per choice (PHASE-57 A3, `POST /v1/config/preview`). */
  interface ModelPreview { model_change: boolean; queued: Partial<Record<'continue' | 'recent' | 'canon', Record<string, number>>> }
  const jobsOf = (q: Record<string, number> | undefined): number => Object.values(q ?? {}).reduce((a, b) => a + b, 0);

  /** Asks, in a centered modal sheet (keeping `.bar .model-change` structure), what the chats already processed get
   * from the new model: carry on (selected), the latest turns again, and the setting read again; null on cancel. */
  function askModelChange(p: ModelPreview, turns: string): Promise<{ mode: 'continue' | 'recent'; canon: boolean } | null> {
    return new Promise((resolve) => {
      const name = `nmos-model-change-${Date.now()}`;
      const carry = el('input', { type: 'radio', name, value: 'continue' });
      const redo = el('input', { type: 'radio', name, value: 'recent' });
      const canon = el('input', { type: 'checkbox' });
      carry.checked = true;
      const extra = Math.max(0, (p.queued.canon?.canon ?? 0) - (p.queued.continue?.canon ?? 0));
      const go = el('button', { class: 'primary', text: L('save') });
      const back = el('button', { text: L('cancel') });
      const done = (answer: { mode: 'continue' | 'recent'; canon: boolean } | null) => {
        activeModalCancel = null;
        bar.classList.remove('modal-open');
        bar.replaceChildren(barText, revert, save);
        resolve(answer);
      };
      activeModalCancel = () => done(null);
      go.addEventListener('click', () => done({ mode: redo.checked ? 'recent' : 'continue', canon: canon.checked }));
      back.addEventListener('click', () => done(null));
      bar.classList.add('modal-open');
      bar.replaceChildren(el('div', { class: 'model-change' },
        el('h2', { text: L('mc.title') }),
        el('p', { class: 'sub', text: L('mc.sub') }),
        el('label', { class: 'check' }, carry, el('span', { text: L('mc.continue', { n: jobsOf(p.queued.continue) }) })),
        el('label', { class: 'check' }, redo, el('span', { text: L('mc.recent', { t: turns, n: jobsOf(p.queued.recent) }) })),
        el('label', { class: 'check' }, canon, el('span', { text: L('mc.canon', { n: extra }) })),
        el('div', { class: 'btns' }, back, go)));
    });
  }

  async function saveAll(): Promise<boolean> {
    const d = dirty();
    if (!d.length) { update({ text: L('no_changes'), kind: 'muted' }); return true; }
    // before anything is written: the sidecar would refuse it, and the field says why (PHASE-61 S4)
    if (extraKnown && !bodyOf(extraText.value)) { update({ text: L('extra.invalid'), kind: 'err' }); return false; }
    save.disabled = true;
    say(barText, L('saving'));
    const v = values();
    let connSaved = 0;
    let connTotal = 0;
    let connComplete = !d.includes('conn');
    let trimComplete = !d.includes('trim');
    try {
      if (d.includes('trim')) {
        // Plugin args only: no sidecar update, and the connection and status-rule state stay as they are.
        const args = trimArgs(v.trim);
        await deps.setArg('trim_old_turns', args.trim_old_turns);
        await deps.setArg('keep_recent_turns', args.keep_recent_turns);
        trimComplete = true;
        trimKeep.value = String(args.keep_recent_turns);  // show what was stored: kept within 4..200
        baseline = { ...baseline, trim: values().trim };
        if (d.length === 1) { update({ text: L('saved'), kind: 'ok' }); return true; }
      }
      if (d.includes('conn')) {
        // The prior connection's capabilities must not enable status writes to a changed sidecar.
        parserSupported = false; updateParser();
        // First, so the server update below already goes to a changed sidecar address.
        const args = connArgs(v.conn);
        connTotal = Object.keys(args).length;
        for (const [k, value] of Object.entries(args)) {
          await deps.setArg(k, value);
          connSaved += 1;
        }
        connComplete = true;
        // Show what was stored: the budget is capped at PANEL_MAX_RESERVED_TOKENS, the deadline kept in range.
        reserved.value = String(args.reserved_memory_tokens);
        deadline.value = String(args.deadline_ms);
        baseline = { ...baseline, conn: values().conn };
      }
      const body = configBody(d, v, { pinAt: pinAtKnown, rerank: rerankKnown, embedChunks: embedChunksKnown,
        extractOnOutput: extractOnOutputKnown }, baseline);
      // Said with any save that touches embed wait, rerank timeout, or deadline; the save itself goes ahead (audit F20, PHASE-77).
      const tightMsg = (d.includes('tune') || d.includes('rerank') || d.includes('conn')) ? timeoutWarning(v).text : '';
      const tight = tightMsg ? ` ${tightMsg}` : '';
      if (!Object.keys(body).length) {
        // First connection: load its active bindings and capabilities without reopening or applying the draft.
        fillServer(await deps.api<ServerConfig>('GET', '/v1/config', undefined, 5000));
        baseline = values();
        update({ text: L('saved') + tight, kind: tight ? 'warn' : 'ok' });
        return true;
      }
      const modelChanged = d.includes('llm') && modelChange(baseline, v);  // a body or switch change too (PHASE-61 S2)
      if (modelChanged) {  // a sidecar older than PHASE-57 has no preview: it saves as before
        const p = await deps.api<ModelPreview>('POST', '/v1/config/preview', body, 10000).catch(() => null);
        if (p?.model_change) {
          const answer = await askModelChange(p, v.tune.backfill.trim() || backfill.value);
          if (!answer) { update({ text: L('mc.cancelled'), kind: 'muted' }); return false; }
          body.on_model_change = answer;
        }
      }
      const r = await deps.api<ServerConfig>('PUT', '/v1/config', body);
      fillServer(r);
      baseline = values();
      const parts = [r.queued_jobs ? L('saved_queued', { n: r.queued_jobs }) : L('saved')];
      if (r.queued_jobs) deps.hud.background();
      update({ text: parts.join(' ') + tight, kind: tight ? 'warn' : 'ok' });
      return true;
    } catch (error) {
      const text = errorText(lang, error);
      update({ text: !trimComplete ? text : !connComplete ? L('conn_save_failed', { n: connSaved, total: connTotal, e: text })
        : d.includes('conn') ? L('conn_saved_server_failed', { e: text }) : text, kind: 'err' });
      return false;
    }
  }

  save.addEventListener('click', () => void saveAll());
  revert.addEventListener('click', () => void loadAll());

  function groupSettings(): void {
    const byTitle: Record<string, Group> = {
      [L('hud.title')]: 'display', [L('conn.title')]: 'connection', [L('llm.title')]: 'models', [L('emb.title')]: 'models',
      [L('rerank.title')]: 'models',
      [L('tune.title')]: 'memory', [L('trimset.title')]: 'memory', [L('rules.title')]: 'rules', [L('exp.title')]: 'backup',
      [L('rst.title')]: 'backup', [L('orph.title')]: 'backup',
    };
    const existingCards = Array.from(settingsView.children) as HTMLElement[];
    for (const card of existingCards) {
      const group = byTitle[card.querySelector('h2')?.textContent ?? ''];
      if (group) card.dataset.group = group;
    }
    statusView.dataset.group = 'connection';
    settingsPane.replaceChildren(chatPage, statusView, ...existingCards);
    settingsView.replaceChildren(settingsShell);

    const makeGroupBtn = (g: Group) => {
      const b = el('button', { class: 'group', 'data-group': g },
        icon(GROUP_ICONS[g], 16),
        el('span', { class: 'grp-txt' },
          el('b', { text: L(`grp.${g}` as StringKey) }),
          el('span', { class: 'sub', text: L(`grp.${g}_sub` as StringKey) })),
        el('span', { class: 'dirty-dot', style: 'display:none' }));
      b.addEventListener('click', () => openGroup(g));
      return b;
    };
    groupList.replaceChildren(
      el('div', { class: 'grp-label', text: L('set.scope_chat') }),
      makeGroupBtn('chat'),
      el('div', { class: 'grp-label', text: L('set.scope_global') }),
      ...GROUPS.filter((g) => g !== 'chat').map(makeGroupBtn),
    );
  }

  function pages(): HTMLElement[] {
    return Array.from(settingsPane.children).filter((x): x is HTMLElement => x instanceof HTMLElement && 'group' in x.dataset);
  }

  function openGroup(group: Group): void {
    currentGroup = group;
    for (const btn of Array.from(groupList.querySelectorAll<HTMLButtonElement>('button[data-group]'))) {
      btn.classList.toggle('on', btn.dataset.group === group);
    }
    for (const page of pages()) {
      page.style.display = page.dataset.group === group && (page !== rerankCard || rerankKnown) ? '' : 'none';
    }
    if (group === 'connection') void ctx.refreshStatus();
    if (group === 'chat') ctx.showChatPage();
  }

  return {
    bar,
    dirty,
    parserDirty,
    update,
    restoreBar(refresh = true) {
      bar.replaceChildren(barText, revert, save);
      if (refresh) update();
    },
    loadAll,
    saveAll,
    syncDirtyDots,
    groupSettings,
    openGroup,
    getCurrentGroup: () => currentGroup,
    setCurrentGroup: (g) => { currentGroup = g; },
    cancelModal() {
      if (!activeModalCancel) return false;
      activeModalCancel();
      return true;
    },
    clearModalCancel() { activeModalCancel = null; },
  };
}
