"""Read-only inspector: plain server-rendered HTML, every value escaped. Korean by default, English
with `?lang=en`. `embed=True` returns only the body, without the language switch, for the plugin panel
(which cannot open a browser tab, ARCHITECTURE H15)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from html import escape
from typing import Any
from urllib.parse import quote

from .entities import USER_NAMES, norm
from .predicates import CONDITIONED_PREDICATES, V21_PREDICATES, address_label, guise
from .repairs import READ_REGISTRY, offered
from .facts import STANDING, earlier, first, participant_entities, symmetric
from . import scene, timeline, tokens
from .packet import TURN_POLICIES
from .readmodel import TURN_TRACES
from .retrieval import CAST_GOALS, cast_facts
from .summaries import LAG, MESSAGE_CHARS, WINDOW
from .memorymap import told_chains
from .ui_common import (
    FAVICON,
    HORIZON_TURNS,
    SIGNS,
    STALE_TURNS,
    T,
    _TURN_HREF,
    _UUID,
    _act,
    _close,
    _corrections,
    _enc,
    _epistemic_acts,
    _exclude_marks,
    _fix,
    _forgot_what,
    _guise_grouped,
    _happened_span,
    _knowledge,
    _named,
    _repair_target,
    _repair_value,
    _secret_status,
    _step,
    _t,
    _turn,
    _undo,
    _v,
    _who_to,
    _with,
    chip,
    cond_extra,
    cond_label,
    fact_line_text,
    feeling_detail,
    feeling_dot,
    feeling_sign,
    happened_mark,
    happened_text,
    last_said,
    note_blocks,
    pairs,
    query,
    stale,
    stale_after,
    timestamp,
    toward_guise,
    turn_link,
    turn_links,
)

STYLE = (
    ":root{color-scheme:dark;" + tokens.css_vars() + ";"
    "--bg:var(--c-bg);--sunken:var(--c-sunken);--surface:var(--c-surface);--raised:var(--c-raised);"
    "--raised-hover:var(--c-raised-hover);--fg:var(--c-text);--fg-strong:var(--c-text-strong);"
    "--fg-soft:var(--c-text-soft);--muted:var(--c-text-muted);--line:var(--c-line);"
    "--line-strong:var(--c-line-strong);--line-hover:var(--c-line-hover);--chip:var(--c-raised);"
    "--accent:var(--c-link);--pos:var(--c-ok);--neg:var(--c-err);--mix:var(--c-warn)}\n"
    + tokens.BROWSER_BAR_STYLE
    + """
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.65 system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:1120px;margin:0 auto;padding:20px 22px 48px}
h1{font-size:21px;font-weight:650;letter-spacing:-0.015em;color:var(--fg-strong);margin:0 0 6px}
h2{font-size:16.5px;font-weight:650;letter-spacing:-0.01em;color:var(--fg-strong);margin:24px 0 10px}
a{color:var(--accent);text-decoration:none} a:hover{text-decoration:underline}
.muted{color:var(--muted)} .mono{font-family:ui-monospace,monospace;font-size:13px}
pre.mono{white-space:pre-wrap;background:var(--sunken);border:1px solid var(--line);padding:12px 14px;border-radius:10px;margin:6px 0 0;color:var(--fg-soft);line-height:1.6}
.top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:8px}
.refresh{margin:0} .refresh button{font:inherit;font-size:13.5px;font-weight:500;color:var(--fg);background:var(--raised);border:1px solid var(--line-strong);border-radius:8px;padding:6px 12px;cursor:pointer;transition:background .15s ease,border-color .15s ease}
.refresh button:hover{background:var(--raised-hover);border-color:var(--line-hover);color:var(--fg-strong)}
.lang{font-size:13px;white-space:nowrap;color:var(--muted)}
.ref{display:block;font-family:ui-monospace,monospace;font-size:12.5px;color:var(--muted);margin-top:2px}
.wrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px;background:var(--surface);margin:8px 0}
main>details .wrap{background:var(--sunken);border-radius:10px}
table{width:100%;border-collapse:collapse} th,td{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line);vertical-align:top}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover td{background:rgba(255,255,255,0.025)}
th{font-weight:600;color:var(--muted);font-size:12.5px;background:rgba(0,0,0,0.14);white-space:nowrap}
.chip{display:inline-flex;align-items:center;padding:2px 9px;border-radius:99px;background:var(--chip);border:1px solid var(--line-strong);font-size:12.5px;color:var(--fg-soft);white-space:nowrap}
.fd{display:inline-block;width:8px;height:8px;border-radius:50%;margin:0 5px 1px 0;vertical-align:middle}
.fd.pos{background:var(--pos)} .fd.neg{background:var(--neg)} .fd.mix{background:var(--mix)}
.warn{color:var(--mix)} .n{display:inline-flex;align-items:center;justify-content:center;color:var(--muted);background:var(--raised);border:1px solid var(--line);border-radius:99px;padding:0 7px;font-weight:600;font-size:12px;margin-left:4px;vertical-align:1px}
.toc{margin:14px 0 12px;font-size:0;line-height:1}
.toc a{display:inline-flex;align-items:center;gap:4px;font-size:13px;padding:6px 11px;margin:0 6px 6px 0;border-radius:9px;background:var(--surface);border:1px solid var(--line);color:var(--fg-soft);transition:background .15s ease,border-color .15s ease,color .15s ease}
.toc a:hover{background:var(--raised);border-color:var(--line-hover);color:var(--fg-strong);text-decoration:none}
.toc a.warn{color:var(--mix);border-color:rgba(232,172,67,0.38);background:rgba(232,172,67,0.10)}
.toc.insp-tabs{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:9px 11px;border-radius:12px;background:var(--surface);border:1px solid var(--line);margin:14px 0 12px;font-size:13px;line-height:1.2}
.toc.insp-tabs a{margin:0;background:var(--sunken);border-color:var(--line)}
.toc.insp-tabs a.on{background:rgba(74,106,245,0.18);border-color:rgba(74,106,245,0.52);color:var(--fg-strong);font-weight:600}
.toc.insp-tabs a.on .n{background:rgba(74,106,245,0.24);border-color:rgba(74,106,245,0.42);color:var(--fg-strong)}
.toc.insp-tabs .toc-all{margin-left:auto;display:inline-flex;align-items:center;padding:6px 11px;border-radius:9px;font:inherit;font-size:12.5px;font-weight:550;background:var(--raised);border:1px solid var(--line-strong);color:var(--fg-soft);cursor:pointer;transition:background .15s ease,border-color .15s ease,color .15s ease}
.toc.insp-tabs .toc-all:hover{background:var(--raised-hover);border-color:var(--line-hover);color:var(--fg-strong)}
.toc.insp-tabs .toc-all.on{background:rgba(74,106,245,0.16);border-color:rgba(74,106,245,0.48);color:var(--fg-strong)}
@media (min-width:721px){.toc.insp-tabs{position:sticky;top:56px;z-index:15;background:rgba(30,33,42,0.95);backdrop-filter:blur(12px);box-shadow:0 6px 18px rgba(0,0,0,0.28)}}
.who{margin:10px 0 6px;font-size:0;line-height:1}
.who a,.who b{display:inline-flex;align-items:center;padding:4px 11px;margin:0 6px 6px 0;border-radius:99px;background:var(--surface);border:1px solid var(--line);color:var(--fg-soft);font-size:13px;font-weight:500}
.who b{background:rgba(74,106,245,0.16);border-color:rgba(74,106,245,0.42);color:var(--fg-strong);font-weight:600}
.who a:hover{background:var(--raised);border-color:var(--line-hover);color:var(--fg-strong);text-decoration:none}
main>details{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:14px 18px;margin:14px 0}
main>details>summary{cursor:pointer;list-style:none} main>details>summary::-webkit-details-marker{display:none}
main>details>summary h2{display:inline-block;margin:0}
details>summary{cursor:pointer;list-style:none} details>summary::-webkit-details-marker{display:none}
details>summary h2{display:inline-block} details>summary h2::before{content:"\\25B8  ";color:var(--muted)}
details[open]>summary h2::before{content:"\\25BE  ";color:var(--accent)}
main>details[open]>summary{margin-bottom:12px}
details.meta{margin:6px 0 0;font-size:13px;background:var(--sunken);border:1px solid var(--line);border-radius:8px;padding:6px 10px} details.meta p{margin:4px 0}
@media (max-width:720px){main{padding:14px 14px 40px}main>details{padding:12px 14px}}
"""
    + timeline.STYLE
)

LANGS = ("ko", "en")

def q_lang(lang: str) -> str:
    """The query that keeps the page's language on a link."""
    return "?lang=en" if lang == "en" else ""


def lang_of(value: str | None) -> str:
    return value if value in LANGS else "ko"


def span_of(value: str | None) -> str | None:
    """The time window a timeline draws (PHASE-32 Q7): `recent`, or the whole chat."""
    return "recent" if value == "recent" else None


def _with_span(q: str, span: str | None) -> str:
    return q if span is None else (q + "&" if q else "?") + f"span={span}"


def _tl_t(lang: str):
    """The timeline's translator: a stored value without a string of its own shows as itself."""
    return lambda key: _t(lang, key) if key in T else key.split(".", 1)[-1]


def _tl_switch(path: str, q: str, span: str | None, lang: str, panel: bool = False) -> str:
    """The two time windows (PHASE-32 Q7): links that keep the token and the language, or in the panel plain choices
    the plugin answers (`data-span`) by asking for the timeline again."""
    choices = ((None, _t(lang, "tl.all")), ("recent", _t(lang, "tl.recent").format(n=timeline.RECENT)))
    links = [f"<b>{_v(name)}</b>" if value == span
             else f"<span class=\"tl-span\" data-span=\"{value or ''}\">{_v(name)}</span>" if panel
             else f"<a href=\"{path}{_with_span(q, value)}\">{_v(name)}</a>"
             for value, name in choices]
    return f"<p class=\"tl-switch\">{' · '.join(links)}</p>"


LAZY = "<div class=\"tl-lazy\"></div>"  # where the plugin puts the timeline when its section is opened (PHASE-32 step 3)
LAZY_STATUS = "<div class=\"tl-lazy tl-status\"></div>"  # the status window's, asked for as `part=status` (PHASE-39)


def character_timeline(conv: dict[str, Any], entity_id: str, view: dict[str, Any], lang: str = "ko",
                       now: int | None = None, span: str | None = None) -> str:
    """A character's timeline alone, in the panel's form (PHASE-32 step 3): the plugin asks for it when the section
    opens. Empty when the entity is gone or is not a character."""
    entity = next((e for e in view["entities"] if e["id"] == entity_id), None)
    if entity is None or entity["type"] != "character":
        return ""
    return timeline.character(_tl_t(lang), entity_id, view["facts"], view.get("threads", []),
                              {norm(n) for n in entity["names"]}, now, span,
                              _tl_switch("", "", span, lang, panel=True), panel=True)


def conversation_status(hist: dict[str, list[dict[str, Any]]], now: int | None, lang: str = "ko",
                        span: str | None = None) -> str:
    """The status window's lanes alone, in the panel's form (PHASE-39 Q3a), asked for when their section opens."""
    return timeline.status(_tl_t(lang), hist, now, span, _tl_switch("", "", span, lang, panel=True), panel=True)


def conversation_cast(conv: dict[str, Any], cast: dict[str, Any], now: int | None, lang: str = "ko",
                      span: str | None = None) -> str:
    """The conversation's cast lines alone, in the panel's form (PHASE-32 step 3); a line opens that character's page."""
    path = f"/inspector/c/{conv['id']}"
    return timeline.cast(_tl_t(lang), cast["entities"], cast["facts"], cast.get("scene") or [], now, span,
                         lambda eid: f"{path}/e/{eid}", _tl_switch("", "", span, lang, panel=True), panel=True)


# Progressive navigation for standalone browser pages (PHASE-72): floating Back-to-Top button + section tabs.
# Never emitted for `embed=True` (the plugin panel runs its own DOM enhancement). Zero innerHTML, zero user data.
PAGE_SCRIPT = (
    "<script data-nmos-nav=\"1\">(function(){"
    "var topBtn=document.querySelector('.nm-top');"
    "if(topBtn){"
    "var syncTop=function(){topBtn.classList.toggle('show',window.scrollY>280);};"
    "window.addEventListener('scroll',syncTop,{passive:true});"
    "topBtn.addEventListener('click',function(){window.scrollTo({top:0,behavior:'smooth'});});"
    "syncTop();}"
    "var toc=document.querySelector('main>p.toc');"
    "var secs=Array.prototype.slice.call(document.querySelectorAll('main>details[id^=\"s-\"]'));"
    "if(!toc||secs.length<2)return;"
    "var byId={},defOpen={};"
    "secs.forEach(function(d){byId[d.id]=d;defOpen[d.id]=d.open;});"
    "var links=Array.prototype.slice.call(toc.querySelectorAll('a[href^=\"#s-\"]'));"
    "if(links.length<2)return;"
    "var allLbl=(topBtn&&topBtn.getAttribute('data-all'))||'Show all';"
    "var oneLbl=(topBtn&&topBtn.getAttribute('data-one'))||'Tab view';"
    "var toggle=document.createElement('button');"
    "toggle.type='button';toggle.className='toc-all';"
    "toc.classList.add('insp-tabs');toc.setAttribute('role','tablist');"
    "while(toc.firstChild)toc.removeChild(toc.firstChild);"
    "links.forEach(function(a){a.setAttribute('role','tab');toc.appendChild(a);});"
    "toc.appendChild(toggle);"
    "var showAll=false;"
    "var activeId=(secs.find(function(d){return d.open;})||secs[0]).id;"
    "function secOfHash(h){"
    "if(!h||h.charAt(0)!=='#')return null;"
    "var id=h.slice(1);if(byId[id])return id;"
    "var el=document.getElementById(id);"
    "while(el){if(el.tagName==='DETAILS'&&byId[el.id])return el.id;el=el.parentElement;}"
    "return null;}"
    "function render(){"
    "secs.forEach(function(d){"
    "if(showAll){d.style.display='';d.open=Boolean(defOpen[d.id]||d.id===activeId);}"
    "else{var on=d.id===activeId;d.style.display=on?'':'none';if(on)d.open=true;}});"
    "links.forEach(function(a){"
    "var on=!showAll&&a.getAttribute('href')==='#'+activeId;"
    "a.classList.toggle('on',on);a.setAttribute('aria-selected',on?'true':'false');});"
    "toggle.textContent=showAll?oneLbl:allLbl;"
    "toggle.classList.toggle('on',showAll);"
    "toggle.setAttribute('aria-pressed',showAll?'true':'false');}"
    "var initSec=secOfHash(location.hash);if(initSec)activeId=initSec;"
    "render();"
    "links.forEach(function(a){a.addEventListener('click',function(e){"
    "var id=(a.getAttribute('href')||'').slice(1);if(!byId[id])return;"
    "if(!showAll){e.preventDefault();activeId=id;render();"
    "try{history.replaceState(null,'','#'+id);}catch(_){}"
    "var secTop=byId[id].getBoundingClientRect().top,tocBot=toc.getBoundingClientRect().bottom;"
    "if(secTop<tocBot)window.scrollTo({top:Math.max(0,secTop+window.scrollY-tocBot-10),behavior:'smooth'});"
    "}else{byId[id].open=true;}});});"
    "toggle.addEventListener('click',function(){showAll=!showAll;render();});"
    "document.addEventListener('click',function(e){"
    "var a=e.target&&e.target.closest?e.target.closest('a[href^=\"#\"]'):null;"
    "if(!a||a.closest('p.toc'))return;"
    "var id=secOfHash(a.getAttribute('href'));"
    "if(id&&!showAll&&id!==activeId){activeId=id;render();}});"
    "window.addEventListener('hashchange',function(){"
    "var id=secOfHash(location.hash);"
    "if(id){activeId=id;if(!showAll)render();else byId[id].open=true;}});"
    "})();</script>"
)


def page(title: str, body: str, lang: str = "ko", token: str | None = None) -> str:
    return (f"<!doctype html><html lang=\"{lang}\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" "
            f"content=\"width=device-width,initial-scale=1\"><title>{escape(title)}</title>"
            f"<link rel=\"icon\" type=\"image/svg+xml\" href=\"{escape(FAVICON)}\"><style>{STYLE}</style>"
            f"</head><body>{tokens.browser_bar('inspector', lang, token)}<main>{body}</main>"
            f"{tokens.browser_top_button(lang, tab_labels=True)}{PAGE_SCRIPT}</body></html>")


def _facts_kept(timings: dict[str, Any], lang: str = "en") -> str | None:
    """Fact lines that fit the budget out of those offered (ADR 0026); traces before it only offered. When
    memory was left out, the budget that would hold it all (ADR 0036)."""
    if "facts" not in timings:
        return None
    kept = f"{timings['kept_facts']}/{timings['facts']}" if "kept_facts" in timings else f"?/{timings['facts']}"
    return kept + (f" ({_t(lang, 'fits_at').format(n=timings['fits_at'])})" if timings.get("fits_at") else "")


def table(headers: list[str], rows: Iterable[list[str]], ids: Iterable[str] | None = None) -> str:
    """A table; `ids` give its rows an anchor (`id`), outside the panel only (PHASE-32)."""
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    rows = list(rows)
    marks = [f" id=\"{_v(i)}\"" for i in ids] if ids is not None else [""] * len(rows)
    body = "".join(f"<tr{mark}>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row, mark in zip(rows, marks))
    return f"<div class=\"wrap\"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"


def _setting_fold(lang: str, story: str, setting: str, n: int) -> str:
    """Rows the setting alone gave (lorebook, card; ADR 0047) folded under one line after the story's own (owner,
    2026-10-07: a lorebook brings many, often in another language, and buried what the story said)."""
    if not n:
        return story
    return (story + f"<details class=\"fold-setting\"><summary class=\"muted\">"
            f"{_v(_t(lang, 'setting_fold').format(n=n))}</summary>{setting}</details>")


# Matches the "status-block" and "hp" rules in config/parsers.example.json.
NO_STATE_EXAMPLE = "```status\nHP: 80/100\nMP: 30/30\nLocation: Cafe\n```"


def _no_state_example(lang: str) -> str:
    return f"<p class=\"muted\">{_t(lang, 'no_state_hint')}</p><pre class=\"mono\">{_v(NO_STATE_EXAMPLE)}</pre>"


# (id, title, count or None, body, open by default)
Section = tuple[str, str, int | None, str, bool]


def sections(lang: str, parts: list[Section]) -> str:
    """Contents with counts, then each section as a fold that the contents links to."""
    def n(count: int | None) -> str:
        return "" if count is None else f" <span class=\"n\">{count}</span>"
    warn = " class=\"warn\""  # a conflict is the one thing that asks for attention
    toc = " · ".join(f"<a href=\"#s-{sid}\"{warn if sid == 'conflicts' and count else ''}>"
                     f"{_t(lang, f'toc.{sid}')}{n(count)}</a>" for sid, _, count, _, _ in parts)
    return f"<p class=\"toc\">{toc}</p>" + "".join(
        f"<details id=\"s-{sid}\"{' open' if is_open else ''}><summary><h2>{title}{n(count)}</h2></summary>{body}</details>"
        for sid, title, count, body, is_open in parts)


def label(conv: dict[str, Any]) -> str:
    """'<bot> · <chat>' as the host last named them; the host chat id when no name was reported."""
    names = [n for n in (conv.get("host_character_name"), conv.get("host_chat_name")) if n]
    return " · ".join(names) if names else str(conv["host_chat_ref"])


def _lang_switch(path: str, token: str | None, lang: str) -> str:
    links = []
    for code, name in (("ko", "한국어"), ("en", "English")):
        links.append(f"<b>{name}</b>" if code == lang else f"<a href=\"{path}{query(token, code)}\">{name}</a>")
    return "<span class=\"lang\">" + " | ".join(links) + "</span>"


def _generation(gen: dict[str, Any] | None, lang: str) -> str:
    if gen is None:
        return f"<span class=\"muted\">{_t(lang, 'none')}</span>"
    return (f"<span class=\"mono\" title=\"{_v(gen['key'])}\">{_v(gen['key'][:20])}</span> "
            f"{_v(gen['model'])} @ {_v(gen['endpoint'])}")


def _left(stats: dict[str, Any], done_key: str) -> dict[str, int]:
    """What keeps coverage short, by reason: failed for good, queued or running, never queued (the rest)."""
    failed, pending = int(stats.get("failed") or 0), int(stats.get("pending") or 0)
    rest = stats.get("not_queued", stats["eligible"] - stats[done_key] - pending - failed)
    return {"failed": failed, "pending": pending, "not_queued": max(0, int(rest))}


def _percent(stats: dict[str, Any] | None, done_key: str, lang: str) -> str:
    """Coverage of the active generation; partial coverage is never shown as complete (#8), and says why it is
    partial. A long message embedded up to the chunk cap (`partial`, K13) is a note: no wait or retry changes it."""
    if not stats or any(key not in stats for key in (done_key, "eligible", "percent", "complete")):
        return "<span class=\"muted\">—</span>"
    text = f"{stats[done_key]}/{stats['eligible']} ({stats['percent']}%)"
    long = int(stats.get("partial") or 0)
    if long:
        text += (f" <span class=\"muted\" title=\"{_v(_t(lang, 'cov.long_title'))}\">"
                 f"· {_v(_t(lang, 'cov.long').format(n=long))}</span>")
    if stats[done_key] >= stats["eligible"]:
        return text
    left = _left(stats, done_key)
    chips = [f"<span class=\"chip{' warn' if k == 'failed' else ''}\">{_v(_t(lang, f'cov.{k}').format(n=n))}</span>"
             for k, n in left.items() if n]
    return " ".join(chips or [f"<span class=\"chip\">{_t(lang, 'partial')}</span>"]) + f" {text}"


def _errors(errors: list[dict[str, Any]], lang: str) -> str:
    """Background jobs that failed for good or are retrying, newest first, with their last error (cut, escaped)."""
    head = f"<h2>{_t(lang, 'errors')}</h2>"
    if not errors:
        return head + f"<p class=\"muted\">{_t(lang, 'errors.none')}</p>"
    rows = [[_v(e["kind"]), _t(lang, f"job.{e['status']}") if f"job.{e['status']}" in T else _v(e["status"]),
             _v(e["attempts"]), timestamp(e["updated_at"]), _v(e["error"])] for e in errors]
    return head + table([_t(lang, k) for k in ("h.job", "h.status", "h.attempts", "h.when", "h.error")], rows)


def index(conversations: list[dict[str, Any]], token: str | None, jobs: dict[str, int] | None = None,
          gens: dict[str, dict[str, Any] | None] | None = None, extraction: dict | None = None,
          embeddings: dict | None = None, lang: str = "ko", embed: bool = False,
          plugin: dict[str, Any] | None = None, version: str | None = None,
          errors: list[dict[str, Any]] | None = None) -> str:
    extraction, embeddings, gens = extraction or {}, embeddings or {}, gens or {}
    q = query(token, lang)
    rows = [[f"<a href=\"/inspector/c/{c['id']}{q}\">{_v(label(c))}</a>"
             + (f"<span class=\"ref\">{_v(c['host_chat_ref'])}</span>" if label(c) != c["host_chat_ref"] else ""),
             _v(c["messages"]), _percent(extraction.get(c["id"]), "compiled", lang),
             _percent(embeddings.get(c["id"]), "embedded", lang), _v(c["commits"]),
             _v(c["branched_from_host_chat_ref"] or ""), timestamp(c["last_retrieval"])]
            for c in conversations]
    queue = " · ".join(f"{_t(lang, f'job.{k}') if f'job.{k}' in T else escape(k)} {v}"
                       for k, v in sorted((jobs or {}).items())) or _t(lang, "empty")
    listing = (table([_t(lang, k) for k in ("h.conversation", "h.messages", "h.facts_cov", "h.vector_cov",
                                            "h.commits", "h.branched", "h.last_retrieval")], rows)
               if rows else f"<p class=\"muted\">{_t(lang, 'no_conversations')}</p>")
    switch = "" if embed else _lang_switch("/inspector", token, lang)
    refresh = "" if embed else (
        '<form class="refresh" method="get" action="/inspector">'
        + (f'<input type="hidden" name="token" value="{_v(token)}">' if token else "")
        + f'<input type="hidden" name="lang" value="{_v(lang)}">'
        + f'<button type="submit">{_t(lang, "refresh")}</button></form>')
    ver = f"<span class=\"muted\">{_t(lang, 'version')} {_v(version)}</span>" if version else ""
    # the panel's new screens (PHASE-52 D9), in the browser too; the panel opens them from its hub
    views_link = "" if embed else f"<p><a href=\"/views/chats{q}\">{_t(lang, 'new_views')}</a></p>"
    # PHASE-61 S6: the log of model calls, a page of its own (the browser's; the panel has its Status card)
    views_link += "" if embed else f"<p><a href=\"/inspector/calls{q}\">{_t(lang, 'calls.link')}</a></p>"
    body = (f"<div class=\"top\"><h1>{_t(lang, 'title')}</h1>{ver}{refresh}{switch}</div>"
            f"<p class=\"muted\">{_t(lang, 'intro')} {queue}</p>"
            f"{views_link}"
            f"<p>{_t(lang, 'extractor')}: {_generation(gens.get('extraction'), lang)}<br>"
            f"{_t(lang, 'projection')}: {_generation(gens.get('embeddings'), lang)}"
            + (f"<br>{_t(lang, 'sm.generation')}: {_generation(gens['summaries'], lang)}" if gens.get("summaries") else "")
            + "</p>"
            + _plugin_status(plugin or {}, q, lang, embed) + listing
            + (_errors(errors, lang) if errors is not None else ""))
    return body if embed else page(_t(lang, "title"), body, lang, token)


def _call_time(value: Any) -> str:
    try:
        return timestamp(datetime.fromisoformat(value)) if isinstance(value, str) else _v(value)
    except ValueError:
        return _v(value)


def _calls_summary(summary: dict[str, Any], lang: str) -> str:
    """The summary line of the log of model calls (`calls.summary`): counts, failures by fault, the median time and the
    last success and failure."""
    t = lambda k: _t(lang, k)  # noqa: E731
    parts = [_v(t("calls.summary").format(m=summary.get("minutes"), total=summary.get("total", 0),
                                          ok=summary.get("ok", 0), failed=summary.get("failed", 0)))]
    def fault(k: str) -> str:
        return t(f"outcome.{k}") if f"outcome.{k}" in T else t("calls.http_other") if k == "http_other" else f"HTTP {k}"

    faults = [f"{_v(fault(k))} {_v(n)}" for k, n in (summary.get("by_fault") or {}).items() if n]
    if faults:
        parts[0] += " (" + ", ".join(faults) + ")"
    if summary.get("median_ms") is not None:
        parts.append(_v(t("calls.median").format(ms=summary["median_ms"])))
    for key in ("last_ok", "last_failed"):
        if summary.get(f"{key}_at"):
            parts.append(_v(t(f"calls.{key}").format(when="\0")).replace("\0", _call_time(summary[f"{key}_at"])))
    return "<p>" + " · ".join(parts) + "</p>"


def _tokens_io(usage: Any) -> str:
    if not isinstance(usage, dict) or not any(k in usage for k in ("input", "output")):
        return "<span class=\"muted\">—</span>"
    return f"{_v(usage.get('input', '—'))} / {_v(usage.get('output', '—'))}"


def model_calls(rows: list[dict[str, Any]], summary: dict[str, Any], token: str | None, lang: str = "ko",
                embed: bool = False) -> str:
    """The log of model calls (PHASE-61 S6, ADR 0089): the summary of the last hour, then the newest calls with their
    time, kind, outcome (and HTTP status), time taken, tokens in and out when reported, model and error. Every value
    is escaped: an error is a provider's text."""
    t = lambda k: _t(lang, k)  # noqa: E731
    table_rows = [[_call_time(r.get("at")),
                   _v(t(f"call.{r['kind']}") if f"call.{r['kind']}" in T else r.get("kind")),
                   _v(t(f"outcome.{r['outcome']}") if f"outcome.{r['outcome']}" in T else r.get("outcome"))
                   + (f" <span class=\"mono\">{_v(r['http_status'])}</span>" if r.get("http_status") else ""),
                   _v(r.get("ms")), _tokens_io(r.get("usage")),
                   f"<span title=\"{_v(r.get('endpoint'))}\">{_v(r.get('model'))}</span>",
                   _v(r.get("error") or "")] for r in rows]
    listing = (table([t(k) for k in ("h.when", "h.kind", "h.outcome", "h.ms", "h.tokens_io", "h.model", "h.error")],
                     table_rows) if table_rows else f"<p class=\"muted\">{t('calls.none')}</p>")
    switch = "" if embed else _lang_switch("/inspector/calls", token, lang)
    back = "" if embed else f"<p><a href=\"/inspector{query(token, lang)}\">{t('title')}</a></p>"
    body = (f"<div class=\"top\"><h1>{t('calls.title')}</h1>{switch}</div>{back}"
            f"<p class=\"muted\">{t('calls.intro')}</p>" + _calls_summary(summary, lang) + listing)
    return body if embed else page(t("calls.title"), body, lang, token)


def _plugin_status(plugin: dict[str, Any], q: str, lang: str, embed: bool) -> str:
    """Whether the plugin that synced last is this sidecar's build (ADR 0037); other builds seen lately (a
    tab or device not reloaded since the plugin was replaced) are named too."""
    want, seen = plugin.get("expected"), plugin.get("seen") or []
    if not want:
        return ""
    t = lambda k: _t(lang, k)
    path = "/v1/plugin/nmos-pocketrisu.js"
    get = (f"<span class=\"mono\">{path}</span>" if embed else f"<a href=\"{path}{q}\" download>{path}</a>")
    if not seen:
        return f"<p class=\"muted\">{t('plugin.none').format(want=want)}</p>"
    name = lambda s: s["build"] or t("plugin.no_build")
    at = lambda s: timestamp(datetime.fromisoformat(s["at"]))
    latest, others = seen[0], [s for s in seen[1:] if not s["matches"]]
    if latest["matches"]:
        out = f"<p>{t('plugin.ok').format(build=want, when=at(latest))}</p>"
    else:
        out = (f"<p class=\"warn\">{t('plugin.old').format(build=_v(name(latest)), want=want, when=at(latest))}"
               f" {t('plugin.get').format(link=get)}</p>")
    if latest["matches"] and others:
        builds = ", ".join(_v(name(s)) for s in others)
        out += f"<p class=\"warn\">{t('plugin.other').format(builds=builds, when=at(others[0]))}</p>"
    return out


def _coverage_section(cov: dict[str, Any], lang: str) -> str:
    ex, emb = cov.get("extraction") or {}, cov.get("embeddings") or {}
    t = lambda k: _t(lang, k)
    rows = []
    if ex.get("generation"):
        rows.append([t("facts_row"), _generation(ex["generation"], lang), _percent(ex, "compiled", lang),
                     _v(f"{t('pending')} {ex.get('pending', 0)} · {t('failed')} {ex.get('failed', 0)} · "
                        f"{t('not_queued')} {ex.get('not_queued', 0)} · {t('older_only')} {ex.get('historical_only', 0)}"
                        f" · {t('truncated')} {ex.get('target_truncated', 0)}" + _cap_note(ex["generation"], lang))])
    cn = cov.get("canon") or {}
    if cn.get("generation"):
        done = f"{cn.get('read', 0)}/{cn.get('wanted', 0)}"
        rows.append([t("canon_row"), _generation(cn["generation"], lang), _v(done),
                     _v(t("canon_detail").format(calls=cn.get("calls", 0), pending=cn.get("pending", 0),
                                                 failed=cn.get("failed", 0), unread=f"{cn.get('unread_chars', 0):,}"))])
    if emb.get("generation"):
        rows.append([t("vectors_row"), _generation(emb["generation"], lang), _percent(emb, "embedded", lang),
                     _v(f"{t('pending')} {emb.get('pending', 0)} · {t('failed')} {emb.get('failed', 0)} · "
                        f"{t('partially_embedded')} {emb.get('partial', 0)}")])
    if not rows:
        return f"<p class=\"muted\">{t('no_generation')}</p>"
    return table([t("h.projection"), t("h.generation"), t("h.coverage"), t("h.detail")], rows) + _coverage_notes(cov, lang)


def _cap_note(gen: dict[str, Any], lang: str) -> str:
    """The cap an extract generation reads each message at, when it is not the default (PHASE-62 S4)."""
    cap = (gen.get("spec") or {}).get("target_chars")
    return f" · {_t(lang, 'cov.cap').format(n=f'{cap:,}')}" if isinstance(cap, int) and cap != MESSAGE_CHARS else ""


def _cut_note(cov: dict[str, Any], lang: str) -> str:
    """Turns an earlier cap cut, which the panel's "read the cut turns again" reads whole (PHASE-62 S3). `has-cut`
    tells the panel to ask what that would read (`/cut-turns`) and show its button."""
    cut = cov.get("cut") or {}
    ex, sm = cut.get("extract") or {}, cut.get("summarize") or {}
    turns, windows = int(ex.get("turns") or 0), int(sm.get("windows") or 0)
    if not turns and not windows:
        return ""
    low, high = (ex.get("input_tokens") or [0, 0])[:2]
    text = _t(lang, "cov.cut_note").format(n=turns, cap=f"{int(cut.get('cap') or 0):,}", low=f"{low:,}", high=f"{high:,}")
    if windows:
        slow, shigh = (sm.get("input_tokens") or [0, 0])[:2]
        text += " " + _t(lang, "cov.cut_summaries").format(n=windows, low=f"{slow:,}", high=f"{shigh:,}")
    return f"<div class=\"has-cut\"><p class=\"muted\">{_v(text)}</p></div>"


def _coverage_notes(cov: dict[str, Any], lang: str) -> str:
    """What the reader can do about short coverage (owner, 2026-10-14): failed work with its last errors and the
    panel's retry, the past outside the queue and "extract all history". `has-failed` shows the panel's retry button."""
    t = lambda k: _t(lang, k)
    shown = [(cov.get(k) or {}, d) for k, d in (("extraction", "compiled"), ("embeddings", "embedded"))]
    shown = [(s, d) for s, d in shown if s.get("generation") and d in s and "eligible" in s]
    failed = sum(_left(s, d)["failed"] for s, d in shown) + sum(
        int((cov.get(k) or {}).get("failed") or 0) for k in ("canon", "summaries"))
    out = []
    if failed:
        errors = "".join(f"<p><span class=\"chip\">{_v(e['kind'])}</span> {_v(e['error'])}</p>"
                         for e in cov.get("failed_errors") or [])  # no list tags: the panel keeps only a few
        out.append(f"<div class=\"has-failed\"><p class=\"warn\">{_v(t('cov.failed_note').format(n=failed))}</p>"
                   + errors
                   + f"<p class=\"muted\">{_v(t('cov.failed_hint'))}</p></div>")
    if any(_left(s, d)["not_queued"] for s, d in shown):
        out.append(f"<p class=\"muted\">{_v(t('cov.not_queued_hint'))}</p>")
    out.append(_cut_note(cov, lang))
    return "".join(out)


def _usage_section(usage: dict[str, Any], lang: str) -> str:
    """What the chat's model calls used, per generation (ADR 0051): only counts the provider reported."""
    t = lambda k: _t(lang, k)

    def cells(u: dict[str, Any]) -> list[str]:
        def tokens(k: str) -> str:  # a count no call reported is "—", never a reported 0
            n = u[f"{k}_reported"]
            if not n:
                return "—"
            return f"{u[k]:,}" + (f" <span class=\"muted\">({t('us.partial')})</span>" if n < u["calls"] else "")
        share = f"{u['reported']:,}/{u['calls']:,}" if u["calls"] else "—"
        if u["calls"] and not u["reported"]:
            share = f"<span class=\"chip\">{t('us.not_reported')}</span> {share}"
        if u["not_recorded"]:
            share += f" <span class=\"muted\">· {t('us.not_recorded').format(n=f'{u['not_recorded']:,}')}</span>"
        return [f"{u['calls']:,}", *(tokens(k) for k in ("input", "output", "cached")), share]

    rows = []
    for g in usage.get("generations") or []:
        kind = f"us.kind.{g['kind']}"
        name = _v(t(kind) if kind in T else g["kind"])
        if g["active"]:
            name += f" <span class=\"chip\">{t('us.active')}</span>"
        gen = (f"<span class=\"mono\" title=\"{_v(g['key'])}\">{_v(g['key'][:20])}</span> {_v(g['model'] or '')}"
               if g["key"] else f"<span class=\"muted\">{t('us.no_generation')}</span>")
        rows.append([name, gen, *cells(g)])
    head = f"<p class=\"muted\">{t('us.intro')}</p>"
    if not rows:
        return head + f"<p class=\"muted\">{t('us.none')}</p>"
    rows.append([f"<strong>{t('us.total')}</strong>", "", *cells(usage["total"])])
    return head + table([t("h.kind"), t("h.generation"), t("us.h.calls"), t("us.h.input"), t("us.h.output"),
                         t("us.h.cached"), t("us.h.reported")], rows)


def _processed(m: dict[str, Any], lang: str) -> str:
    """Was the whole revision semantically processed? Normalized chars embedded / seen by extraction."""
    clean = m.get("clean_chars")
    if clean is None:
        return f"<span class=\"muted\">{_t(lang, 'not_normalized')}</span>"
    parts = [f"{_t(lang, 'raw')} {m['length']:,} → {_t(lang, 'clean')} {clean:,}"]
    for key_label, key in (("emb", "embedded_chars"), ("ext", "extracted_chars")):
        if m.get(key) is not None:
            done = m[key] >= clean
            parts.append(f"{_t(lang, key_label)} {_t(lang, 'full') if done else f'{m[key]:,}/{clean:,}'}")
    partial = any(m.get(k) is not None and m[k] < clean for k in ("embedded_chars", "extracted_chars"))
    chip = (f"<span class=\"chip\" title=\"{_v(_t(lang, 'start_only_title'))}\">{_t(lang, 'start_only')}</span> "
            if partial else "")  # a cap by design (K13), not work left
    return chip + _v(" · ".join(parts))


def _named_cell(a: dict[str, Any], side: str) -> str:
    shown, written = _named(a, side), a.get(side) or ""
    return f"<span title=\"{_v(written)}\">{_v(shown)}</span>" if written and shown != written else _v(shown)


def v21_marks(row: dict[str, Any], lang: str) -> str:
    """The marks of an extract-v21 fact as chips, escaped (PHASE-66 part 5): its slot label (a conditional address
    keeps showing its own where it did), before whom, under which guise, and a fungible item. "" for a row of every
    earlier generation, so its cell stays byte-identical."""
    bits = []
    if row.get("predicate") in V21_PREDICATES and row.get("object") and row.get("value"):  # a rank, a guise's note
        bits.append(f"<span>: {_v(row['value'])}</span>")
    if row.get("predicate") != "addresses" and (label := cond_label(row, lang)):
        bits.append(f"<span class=\"chip\">{_v(label)}</span>")
    bits += [f"<span class=\"muted\">{_v(x)}</span>" for x in cond_extra(row, lang)]
    if row.get("item_kind") == "fungible":
        bits.append(f"<span class=\"chip\">{_v(_t(lang, 'fungible'))}</span>")
    return "".join(f" {b}" for b in bits)


def _items_table(items: list[dict[str, Any]], lang: str) -> str:
    """Item timelines, those only the setting gave (every step from canon, ADR 0047) folded as the facts' are."""
    def rows(group: list[dict[str, Any]]) -> str:
        return table([_t(lang, "h.item"), _t(lang, "h.timeline")],
                     [[_v(i["item"]), " → ".join(_step(h, lang) for h in i["history"])] for i in group])

    setting = [i for i in items if i["history"] and all(h.get("canon") for h in i["history"])]
    story = [i for i in items if i not in setting]
    if not setting:
        return rows(items)
    return _setting_fold(lang, rows(story) if story else "", rows(setting), len(setting))


def with_participants(view: dict[str, Any]) -> dict[str, Any]:
    """Resolve the participants of the view's facts and claims for display (PHASE-8). Done here, not in
    every fact read: recall needs only their names."""
    r = view.get("resolution")
    if r is not None:
        for f in (*view["facts"], *view["claims"]):
            if f.get("participants"):
                f["participant_entities"] = participant_entities(f, r)
    return view


def _cause(f: dict[str, Any], lang: str) -> str:
    """The cause the story states (extract-v13), and the event it names when one clearly does (ADR 0040)."""
    if not f.get("because"):
        return ""
    out = f"<br><span class=\"muted\">{_t(lang, 'because')}: {_v(f['because'])}"
    if e := f.get("cause_event"):
        when = e["turn"] if e.get("turn") is not None else e["position"]
        out += f" · {_t(lang, 'cause_event')} {_v(when)}: {_v(e['text'])}"
    return out + "</span>"


def _pairs_table(entries: list[dict[str, Any]], lang: str, persona: frozenset[str] | None = None) -> str:
    def said(f: dict[str, Any], directed: bool) -> str:
        who = f"{_named(f, 'subject')} → {_named(f, 'object')}: " if directed else ""
        cond = f'<span class="chip">{_v(label)}</span> ' if (label := cond_label(f, lang)) else ""
        cond += "".join(f'<span class="muted">{_v(x)}</span> ' for x in cond_extra(f, lang))
        text = (_v(who) + cond + feeling_dot(f, lang) + _v(f.get("value") or "") + feeling_detail(f, lang)
                + f" <span class=\"muted\">{_turn(f)}</span>")
        if f.get("polarity") == "negative":
            text += f" <span class=\"chip\">{_t(lang, 'negated')}</span>"
        if f.get("because"):
            text += f" <span class=\"muted\">· {_t(lang, 'because')}: {_v(f['because'])}</span>"
        for key, was in (("before", earlier(f)), ("first", first(f))):
            if was:
                wcond = f"[{wl}] " if (wl := cond_label(was, lang)) else ""
                text += (f" <span class=\"muted\">· {_t(lang, key)}: {_v(wcond + str(was.get('value') or ''))}"
                         f"{feeling_detail(was, lang)} ({_turn(was)})</span>")
        return text

    def setting_only(p: dict[str, Any]) -> bool:
        said_all = [f for k in ("relationship", "role", "feels", "speech") for f in p[k]]
        return bool(said_all) and all(f.get("canon") for f in said_all)

    entries = entries[:100]
    story = [p for p in entries if not setting_only(p)]
    setting = [p for p in entries if setting_only(p)]
    if not setting:
        return _pairs_rows(entries, lang, said, persona)
    return _setting_fold(lang, _pairs_rows(story, lang, said, persona) if story else "",
                         _pairs_rows(setting, lang, said, persona), len(setting))


def _pairs_rows(entries: list[dict[str, Any]], lang: str, said: Any, persona: frozenset[str] | None = None) -> str:
    return table([_t(lang, k) for k in ("h.pair", "h.relationship", "h.role", "h.feelings", "h.speech")],
                 [[_v(" ↔ ".join(sorted(p["names"].values())))
                   + (_exclude_marks(p, persona) if persona is not None else ""),
                   # a directed value ("엄마") says who is whose only with its direction; a symmetric one needs it
                   # only when both directions are current
                   "<br>".join(said(f, len(p["relationship"]) > 1 or not symmetric(f.get("value")))
                               for f in p["relationship"]),
                   "<br>".join(said(f, True) for f in p["role"]),
                   "<br>".join(said(f, True) for f in p["feels"]),
                   "<br>".join(said(f, True) for f in p["speech"])] for p in entries])


def _job_state(job: dict[str, Any], notes: list[str], lang: str) -> str:
    """A summary job still to finish, as a chip; a failed one adds its error to `notes`."""
    if job["status"] == "dead" and job.get("last_error"):
        notes.append(str(job["last_error"])[:200])
    return chip(lang, "sm", job["status"])


def _summary_state(x: dict[str, Any], lang: str) -> str:
    """Why a summary is or is not used (PHASE-12 step 6): held for a secret, not used in front of someone, or, without
    one, its job's state; with the secrets and the error that explain it."""
    notes = [f"{_t(lang, 'sm.secret')}: {s['text']}" for s in x["leaks"] + x["unlisted"]]
    job = x.get("job")  # the newest job of its window, or of the story that would replace it
    pending = " " + _job_state(job, notes, lang) if job and job["status"] != "done" else ""
    if x["summary"] is not None:
        out = (chip(lang, "sm", "held") if x["leaks"] else chip(lang, "sm", "unlisted") if x["unlisted"]
               else chip(lang, "sm", "current")) + pending
        if x["near"]:
            names = ", ".join(sorted({n for s in x["near"] for n in s.get("open") or []}))
            out += f" <span class=\"chip\">{_v(_t(lang, 'sm.near').format(names=names))}</span>"
        if x.get("older"):  # served by an earlier summarizer until this one writes it (PHASE-57 A2)
            out += f" <span class=\"muted\">{_v(_t(lang, 'sm.older'))}</span>"
    else:
        out = ((chip(lang, "sm", "changed") if x.get("changed") else "") + pending).strip() or chip(lang, "sm", "waiting")
    return out + "".join(f"<br><span class=\"muted\">{_v(n[:160])}</span>" for n in notes)


def _summaries_section(view: dict[str, Any], lang: str, gen: dict[str, Any] | None = None, on: bool = True,
                       narrator: str | None = None) -> str:
    """The story so far and each due scene with its summary and state (PHASE-12, ADR 0042), newest scene first."""
    t = lambda k: _t(lang, k)
    head = f"<p class=\"muted\">{t('sm.generation')}: {_generation(gen, lang)}</p>"
    head += "" if on else f"<p class=\"warn\">{_v(t('sm.off'))}</p>"
    head += f"<p class=\"muted\">{_v(t('sm.narrator'))}</p>" if narrator else ""
    if not view["scenes"]:
        return head + f"<p class=\"muted\">{t('sm.none').format(w=WINDOW, l=LAG)}</p>"
    out = head
    if story := view.get("story"):
        covered = int((story.get("coverage") or {}).get("scenes") or len(story["members"]))
        covers = t("sm.story_covers").format(n=covered, m=view["due"])
        state = _summary_state({"summary": story, "job": view.get("story_job"), **view["story_why"]}, lang)
        behind = "" if view["story_current"] else f" <span class=\"muted\">{_v(t('sm.behind'))}</span>"
        out += f"<p><b>{t('story')}</b> <span class=\"muted\">({covers})</span> {state}{behind}<br>{_v(story['text'])}</p>"
    else:
        job, notes = view.get("story_job"), []
        state = f" {_job_state(job, notes, lang)}" if job and job["status"] != "done" else ""
        state += "".join(f"<br><span class=\"muted\">{_v(n[:160])}</span>" for n in notes)
        out += (f"<p><b>{t('story')}</b> <span class=\"muted\">"
                f"{_v(t('sm.story_wait').format(n=view['done'], m=view['due']))}</span>{state}</p>")
    if on and (nxt := view.get("next_scene")):
        rem = int(nxt["remaining"])
        nk = "sm.next_one" if rem == 1 else "sm.next"
        out += f'<p class="muted">{_v(t(nk).format(a=nxt["first_turn"], b=nxt["last_turn"], at=nxt["ready_turn"], n=rem))}</p>'
    if arcs := view.get("arcs"):
        out += (f"<p class=\"muted\"><b>{_v(t('sm.arcs').format(n=len(arcs)))}</b></p>"
                + table([t(k) for k in ("h.turns", "h.status", "h.summary")],
                        [[_v(f"{a['chunk'].first_turn}–{a['chunk'].last_turn}"), _summary_state(a, lang),
                          _v((a["summary"] or {}).get("text") or "")] for a in reversed(arcs)][:60]))
    return out + table([t(k) for k in ("h.turns", "h.status", "h.summary")],
                       [[_v(f"{x['window'].first_turn}–{x['window'].last_turn}"), _summary_state(x, lang),
                         _v((x["summary"] or {}).get("text") or "")] for x in reversed(view["scenes"])][:200])


def _facts_table(facts: list[dict[str, Any]], active: str | None, lang: str, anchors: bool = False) -> str:
    story = [f for f in facts if not f.get("canon") or f.get("owner")]
    setting = [f for f in facts if f.get("canon") and not f.get("owner")]
    if not setting:
        return _facts_rows(facts, active, lang, anchors)
    return _setting_fold(lang, _facts_rows(story, active, lang, anchors) if story else "",
                         _facts_rows(setting, active, lang, anchors), len(setting))


def _facts_rows(facts: list[dict[str, Any]], active: str | None, lang: str, anchors: bool = False) -> str:
    t = lambda k: _t(lang, k)
    # A fact whose turn the active generation has not compiled yet comes from an older one (ADR 0014).
    older = f" <span class=\"chip\">{t('older_gen')}</span>"
    facts, under = _guise_grouped(facts)  # PHASE-66 part 5: what is held toward a guise, under its disguise
    return table(
        [t(k) for k in ("h.subject", "h.predicate", "h.object", "h.with", "h.knowledge", "h.turn", "h.versions")],
        [[("↳ " if id(f) in under else "") + _named_cell(f, "subject"), chip(lang, "p", f["predicate"]),
          (_named_cell(f, "object") if f.get("object") else _v(f.get("value"))) + v21_marks(f, lang) + _cause(f, lang)
          + ("" if f.get("owner") else _act("fact_retract", f["id"]) + "".join(_act("fact_correct", f["id"], x) for x in _corrections(f)))
          + (_act("fact_lock", f["id"]) if (f.get("canon") or f.get("owner")) and not f.get("locked") else ""),
          _with(f, lang),
          _knowledge(f, lang),
          _turn(f, lang)
          # a canon fact carries its canon generation, whose reads the Canon section covers (ADR 0047)
          + (older if active and f.get("generation") not in (None, active) and not f.get("owner")
             and not f.get("canon") else "")
          + (f" {chip(lang, 'or', 'corrected')}" if f.get("owner") else "")
          + (f" {chip(lang, 'or', 'locked')}" + _act("undo", f["locked"]) if f.get("locked") else "")
          + (f" <span class=\"chip\">{_v(t('held_off').format(n=f['held_off']))}</span>" if f.get("held_off") else "")
          + (f" <span class=\"chip\">{t('negated')}</span>" if f.get("polarity") == "negative" else "")
          + (f" <span class=\"chip\">{t('disputed')}</span>" if f.get("disputed_by") else "")
          + (f" <span class=\"chip\">{t('legacy')}</span>" if f.get("source") is None else "")
          + _salience(f, lang),
          _v(f.get("versions", 1))]
         for f in facts], ids=[f"a-{f['id']}" for f in facts] if anchors else None)


def _salience(f: dict[str, Any], lang: str) -> str:
    """Events show their salience (ADR 0020); an unlabeled one (older generation) shows "—"."""
    if f.get("predicate") != "event":
        return ""
    if not f.get("salience"):
        return f" <span class=\"muted\" title=\"{_t(lang, 'salience')}\">—</span>"
    return " " + chip(lang, "s", f["salience"])


def _threads_table(threads: list[dict[str, Any]], lang: str, anchors: bool = False) -> str:
    """Threads with their status and what closed them (PHASE-7, ADR 0019; PHASE-11, ADR 0039), newest first."""
    def closed(t: dict[str, Any]) -> str:
        c = t.get("closed_by")
        if c and c.get("owner"):
            return f"<span title=\"{_v(c.get('evidence') or '')}\">{_turn(c)} · {chip(lang, 'or', 'closed')}</span>"
        return f"{_turn(c)} · {_v(fact_line_text(c))}" if c else ""

    counts: dict[str, int] = {}
    for th in threads:
        if th["status"] == "open":
            counts[th.get("kind", "promise")] = counts.get(th.get("kind", "promise"), 0) + 1
    summary = (f"<p class=\"muted\">{_t(lang, 't.open')}: "
               + " · ".join(f"{_t(lang, f'k.{k}')} {n}" for k, n in sorted(counts.items(), key=lambda kv: -kv[1]))
               + "</p>") if counts else ""
    return summary + table([_t(lang, k) for k in ("h.kind", "h.by", "h.to", "h.promise", "h.turn", "h.status", "h.closed",
                                                  "h.restated")],
                 [[chip(lang, "k", t.get("kind", "promise")) + (" " + chip(lang, "hz", t["horizon"]) if t.get("horizon") else ""),
                   _v(t["by"]), _v(t.get("to") or ""), _v(t.get("text")),
                   _turn(t, lang), chip(lang, "t", t["status"])
                   + (_close(t) if t["status"] == "open"
                      else _act("thread_reopen", t["id"]) if not (t.get("closed_by") or {}).get("owner") else ""),
                   closed(t), _v(", ".join(str(r["turn"] if r.get("turn") is not None else r["position"])
                                          for r in t.get("restated") or []))]
                  for t in threads[:100]], ids=[f"a-{t['id']}" for t in threads[:100]] if anchors else None)


def _unmatched_table(unmatched: list[dict[str, Any]], lang: str) -> str:
    return table([_t(lang, k) for k in ("h.subject", "h.predicate", "h.object", "h.turn")],
                 [[_v(u["subject"]), chip(lang, "p", u["predicate"])
                   + (f" <span class=\"chip\">{_t(lang, 'negated')}</span>" if u.get("polarity") == "negative" else ""),
                   _v(u.get("value")), _turn(u)] for u in unmatched[:100]])


def _bulk(group: str, lang: str, apply: dict[str, Any] | None = None, retract: dict[str, Any] | None = None) -> str:
    """Where the panel puts a row's checkbox for Apply / Retract selected (PHASE-57 B1): the request each would send
    (a repair, or `{"undo": id}`), the row's kind and its label. Nothing shows in a browser tab (H15)."""
    if not apply and not retract:
        return ""
    data = {"g": group, "l": _t(lang, "bk." + group), **({"apply": apply} if apply else {}),
            **({"retract": retract} if retract else {})}
    return f"<span class=\"rq\" data-bulk=\"{_v(json.dumps(data, ensure_ascii=False))}\"></span>"


def _attention(view: dict[str, Any], repairs: list[dict[str, Any]], last_turn: int | None, lang: str) -> list[list[str]]:
    """What needs a look (PHASE-13 Q6), each with its repair where one fits: from what NMOS already detects."""
    rows: list[list[str]] = []
    if last_turn is not None:
        for th in view.get("threads", []):
            if stale(th, last_turn):
                label = _t(lang, "at.stale").format(n=stale_after(th) or STALE_TURNS)
                ends = offered(th["kind"])
                rows.append([_v(label), _v(_who_to(th) + f": {th.get('text') or ''}"), _v(last_said(th)),
                             _close(th) + _bulk("stale", lang, {"kind": "thread_close", "item": str(th["id"]),
                                                                 **({"outcome": ends[0]} if ends else {})})])
    for u in view.get("unmatched", []):
        rows.append([_v(_t(lang, "at.unmatched")), _v(fact_line_text(u)), _turn(u), ""])
    for f in view.get("dropped", []):  # PHASE-22 Q6
        rows.append([_v(_t(lang, "at.dropped")), _v(fact_line_text(f)), _v(f.get("turn")), _act("fact_restore", f["id"])
                     + _bulk("dropped", lang, {"kind": "fact_restore", "item": str(f["id"])})])
    ends = view.get("endings") or {}  # PHASE-28 Q7: role endings, applied or held, each with the owner's one action
    for f in ends.get("automatic", []):
        rows.append([_v(_t(lang, "at.role_auto")), _v(fact_line_text(f)) + _quote(f.get("quote")), _v(f.get("turn")),
                     _act("fact_retract", f["id"])
                     + _bulk("role_auto", lang, retract={"kind": "fact_retract", "item": str(f["id"])})])
    for f in ends.get("held", []):
        why = ((f.get("reason") or "").split(": ", 1) + [""])[1]
        rows.append([_v(_t(lang, "at.role_held").format(why=why)), _v(fact_line_text(f)) + _quote(f.get("evidence")),
                     _v(f.get("turn")), _act("fact_restore", f["id"]) + _act("attention_dismiss", f["id"], "role_held")
                     + _bulk("role_held", lang, {"kind": "fact_restore", "item": str(f["id"])},
                             {"kind": "attention_dismiss", "item": str(f["id"]), "attention": "role_held"})])
    for f in ends.get("aliases_held", []):
        why = ((f.get("reason") or "").split(": ", 1) + [""])[1]
        rows.append([_v(_t(lang, "at.alias_held").format(why=why)), _v(f"{f.get('subject')} = {f.get('value')}")
                     + _quote(f.get("evidence")), _v(f.get("turn")),
                     _act("alias_join", f["id"], f"{f.get('subject')}|{f.get('value')}")
                     + _act("attention_dismiss", f["id"], "alias_held")
                     + _bulk("alias_held", lang,
                             retract={"kind": "attention_dismiss", "item": str(f["id"]), "attention": "alias_held"})])
    owned = {f["id"]: f["repair"] for f in view.get("facts", []) if f.get("owner")}  # the owner's corrections
    for c in view.get("conflicts", []):
        against = c.get("against") or {}
        fields = _corrections(against) if against.get("predicate") else []  # one predicate: their version key
        if c.get("kind") == "canon":  # keep canon's (a lock) or the story's (canon's statement retracted), or leave it
            other = str(against["id"])
            rows.append([_v(_t(lang, "at.canon")),
                         _v(f"{_t(lang, 'at.canon_says')}: {fact_line_text(c['against'])} · "
                            f"{_t(lang, 'at.story_says')}: {c['text']}"), _v(c.get("turn")),
                         _act("fact_lock", c["against"]["id"]) + _act("fact_retract", c["against"]["id"])
                         + _fix(c["against"]["id"], fields, lock=True) + _fix(c["fact"], fields)
                         + _bulk("canon", lang, {"kind": "fact_lock", "item": other},
                                 {"kind": "fact_retract", "item": other})])
            continue
        if c.get("kind") == "locked":  # the owner chose: the Conflicts section lists it
            continue
        mine = c["fact"] in owned
        act = _act("undo", owned[c["fact"]]) if mine else _act("fact_retract", c["fact"]) + _fix(c["fact"], fields)
        rows.append([_v(_t(lang, "at.disputed")), _v(c["text"]), _v(c.get("turn")),
                     act + (_fix(against["id"], fields) if against.get("id") is not None else "")
                     + _bulk("disputed", lang, retract={"undo": str(owned[c["fact"]])} if mine
                             else {"kind": "fact_retract", "item": str(c["fact"])})])
    for rep in repairs:
        if rep.get("removed_at") or rep.get("kind") in ("state_dismiss", "attention_dismiss"):  # a dismissed item that is gone is no problem
            continue
        if rep.get("via"):
            rows.append([_v(_t(lang, "at.split")), _repair_target(rep), "", _undo(rep)])
        elif not rep.get("applied"):
            rows.append([_v(_t(lang, "at.repair")), _repair_target(rep), "", _undo(rep)
                         + ("" if rep.get("kind") in ("name_split", "entity_exclude")
                            else _bulk("repair", lang, retract={"undo": str(rep["id"])}))])
    for a in view.get("ambiguous", []):
        rows.append([_v(_t(lang, "at.ambiguous")), _v(f"{a['name']}: " + ", ".join(a.get("candidates") or [])), "", ""])
    for f in view.get("state_flags", []):  # PHASE-39 Q4, each with its one action: dismiss
        what = f"{f['key']}: {f['old']} → {f['new']}" + (f" ({f['item']})" if f.get("item") else "")
        label = _t(lang, f"at.state_{f['reason']}")
        rows.append([_v(label), _v(what), turn_link(f["turn"]) if f.get("turn") is not None
                     else "", _act("state_dismiss", f["id"])
                     + _bulk("state", lang, {"kind": "state_dismiss", "item": str(f["id"])})])
    return rows


def _quote(text: str | None) -> str:
    return f"<br><span class=\"muted\">“{_v(text)}”</span>" if text else ""


def _repairs_table(repairs: list[dict[str, Any]], lang: str) -> str:
    """The owner's repairs of the chat (ADR 0044), newest first: in force (applied, or matching nothing now) or taken
    back."""
    def state(rep: dict[str, Any]) -> str:
        if rep.get("removed_at"):
            return chip(lang, "rs", "removed")
        undo = _undo(rep)
        if rep.get("via"):
            return f"<span class=\"warn\">{_v(_t(lang, 'rs.via').format(names=', '.join(rep['via'])))}</span>" + undo
        return (chip(lang, "rs", "applied") if rep.get("applied")
                else f"<span class=\"warn\">{_v(_t(lang, 'rs.unmatched'))}</span>") + undo

    batches: dict[str, list[dict[str, Any]]] = {}  # PHASE-57 B1: the repairs one bulk action wrote, still in force
    for rep in repairs:
        if rep.get("batch_id") and not rep.get("removed_at"):
            batches.setdefault(str(rep["batch_id"]), []).append(rep)
    lines = "".join(f"<p>{_v(_t(lang, 'rs.batch').format(n=len(reps)))} {timestamp(reps[-1]['created_at'])}"
                    f"{_act('undo_batch', batch)}</p>" for batch, reps in batches.items())
    return (lines + table([_t(lang, k) for k in ("h.repair", "h.target", "h.value", "h.made", "h.status")],
                          [[chip(lang, "rk", rep["kind"]), _repair_target(rep), _repair_value(rep, lang),
                            timestamp(rep["created_at"]), state(rep)] for rep in repairs[:200]])
            + f"<p class=\"muted\">{_v(_t(lang, 'or.note'))}</p>")


def _canon_table(rows: list[dict[str, Any]], history: dict[str, dict[str, Any]], held: dict[str, dict[str, Any]],
                 lang: str, read: dict[str, dict[str, Any]] | None = None) -> str:
    """The chat's canon in force (ADR 0045): what each text is, how long, since when and in how many versions,
    whether a request's prompt held it (the host sends what it activates; NMOS does not repeat it, D3), and what the
    canon generation read of it (ADR 0047: a lorebook entry only once a prompt held it)."""
    def facts(key: str) -> str:
        if read is None:
            return ""
        x = read.get(key)
        if x is None:
            return f"<span class=\"muted\">{_v(_t(lang, 'cn.unread' if key.startswith('lore:') else 'cn.none'))}</span>"
        if x["job"] in ("queued", "running"):
            return _v(_t(lang, "cn.reading"))
        if x["job"] == "dead":
            return f"<span class=\"warn\">{_v(_t(lang, 'cn.failed'))}</span>"
        return _v(_t(lang, "cn.read").format(n=x["calls"])) if x["calls"] else ""

    def what(r: dict[str, Any]) -> str:
        m = r["metadata"] or {}
        bits = [m.get("scope"), m.get("mode"), "always" if m.get("always_active") else None,
                _t(lang, "cn.keys").format(n=len(m["keys"])) if m.get("keys") else None]
        return _v(" · ".join(b for b in bits if b))

    def seen(key: str) -> str:
        h = held.get(key)
        return (_v(_t(lang, "cn.held").format(n=h["requests"])) + " " + timestamp(h["last_at"])) if h \
            else f"<span class=\"muted\">{_v(_t(lang, 'cn.never'))}</span>"

    def text(r: dict[str, Any]) -> str:
        c = r.get("content")
        return _v(c[:120] + ("…" if len(c) > 120 else "")) if c is not None \
            else f"<span class=\"warn\">{_v(_t(lang, 'cn.missing'))}</span>"

    return (table([_t(lang, k) for k in ("h.source", "h.key", "h.what", "h.chars", "h.versions", "h.since", "h.held",
                                         "h.read", "h.text")],
                  [[chip(lang, "cn", r["key"].split(":")[0]), _v(r["key"]), what(r),
                    _v(len(r["content"]) if r.get("content") is not None else "—"),
                    _v((history.get(r["key"]) or {}).get("versions", 1)),
                    timestamp((history.get(r["key"]) or {}).get("since")), seen(r["key"]), facts(r["key"]), text(r)]
                   for r in rows[:500]])
            + f"<p class=\"muted\">{_v(_t(lang, 'cn.about'))}</p>")


def _secrets_table(secrets: list[dict[str, Any]], lang: str) -> str:
    """A chat's secrets, newest first (PHASE-10 step 6, ADR 0033): holders, whom it is kept from, the turn that
    made it, and per character whether and when they found out."""
    return (table([_t(lang, k) for k in ("h.secret", "h.holders", "h.kept_from", "h.turn", "h.status")],
                  [[_v(s["text"]), _v(", ".join(s["holders"])), _v(", ".join(s["kept_from"])), _turn(s),
                    _secret_status(s, lang)] for s in secrets[:100]])
            + f"<p class=\"muted\">{_v(_t(lang, 'sec.note'))}</p>")


def _disguises_table(disguises: list[dict[str, Any]], facts: list[dict[str, Any]], lang: str) -> str:
    """A character's disguises (`view["disguises"]`, PHASE-66 part 5), newest first: the guise, its turn, whom it is
    kept from and who found it out, whether it still holds, and the current facts held toward it, grouped under it."""
    by_id = {str(f["id"]): f for f in facts}

    def held(d: dict[str, Any]) -> str:
        rows = [by_id[str(i)] for i in d.get("held") or () if str(i) in by_id]
        return "<br>".join(f"{_turn(f)} {_v(fact_line_text(f))}" for f in rows[:50])

    return table([_t(lang, k) for k in ("h.guise", "h.turn", "h.kept_from", "h.revealed", "h.status", "h.held_toward")],
                 [[_v(d.get("guise")), _turn(d), _v(", ".join(str(n) for n in d.get("kept_from") or ())),
                   _v(", ".join(str(x.get("to")) for x in d.get("revealed") or ())),
                   chip(lang, "dg", "current" if d.get("current") else "over"), held(d)] for d in disguises[:50]])


def _owner_chip(row: dict[str, Any], lang: str) -> str:
    return f" {chip(lang, 'or', 'corrected')}" if row.get("owner") else ""


def _beliefs_table(beliefs: list[dict[str, Any]], lang: str, anchors: bool = False) -> str:
    """What characters believe (extract-v21 `believes`, PHASE-66 part 5), newest first: held, or ended by the
    statement that ended it (a later `knows` or `learned` of the matter, or a forgetting)."""
    def ended(b: dict[str, Any]) -> str:
        e = b.get("ended_by")
        return f"{_turn(e)} · {_v(fact_line_text(e))}" if e else ""

    rows = beliefs[:100]
    return (table([_t(lang, k) for k in ("h.who", "h.believes", "h.knowledge", "h.turn", "h.status", "h.ended_by")],
                  [[_named_cell(b, "subject"),
                    _v(b.get("value")) + (f" <span class=\"chip\">{_t(lang, 'negated')}</span>"
                                          if b.get("polarity") == "negative" else "") + _epistemic_acts(b),
                    _knowledge(b, lang), _turn(b, lang) + _owner_chip(b, lang),
                    chip(lang, "bs", b.get("status") or "held"), ended(b)] for b in rows],
                  ids=[f"a-{b['id']}" for b in rows] if anchors else None)
            + f"<p class=\"muted\">{_v(_t(lang, 'ep.note'))}</p>")


def _forgotten_table(forgotten: list[dict[str, Any]], lang: str, anchors: bool = False) -> str:
    """Who forgot what, since when, and what each forgetting withdrew (extract-v21 `forgot`, PHASE-66 part 5): a
    `knows` fact it took out of memory, or the forgetter's name taken from a fact's `known_by`."""
    def withdrew(g: dict[str, Any]) -> str:
        items = g.get("withdrew") or []
        if not items:
            return f"<span class=\"muted\">{_v(_t(lang, 'fg.none'))}</span>"
        return "<br>".join(f"{_turn(w)} {_v(w.get('text'))} {chip(lang, 'fg', w.get('how') or 'fact')}"
                           for w in items[:20])

    rows = forgotten[:100]
    return (table([_t(lang, k) for k in ("h.who", "h.forgot", "h.turn", "h.withdrew")],
                  [[_v(g.get("who") or g.get("subject")),
                    _v(_forgot_what(g, lang)) + _epistemic_acts(g),
                    _turn(g, lang) + _owner_chip(g, lang), withdrew(g)] for g in rows],
                  ids=[f"a-{g['id']}" for g in rows] if anchors else None)
            + f"<p class=\"muted\">{_v(_t(lang, 'ep.note'))}</p>")


def _unrevealed_table(unrevealed: list[dict[str, Any]], lang: str) -> str:
    return (table([_t(lang, k) for k in ("h.who", "h.listed", "h.turn", "h.evidence")],
                  [[_v(u["subject"]), _v(u.get("value")), _turn(u), _v(u.get("evidence") or "")]
                   for u in unrevealed[:100]])
            + f"<p class=\"muted\">{_v(_t(lang, 'unrevealed_note'))}</p>")


def _conflicts_table(conflicts: list[dict[str, Any]], lang: str) -> str:
    """The story against itself (disputed), against canon (canon, ADR 0047), and against the owner's lock (locked:
    the locked fact stays current, the statement is held off)."""
    return table([_t(lang, k) for k in ("h.kind", "h.fact", "h.turn", "h.against", "h.turn")],
                 [[chip(lang, "cf", c.get("kind") or "disputed"), _v(c["text"]), _turn(c),
                   _v(fact_line_text(c["against"])), _turn(c["against"])]
                  for c in conflicts[:100]])


def _claims_table(claims: list[dict[str, Any]], lang: str) -> str:
    return table([_t(lang, k) for k in ("h.by", "h.subject", "h.predicate", "h.object", "h.turn")],
                 [[_v(c.get("asserted_by")), _v(c["subject"]), chip(lang, "p", c["predicate"]),
                   _v(c.get("object") or c.get("value")) + _cause(c, lang), _turn(c)] for c in claims[:100]])


def _other_table(other: list[dict[str, Any]], lang: str) -> str:
    return table([_t(lang, k) for k in ("h.modality", "h.subject", "h.predicate", "h.object", "h.turn")],
                 [[chip(lang, "m", a["modality"]), _v(a["subject"]), chip(lang, "p", a["predicate"]),
                   _v(a.get("object") or a.get("value")), _turn(a)] for a in other[:100]])


def _not_a_character(entity: dict[str, Any], view: dict[str, Any], lang: str) -> str:
    """A character's "not a character" (PHASE-47 S6): where the panel puts the button, or that it is marked so."""
    if entity["type"] != "character" or entity.get("persona"):
        return ""
    if str(entity["id"]) in (view.get("excluded") or {}):
        return f"<p class=\"muted\">{_v(_t(lang, 'ex.now'))} · {chip(lang, 'ex', view['excluded'][str(entity['id'])]['scope'])}</p>"
    return f"<p>{_act('entity_exclude', entity['id'], entity['name'])}</p>"


def _who(conv_id: Any, entities: list[dict[str, Any]], current: str | None, q: str, lang: str) -> str:
    """Character picker: links here (the panel turns them into a drop-down), the shown one in bold."""
    chars = [e for e in entities if e["type"] == "character"][:50]
    chars += [e for e in entities if e["id"] == current and e not in chars]
    if not chars:
        return ""
    base, everyone = f"/inspector/c/{conv_id}", _t(lang, "who.all")
    links = [f"<b>{everyone}</b>" if current is None else f"<a href=\"{base}{q}\">{everyone}</a>"]
    links += [f"<b>{_v(e['name'])}</b>" if e["id"] == current else f"<a href=\"{base}/e/{e['id']}{q}\">{_v(e['name'])}</a>"
              for e in chars]
    return f"<p class=\"who\"><span class=\"muted\">{_t(lang, 'who')}</span> " + " · ".join(links) + "</p>"


def _meta(conv: dict[str, Any], lang: str) -> str:
    """Internal identifiers, folded away; where a branch came from stays in view."""
    t = lambda k: _t(lang, k)
    branched = (f"<p class=\"muted\">{t('branched_from')} {_v(conv['branched_from_host_chat_ref'])} {t('at')} "
                f"{_v(conv['branched_from_message_ref'])}"
                f"{_act('branch_inherit', conv['id'])}</p>" if conv.get("branched_from_host_chat_ref") else "")
    return (branched + f"<details class=\"meta\"><summary class=\"muted\">{t('ids')}</summary>"
            f"<p class=\"muted mono\">{_v(conv['host_chat_ref'])}<br>{t('conversation')} {_v(conv['id'])} · "
            f"{t('head')} {_v(conv['head_commit_id'])}</p></details>")


def detail(conv: dict[str, Any], state: list[dict[str, Any]], members: list[dict[str, Any]],
           commits: list[dict[str, Any]], traces: list[dict[str, Any]], facts: list[dict[str, Any]],
           token: str | None, coverage: dict[str, Any] | None = None, lang: str = "ko", embed: bool = False,
           claims: list[dict[str, Any]] | None = None, other: list[dict[str, Any]] | None = None,
           entities: list[dict[str, Any]] | None = None, ambiguous: list[dict[str, Any]] | None = None,
           conflicts: list[dict[str, Any]] | None = None, items: list[dict[str, Any]] | None = None,
           threads: list[dict[str, Any]] | None = None, unmatched: list[dict[str, Any]] | None = None,
           packet: dict[str, Any] | None = None, secrets: list[dict[str, Any]] | None = None,
           unrevealed: list[dict[str, Any]] | None = None, standing: list[dict[str, Any]] | None = None,
           summaries: dict[str, Any] | None = None, repairs: list[dict[str, Any]] | None = None,
           last_turn: int | None = None, canon_rows: list[dict[str, Any]] | None = None,
           canon_history: dict[str, dict[str, Any]] | None = None,
           canon_held: dict[str, dict[str, Any]] | None = None, canon_read: dict[str, dict[str, Any]] | None = None,
           canon_facts: int = 0, dropped: list[dict[str, Any]] | None = None,
           endings: dict[str, list[dict[str, Any]]] | None = None, overuse: dict[str, Any] | None = None,
           cast: dict[str, Any] | None = None, span: str | None = None, lazy: bool = False,
           status: dict[str, list[dict[str, Any]]] | None = None, status_lazy: bool = False,
           state_flags: list[dict[str, Any]] | None = None, beliefs: list[dict[str, Any]] | None = None,
           forgotten: list[dict[str, Any]] | None = None) -> str:
    """One conversation. `cast` (the full memory view's facts and entities, and the current scene's character keys)
    draws a line per character over the turns (PHASE-32), outside the panel only."""
    t = lambda k: _t(lang, k)
    q = query(token, lang)
    name, path = label(conv), f"/inspector/c/{conv['id']}"
    head = (f"<div class=\"top\"><p><a href=\"/inspector{q}\">{t('back')}</a></p>"
            f"{'' if embed else _lang_switch(path, token, lang)}</div>"
            f"<h1>{_v(name)}</h1>" + _meta(conv, lang) + _who(conv["id"], entities or [], None, q, lang))
    active = (((coverage or {}).get("extraction") or {}).get("generation") or {}).get("key")
    # What needs a look comes first; logs of the machinery start folded.
    queue = _attention({"threads": threads or [], "unmatched": unmatched or [], "conflicts": conflicts or [],
                        "ambiguous": ambiguous or [], "dropped": dropped or [], "endings": endings or {},
                        "state_flags": state_flags or []}, repairs or [], last_turn, lang)
    parts: list[Section] = [
        ("attention", t("attention"), len(queue),
         table([t(k) for k in ("h.issue", "h.text", "h.turn", "h.repair")], queue) + f"<p class=\"muted\">{t('at.note')}</p>"
         if queue else f"<p class=\"muted\">{t('at.none')}</p>", bool(queue)),
        ("state", t("state"), None, table([t("h.key"), t("h.value"), t("h.as_of"), t("h.rule")],
                                          [[_v(s["key"]), _v(s["value"]), _v(s["turn"]), _v(s["rule_id"])]
                                           for s in state])
         if state else f"<p class=\"muted\">{t('no_state')}</p>{_no_state_example(lang)}", True),
        ("coverage", t("coverage"), None, _coverage_section(coverage or {}, lang), True)]
    if cast is not None and not embed:
        parts.insert(1, ("people", t("people"), None, timeline.cast(
            _tl_t(lang), cast["entities"], cast["facts"], cast.get("scene") or [], last_turn, span,
            lambda eid: f"{path}/e/{eid}{_with_span(q, span)}", _tl_switch(path, q, span, lang)), True))
    elif lazy and embed:  # a plugin that asked for it fills this when it is opened (PHASE-32 step 3)
        parts.insert(1, ("people", t("people"), None, LAZY, False))
    at = next(i for i, part in enumerate(parts) if part[0] == "state") + 1  # PHASE-39 Q3a: after the current state
    if status and not embed:
        changed = sum(1 for entries in status.values() if len(entries) > 1)
        parts.insert(at, ("status", t("status"), changed, timeline.status(
            _tl_t(lang), status, last_turn, span, _tl_switch(path, q, span, lang),
            link=lambda turn: f"{path}/t/{turn}{q}"), True))
    elif status_lazy and embed:  # the panel asks for the lanes when it opens the section (as the cast)
        parts.insert(at, ("status", t("status"), None, LAZY_STATUS, False))
    if (coverage or {}).get("usage") is not None:
        parts.append(("usage", t("us.title"), None, _usage_section(coverage["usage"], lang), False))
    if conflicts:
        parts.append(("conflicts", t("conflicts"), len(conflicts), _conflicts_table(conflicts, lang), True))
    if threads:
        parts.append(("threads", t("threads"), len(threads), _threads_table(threads, lang), True))
    if unmatched:
        parts.append(("unmatched", t("unmatched"), len(unmatched), _unmatched_table(unmatched, lang), True))
    if secrets:
        parts.append(("secrets", t("secrets"), len(secrets), _secrets_table(secrets, lang), True))
    if unrevealed:
        parts.append(("unrevealed", t("unrevealed"), len(unrevealed), _unrevealed_table(unrevealed, lang), True))
    left_out = frozenset(str(e["id"]) for e in entities or () if e.get("excluded"))  # PHASE-47
    if both := pairs(facts if standing is None else standing, left_out):  # every pair, not only the capped facts
        persona = frozenset(str(e["id"]) for e in entities or () if e.get("persona"))
        parts.append(("pairs", t("pairs"), len(both), _pairs_table(both, lang, persona), True))
    if summaries is not None:
        parts.append(("summaries", t("summaries"), summaries["done"], _summaries_section(summaries, lang, summaries.get("generation"), summaries.get("on", True),
                                                        conv.get("memory_narrator")), False))
    if repairs:
        live = sum(1 for rep in repairs if not rep.get("removed_at"))
        parts.append(("repairs", t("repairs"), live, _repairs_table(repairs, lang), True))
    if canon_rows:
        parts.append(("canon", t("canon"), len(canon_rows),
                      _canon_table(canon_rows, canon_history or {}, canon_held or {}, lang, canon_read)
                      + note_blocks(canon_rows, last_turn, lang)
                      + (f"<p class=\"muted\">{_v(t('cn.facts').format(n=canon_facts))}</p>" if canon_read is not None
                         else ""), False))
    if facts:
        parts.append(("facts", t("facts"), len(facts), _facts_table(facts, active, lang), True))
    if beliefs:  # extract-v21 (PHASE-66 part 5): `view["beliefs"]`, absent for every earlier chat
        parts.append(("beliefs", t("beliefs"), len(beliefs), _beliefs_table(beliefs, lang), True))
    if forgotten:
        parts.append(("forgotten", t("forgotten"), len(forgotten), _forgotten_table(forgotten, lang), True))
    if items:
        parts.append(("items", t("items"), len(items), _items_table(items[:100], lang), True))
    if entities:
        parts.append(("entities", t("entities"), len(entities), table(
            [t(k) for k in ("h.type", "h.names", "h.mentions", "h.alias_turns", "h.owner_links")],
            [[chip(lang, "e", e["type"]), _v(" · ".join(e["names"])), _v(e["mentions"]),
              _v(", ".join("canon" if a.get("canon") else str(a["turn"]) for a in e["aliases"])), _owner_links(e)] for e in entities[:200]]), True))
    if ambiguous:
        parts.append(("ambiguous", t("ambiguous"), len(ambiguous), table(
            [t(k) for k in ("h.type", "h.names", "h.candidates")],
            [[chip(lang, "e", a["type"]), _v(a["name"]), _v(" · ".join(a["candidates"]))] for a in ambiguous]), True))
    if claims:
        parts.append(("claims", t("claims"), len(claims), _claims_table(claims, lang), True))
    if other:
        parts.append(("other", t("other"), len(other), _other_table(other, lang), False))
    if packet and packet.get("lines"):
        parts.append(("packet", t("packet"), sum(e["placed"] for e in packet["lines"]),
                      _packet_section(packet, traces[0] if traces else {}, lang), True))
    if overuse and overuse.get("requests", 0) >= 4:
        parts.append(("overuse", t("overuse").format(n=overuse["requests"]), None, _overuse_section(overuse, lang),
                      False))
    parts.append(("retrievals", t("retrievals"), len(traces), table(
        [t(k) for k in ("h.when", "h.query", "h.fresh", "h.cand", "h.sel", "h.in_ctx", "h.facts_kept", "h.placed",
                        "h.tokens")] + ["ms"],
        [[timestamp(r["created_at"]), _v(r["query"]), chip(lang, "f", r["freshness"]), _v(r["candidates"]),
          _v(r["selected"]), _v(r["excluded"]), _v(_facts_kept(r["latency_ms"] or {}, lang)), _placed(r, lang),
          _v(r["token_estimate"]),
          _v((r["latency_ms"] or {}).get("sidecar_total"))] for r in traces]), False))
    parts.append(("commits", t("h.commits"), len(commits), table(
        ["#", t("h.reason"), t("h.changes"), t("h.kinds"), t("h.when")],
        [[_v(c["seq"]), chip(lang, "r", c["reason"]), _v(c["changes"]), _v(c["kinds"]), timestamp(c["created_at"])]
         for c in commits]), False))
    parts.append(("members", t("members"), len(members), table(
        [t(k) for k in ("h.position", "h.turn", "h.role", "h.lifecycle", "h.disabled", "h.processed", "h.text")],
        [[_v(m["position"]), turn_link(m.get("turn")), _v(m["role"]), chip(lang, "l", m["lifecycle"]),
          _v(m["disabled"] or ""), _processed(m, lang), _v(m["preview"]) + ("…" if m["length"] > 240 else "")]
         for m in members]), False))
    body = head + sections(lang, parts)
    return body if embed else page(f"NMOS · {name}", body, lang, token)


def _placed(trace: dict[str, Any], lang: str) -> str:
    """What a request's packet held by kind (ADR 0027), e.g. "사실 6 · 원문 1"; empty before the ledger."""
    placed = (trace.get("latency_ms") or {}).get("placed") or {}
    return _v(" · ".join(f"{_t(lang, f'lk.{k}')} {n}" for k, n in placed.items() if n))


def _overuse_section(o: dict[str, Any], lang: str) -> str:
    """The chat's repetition over its latest requests (PHASE-34 Q7): the overuse report's placement numbers."""
    t = lambda k: _t(lang, k)
    pct = lambda x: "—" if x is None else f"{round(x * 100)}%"
    rows = [[_v(t("ov.repeat")), _v(pct(o.get("repeat_share")))], [_v(t("ov.stale")), _v(pct(o.get("stale_token_share")))]]
    if "supportive_repeat_share" in o:
        rows += [[_v(t("ov.sup_repeat")), _v(pct(o.get("supportive_repeat_share")))],
                 [_v(t("ov.sup_stale")), _v(pct(o.get("supportive_stale_token_share")))]]
    return table([t("ov.what"), t("ov.value")], rows) + f"<p class=\"muted\">{_v(t('ov.note'))}</p>"


def _packet_section(packet: dict[str, Any], trace: dict[str, Any], lang: str) -> str:
    """The latest request's ledger: every offered line with its outcome, cost and echo (ADR 0027)."""
    t = lambda k: _t(lang, k)
    summary = packet["summary"]
    intro = t("packet_intro").format(when=timestamp(trace.get("created_at")), policy=_v(packet.get("policy")),
                                     tokens=_v(packet.get("tokens")), budget=_v(packet.get("budget_tokens")),
                                     reply=_v(t(f"rp.{summary['reply']}")))
    rows = []
    for e in packet["lines"]:
        outcome = chip(lang, "pk", e["why"])
        if e.get("form"):
            outcome += " " + chip(lang, "pk", e["form"])
        echo = "" if "echo" not in e else f"{round(e['echo'] * 100)}%"
        if e.get("possible_leak"):
            echo += f" <span class=\"warn\">{_v(t('leak'))}</span>"
        kind = chip(lang, "lk", e["kind"]) + (f" {chip(lang, 'lk', 'cast')}" if e.get("section") == "cast" else "")
        if e.get("label"):  # packet-v14 (PHASE-34 Q1)
            kind += f" {chip(lang, 'lb', e['label'])}"
        by_turn = packet.get("policy") in TURN_POLICIES  # the ledger's turn is the message's turn (ADR 0041)
        rows.append([kind, turn_link(e.get("turn")) if by_turn else _v(e.get("turn")), _v(e.get("text")), outcome,
                     _v(e.get("tok")), echo])
    timings, options = trace.get("latency_ms") or {}, trace.get("recall_options") or {}
    scene = ""
    if "scene_cast" in timings:  # recorded since packet-v3 (ADR 0034) and the memory mode (ADR 0035)
        mode = [t("mode.strict")] if options.get("strict") else []
        mode += [t("mode.narrator").format(n=options["narrator"])] if options.get("narrator") else []
        if timings.get("memory_mode_withheld"):
            mode.append(t("mode.withheld").format(n=timings["memory_mode_withheld"]))
        scene = (f"<p class=\"muted\">{_v(t('scene').format(cast=', '.join(timings['scene_cast']) or '—',
                                                          mode=' · '.join(mode) or t('mode.default')))}</p>")
    if "rested" in timings:  # packet-v14 (PHASE-34 Q3, Q4)
        counts = t("rest_counts").format(n=timings.get("rested") or 0, m=timings.get("below_floor") or 0,
                                         k=options.get("rest_after") or 2)
        scene += f"<p class=\"muted\">{_v(counts)}</p>"
    return (f"<p class=\"muted\">{intro}</p>" + scene
            + table([t(k) for k in ("h.kind", "h.turn", "h.text", "h.outcome", "h.tokens", "h.echo")], rows)
            + f"<p class=\"muted\">{_v(t('packet_echo'))}</p>")


def _owner_links(entity: dict[str, Any]) -> str:
    """The owner's links that joined this entity's names (ADR 0025), as "name = same as"."""
    return _v(", ".join(f"{link['name']} = {link['same_as']}" for link in entity.get("links") or []))


def _cast_state(view: dict[str, Any], entity_id: str, r: Any, lang: str) -> str:
    """A character's state block (PHASE-12 step 6): the lines <Cast> gives them, by the same rule (ADR 0043), and
    their open goals, newest first."""
    persona = scene.key(r, scene.PERSONA)
    own = [f for f in view["facts"] if scene.key(r, f["subject"]) == entity_id]
    rows = [[chip(lang, "cs", f["predicate"]), _v(fact_line_text(f)), _turn(f), _knowledge(f, lang)]
            for f in cast_facts(own, lambda f: scene.key(r, f["object"]) == persona)]
    goals = sorted((th for th in view.get("threads", []) if th.get("kind") == "goal" and th["status"] == "open"
                    and scene.key(r, th["by"]) == entity_id), key=lambda th: th["position"], reverse=True)
    rows += [[chip(lang, "cs", "goal"), _v(th.get("text")), _turn(th), ""] for th in goals[:20]]
    if not rows:
        return f"<p class=\"muted\">{_v(_t(lang, 'cs.empty'))}</p>"
    return (table([_t(lang, k) for k in ("h.aspect", "h.fact", "h.turn", "h.knowledge")], rows)
            + f"<p class=\"muted\">{_v(_t(lang, 'cs.note').format(n=CAST_GOALS))}</p>")


def character(conv: dict[str, Any], entity_id: str, view: dict[str, list[dict[str, Any]]], token: str | None,
              active: str | None = None, lang: str = "ko", embed: bool = False, now: int | None = None,
              span: str | None = None, lazy: bool = False) -> str:
    """One character's side of the conversation: what is true of them, what they hold, know and claim.

    Read-only regrouping of the same memory view as the detail page; it changes nothing the packet uses.
    """
    t = lambda k: _t(lang, k)
    q = query(token, lang)
    conv_path = f"/inspector/c/{conv['id']}"
    entity = next((e for e in view["entities"] if e["id"] == entity_id), None)
    title = entity["name"] if entity else t("who")
    head = (f"<div class=\"top\"><p><a href=\"{conv_path}{q}\">← {_v(label(conv))}</a></p>"
            f"{'' if embed else _lang_switch(f'{conv_path}/e/{entity_id}', token, lang)}</div>"
            f"<h1>{_v(title)}</h1>" + _who(conv["id"], view["entities"], entity_id, q, lang))
    if entity is None:
        body = head + f"<p class=\"muted\">{t('who.gone')}</p>"
        return body if embed else page(f"NMOS · {title}", body, lang, token)

    names = {norm(n) for n in entity["names"]}

    def me(ref: dict[str, Any] | None) -> bool:
        return (ref or {}).get("id") == entity_id

    def involves(a: dict[str, Any]) -> bool:
        return me(a.get("subject_entity")) or me(a.get("object_entity"))

    def among(people: list[str] | None) -> bool:
        return any(norm(p) in names for p in people or [])

    facts = view["facts"]
    mine = [f for f in facts if involves(f)]
    held = [f for f in mine if f["predicate"] == "possesses" and f.get("polarity") == "positive"
            and me(f.get("subject_entity"))]
    knows = [f for f in facts if among(f.get("known_by"))
             or (f["predicate"] == "knows" and f.get("polarity") == "positive" and me(f.get("subject_entity")))]
    about = [f for f in mine if f not in held and f not in knows]  # each fact under one heading
    takes_part = [f for f in facts if not involves(f) and f not in knows
                  and any(me(p.get("entity")) for p in f.get("participant_entities") or [])]
    hidden = [f for f in facts if among(f.get("hidden_from"))]
    found = [s for s in view.get("secrets", []) if among(list(s["ended"]))]
    claims = [c for c in view["claims"] if norm(c.get("asserted_by")) in names or involves(c)]
    other = [a for a in view["other"] if involves(a)]
    ids = {f["id"] for f in mine}
    conflicts = [c for c in view["conflicts"] if c["fact"] in ids]
    threads = [th for th in view.get("threads", []) if norm(th["by"]) in names or norm(th.get("to")) in names]

    def knowledge(rows: list[dict[str, Any]]) -> str:
        return table([t("h.fact"), t("h.knowledge"), t("h.turn")],
                     [[_v(fact_line_text(f)), _knowledge(f, lang), _turn(f)] for f in rows]) \
            + f"<p class=\"muted\">{t('knows_note')}</p>"

    ent_note = next((n for n in view.get("entity_notes") or () if str(n["entity_id"]) == str(entity_id)), None)
    note_html = f"<p><b>{_v(t('en.title'))}</b>: {_v(ent_note['text'])}</p>" if ent_note else ""
    parts: list[Section] = [("profile", t("profile"), None, table(
        [t("h.type"), t("h.names"), t("h.mentions"), t("h.alias_turns"), t("h.owner_links")],
        [[chip(lang, "e", entity["type"]), _v(" · ".join(entity["names"])), _v(entity["mentions"]),
          _v(", ".join(str(a["turn"]) for a in entity["aliases"])), _owner_links(entity)]]) + note_html + _not_a_character(entity, view, lang),
        True)]
    if not embed and entity["type"] == "character":  # PHASE-32
        parts.append(("timeline", t("timeline"), None, timeline.character(
            _tl_t(lang), entity_id, facts, view.get("threads", []), names, now, span,
            _tl_switch(f"{conv_path}/e/{entity_id}", q, span, lang)), True))
    elif lazy and entity["type"] == "character":  # a plugin that asked for it fills this when it is opened
        parts.append(("timeline", t("timeline"), None, LAZY, False))
    if (r := view.get("resolution")) is not None and entity["type"] == "character" \
            and entity_id != scene.key(r, scene.PERSONA):
        parts.append(("now", _v(t("now")), None, _cast_state(view, entity_id, r, lang), True))
    if conflicts:
        parts.append(("conflicts", t("conflicts"), len(conflicts), _conflicts_table(conflicts, lang), True))
    if threads:
        parts.append(("threads", t("threads"), len(threads), _threads_table(threads, lang, anchors=not embed), True))
    if mine_pairs := [p for p in pairs(facts, frozenset(view.get("excluded") or ())) if entity_id in p["ids"]]:
        persona = frozenset(str(e["id"]) for e in view["entities"] if e.get("persona"))
        parts.append(("pairs", t("pairs"), len(mine_pairs), _pairs_table(mine_pairs, lang, persona), True))
    if held:
        parts.append(("held", t("held"), len(held), table(
            [t("h.item"), t("h.turn"), t("h.timeline")],
            [[_v(f["object"]), _turn(f), " → ".join(_step(h, lang) for h in f.get("history") or [])] for f in held],
            ids=None if embed else [f"a-{f['id']}" for f in held]), True))
    if about:
        parts.append(("about", t("about"), len(about), _facts_table(about, active, lang, anchors=not embed), True))
    if takes_part:
        parts.append(("takes_part", t("takes_part"), len(takes_part),
                      _facts_table(takes_part, active, lang, anchors=not embed), True))
    if knows:
        parts.append(("knows", t("knows"), len(knows), knowledge(knows), True))
    if worn := [d for d in view.get("disguises") or () if me(d.get("subject_entity"))]:  # PHASE-66 part 5
        parts.append(("disguises", t("disguises"), len(worn), _disguises_table(worn, facts, lang), True))
    if believes := [b for b in view.get("beliefs") or () if me(b.get("subject_entity"))]:  # PHASE-66 part 5
        parts.append(("beliefs", t("beliefs"), len(believes), _beliefs_table(believes, lang, anchors=not embed), True))
    if forgot := [g for g in view.get("forgotten") or () if me(g.get("subject_entity"))]:
        parts.append(("forgotten", t("forgotten"), len(forgot), _forgotten_table(forgot, lang, anchors=not embed),
                      True))
    if hidden:
        parts.append(("hidden", t("hidden"), len(hidden), knowledge(hidden), True))
    if found:
        def when(s: dict[str, Any]) -> dict[str, Any]:
            return next(e for n, e in s["ended"].items() if norm(n) in names)
        parts.append(("found_out", t("found_out"), len(found), table(
            [t(k) for k in ("h.secret", "h.holders", "h.turn", "h.found", "h.evidence")],
            [[_v(s["text"]), _v(", ".join(s["holders"])), _turn(s), _turn(when(s)), _v(when(s).get("evidence") or "")]
             for s in found[:100]]), True))
    if told_rows := view.get("told"):
        if chains := told_chains(told_rows):
            parts.append(("told", t("told"), len(chains), _told_table(chains, lang), True))
    if claims:
        parts.append(("claims", t("who_claims"), len(claims), _claims_table(claims, lang), True))
    if other:
        parts.append(("other", t("who_other"), len(other), _other_table(other, lang), False))
    body = head + sections(lang, parts)
    if len(parts) == 1:
        body += f"<p class=\"muted\">{t('who.empty')}</p>"
    return body if embed else page(f"NMOS · {title}", body, lang, token)


def _marked(text: str, spans: list[str]) -> str:
    """The text escaped, with every occurrence of the evidence spans in bold and line breaks kept. An evidence quote
    the extractor elided ("추오월은… 붓 한 자루를 …") is looked for piece by piece, pieces of 6 characters or more."""
    found: list[tuple[int, int]] = []
    pieces = {piece.strip(" \"'“”") for x in spans if x for piece in re.split(r"…|\.\.\.", x)}
    for span in {x for x in pieces if len(x) >= 6}:
        start = text.find(span)
        while start >= 0:
            found.append((start, start + len(span)))
            start = text.find(span, start + 1)
    merged: list[list[int]] = []
    for a, b in sorted(found):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, at = [], 0
    for a, b in merged:
        out += [_v(text[at:a]), f"<b class=\"hl\">{_v(text[a:b])}</b>"]
        at = b
    out.append(_v(text[at:]))
    return "".join(out).replace("\n", "<br>")


def source_turn(conv: dict[str, Any], turn: int, messages: list[dict[str, Any]], made: list[dict[str, Any]],
                generations: list[dict[str, Any]], uses: list[dict[str, Any]], bounds: tuple[int | None, int | None],
                token: str | None, lang: str = "ko", embed: bool = False, active: str | None = None) -> str:
    """One turn as the source of memory (PHASE-33 Q7): the text NMOS read, with the words its facts were checked
    against in bold; what the active generation made of it (current, superseded or ended; the other generations
    counted); the packet lines of recent requests that came from it; and the turns either side. Read-only."""
    t = lambda k: _t(lang, k)
    q = query(token, lang)
    conv_path = f"/inspector/c/{conv['id']}"
    title = t("turn.title").format(n=turn)
    lo, hi = bounds
    nav = []
    with turn_links(conv["id"], token, lang):
        if lo is not None and turn - 1 >= lo:
            nav.append(turn_link(turn - 1, t("turn.prev").format(n=turn - 1)))
        if hi is not None and turn + 1 <= hi:
            nav.append(turn_link(turn + 1, t("turn.next").format(n=turn + 1)))
        head = (f"<div class=\"top\"><p><a href=\"{conv_path}{q}\">← {_v(label(conv))}</a></p>"
                f"{'' if embed else _lang_switch(f'{conv_path}/t/{turn}', token, lang)}</div>"
                f"<h1>{_v(title)}</h1>" + (f"<p>{' · '.join(nav)}</p>" if nav else ""))
        if not messages:
            body = head + f"<p class=\"muted\">{t('turn.none')}</p>"
            return body if embed else page(f"NMOS · {title}", body, lang, token)
        evidence = [a.get("evidence") or "" for a in made]
        source = "".join(
            f"<p><span class=\"chip\">{_v(m.get('name') or m.get('role') or '?')}</span> "
            f"<span class=\"muted\">#{_v(m['position'])}</span></p><p>{_marked(m.get('text') or '', evidence)}</p>"
            for m in messages)
        source += f"<p class=\"muted\">{_v(t('turn.source_note'))}</p>"
        rows = [[chip(lang, "o", a.get("outcome") or "current"), _v(fact_line_text(a)), _v(a.get("evidence") or "")]
                for a in made]
        facts_body = (table([t("h.outcome"), t("h.assertion"), t("h.evidence")], rows) if rows
                      else f"<p class=\"muted\">{_v(t('turn.no_facts'))}</p>")
        if generations:
            gens = ", ".join(f"{g['extractor_key'][:20]}{' ✓' if g['extractor_key'] == active else ''} "
                             f"{g['assertions']}" + ("" if g.get("current_window") else f" ({t('turn.stale')})")
                             for g in generations)
            facts_body += f"<p class=\"muted\">{_v(t('turn.generations').format(gens=gens))}</p>"
        if uses:
            used = table([t("h.when"), t("h.kind"), t("h.outcome"), t("h.text")],
                         [[timestamp(e.get("created_at")), chip(lang, "lk", e.get("kind")), chip(lang, "pk", e.get("why")),
                           _v(e.get("text"))] for e in uses[:50]])
            used += f"<p class=\"muted\">{_v(t('turn.uses_note').format(n=TURN_TRACES))}</p>"
        else:
            used = f"<p class=\"muted\">{_v(t('turn.no_uses').format(n=TURN_TRACES))}</p>"
        parts: list[Section] = [("source", t("toc.source"), len(messages), source, True),
                                ("made", t("toc.made"), len(made), facts_body, True),
                                ("used", t("toc.used"), len(uses), used, True)]
        body = head + sections(lang, parts)
    return body if embed else page(f"NMOS · {title}", body, lang, token)


def _told_table(chains: list[list[dict[str, Any]]], lang: str) -> str:
    """Grouped `told` chains, oldest first, one line each (PHASE-60 S8): who passed it to whom, what, about whom and
    the turns. Lines, not a four-column table: on a phone a narrow column broke Korean words mid-syllable."""
    lines = []
    for chain in chains:
        people = [chain[0]["teller"], *(link["hearer"] for link in chain)]
        who = " → ".join(_v(name) for name in people)
        about = list(dict.fromkeys(w for link in chain for w in link.get("about") or ()))
        turns = [turn_link(link["turn"], f"t{link['turn']}") for link in chain
                 if isinstance(link.get("turn"), int) and not isinstance(link.get("turn"), bool)]
        meta = [_v(_t(lang, "told_about").format(who=", ".join(about))) if about else "", " → ".join(turns)]
        tail = " · ".join(x for x in meta if x)
        acts = "".join(_act("told_retract", link["id"]) for link in chain if link.get("id") is not None)
        lines.append(f"<p>{who}: {_v(chain[0]['what'])}" + (f" <span class=\"muted\">· {tail}</span>" if tail else "")
                     + acts + "</p>")
    return "".join(lines)


def told_section(rows: list[dict[str, Any]] | None, lang: str = "ko") -> str:
    """Who told whom chains as an Inspector section body (PHASE-60 S8), oldest first; empty without rows."""
    if not rows:
        return ""
    chains = told_chains(rows, include_id=True)
    return _told_table(chains, lang) if chains else ""
