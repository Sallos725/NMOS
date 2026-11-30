// Panel stylesheet extracted from ui.ts (PHASE-74 W2-5).
// Opaque on purpose: the host settings page behind the full-screen frame must not show through.

import { alpha, PALETTE, paletteVars } from './palette';

export const CSS = `
html,body{margin:0;background:${PALETTE.bg}}
.nmos{${paletteVars()}}
.nmos{position:fixed;inset:0;overflow:auto;background:var(--c-bg);font:15px/1.6 system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif;color:var(--c-text);-webkit-font-smoothing:antialiased}
.nmos *{box-sizing:border-box}
.nmos svg.ic{flex:none;display:inline-block;vertical-align:-2px}
.nmos .wrap{max-width:760px;margin:0 auto;padding:20px 16px 32px}
.nmos.shell-on .wrap{max-width:1120px;padding:18px 22px 48px}
.nmos header{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:8px}
.nmos h1{font-size:20px;font-weight:600;letter-spacing:-0.01em;margin:0;flex:1;white-space:nowrap;color:var(--c-text-strong)}
.nmos .tabs{display:flex;gap:6px;border-bottom:1px solid var(--c-line);margin:8px 0 8px}
.nmos .tabs button{background:none;border:0;border-bottom:2px solid transparent;border-radius:0;padding:9px 14px;color:var(--c-text-muted);font-size:15px;font-weight:500;transition:all .15s ease}
.nmos .tabs button:hover:not(:disabled){background:none;border-bottom-color:transparent;color:var(--c-text)}
.nmos .tabs button.on,.nmos .tabs button.on:hover:not(:disabled){color:var(--c-text-strong);border-bottom-color:var(--c-accent)}
.nmos .card{background:var(--c-surface);border:1px solid var(--c-line);border-radius:12px;padding:18px 20px;margin:14px 0}
.nmos h2{font-size:16.5px;font-weight:650;letter-spacing:-0.01em;color:var(--c-text-strong);margin:0 0 4px}
.nmos .sub{color:var(--c-text-muted);font-size:13.5px;line-height:1.55;margin:0 0 12px}
.nmos label{display:block;font-size:13px;font-weight:500;color:var(--c-text-muted);margin:12px 0 5px;letter-spacing:0.01em}
.nmos input,.nmos select,.nmos textarea{width:100%;background:var(--c-sunken);color:var(--c-text);border:1px solid var(--c-line-strong);border-radius:8px;padding:9px 12px;font:inherit;font-size:15px;transition:border-color .15s ease,box-shadow .15s ease}
.nmos input:focus,.nmos select:focus,.nmos textarea:focus{border-color:${alpha('accent', 0.7)};outline:none;box-shadow:0 0 0 3px ${alpha('accent', 0.22)}}
.nmos header select,.nmos .nmos-top-right select{width:auto;padding:5px 9px;font-size:13px;border-radius:8px}
.nmos textarea{min-height:150px;font-family:ui-monospace,monospace;font-size:13.5px;line-height:1.6}
.nmos .row{display:flex;gap:12px;flex-wrap:wrap}.nmos .row>*{flex:1;min-width:140px}
.nmos .btns{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;align-items:center}
.nmos button{background:var(--c-raised);color:var(--c-text);border:1px solid var(--c-line-strong);border-radius:8px;padding:8px 14px;font:inherit;font-size:14px;font-weight:500;cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;transition:background .15s ease,border-color .15s ease,color .15s ease}
.nmos button:hover:not(:disabled){background:var(--c-raised-hover);color:var(--c-text-strong);border-color:var(--c-line-hover)}
.nmos button:focus-visible{outline:2px solid ${alpha('accent', 0.65)};outline-offset:1px}
.nmos button.primary{background:var(--c-accent);border-color:var(--c-accent);color:#fff}
.nmos button.primary:hover:not(:disabled){background:var(--c-accent-hover);border-color:var(--c-accent-hover)}
.nmos button.danger{background:${alpha('err', 0.14)};border-color:${alpha('err', 0.42)};color:var(--c-err)}
.nmos button.danger:hover:not(:disabled){background:${alpha('err', 0.24)};border-color:${alpha('err', 0.6)};color:var(--c-text-strong)}
.nmos button.ghost{background:transparent;border-color:transparent;color:var(--c-text-muted)}
.nmos button.ghost:hover:not(:disabled){background:var(--c-raised);color:var(--c-text-strong);border-color:var(--c-line)}
.nmos button:disabled{opacity:.42;cursor:default}
.nmos .msg{margin-top:10px;font-size:13.5px;white-space:pre-wrap}.nmos .msg:empty{display:none}
.nmos .ok{color:var(--c-ok)}.nmos .err{color:var(--c-err)}.nmos .warn{color:var(--c-warn)}.nmos .muted{color:var(--c-text-muted)}
.nmos .check{display:flex;align-items:center;gap:8px;margin-top:10px;font-size:14px;color:var(--c-text-soft)}.nmos .check input{width:auto}
.nmos .preview{margin:8px 0;padding:10px 12px;border-left:3px solid var(--c-accent);background:var(--c-sunken);border-radius:0 8px 8px 0;font-size:13.5px;line-height:1.6}.nmos .preview>b{display:block;margin-bottom:4px;color:var(--c-text-strong)}
.nmos .line{display:flex;align-items:center;gap:8px;margin:5px 0}
.nmos .dot{flex:none;width:8px;height:8px;border-radius:50%;background:var(--c-text-ghost)}
.nmos .dot.ok{background:var(--c-ok);box-shadow:0 0 0 3px ${alpha('ok', 0.18)}}
.nmos .dot.err{background:var(--c-err);box-shadow:0 0 0 3px ${alpha('err', 0.18)}}
.nmos .dot.warn{background:var(--c-warn);box-shadow:0 0 0 3px ${alpha('warn', 0.18)}}
.nmos .pills{display:flex;gap:8px;flex-wrap:wrap}
.nmos .pill{border:1px solid var(--c-line-strong);border-radius:999px;padding:3px 10px;font-size:12.5px;color:var(--c-text-muted);background:var(--c-sunken)}
.nmos .pill.on{border-color:${alpha('ok', 0.4)};background:${alpha('ok', 0.1)};color:var(--c-ok)}
.nmos .badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:600;border:1px solid var(--c-line-strong);background:var(--c-raised);color:var(--c-text-soft);white-space:nowrap}
.nmos .badge.b-llm{background:${alpha('violet', 0.14)};border-color:${alpha('violet', 0.36)};color:var(--c-violet)}
.nmos .badge.b-free{background:${alpha('ok', 0.12)};border-color:${alpha('ok', 0.34)};color:var(--c-ok)}
.nmos .badge.b-warn{background:${alpha('warn', 0.14)};border-color:${alpha('warn', 0.38)};color:var(--c-warn)}
.nmos .badge.b-danger{background:${alpha('err', 0.14)};border-color:${alpha('err', 0.4)};color:var(--c-err)}
.nmos .badge.b-info{background:${alpha('cyan', 0.12)};border-color:${alpha('cyan', 0.34)};color:var(--c-cyan)}
.nmos .mono{font-family:ui-monospace,monospace;font-size:12.5px;word-break:break-all}
.nmos.wide>.wrap{max-width:1120px}

/* PHASE-59: persistent top chrome + chat switcher + mobile bottom nav */
.nmos .nmos-topbar{position:sticky;top:0;z-index:30;background:${alpha('bg', 0.9)};backdrop-filter:blur(16px);border-bottom:1px solid var(--c-line)}
.nmos .nmos-topbar-in{max-width:1120px;margin:0 auto;padding:10px 22px;display:flex;align-items:center;gap:12px}
.nmos .nmos-brand{background:none;border:0;padding:4px 6px 4px 2px;border-radius:9px;display:inline-flex;align-items:center;gap:8px;color:var(--c-text-strong);font-size:16px;font-weight:750;letter-spacing:-0.02em}
.nmos .nmos-brand:hover:not(:disabled){background:var(--c-raised);border-color:transparent}
.nmos .nmos-logo{width:28px;height:28px;border-radius:7px;display:inline-flex;align-items:center;justify-content:center;background:var(--c-raised);border:1px solid var(--c-line-strong);color:var(--c-text-strong)}
.nmos .chat-picker{position:relative;flex:0 1 240px;min-width:120px}
.nmos .chat-btn{width:100%;justify-content:space-between;padding:6px 10px;border-radius:9px;background:var(--c-surface);border-color:var(--c-line-strong);color:var(--c-text-strong);font-size:13.5px}
.nmos .chat-btn .chat-lbl{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-align:left}
.nmos .chat-pop{position:absolute;top:calc(100% + 6px);left:0;width:300px;max-width:calc(100vw - 24px);background:var(--c-surface);border:1px solid var(--c-line-strong);border-radius:12px;padding:10px;box-shadow:0 16px 40px rgba(0,0,0,0.52);z-index:40}
.nmos .chat-pop input{padding:7px 10px;font-size:13.5px;margin-bottom:8px}
.nmos .chat-list{max-height:260px;overflow:auto;display:flex;flex-direction:column;gap:3px}
.nmos .chat-opt{width:100%;justify-content:space-between;text-align:left;padding:8px 10px;border-radius:8px;background:transparent;border-color:transparent;font-size:13.5px;color:var(--c-text)}
.nmos .chat-opt:hover:not(:disabled){background:var(--c-raised);border-color:var(--c-line)}
.nmos .chat-opt.on{background:${alpha('accent', 0.16)};border-color:${alpha('accent', 0.38)};color:var(--c-text-strong)}
.nmos .chat-opt .chat-meta{font-size:11.5px;color:var(--c-text-muted);flex:none}
.nmos .chat-pop-foot{margin-top:8px;padding-top:8px;border-top:1px solid var(--c-line);display:flex;justify-content:flex-end}
.nmos .nmos-nav{display:flex;align-items:center;gap:4px;padding:3px;background:var(--c-sunken);border:1px solid var(--c-line);border-radius:11px;margin:0 auto}
.nmos .nmos-nav button{background:transparent;border:1px solid transparent;border-radius:8px;padding:6px 12px;font-size:13.5px;font-weight:550;color:var(--c-text-muted)}
.nmos .nmos-nav button:hover:not(:disabled){color:var(--c-text-strong);background:var(--c-raised);border-color:transparent}
.nmos .nmos-nav button.on{background:var(--c-raised-hover);color:var(--c-text-strong);border-color:var(--c-line-strong);box-shadow:0 1px 4px rgba(0,0,0,0.28)}
.nmos .nav-badge{display:inline-flex;align-items:center;justify-content:center;min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--c-warn);color:#120d02;font-size:11px;font-weight:750;line-height:1}
.nmos .nmos-top-right{display:flex;align-items:center;gap:8px;margin-left:auto}
.nmos .status-pill{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:999px;background:var(--c-surface);border:1px solid var(--c-line);font-size:12.5px;font-weight:550;color:var(--c-text-soft);white-space:nowrap}
.nmos .status-pill.ok{border-color:${alpha('ok', 0.35)};background:${alpha('ok', 0.08)};color:var(--c-ok)}
.nmos .status-pill.warn{border-color:${alpha('warn', 0.4)};background:${alpha('warn', 0.1)};color:var(--c-warn)}
.nmos .status-pill.err{border-color:${alpha('err', 0.4)};background:${alpha('err', 0.1)};color:var(--c-err)}
.nmos .nmos-close{padding:6px 9px;border-radius:8px}
.nmos .nmos-bottomnav{display:none}

/* PHASE-59: Home inline quick bar + advisories */
.nmos .home-quick{display:flex;flex-direction:column;gap:10px;margin:0 0 14px}
.nmos .chat-strip{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:12px 16px;border-radius:12px;background:var(--c-surface);border:1px solid var(--c-line)}
.nmos .chat-strip.off{border-color:${alpha('warn', 0.38)};background:linear-gradient(90deg,${alpha('warn', 0.1)},var(--c-surface) 55%)}
.nmos .chat-strip-info{display:flex;align-items:center;gap:10px;min-width:0;flex:1}
.nmos .chat-strip-title{font-size:14.5px;font-weight:600;color:var(--c-text-strong)}
.nmos .chat-strip-sub{font-size:12.5px;color:var(--c-text-muted)}
.nmos .adv-card{padding:12px 16px;border-radius:12px;background:var(--c-surface);border:1px solid ${alpha('warn', 0.4)};display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}
.nmos .adv-card.err{border-color:${alpha('err', 0.45)};background:${alpha('err', 0.08)}}
.nmos .adv-card p{margin:3px 0 0;font-size:13px;color:var(--c-text-muted)}

/* PHASE-59: Memory workspace sub-tab bar */
.nmos .mem-subbar{margin:0 0 14px;padding:12px 14px;border-radius:12px;background:var(--c-surface);border:1px solid var(--c-line)}
.nmos .mem-subtabs{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.nmos .mem-subtabs button{background:transparent;border:1px solid transparent;border-radius:8px;padding:6px 12px;font-size:13.5px;color:var(--c-text-muted)}
.nmos .mem-subtabs button:hover:not(:disabled){background:var(--c-raised);color:var(--c-text-strong)}
.nmos .mem-subtabs button.on{background:${alpha('accent', 0.16)};border-color:${alpha('accent', 0.4)};color:var(--c-text-strong)}
.nmos .mem-subhead{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-top:8px;padding-top:8px;border-top:1px solid var(--c-line)}
.nmos .mem-subtext{margin:0;font-size:13px;color:var(--c-text-muted)}
.nmos .diag-toggle{display:inline-flex;gap:3px;padding:2px;background:var(--c-sunken);border:1px solid var(--c-line);border-radius:8px}
.nmos .diag-toggle button{padding:4px 10px;font-size:12.5px;border-radius:6px;background:transparent;border:0;color:var(--c-text-muted)}
.nmos .diag-toggle button.on{background:var(--c-raised-hover);color:var(--c-text-strong)}

/* PHASE-59: Dedicated Author's Note Studio */
.nmos .studio-head{margin-bottom:14px}
.nmos .notes-studio{display:grid;grid-template-columns:minmax(310px,420px) minmax(0,1fr);gap:18px;align-items:start}
.nmos .studio-col{background:var(--c-surface);border:1px solid var(--c-line);border-radius:14px;padding:18px 20px}
.nmos .studio-col h3{margin:0 0 12px;font-size:14px;font-weight:650;color:var(--c-text-soft);letter-spacing:0.01em}
.nmos .note-opt{display:flex;align-items:flex-start;gap:10px;padding:11px 12px;margin:0 0 8px;border-radius:10px;background:var(--c-sunken);border:1px solid var(--c-line);cursor:pointer;transition:border-color .15s ease,background .15s ease}
.nmos .note-opt:hover{border-color:var(--c-line-hover)}
.nmos .note-opt.on{background:${alpha('accent', 0.08)};border-color:${alpha('accent', 0.45)}}
.nmos .note-opt input[type=checkbox]{width:auto;margin-top:3px;flex:none}
.nmos .note-opt-body{flex:1;min-width:0}
.nmos .note-opt-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.nmos .note-opt-title{font-size:14px;font-weight:600;color:var(--c-text-strong)}
.nmos .note-opt-desc{font-size:12.5px;color:var(--c-text-muted);margin-top:3px;line-height:1.45}
.nmos .notes-est{margin:12px 0 0;padding:8px 12px;border-radius:8px;background:var(--c-sunken);border:1px solid var(--c-line);font-size:12.5px;color:var(--c-text-soft);display:flex;align-items:center;gap:6px}
.nmos .studio-empty{padding:42px 20px;text-align:center;color:var(--c-text-muted);font-size:14px;border:1px dashed var(--c-line-strong);border-radius:10px;background:var(--c-sunken)}

/* PHASE-59: 2-column Settings + Chat Maintenance rows */
.nmos .settings-shell{display:grid;grid-template-columns:236px minmax(0,1fr);gap:20px;align-items:start}
.nmos .settings-shell .groups{position:sticky;top:72px;display:flex;flex-direction:column;gap:4px;margin:0;padding:10px;background:var(--c-surface);border:1px solid var(--c-line);border-radius:14px}
.nmos .grp-label{font-size:11.5px;font-weight:650;letter-spacing:.04em;color:var(--c-text-faint);padding:8px 10px 4px;text-transform:uppercase}
.nmos .grp-label:first-child{padding-top:2px}
.nmos .settings-shell .groups button.group{display:flex;flex-direction:row;align-items:center;justify-content:flex-start;gap:10px;text-align:left;padding:9px 11px;border-radius:9px;background:transparent;border:1px solid transparent;font-size:14px;color:var(--c-text-soft)}
.nmos .settings-shell .groups button.group:hover:not(:disabled){background:var(--c-raised);color:var(--c-text-strong);border-color:transparent}
.nmos .settings-shell .groups button.group.on{background:${alpha('accent', 0.16)};border-color:${alpha('accent', 0.42)};color:var(--c-text-strong)}
.nmos .settings-shell .groups button.group .grp-txt{display:flex;flex-direction:column;min-width:0}
.nmos .settings-shell .groups button.group .sub{font-size:11.5px;margin:1px 0 0;color:var(--c-text-muted);display:none}
.nmos .settings-pane{min-width:0}
.nmos .settings-pane>.card:first-child,.nmos .settings-pane>[data-group]>.card:first-child{margin-top:0}
.nmos .maint-list{display:flex;flex-direction:column;gap:8px;margin-top:10px}
.nmos .maint-row{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:12px 14px;border-radius:10px;background:var(--c-sunken);border:1px solid var(--c-line)}
.nmos .maint-row.danger-row{border-color:${alpha('err', 0.3)}}
.nmos .maint-info{flex:1;min-width:200px}
.nmos .maint-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:14px;font-weight:600;color:var(--c-text-strong)}
.nmos .maint-desc{font-size:12.5px;color:var(--c-text-muted);margin-top:3px}

/* Inspector & Timeline (kept intact, refined surfaces) */
.nmos .insp{margin-top:8px}.nmos .insp+.sub{margin-top:18px}
.nmos .insp h1{font-size:16px;font-weight:600;margin:4px 0;color:var(--c-text-strong)}
.nmos .insp h2{margin:22px 0 8px;font-size:13.5px;font-weight:600;color:var(--c-text-strong)}
.nmos .insp .top{display:flex;justify-content:space-between;align-items:baseline;gap:12px}.nmos .insp .top p{margin:0}
.nmos .insp a{color:var(--c-link);text-decoration:none;cursor:pointer}
.nmos .insp a:hover{text-decoration:underline}
.nmos .insp .tl{margin:6px 0 16px}.nmos .insp .tl .tl-h{font-size:13px;font-weight:500;letter-spacing:.04em;color:var(--c-text-muted);margin:16px 0 4px;cursor:pointer;list-style:none}
.nmos .insp .tl .tl-h::-webkit-details-marker{display:none}.nmos .insp .tl .tl-h::before{content:"\\25BE  "}.nmos .insp .tl details:not([open])>.tl-h::before{content:"\\25B8  "}
.nmos .insp .tl-switch{font-size:14px;margin:0 0 8px}.nmos .insp .tl-span{color:var(--c-link);cursor:pointer}
.nmos .insp .tl-hint{font-size:13px;color:var(--c-text-faint);margin:0 0 8px}
.nmos .insp .tl-row{display:grid;grid-template-columns:112px minmax(0,1fr);gap:8px;align-items:center;padding:3px 0;color:inherit}.nmos .insp a.tl-line{text-decoration:none;border-radius:6px}
.nmos .insp .tl-cast .tl-row{display:block}
.nmos .insp .tl-lab{display:block;font-size:14px;line-height:1.3;color:var(--c-text);overflow:hidden;text-overflow:ellipsis;max-height:2.6em}
.nmos .insp .tl-cast .tl-lab{white-space:nowrap;margin-bottom:2px}
.nmos .insp .tl-lab .tl-k{display:block;font-size:13px;color:var(--c-text-muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.nmos .insp .tl-lab .tl-val{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.nmos .insp .tl-lab .tl-val.canon{color:var(--c-text-muted)}
.nmos .insp .tl-last{color:var(--c-text-faint);font-size:13px}.nmos .insp .tl-end{display:none}
.nmos .insp .tl-me{font-size:13px;color:var(--c-link);margin-left:6px}
.nmos .insp .tl-track{display:block;position:relative;height:26px}
.nmos .insp .tl-rule{position:absolute;left:0;right:0;top:13px;height:1px;background:var(--c-line)}
.nmos .insp .tl-bar{position:absolute;top:5px;height:16px;min-width:6px;border-radius:4px;overflow:hidden;box-sizing:border-box;background:var(--c-raised);border:1px solid var(--c-text-faint);cursor:pointer}
.nmos .insp .tl-bar.short{z-index:2}
.nmos .insp .tl-bar.past{background:transparent;border-color:var(--c-line-hover)}.nmos .insp .tl-bar.neg{border-style:dotted}
.nmos .insp .tl-bar.open{border-right-style:dashed}.nmos .insp .tl-bar.canon{border-left:2px dotted var(--c-text-muted)}
.nmos .insp .tl-bar.owner{border-color:var(--c-warn)}
.nmos .insp .tl .sel{background:var(--c-accent);border-color:var(--c-accent);color:#fff}
.nmos .insp .tl-dot{position:absolute;top:2px;bottom:2px;width:10px;margin-left:-5px;cursor:pointer}
.nmos .insp .tl-dot::after{content:"";position:absolute;left:4px;bottom:2px;width:2px;height:10px;border-radius:1px;background:var(--c-text-muted)}
.nmos .insp .tl-dot.s-major::after{height:18px;background:var(--c-text-strong)}.nmos .insp .tl-dot.s-minor::after{height:6px}
.nmos .insp .tl-dot.n1{transform:translateX(4px)}.nmos .insp .tl-dot.n2{transform:translateX(8px)}.nmos .insp .tl-dot.n3{transform:translateX(12px)}
.nmos .insp .tl .tl-dot.sel{background:transparent}.nmos .insp .tl .tl-dot.sel::after{background:var(--c-accent)}
.nmos .insp .tl-tick{position:absolute;top:5px;width:2px;height:16px;margin-left:-1px;border-radius:1px;background:var(--c-text-soft)}
.nmos .insp .tl-axis .tl-track{height:18px}
.nmos .insp .tl-axis .tl-track span{position:absolute;top:0;font-size:13px;color:var(--c-text-faint);transform:translateX(-50%);white-space:nowrap}
.nmos .insp .tl-axis .tl-track span.first{transform:none}.nmos .insp .tl-axis .tl-track span.last{transform:translateX(-100%)}
.nmos .insp .tl-axis .tl-track span.odd,.nmos .insp .tl-axis .tl-track span.near{display:none}
.nmos .insp .tl-card{margin:6px 0 10px;padding:10px 12px;border-radius:8px;background:var(--c-raised);font-size:14px}
.nmos .insp .tl-card p{margin:2px 0}.nmos .insp .tl-card .v{font-size:17px;font-weight:600;line-height:1.35;color:var(--c-text-strong);overflow-wrap:anywhere}
.nmos .insp .tl-hist{margin-top:8px;color:var(--c-text-muted)}.nmos .insp .tl-hist .cur{color:var(--c-text-strong)}
.nmos .insp .tl-more{font-size:13px;color:var(--c-text-faint);margin:2px 0}
.nmos .insp .tl-fold>summary,.nmos .insp .tl-others>summary{font-size:13px;color:var(--c-text-muted);margin:8px 0 2px;cursor:pointer}
.nmos .insp .ref{display:block;font-family:ui-monospace,monospace;font-size:12.5px;color:var(--c-text-faint)}
.nmos .insp .wrap{max-width:none;margin:0;padding:0;overflow-x:auto}
.nmos .insp table{width:100%;border-collapse:collapse;font-size:14px}
.nmos .insp th,.nmos .insp td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--c-line);vertical-align:top}
.nmos .insp th{font-weight:500;color:var(--c-text-faint);font-size:13px;letter-spacing:0.02em;white-space:nowrap}
.nmos .insp tr:hover td{background:rgba(255,255,255,0.02)}
.nmos .insp .chip{display:inline-flex;align-items:center;padding:1px 8px;border-radius:999px;background:rgba(146,148,160,0.10);border:1px solid rgba(255,255,255,0.07);font-size:12px;font-weight:500;color:var(--c-text-muted);cursor:default;user-select:text;vertical-align:middle}
.nmos .insp span.rp{display:inline-flex;flex-wrap:wrap;align-items:center;gap:5px;margin-left:6px;vertical-align:middle}
.nmos .insp .rp-bar{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:4px}
.nmos .insp .rp-bar.has-sep{margin-top:7px;padding-top:7px;border-top:1px dashed var(--c-line)}
.nmos .insp .rp-bar span.rp,.nmos .insp .v-edit-body span.rp,.nmos .insp .v-card-acts span.rp{margin-left:0}
.nmos .insp span.rp input,.nmos .insp span.rp select{width:auto;padding:3px 7px;font-size:13px;border-radius:6px}
.nmos .insp span.rp input[type=text]{width:12em}.nmos .insp span.rp input.turn{width:7em}
.nmos .insp .rp-note-form{display:flex;flex-direction:column;gap:6px;min-width:240px;width:100%;margin-top:4px}
.nmos .insp .rp-note-form textarea{min-height:64px;font-family:inherit;font-size:13.5px;line-height:1.45;padding:7px 10px}
.nmos .note-card textarea{min-height:76px;font-family:inherit;font-size:14px;line-height:1.5}
.nmos .note-meta{display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;margin-top:6px;font-size:12.5px;color:var(--c-text-muted)}
.nmos .note-meta .btns{margin-top:0}
.nmos button.mini{padding:4px 9px;font-size:12.5px;border-radius:6px}
.nmos button.rp-btn{padding:4px 10px;font-size:12.5px;font-weight:550;border-radius:6px;gap:4px;box-shadow:0 1px 2px rgba(0,0,0,0.28)}
.nmos button.rp-btn.rp-act{background:${alpha('accent', 0.14)};border-color:${alpha('accent', 0.42)};color:#d6e2ff}
.nmos button.rp-btn.rp-act:hover:not(:disabled){background:${alpha('accent', 0.24)};border-color:${alpha('accent', 0.65)};color:#fff}
.nmos button.rp-btn.rp-danger{background:${alpha('err', 0.13)};border-color:${alpha('err', 0.42)};color:#ff9495}
.nmos button.rp-btn.rp-danger:hover:not(:disabled){background:${alpha('err', 0.24)};border-color:${alpha('err', 0.65)};color:#fff}
.nmos button.rp-btn.rp-undo{background:${alpha('warn', 0.13)};border-color:${alpha('warn', 0.4)};color:var(--c-warn)}
.nmos button.rp-btn.rp-undo:hover:not(:disabled){background:${alpha('warn', 0.22)};border-color:${alpha('warn', 0.62)};color:var(--c-text-strong)}
.nmos .groups{display:flex;flex-direction:column;gap:8px;margin:8px 0}
.nmos .groups button.group{display:flex;flex-direction:column;align-items:flex-start;gap:2px;text-align:left;padding:14px 16px;border-radius:12px;font-size:16px}
.nmos .groups button.group .sub{margin:0}
.nmos .inspbar{position:sticky;top:0;z-index:5;background:var(--c-bg);padding:8px 0;margin-top:0}
.nmos.shell-on .inspbar{position:static;background:transparent;padding:0 0 10px}
.nmos .help{margin:8px 0 0}.nmos .help summary{cursor:pointer;color:var(--c-text-muted)}.nmos .help p{margin:6px 0 0}
.nmos .packet{margin:8px 0 0;max-height:420px;overflow:auto;background:var(--c-sunken);border:1px solid var(--c-line);border-radius:8px;padding:12px;font-family:ui-monospace,monospace;font-size:13px;line-height:1.6;color:var(--c-text-soft);white-space:pre-wrap;word-break:break-word}
.nmos .insp.busy{opacity:.5;transition:opacity .15s}
.nmos .insp details>summary{cursor:pointer;list-style:none}.nmos .insp details>summary::-webkit-details-marker{display:none}
.nmos .insp details>summary h2{display:inline-block}
.nmos .insp details>summary h2::before{content:"▸ ";color:var(--c-text-ghost)}.nmos .insp details[open]>summary h2::before{content:"▾ "}
.nmos .insp .n{color:var(--c-text-muted);font-weight:400;font-size:13px}
.nmos .insp .toc{font-size:14px;line-height:1.9;margin:8px 0}.nmos .insp a.warn{color:var(--c-warn)}
.nmos .insp .toc.insp-tabs{display:flex;flex-wrap:wrap;align-items:center;gap:6px;padding:9px 11px;border-radius:12px;background:var(--c-surface);border:1px solid var(--c-line);margin:10px 0 12px;font-size:13px;line-height:1.2}
.nmos .insp .toc.insp-tabs a{display:inline-flex;align-items:center;gap:4px;padding:5px 10px;border-radius:9px;background:var(--c-sunken);border:1px solid var(--c-line);color:var(--c-text-soft);text-decoration:none;transition:background .15s ease,border-color .15s ease,color .15s ease}
.nmos .insp .toc.insp-tabs a:hover{background:var(--c-raised);border-color:var(--c-line-hover);color:var(--c-text-strong);text-decoration:none}
.nmos .insp .toc.insp-tabs a.warn{color:var(--c-warn);border-color:${alpha('warn', 0.38)};background:${alpha('warn', 0.1)}}
.nmos .insp .toc.insp-tabs a.on{background:${alpha('accent', 0.18)};border-color:${alpha('accent', 0.52)};color:var(--c-text-strong);font-weight:600}
.nmos .insp .toc.insp-tabs a.on .n{color:var(--c-text-strong)}
.nmos .insp .toc.insp-tabs .toc-all{margin-left:auto;padding:5px 10px;font-size:12.5px;border-radius:9px}
.nmos .insp .toc.insp-tabs .toc-all.on{background:${alpha('accent', 0.16)};border-color:${alpha('accent', 0.48)};color:var(--c-text-strong)}
.nmos .nmos-top-btn{position:fixed;right:20px;bottom:22px;z-index:42;padding:8px 13px;border-radius:999px;background:${alpha('raised', 0.94)};backdrop-filter:blur(12px);border:1px solid var(--c-line-hover);color:var(--c-text-strong);font-size:13px;font-weight:600;box-shadow:0 8px 24px rgba(0,0,0,0.45);opacity:0;pointer-events:none;transform:translateY(8px);transition:opacity .15s ease,transform .15s ease,border-color .15s ease,background .15s ease}
.nmos .nmos-top-btn.show{opacity:1;pointer-events:auto;transform:translateY(0)}
.nmos .nmos-top-btn:hover:not(:disabled){background:var(--c-raised-hover);border-color:${alpha('accent', 0.65)};color:#fff}
.nmos .insp .who{display:flex;align-items:center;gap:8px;margin:10px 0}.nmos .insp .who select{width:auto;min-width:180px;padding:5px 8px}
.nmos .insp details.meta{font-size:13px;margin-top:2px;color:var(--c-text-muted)}.nmos .insp details.meta p{margin:4px 0}
.nmos .bulk-card{padding:10px 14px;border-radius:10px;background:var(--c-surface);border:1px solid var(--c-line);margin:0 0 12px}
.nmos .bulk-card .btns{margin-top:0}.nmos .bulk-card .btns+.btns{margin-top:8px}
.nmos .bar{position:sticky;bottom:0;background:${alpha('surface', 0.96)};backdrop-filter:blur(12px);border-top:1px solid var(--c-line-strong);padding:12px max(16px,calc((100% - 760px) / 2 + 16px));display:flex;align-items:center;gap:10px;flex-wrap:wrap;z-index:20}
.nmos.shell-on .bar{padding:12px max(22px,calc((100% - 1120px) / 2 + 22px))}
.nmos .bar .text{flex:1;min-width:160px;font-size:14px}
.nmos .bar .model-change{flex:1;display:flex;flex-direction:column;gap:2px;font-size:14px}.nmos .bar .model-change p{margin:0}
.nmos .bar .model-change .btns{justify-content:flex-end;margin-top:8px}
.nmos .bar.modal-open{position:fixed;inset:0;bottom:0;z-index:60;background:rgba(8,10,14,0.72);backdrop-filter:blur(4px);display:flex;align-items:center;justify-content:center;padding:16px;border:0}
.nmos .bar.modal-open .model-change{flex:0 1 460px;width:100%;max-width:460px;background:var(--c-surface);border:1px solid var(--c-line-strong);border-radius:14px;padding:18px 20px;box-shadow:0 22px 60px rgba(0,0,0,0.65);gap:8px}
.nmos .bar.modal-open .model-change label.check{margin:0;padding:9px 11px;border-radius:9px;background:var(--c-sunken);border:1px solid var(--c-line);cursor:pointer}
.nmos .status-pill{cursor:pointer}
.nmos .status-pill:hover{border-color:var(--c-line-hover)}
.nmos .dirty-dot{display:inline-block;width:7px;height:7px;border-radius:50%;background:var(--c-warn);margin-left:auto;flex:none}
.nmos .other-chat-banner{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:12px 15px;border-radius:12px;border:1px solid ${alpha('cyan', 0.4)};background:linear-gradient(90deg,${alpha('cyan', 0.12)},var(--c-surface) 60%);margin-bottom:10px}
.nmos .worker-home{padding:14px 16px;border-radius:12px;background:var(--c-surface);border:1px solid var(--c-line-strong)}
.nmos .worker-home.trouble{border-color:${alpha('warn', 0.48)};background:linear-gradient(135deg,${alpha('warn', 0.08)},var(--c-surface) 58%)}
.nmos .worker-home-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.nmos .worker-home-title{display:inline-flex;align-items:center;gap:8px;font-weight:650;font-size:14.5px;color:var(--c-text-strong)}
.nmos .worker-home-lines{display:flex;flex-direction:column;gap:4px;font-size:13px}
.nmos .onboard-card{padding:16px 18px;border-radius:13px;background:var(--c-surface);border:1px solid ${alpha('accent', 0.36)}}
.nmos .onboard-step{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 12px;border-radius:10px;background:var(--c-sunken);border:1px solid var(--c-line);margin-top:8px}
.nmos .doc-search-bar{margin:0 0 12px}
.nmos .doc-search-bar input{width:100%}
.nmos .filter-chips{display:flex;flex-wrap:wrap;gap:6px;margin:0 0 10px}
.nmos .filter-chip{padding:4px 10px;border-radius:999px;font-size:12px;background:var(--c-sunken);border:1px solid var(--c-line);color:var(--c-text-soft)}
.nmos .filter-chip.on{background:${alpha('accent', 0.18)};border-color:${alpha('accent', 0.48)};color:var(--c-text-strong)}
.nmos .insp tr.call-fail td{background:${alpha('err', 0.06)}}
.nmos .g-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:8px}
.nmos .g-toolbar .g-search{flex:1 1 160px;min-width:140px;padding:6px 10px;font-size:13px}
.nmos .g-chips{display:flex;flex-wrap:wrap;gap:5px}
.nmos .g-chip{padding:4px 9px;border-radius:999px;font-size:12px;background:var(--c-sunken);border:1px solid var(--c-line);color:var(--c-text-soft)}
.nmos .g-chip.on{background:${alpha('accent', 0.18)};border-color:${alpha('accent', 0.48)};color:var(--c-text-strong)}
.nmos .g-stage{position:relative}
.nmos .g-zoom{position:absolute;right:10px;bottom:10px;display:flex;gap:4px}
.nmos svg.g-panel .g-node.dim{opacity:.18}
.nmos .g-drawer{margin-top:10px;padding:12px 14px;border-radius:11px;background:var(--c-raised);border:1px solid ${alpha('accent', 0.36)}}
.nmos .g-drawer-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.nmos .g-drawer-head b{color:var(--c-text-strong);font-size:14.5px}
.nmos .g-drawer-acts{display:flex;gap:6px;flex-wrap:wrap}
.nmos .g-drawer-list{display:flex;flex-direction:column;gap:4px}
.nmos .g-drawer-row{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:4px 6px;border-radius:6px;font-size:13px;color:var(--c-text-soft)}
.nmos .g-drawer-row.clickable{cursor:pointer}
.nmos .g-drawer-row.clickable:hover{background:var(--c-surface);color:var(--c-text-strong)}
.nmos .nmos-toast{position:sticky;bottom:16px;z-index:50;max-width:520px;margin:12px auto 0;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 14px;border-radius:11px;background:var(--c-raised-hover);border:1px solid ${alpha('accent', 0.52)};box-shadow:0 12px 32px rgba(0,0,0,0.5);color:var(--c-text-strong);font-size:13.5px}
.nmos .note-presets{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:0 0 8px}
.nmos .note-sec-row{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 6px}
.nmos .orph-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin:10px 0 8px;padding:8px 12px;border-radius:9px;background:var(--c-sunken);border:1px solid var(--c-line)}
.nmos .orph-all{display:inline-flex;align-items:center;gap:8px;margin:0;font-size:13.5px;font-weight:600;color:var(--c-text-strong);cursor:pointer}
.nmos .orph-all input[type=checkbox],.nmos .orph-row input[type=checkbox]{width:auto;flex:none;margin:2px 0 0;cursor:pointer}
.nmos .orph-list{display:flex;flex-direction:column;gap:6px;max-height:360px;overflow:auto;margin:0 0 10px}
.nmos .orph-row{display:flex;align-items:flex-start;gap:10px;padding:10px 12px;border-radius:10px;background:var(--c-sunken);border:1px solid var(--c-line);cursor:pointer;margin:0}
.nmos .orph-row:hover{border-color:var(--c-line-hover)}
.nmos .orph-row.has-carry{border-color:${alpha('warn', 0.42)};background:linear-gradient(90deg,${alpha('warn', 0.08)},var(--c-sunken) 55%)}
.nmos .orph-row-body{flex:1;min-width:0;display:flex;flex-direction:column;gap:3px}
.nmos .orph-title{font-size:14px;font-weight:600;color:var(--c-text-strong);word-break:break-word}
.nmos .orph-meta{font-size:12.5px;color:var(--c-text-muted)}
.nmos .orph-carry-warn{font-size:12.5px;color:var(--c-warn);line-height:1.45;margin-top:2px}
.nmos .orph-banner{padding:10px 12px;border-radius:9px;border:1px solid ${alpha('warn', 0.48)};background:${alpha('warn', 0.1)};color:var(--c-warn);font-size:13px;line-height:1.5;margin:0 0 10px}

@media (max-width: 860px){
  .nmos .notes-studio{grid-template-columns:1fr}
  .nmos .settings-shell{grid-template-columns:1fr}
  .nmos .settings-shell .groups{position:static;flex-direction:row;flex-wrap:wrap;gap:6px;padding:8px}
  .nmos .settings-shell .grp-label{width:100%;padding:4px 4px 2px}
  .nmos .settings-shell .groups button.group{padding:7px 10px;font-size:13px}
}
/* PHASE-69: Memory Explorer filter toolbar */
.nmos .exp-toolbar{padding:12px 14px;border-radius:12px;background:var(--c-surface);border:1px solid var(--c-line);display:flex;flex-direction:column;gap:10px}
.nmos .exp-toolbar .filter-chips{margin:0}
.nmos .exp-controls{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.nmos .exp-controls input[type=search]{flex:1 1 200px;min-width:140px;padding:7px 11px;font-size:13.5px}
.nmos .exp-controls select.exp-who{flex:0 1 170px;min-width:120px;width:auto;padding:7px 10px;font-size:13.5px}
.nmos .exp-add{margin-left:auto;white-space:nowrap}
.nmos .exp-empty{margin:10px 0;padding:22px 14px;text-align:center;color:var(--c-text-muted);font-size:14px;border:1px dashed var(--c-line-strong);border-radius:11px;background:var(--c-sunken)}
/* PHASE-77: Trace X-Ray, replay diff, Settings 2-tier fold, scope lock, engine badge, fact_add past-turn */
.nmos .xray-shell{display:flex;flex-direction:column;gap:12px}
.nmos .xray-recent-label{font-size:12.5px;font-weight:600;margin:4px 0 6px}
.nmos .xray-recent-list{display:flex;flex-direction:column;gap:5px;max-height:210px;overflow:auto;padding-right:2px}
.nmos .xray-row{width:100%;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;text-align:left;padding:8px 11px;border-radius:9px;background:var(--c-sunken);border:1px solid var(--c-line);color:var(--c-text)}
.nmos .xray-row:hover:not(:disabled){background:var(--c-raised);border-color:var(--c-line-hover)}
.nmos .xray-row.on{background:${alpha('accent', 0.16)};border-color:${alpha('accent', 0.52)};color:var(--c-text-strong)}
.nmos .xray-row-main{display:flex;align-items:center;gap:8px;min-width:0;flex:1 1 220px}
.nmos .xray-row-time{font-size:11.5px;color:var(--c-text-muted);white-space:nowrap;flex:none}
.nmos .xray-row-q{font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;min-width:0}
.nmos .xray-row-badges{display:flex;align-items:center;gap:5px;flex-wrap:wrap;flex:none}
.nmos .xray-badges{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:8px}
.nmos .xray-query{padding:8px 10px;border-radius:8px;background:var(--c-sunken);border:1px solid var(--c-line);font-size:13px;color:var(--c-text-soft);margin-bottom:10px;white-space:pre-wrap;word-break:break-word}
.nmos .xray-tok-bar{display:flex;flex-direction:column;gap:5px;margin-bottom:10px}
.nmos .xray-tok-meta{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;font-size:12.5px;color:var(--c-text-soft)}
.nmos .xray-bar-track{height:7px;border-radius:999px;background:var(--c-sunken);border:1px solid var(--c-line);overflow:hidden}
.nmos .xray-bar-fill{height:100%;background:var(--c-accent);border-radius:999px;transition:width .2s ease}
.nmos .xray-bar-fill.high{background:var(--c-warn)}
.nmos .xray-lat-pills{display:flex;gap:6px;flex-wrap:wrap}
.nmos .xray-sec-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:10px}
.nmos .xray-sec-head .filter-chips{margin:0}
.nmos .xray-ledger-list{display:flex;flex-direction:column;gap:6px;max-height:420px;overflow:auto}
.nmos .xray-line{padding:8px 11px;border-radius:9px;background:var(--c-sunken);border:1px solid var(--c-line);border-left:3px solid var(--c-line-strong)}
.nmos .xray-line.placed{border-left-color:var(--c-ok)}
.nmos .xray-line.excluded{border-left-color:var(--c-warn);opacity:.9}
.nmos .xray-line-meta{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px}
.nmos .xray-tok{font-family:ui-monospace,monospace;font-size:11.5px;color:var(--c-text-muted)}
.nmos .xray-line-text{font-size:13px;line-height:1.5;color:var(--c-text-soft);word-break:break-word}
.nmos .xray-replay-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:8px}
.nmos .xray-replay-bar select{width:auto;min-width:120px;padding:6px 10px;font-size:13px}
.nmos .xray-replay-bar input.xray-replay-budget{width:130px;padding:6px 10px;font-size:13px}
.nmos .xray-diff-head{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:10px 0 8px}
.nmos .xray-diff-summary{font-size:13px;font-weight:600;color:var(--c-text-strong)}
.nmos .xray-diff-list{display:flex;flex-direction:column;gap:5px;max-height:320px;overflow:auto}
.nmos .xray-diff-row{display:flex;align-items:flex-start;gap:7px;padding:7px 10px;border-radius:8px;font-size:13px;line-height:1.45}
.nmos .xray-diff-sign{font-family:ui-monospace,monospace;font-weight:700;flex:none;width:14px;text-align:center}
.nmos .diff-add{background:${alpha('ok', 0.1)};border:1px solid ${alpha('ok', 0.36)};color:var(--c-text)}
.nmos .diff-add .xray-diff-sign{color:var(--c-ok)}
.nmos .diff-del{background:${alpha('err', 0.1)};border:1px solid ${alpha('err', 0.36)};color:var(--c-text)}
.nmos .diff-del .xray-diff-sign{color:var(--c-err)}
.nmos details.adv-fold{margin-top:12px;border:1px solid var(--c-line);border-radius:10px;background:var(--c-sunken);padding:2px 12px}
.nmos details.adv-fold>summary{cursor:pointer;padding:9px 2px;font-size:13.5px;font-weight:600;color:var(--c-text-soft);list-style:none;display:flex;align-items:center;gap:6px}
.nmos details.adv-fold>summary::-webkit-details-marker{display:none}
.nmos details.adv-fold>summary::before{content:"▸";color:var(--c-text-muted);font-size:12px}
.nmos details.adv-fold[open]>summary::before{content:"▾"}
.nmos details.adv-fold>summary:hover{color:var(--c-text-strong)}
.nmos .adv-fold-body{padding:4px 0 12px;border-top:1px solid var(--c-line)}
.nmos .scope-lock{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;padding:11px 14px;border-radius:11px;margin-bottom:12px}
.nmos .scope-lock.locked{border:1px solid ${alpha('warn', 0.45)};background:linear-gradient(90deg,${alpha('warn', 0.12)},var(--c-surface) 60%)}
.nmos .scope-lock.unlocked{border:1px solid ${alpha('ok', 0.38)};background:${alpha('ok', 0.08)}}
.nmos .scope-lock-body{flex:1;min-width:180px}
.nmos .scope-lock-title{display:inline-flex;align-items:center;gap:6px;font-size:13.5px;color:var(--c-warn)}
.nmos .chat-cards-wrap.scope-locked{opacity:.58;filter:saturate(.75);transition:opacity .15s ease}
.nmos .engine-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.nmos .engine-badge{display:inline-flex;align-items:center;gap:5px;padding:3px 10px;border-radius:999px;font-family:ui-monospace,monospace;font-size:12px;font-weight:600;background:${alpha('accent', 0.14)};border:1px solid ${alpha('accent', 0.38)};color:var(--c-text-strong)}
.nmos .fact-turn-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin:8px 0}
.nmos .fact-turn-row .fact-turn-input{width:110px;padding:5px 9px;font-size:13.5px}
.nmos .fact-turn-row .msg{margin-top:0;font-size:12.5px}
.nmos .v-trunc{margin-left:6px;font-family:ui-monospace,monospace;font-size:11.5px;vertical-align:middle}
@media (min-width: 721px){
  .nmos.shell-on .exp-toolbar{position:sticky;top:54px;z-index:16;background:${alpha('surface', 0.95)};backdrop-filter:blur(12px);box-shadow:0 6px 18px rgba(0,0,0,0.28)}
  .nmos.shell-on .insp .toc.insp-tabs{position:sticky;top:54px;z-index:15;background:${alpha('surface', 0.95)};backdrop-filter:blur(12px);box-shadow:0 6px 18px rgba(0,0,0,0.28)}
}
@media (max-width: 720px){
  .nmos .exp-add{margin-left:0;flex:1 1 auto}
  .nmos.shell-on .exp-toolbar,.nmos.shell-on .insp .toc.insp-tabs{position:static;box-shadow:none}
  .nmos.shell-on .wrap{padding:12px 12px 84px}
  .nmos .nmos-topbar-in{padding:8px 12px;gap:8px}
  .nmos .nmos-nav{display:none}
  .nmos .status-pill .st-txt{display:none}
  .nmos .chat-picker{flex:1;min-width:0}
  .nmos .nmos-bottomnav{position:fixed;left:0;right:0;bottom:0;z-index:35;display:grid;grid-template-columns:repeat(4,1fr);background:${alpha('surface', 0.96)};backdrop-filter:blur(16px);border-top:1px solid var(--c-line-strong);padding:6px 6px max(8px,env(safe-area-inset-bottom))}
  .nmos .nmos-bottomnav button{flex-direction:column;gap:3px;padding:6px 4px;border:0;background:transparent;color:var(--c-text-muted);font-size:11px;font-weight:550;border-radius:8px;position:relative}
  .nmos .nmos-bottomnav button.on{color:var(--c-accent-hover);background:${alpha('accent', 0.12)}}
  .nmos .nmos-bottomnav .nav-badge{position:absolute;top:2px;right:calc(50% - 22px);min-width:16px;height:16px;font-size:10px}
  .nmos.shell-on .bar{bottom:calc(68px + env(safe-area-inset-bottom));padding:10px 12px}
  .nmos .nmos-top-btn{right:14px;bottom:calc(70px + env(safe-area-inset-bottom));padding:7px 11px}
  .nmos.shell-on.has-bar .nmos-top-btn{bottom:calc(126px + env(safe-area-inset-bottom))}
  .nmos.shell-on .nmos-toast{bottom:calc(74px + env(safe-area-inset-bottom))}
}
`;
