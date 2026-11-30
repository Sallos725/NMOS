// Author's Note Studio & legacy note card extracted from ui.ts (PHASE-74 W2-5).

import type { Lang, StringKey } from './i18n';
import { icon } from './icons';
import { copyText, loadNotePresets, PROMPT_MAX, saveNotePresets, splitNoteSections, type NotePreset } from './notes';
import { el, errorText, field, say, type Localizer, type PanelDeps } from './ui-dom';

export interface NotePart {
  kind: string;
  made: string;
  cached: boolean;
  held: number;
  reason: string;
  stale?: number;
  entries?: number;
  left_out?: number;
}

export interface NotesResult {
  text: string;
  chars: number;
  sections: NotePart[];
  last_turn: number | null;
}

export interface NotesContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  notesCard: HTMLElement;
}

export interface NotesController {
  buildNotes(conversation: string, target?: HTMLElement, studio?: boolean): void;
  getFor(): string | null;
  resetFor(): void;
  clearTimer(): void;
}

export function createNotesController(ctx: NotesContext): NotesController {
  const { deps, lang, L, notesCard } = ctx;
  let notesFor: string | null = null; // the chat the note form is for: a page's, or the hub's
  const notesCache = new Map<string, NotesResult>();
  let notesElapsedTimer: ReturnType<typeof setInterval> | null = null;

  function clearNotesTimer(): void {
    if (notesElapsedTimer !== null) { clearInterval(notesElapsedTimer); notesElapsedTimer = null; }
  }

  /** The note: how each part was made, the one text in a box, and Copy (PHASE-50 S6, amendment 2). */
  function noteResult(r: NotesResult, msg: HTMLElement, studio = false): HTMLElement {
    const how = (p: NotePart): string => {
      const part = L(`notes.part.${p.kind}` as StringKey);
      if (p.reason === 'no_scenes') return L('notes.part_no_scenes', { part });
      if (p.reason === 'none') return L('notes.part_none', { part });
      // PHASE-56: the custom part has no fallback; it is left out and says why
      if (p.reason === 'no_model' || p.reason === 'failed' || p.reason === 'held') {
        return L(`notes.part_${p.reason}` as StringKey, { part });
      }
      const bits = [L(`notes.made_${p.made}` as StringKey)];
      if (p.cached) bits.push(L('notes.cached'));
      if (p.held) bits.push(L('notes.held', { n: p.held }));
      if (p.entries !== undefined) bits.push(L('notes.entries', { n: p.entries, m: p.left_out ?? 0 }));
      if (p.kind === 'custom') bits.push(L('notes.unchecked'));
      return L('notes.part_made', { part, how: bits.join(', ') });
    };
    // the chronicle and the custom part read the same threads: the same stale ones, counted once (PHASE-56)
    const stale = r.sections.reduce((n, p) => Math.max(n, p.stale ?? 0), 0);
    const about = el('ul', { class: 'sub' }, ...r.sections.map((p) => el('li', { text: how(p) })),
      ...(stale ? [el('li', { text: L('notes.stale', { n: stale }) })] : []));
    if (!r.text) return el('div', {}, about);
    // Korean names in it read badly in monospace (the owner's design rules): the box keeps the panel's font.
    const box = el('textarea', { readonly: true, rows: 14, spellcheck: 'false', style: 'font-family:inherit',
      'aria-label': L('notes.result') });
    box.value = r.text;
    const copy = el('button', { class: 'primary' }, icon('copy', 15), L('notes.copy'));
    copy.addEventListener('click', async () => {
      const copied = await copyText(box, navigator.clipboard);
      say(msg, L(copied ? 'notes.copied' : 'notes.copy_hint'), copied ? 'ok' : 'warn');
    });
    const secButtons: HTMLElement[] = [];
    if (studio) {
      const sections = splitNoteSections(r.text);
      if (sections.length > 1) {
        for (const sec of sections) {
          const sb = el('button', { type: 'button', class: 'mini', title: L('notes.copy_section') },
            icon('copy', 13), sec.title);
          sb.addEventListener('click', async () => {
            const temp = el('textarea', { readonly: true, 'aria-hidden': 'true',
              style: 'position:fixed;left:-9999px;top:0;opacity:0;pointer-events:none' });
            temp.value = sec.body;
            document.body.append(temp);
            let copied = false;
            try {
              copied = await copyText(temp, navigator.clipboard);
            } finally {
              temp.remove();
            }
            if (!copied) {
              const at = box.value.indexOf(sec.body);
              if (at >= 0) {
                box.focus();
                box.setSelectionRange(at, at + sec.body.length);
              }
            }
            say(msg, copied ? L('notes.section_copied', { title: sec.title }) : L('notes.copy_hint'), copied ? 'ok' : 'warn');
          });
          secButtons.push(sb);
        }
      }
    }
    return el('div', {}, el('h2', { text: L('notes.result') }), about,
      el('p', { class: 'sub', text: L('notes.chars', { n: r.chars }) }),
      ...(secButtons.length ? [el('div', { class: 'note-sec-row' }, ...secButtons)] : []),
      box, el('div', { class: 'btns' }, copy));
  }

  /** The form: which sections, the chronicle's length, whether secrets go in (PHASE-50 S1, PHASE-59 Studio). */
  function buildNotes(conversation: string, target: HTMLElement = notesCard, studio = false): void {
    notesFor = conversation;
    clearNotesTimer();
    interface OptSpec {
      key: StringKey; kind: string; on: boolean; desc: StringKey;
      badge: StringKey; badgeCls: string; calls: number;
    }
    const specs: OptSpec[] = [
      { key: 'notes.diverged', kind: 'diverged', on: true, desc: 'notes.desc_diverged', badge: 'notes.badge_llm', badgeCls: 'b-llm', calls: 1 },
      { key: 'notes.chronicle', kind: 'chronicle', on: false, desc: 'notes.desc_chronicle', badge: 'notes.badge_llm', badgeCls: 'b-llm', calls: 1 },
      { key: 'notes.address', kind: 'address', on: false, desc: 'notes.desc_address', badge: 'notes.badge_free', badgeCls: 'b-free', calls: 0 },
      { key: 'notes.custom', kind: 'custom', on: false, desc: 'notes.desc_custom', badge: 'notes.badge_unchecked', badgeCls: 'b-warn', calls: 1 },
    ];
    const estBar = el('div', { class: 'notes-est' });
    const kinds = specs.map((s) => {
      const box = el('input', { type: 'checkbox', value: s.kind });
      box.checked = s.on;
      if (!studio) {
        return { box, calls: s.calls, row: el('div', { class: 'check' }, box, el('span', { text: L(s.key) })) };
      }
      const card = el('label', { class: `note-opt${s.on ? ' on' : ''}` },
        box,
        el('div', { class: 'note-opt-body' },
          el('div', { class: 'note-opt-top' },
            el('span', { class: 'note-opt-title', text: L(s.key) }),
            el('span', { class: `badge ${s.badgeCls}`, text: L(s.badge) })),
          el('div', { class: 'note-opt-desc', text: L(s.desc) })));
      box.addEventListener('change', () => {
        card.classList.toggle('on', box.checked);
        updateEst();
      });
      return { box, calls: s.calls, row: card };
    });
    const updateEst = () => {
      const calls = kinds.reduce((sum, k) => sum + (k.box.checked ? k.calls : 0), 0);
      estBar.replaceChildren(icon(calls > 0 ? 'sparkles' : 'check', 14),
        el('span', { text: calls > 0 ? L('notes.calls_est', { n: calls }) : L('notes.calls_free') }));
    };
    if (studio) updateEst();
    // PHASE-56: the owner's prompt, one for every chat (the sidecar keeps it), and whether the setting goes in.
    const custom = kinds[3]!.box;
    const prompt = el('textarea', { rows: 6, maxlength: String(PROMPT_MAX), spellcheck: 'false',
      style: 'font-family:inherit', 'aria-label': L('notes.custom_prompt'), placeholder: L('notes.custom_placeholder') });
    const count = el('p', { class: 'sub' });
    const counted = () => { count.textContent = L('notes.custom_count', { n: prompt.value.trim().length, max: PROMPT_MAX }); };
    prompt.addEventListener('input', counted);
    counted();
    // Studio prompt presets (#7): 3 built-in starters + locally saved custom presets.
    const presetRow = el('div', { class: 'note-presets' });
    let userPresets: NotePreset[] = studio ? loadNotePresets() : [];
    const builtInPresets: NotePreset[] = studio ? [
      { name: L('notes.preset_feelings'), prompt: L('notes.preset_feelings_body') },
      { name: L('notes.preset_threads'), prompt: L('notes.preset_threads_body') },
      { name: L('notes.preset_npcs'), prompt: L('notes.preset_npcs_body') },
    ] : [];
    const renderPresets = () => {
      if (!studio) return;
      const all = [...builtInPresets, ...userPresets];
      const cur = prompt.value.trim();
      const chips = all.map((p) => {
        const b = el('button', { type: 'button', class: `filter-chip${cur === p.prompt ? ' on' : ''}`, text: p.name });
        b.addEventListener('click', () => {
          prompt.value = p.prompt;
          counted();
          renderPresets();
        });
        return b;
      });
      const savePreset = el('button', { type: 'button', class: 'mini ghost', text: `+ ${L('notes.preset_save')}` });
      savePreset.addEventListener('click', () => {
        const bodyText = prompt.value.trim();
        if (!bodyText) return;
        const firstLine = bodyText.split('\n')[0]!.trim().slice(0, 18) || 'Preset';
        userPresets = [{ name: firstLine, prompt: bodyText }, ...userPresets.filter((p) => p.prompt !== bodyText)].slice(0, 6);
        saveNotePresets(userPresets);
        renderPresets();
      });
      presetRow.replaceChildren(el('span', { class: 'muted', style: 'font-size:12px', text: `${L('notes.presets_label')}:` }),
        ...chips, savePreset);
    };
    if (studio) {
      prompt.addEventListener('input', renderPresets);
      renderPresets();
    }
    const setting = el('input', { type: 'checkbox' });
    const customArea = el('div', { style: 'display:none;margin:8px 0 12px' },
      ...(studio ? [presetRow] : []), prompt, count,
      el('div', { class: 'check' }, setting, el('span', { text: L('notes.custom_setting') })),
      el('p', { class: 'sub', text: L('notes.custom_setting_sub') }),
      el('p', { class: 'sub', text: L('notes.custom_unchecked') }));
    custom.addEventListener('change', () => { customArea.style.display = custom.checked ? '' : 'none'; });
    let saved = '';
    void deps.api<{ prompt?: string }>('GET', '/v1/notes/prompt', undefined, 15_000).then((r) => {
      saved = typeof r?.prompt === 'string' ? r.prompt : '';
      if (!prompt.value) { prompt.value = saved; counted(); renderPresets(); }
    }).catch(() => {}); // an older sidecar has no prompt: the box starts empty
    const length = el('select', { 'aria-label': L('notes.length') },
      el('option', { value: '3000', text: L('notes.short') }), el('option', { value: '6000', text: L('notes.long') }));
    // What a model writes the note's parts in (`notes.LANGUAGES`): the chat's own language, or English.
    const language = el('select', { 'aria-label': L('notes.language') },
      el('option', { value: 'chat', text: L('notes.lang_chat') }), el('option', { value: 'en', text: L('notes.lang_en') }));
    const secrets = el('input', { type: 'checkbox' });
    const warn = el('p', { class: 'sub warn', text: L('notes.secrets_warn'), style: 'display:none' });
    secrets.addEventListener('change', () => { warn.style.display = secrets.checked ? '' : 'none'; });
    const make = el('button', { class: 'primary' }, ...(studio ? [icon('sparkles', 15)] : []), L('notes.make'));
    const cancelBtn = el('button', { class: 'danger mini', style: 'display:none', text: L('notes.cancel', { s: 0 }) });
    const msg = el('div', { class: 'msg' });
    const cached = studio ? notesCache.get(conversation) : undefined;
    const results = el('div', {}, ...(cached
      ? [el('p', { class: 'sub', text: L('notes.cached_hint') }), noteResult(cached, msg, studio)]
      : studio ? [el('div', { class: 'studio-empty', text: L('notes.empty_hint') })] : []));
    let runSeq = 0;
    cancelBtn.addEventListener('click', () => {
      runSeq += 1;
      clearNotesTimer();
      make.disabled = false;
      cancelBtn.style.display = 'none';
      say(msg, L('notes.cancelled'), 'muted');
      const prev = studio ? notesCache.get(conversation) : undefined;
      results.replaceChildren(...(prev
        ? [el('p', { class: 'sub', text: L('notes.cached_hint') }), noteResult(prev, msg, studio)]
        : studio ? [el('div', { class: 'studio-empty', text: L('notes.empty_hint') })] : []));
    });
    make.addEventListener('click', async () => {
      const sections = kinds.filter((k) => k.box.checked).map((k) => k.box.value);
      if (!sections.length) return say(msg, L('notes.pick'), 'warn');
      const text = prompt.value.trim();
      if (custom.checked && !text) return say(msg, L('notes.custom_empty'), 'warn');
      const myRun = ++runSeq;
      let elapsed = 0;
      make.disabled = true;
      say(msg, L('act.working'));
      const waitBox = el('div', { class: 'studio-empty', text: studio ? L('notes.working_sec', { s: 0 }) : L('act.working') });
      results.replaceChildren(...(studio ? [waitBox] : []));
      if (studio) {
        cancelBtn.textContent = L('notes.cancel', { s: 0 });
        cancelBtn.style.display = '';
        clearNotesTimer();
        notesElapsedTimer = setInterval(() => {
          if (myRun !== runSeq) return clearNotesTimer();
          elapsed += 1;
          waitBox.textContent = L('notes.working_sec', { s: elapsed });
          cancelBtn.textContent = L('notes.cancel', { s: elapsed });
        }, 1000);
      }
      let unsaved = false;
      if (custom.checked && text !== saved) {
        try {
          await deps.api('PUT', '/v1/notes/prompt', { prompt: text }, 15_000);
          saved = text;
        } catch { unsaved = true; } // the note is still made from the box (C2)
      }
      // `language` only when not the sidecar's default (`chat`): the body is then the one an older sidecar was sent.
      // Whether a sidecar reads it is not reported (no `/v1/health` feature): an older one writes in the chat's language.
      const body: Record<string, unknown> = { sections, chars: Number(length.value), secrets: secrets.checked,
        ...(language.value !== 'chat' ? { language: language.value } : {}) };
      if (custom.checked) Object.assign(body, { custom_prompt: text, custom_setting: setting.checked });
      try {
        const r = await deps.api<NotesResult>('POST', `/v1/conversations/${conversation}/notes`,
          body, 900_000); // up to three model parts, each with a retry
        if (notesFor !== conversation || myRun !== runSeq) return;
        notesCache.set(conversation, r);
        results.replaceChildren(noteResult(r, msg, studio));
        const done = r.text ? L('notes.done') : L('notes.part_none', { part: L('notes.title') });
        say(msg, unsaved ? `${done} ${L('notes.custom_unsaved')}` : done, r.text && !unsaved ? 'ok' : 'warn');
      } catch (error) {
        if (myRun !== runSeq) return;
        say(msg, errorText(lang, error), 'err');
      } finally {
        if (myRun === runSeq) {
          clearNotesTimer();
          make.disabled = false;
          cancelBtn.style.display = 'none';
        }
      }
    });
    if (!studio) {
      target.replaceChildren(el('h2', { text: L('notes.title') }), el('p', { class: 'sub', text: L('notes.sub') }),
        ...kinds.map((k) => k.row), customArea,
        el('div', { class: 'row' }, field(L('notes.length'), length), field(L('notes.language'), language)),
        el('div', { class: 'check' }, secrets, el('span', { text: L('notes.secrets') })), warn,
        el('div', { class: 'btns' }, make), msg, results);
      return;
    }
    const leftCol = el('div', { class: 'studio-col' },
      el('h3', { text: L('notes.config_head') }),
      ...kinds.map((k) => k.row), customArea,
      el('div', { class: 'row' }, field(L('notes.length'), length), field(L('notes.language'), language)),
      el('div', { class: 'check' }, secrets, el('span', { text: L('notes.secrets') })), warn,
      estBar, el('div', { class: 'btns' }, make, cancelBtn), msg);
    const rightCol = el('div', { class: 'studio-col' },
      el('h3', { text: L('notes.preview_head') }), results);
    target.replaceChildren(
      el('div', { class: 'studio-head' }, el('h2', { text: L('notes.title') }), el('p', { class: 'sub', text: L('notes.studio_sub') })),
      el('div', { class: 'notes-studio' }, leftCol, rightCol));
  }

  return {
    buildNotes,
    getFor: () => notesFor,
    resetFor: () => { notesFor = null; },
    clearTimer: clearNotesTimer,
  };
}
