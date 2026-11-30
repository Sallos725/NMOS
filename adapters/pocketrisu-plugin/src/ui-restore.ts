// Archive export and chunked restore cards extracted from ui.ts (PHASE-74 W2-5).

import type { Lang } from './i18n';
import { uploadArchive, waitFor, type ArchiveSummary } from './restore';
import { archiveName, el, errorText, say, type Localizer, type PanelDeps } from './ui-dom';

/** Fetch an archive from the sidecar and save it (ADR 0050, H21), saying how it went under the button. */
export async function exportTo(
  deps: PanelDeps,
  lang: Lang,
  L: Localizer,
  button: HTMLButtonElement,
  msg: HTMLElement,
  path: string,
  kind: string,
): Promise<void> {
  button.disabled = true;
  say(msg, L('exp.working'));
  try {
    const size = await deps.download(path, archiveName(kind, new Date()));
    say(msg, L('exp.saved', { mb: (size / 1_048_576).toFixed(1) }), 'ok');
  } catch (error) {
    say(msg, errorText(lang, error), 'err');
  } finally {
    button.disabled = false;
  }
}

/** Settings card: export all conversations (applied at once; ADR 0050). */
export function buildExportCard(deps: PanelDeps, lang: Lang, L: Localizer): HTMLElement {
  const exportEmbeddings = el('input', { type: 'checkbox' });
  const exportAll = el('button', { text: L('exp.all') });
  const exportMsg = el('div', { class: 'msg' });
  exportAll.addEventListener('click', () => void exportTo(
    deps, lang, L, exportAll, exportMsg,
    `/v1/archive${exportEmbeddings.checked ? '?embeddings=true' : ''}`, 'all',
  ));
  return el('div', { class: 'card', id: 'nmos-backup' },
    el('h2', { text: L('exp.title') }), el('p', { class: 'sub', text: L('exp.sub') }),
    el('div', { class: 'check' }, exportEmbeddings, el('span', { text: L('exp.embeddings') })),
    el('div', { class: 'btns' }, exportAll), exportMsg);
}

/** Settings card: restore from an archive (applied at once; PHASE-38). */
export function buildRestoreCard(deps: PanelDeps, lang: Lang, L: Localizer): HTMLElement {
  const restoreFile = el('input', { type: 'file', accept: '.zip,application/zip', style: 'display:none' });
  const restorePick = el('button', { text: L('rst.pick') });
  const restoreMsg = el('div', { class: 'msg' });
  const restoreSummary = el('div', {});
  const restoreGo = el('button', { text: L('rst.restore'), style: 'display:none' });
  const restoreCancel = el('button', { text: L('rst.cancel'), style: 'display:none' });
  let restoreId: string | null = null;
  const restoreIdle = (id: string | null) => {
    restoreId = id;
    restorePick.disabled = false;
    restoreGo.style.display = restoreCancel.style.display = id ? '' : 'none';
    restoreGo.disabled = restoreCancel.disabled = false;
  };
  restorePick.addEventListener('click', () => restoreFile.click());
  restoreFile.addEventListener('change', async () => {
    const file = restoreFile.files?.[0];
    restoreFile.value = '';  // picking the same file again fires `change` again
    if (!file) return;
    restoreSummary.replaceChildren();
    restoreIdle(null);
    // Each chunk is hashed with crypto.subtle, which a page over plain HTTP on another host does not have (H8).
    if (!globalThis.crypto?.subtle) return say(restoreMsg, L('rst.insecure'), 'err');
    restorePick.disabled = true;
    try {
      const up = await uploadArchive(deps.api, file, (sent, total) => say(restoreMsg, L('rst.uploading', {
        pct: total ? Math.floor((sent / total) * 100) : 100, sent: (sent / 1_048_576).toFixed(1),
        total: (total / 1_048_576).toFixed(1) })));
      say(restoreMsg, L('rst.checking'));
      await deps.api('POST', `/v1/archive/uploads/${up.id}/check`, {});  // nativeFetch refuses a POST without a body
      const view = await waitFor(deps.api, up.id, ['checked', 'refused']);
      if (view.state === 'refused' || !view.summary) {
        say(restoreMsg, L('rst.refused', { why: view.detail ?? '' }), 'err');
        restoreIdle(null);
        return;
      }
      showSummary(view.summary);
      const blocked = view.summary.conversations.some((c) => c.here);
      say(restoreMsg, blocked ? L('rst.blocked') : '', blocked ? 'err' : 'muted');
      restoreIdle(up.id);
      restoreGo.disabled = blocked;
    } catch (error) {
      say(restoreMsg, errorText(lang, error), 'err');
      restoreIdle(null);
    }
  });
  /** What the checked archive holds: its scope, chats (those already here marked), settings and upgrades (Q2, Q5). */
  function showSummary(s: ArchiveSummary): void {
    const head = L('rst.summary', { scope: L(s.scope === 'install' ? 'rst.scope_install' : 'rst.scope_chats'),
      n: s.conversations.length, version: s.nmos_version ?? '?', date: (s.created_at ?? '').slice(0, 10) });
    const list = el('ul', {}, ...s.conversations.map((c) => el('li', {
      text: `${c.character ?? L('rst.no_character')} — ${c.chat ?? `${L('rst.no_chat')} (${c.host_chat_ref.slice(0, 8)})`}`
        + (c.here ? ` (${L('rst.here')})` : '') })));
    restoreSummary.replaceChildren(el('p', { class: 'sub', text: head }), list,
      ...(s.settings_added.length ? [el('p', { class: 'sub', text: L('rst.settings', {
        keys: s.settings_added.map((x) => (x.value !== undefined ? `${x.key} = ${String(x.value)}` : x.key)).join(', ') }) })] : []),
      ...(s.migrations.length ? [el('p', { class: 'sub', text: L('rst.migrations', { list: s.migrations.join(', ') }) })] : []));
  }
  restoreGo.addEventListener('click', async () => {
    const id = restoreId;
    if (!id) return;
    restoreGo.disabled = restoreCancel.disabled = restorePick.disabled = true;
    say(restoreMsg, L('rst.restoring'));
    try {
      await deps.api('POST', `/v1/archive/uploads/${id}/restore`, {});
      const view = await waitFor(deps.api, id, ['restored', 'failed']);
      if (view.state === 'restored' && view.result) {
        say(restoreMsg, L('rst.done', { n: view.result.conversations.length, jobs: view.result.queued_jobs ?? 0 })
          + (view.detail ? ` ${view.detail}` : ''), 'ok');
      } else {
        say(restoreMsg, L('rst.failed', { why: view.detail ?? '' }), 'err');
      }
      restoreSummary.replaceChildren();
    } catch (error) {
      say(restoreMsg, errorText(lang, error), 'err');
    }
    restoreIdle(null);
  });
  restoreCancel.addEventListener('click', async () => {
    const id = restoreId;
    restoreIdle(null);
    restoreSummary.replaceChildren();
    say(restoreMsg, '');
    if (id) await deps.api('DELETE', `/v1/archive/uploads/${id}`).catch(() => undefined);
  });
  return el('div', { class: 'card' },
    el('h2', { text: L('rst.title') }), el('p', { class: 'sub', text: L('rst.sub') }),
    el('div', { class: 'btns' }, restorePick, restoreGo, restoreCancel), restoreFile, restoreSummary, restoreMsg);
}
