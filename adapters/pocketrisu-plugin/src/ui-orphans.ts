// Orphan conversations bulk cleanup card extracted from ui.ts (PHASE-74 W2-5).

import type { Lang } from './i18n';
import {
  chunkIds, formatOrphanDate, orphanLabel, selectionSummary,
  type BatchDeleteResult, type HostChatScan, type OrphanPreview, type OrphanRow,
} from './orphans';
import { el, errorText, say, type Localizer, type PanelDeps } from './ui-dom';

export interface OrphansContext {
  deps: PanelDeps;
  lang: Lang;
  L: Localizer;
  onConversationsRemoved(removed: Set<string>): void;
}

/** Settings card: clean up conversations missing from the host (PHASE-68, H22, ADR 0009). */
export function buildOrphansCard(ctx: OrphansContext): HTMLElement {
  const { deps, lang, L, onConversationsRemoved } = ctx;
  let orphanRows: OrphanRow[] = [];
  let orphanSelected = new Set<string>();
  let orphanArmed = false;
  let orphanBusy = false;
  let orphanTotalHost = 0;
  let orphanMatchedActive = 0;
  const orphanScan = el('button', { text: L('orph.scan') });
  const orphanSummary = el('p', { class: 'sub', style: 'display:none;margin-top:12px' });
  const orphanSelectAll = el('input', { type: 'checkbox', class: 'orph-select-all' });
  const orphanCount = el('span', { class: 'muted', style: 'font-size:13px' });
  const orphanHead = el('div', { class: 'orph-head', style: 'display:none' },
    el('label', { class: 'orph-all' }, orphanSelectAll, el('span', { text: L('orph.select_all') })),
    orphanCount);
  const orphanList = el('div', { class: 'orph-list', style: 'display:none' });
  const orphanBanner = el('div', { class: 'orph-banner', style: 'display:none' });
  const orphanDelete = el('button', { class: 'danger', style: 'display:none', disabled: true,
    text: L('orph.delete', { n: 0 }) });
  const orphanMsg = el('div', { class: 'msg' });

  const formatCarryTargetList = (targets: { character?: string | null; chat?: string | null; id?: string | null;
    target_missing?: boolean }[]) => targets.map((tg) => {
    const name = orphanLabel(tg, L('orph.unnamed'));
    return tg.target_missing ? L('orph.carry_target_missing', { name }) : name;
  }).join(', ');

  function syncOrphanControls(): void {
    const sum = selectionSummary(orphanRows, orphanSelected);
    const hasRows = sum.totalCount > 0;
    orphanHead.style.display = hasRows ? '' : 'none';
    orphanList.style.display = hasRows ? '' : 'none';
    orphanDelete.style.display = hasRows ? '' : 'none';
    if (!hasRows) {
      orphanBanner.style.display = 'none';
      orphanSelectAll.checked = false;
      orphanSelectAll.indeterminate = false;
      orphanDelete.disabled = true;
      return;
    }
    orphanSelectAll.checked = sum.allSelected;
    orphanSelectAll.indeterminate = sum.indeterminate;
    orphanSelectAll.disabled = orphanBusy;
    orphanCount.textContent = L('orph.selected_count', { n: sum.selectedCount, total: sum.totalCount });
    if (sum.activeCarryTargets.length > 0) {
      orphanBanner.textContent = L('orph.carry_banner', {
        n: sum.activeCarryTargets.length,
        targets: formatCarryTargetList(sum.activeCarryTargets),
      });
      orphanBanner.style.display = '';
    } else {
      orphanBanner.style.display = 'none';
    }
    orphanDelete.disabled = orphanBusy || sum.selectedCount === 0;
    orphanDelete.textContent = orphanArmed
      ? L('orph.delete_confirm', { n: sum.selectedCount })
      : L('orph.delete', { n: sum.selectedCount });
  }

  function disarmOrphan(): void {
    if (!orphanArmed) return;
    orphanArmed = false;
    say(orphanMsg, '');
  }

  function renderOrphanList(): void {
    orphanList.replaceChildren(...orphanRows.map((row) => {
      const box = el('input', { type: 'checkbox', 'data-orph-id': row.id });
      box.checked = orphanSelected.has(row.id);
      box.disabled = orphanBusy;
      box.addEventListener('change', () => {
        if (box.checked) orphanSelected.add(row.id);
        else orphanSelected.delete(row.id);
        disarmOrphan();
        syncOrphanControls();
      });
      const metaBits = [row.messages > 0 ? L('orph.msgs', { n: row.messages }) : L('orph.stub')];
      const when = formatOrphanDate(row.last_retrieval || row.created_at);
      if (when) metaBits.push(L(row.last_retrieval ? 'orph.last_used' : 'orph.created', { when }));
      const bodyChildren: HTMLElement[] = [
        el('span', { class: 'orph-title', text: orphanLabel(row, L('orph.unnamed')) }),
        el('span', { class: 'orph-meta', text: metaBits.join(' · ') }),
      ];
      if (row.carried_by.length > 0) {
        bodyChildren.push(el('span', {
          class: 'orph-carry-warn',
          text: L('orph.carry_badge', { targets: formatCarryTargetList(row.carried_by) }),
        }));
      }
      const hasCarry = row.carried_by.length > 0;
      return el('label', { class: `orph-row${hasCarry ? ' has-carry' : ''}` },
        box, el('span', { class: 'orph-row-body' }, ...bodyChildren));
    }));
    syncOrphanControls();
  }

  orphanSelectAll.addEventListener('change', () => {
    if (orphanSelectAll.checked) orphanSelected = new Set(orphanRows.map((r) => r.id));
    else orphanSelected.clear();
    for (const box of Array.from(orphanList.querySelectorAll<HTMLInputElement>('input[data-orph-id]'))) {
      box.checked = orphanSelectAll.checked;
    }
    disarmOrphan();
    syncOrphanControls();
  });

  orphanScan.addEventListener('click', async () => {
    if (orphanBusy) return;
    orphanBusy = true;
    orphanArmed = false;
    orphanRows = [];
    orphanSelected = new Set();
    orphanSummary.style.display = 'none';
    orphanScan.disabled = true;
    renderOrphanList();
    say(orphanMsg, L('orph.scanning'));
    try {
      const scan: HostChatScan = deps.scanHostChats
        ? await deps.scanHostChats()
        : { ok: false, reason: 'unsupported' };
      if (!scan.ok) {
        const key = scan.reason === 'denied' ? 'orph.err_denied'
          : scan.reason === 'invalid' ? 'orph.err_invalid' : 'orph.err_unsupported';
        say(orphanMsg, L(key), 'err');
        return;
      }
      // Q3 (a): an empty host list blocks cleanup rather than risking a wipe on host schema/load issues.
      if (scan.chatIds.length === 0) {
        say(orphanMsg, L('orph.err_empty_host'), 'warn');
        return;
      }
      const preview = await deps.api<OrphanPreview>('POST', '/v1/conversations/orphans/preview',
        { host: 'pocketrisu', active_chat_refs: scan.chatIds }, 30_000);
      if (!preview.orphans.length) {
        say(orphanMsg, L('orph.none', { matched: preview.matched_active, total: preview.total_host_conversations }), 'ok');
        return;
      }
      // Q1 (a): all candidates start unchecked by default; user picks via row checkboxes or Select all.
      orphanRows = preview.orphans;
      orphanSelected = new Set();
      orphanTotalHost = preview.total_host_conversations;
      orphanMatchedActive = preview.matched_active;
      orphanSummary.textContent = L('orph.summary', {
        total: orphanTotalHost,
        n: orphanRows.length,
        matched: orphanMatchedActive,
      });
      orphanSummary.style.display = '';
      say(orphanMsg, '');
    } catch (error) {
      const msg = error instanceof Error ? error.message : String(error);
      say(orphanMsg, /-> HTTP (?:404|405)\b/.test(msg) ? L('orph.no_sidecar') : errorText(lang, error), 'err');
    } finally {
      orphanBusy = false;
      orphanScan.disabled = false;
      renderOrphanList();
    }
  });

  orphanDelete.addEventListener('click', async () => {
    if (orphanBusy) return;
    const sum = selectionSummary(orphanRows, orphanSelected);
    if (sum.selectedCount === 0) return;
    if (!orphanArmed) {
      orphanArmed = true;
      syncOrphanControls();
      say(orphanMsg, sum.activeCarryTargets.length > 0
        ? L('orph.delete_warn_carry', { n: sum.selectedCount, m: sum.totalMessages, c: sum.activeCarryTargets.length })
        : L('orph.delete_warn', { n: sum.selectedCount, m: sum.totalMessages }), 'err');
      return;
    }
    orphanArmed = false;
    orphanBusy = true;
    orphanScan.disabled = true;
    renderOrphanList();
    say(orphanMsg, L('orph.deleting'));
    const removed = new Set<string>();
    let deletedConvs = 0;
    let deletedMsgs = 0;
    let deletedCarry = 0;
    try {
      for (const batch of chunkIds(Array.from(orphanSelected))) {
        const res = await deps.api<BatchDeleteResult>('POST', '/v1/conversations/delete-batch', { ids: batch }, 120_000);
        for (const item of res.deleted ?? []) removed.add(item.id);
        for (const id of res.not_found ?? []) removed.add(id);
        deletedConvs += res.totals?.conversations ?? (res.deleted?.length ?? 0);
        deletedMsgs += res.totals?.messages ?? 0;
        deletedCarry += res.totals?.carry_links ?? 0;
      }
      say(orphanMsg, deletedCarry > 0
        ? L('orph.done_carry', { n: deletedConvs, m: deletedMsgs, c: deletedCarry })
        : L('orph.done', { n: deletedConvs, m: deletedMsgs }), 'ok');
    } catch (error) {
      say(orphanMsg, errorText(lang, error), 'err');
    } finally {
      if (removed.size > 0) {
        orphanRows = orphanRows
          .filter((r) => !removed.has(r.id))
          .map((r) => ({ ...r, carried_by: r.carried_by.filter((t) => !removed.has(t.id)) }));
        orphanTotalHost = Math.max(orphanMatchedActive + orphanRows.length, orphanTotalHost - deletedConvs);
        for (const id of removed) orphanSelected.delete(id);
        onConversationsRemoved(removed);
        if (!orphanRows.length) {
          orphanSummary.style.display = 'none';
        } else {
          orphanSummary.textContent = L('orph.summary', {
            total: orphanTotalHost,
            n: orphanRows.length,
            matched: orphanMatchedActive,
          });
        }
      }
      orphanBusy = false;
      orphanScan.disabled = false;
      renderOrphanList();
    }
  });

  return el('div', { class: 'card', id: 'nmos-orphans' },
    el('h2', { text: L('orph.title') }), el('p', { class: 'sub', text: L('orph.sub') }),
    el('div', { class: 'btns' }, orphanScan),
    orphanSummary, orphanHead, orphanList, orphanBanner,
    el('div', { class: 'btns' }, orphanDelete), orphanMsg);
}
