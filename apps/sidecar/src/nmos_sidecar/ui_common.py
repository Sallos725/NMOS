"""Shared pure UI/i18n/formatting/badge/repair helpers (Phase 74 W2-5).

Self-contained leaf for `inspector.py`, `views.py`, `memorymap.py`, `notes.py`, and
`divergence.py` — breaks the `inspector <-> memorymap` circular dependency and eliminates
deferred function-local imports in `views.py` and `inspector.py` with zero behavior change.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from html import escape
import re
from typing import Any
from urllib.parse import quote

from .entities import USER_NAMES, norm
from .facts import STANDING
from .predicates import CONDITIONED_PREDICATES, address_label, guise
from .repairs import READ_REGISTRY, offered

T: dict[str, tuple[str, str]] = {  # key: (ko, en)
    "told": ("누가 누구에게 들었나", "Who told whom"),
    "toc.told": ("누가 누구에게 들었나", "Who told whom"),
    "told_about": ("{who}에 대해", "about {who}"),
    "title": ("NMOS 인스펙터", "NMOS inspector"),
    "new_views": ("새 화면으로 보기 (채팅 목록 · 허브 · 기억)", "Open the new screens (chats · hub · memory)"),
    "intro": ("원장(source ledger) 읽기 전용 화면입니다. 백그라운드 작업:", "Read-only view of the source ledger. Background jobs:"),
    "empty": ("없음", "empty"),
    "none": ("없음", "none"),
    "extractor": ("사실 추출 세대", "Extractor generation"),
    "projection": ("임베딩 공간", "Embedding projection"),
    "partial": ("일부", "partial"),
    "h.conversation": ("대화", "Conversation"),
    "h.messages": ("메시지", "Messages"),
    "h.facts_cov": ("사실 커버리지", "Facts coverage"),
    "h.vector_cov": ("벡터 커버리지", "Vector coverage"),
    "h.commits": ("커밋", "Commits"),
    "h.branched": ("분기 원본", "Branched from"),
    "h.last_retrieval": ("마지막 검색", "Last retrieval"),
    "no_conversations": ("아직 동기화된 대화가 없습니다. PocketRisu에서 메시지를 보내 보세요.",
                         "No conversation synced yet. Send a message in PocketRisu."),
    "back": ("← 대화 목록", "← conversations"),
    "conversation": ("대화", "conversation"),
    "head": ("헤드", "head"),
    "branched_from": ("분기 원본", "branched from"),
    "at": ("메시지", "at"),
    "state": ("현재 상태", "Current state"),
    "h.key": ("키", "Key"), "h.value": ("값", "Value"), "h.as_of": ("기준 턴", "As of turn"), "h.rule": ("규칙", "Rule"),
    "no_state": ("상태창 규칙으로 읽은 값이 없습니다.", "No parser state."),
    "no_state_hint": ("예: 봇 응답이 아래처럼 쓰여 있으면 규칙이 값을 읽습니다 (규칙 예시는 config/parsers.example.json 참고).",
                      "Example: rules read values when the bot's reply looks like this (see config/parsers.example.json for matching rules)."),
    "coverage": ("의미 처리 현황", "Semantic coverage"),
    "no_generation": ("활성화된 사실 추출·임베딩이 없습니다.", "No extractor or embedding generation is active."),
    "h.projection": ("종류", "Projection"), "h.generation": ("세대", "Generation"),
    "h.coverage": ("커버리지", "Coverage"), "h.detail": ("상세", "Detail"),
    "facts_row": ("사실 (추출)", "Facts (extraction)"), "vectors_row": ("벡터 (임베딩)", "Vectors (embedding)"),
    "pending": ("대기", "pending"), "failed": ("실패", "failed"), "not_queued": ("대기열 밖", "not queued"),
    "older_only": ("이전 세대에서 읽음", "served by an older generation"),
    "older_gen": ("이전 세대", "older generation"), "truncated": ("대상 잘림", "target truncated"),
    "partially_embedded": ("일부만 임베딩", "partially embedded"),
    # Why coverage is short (owner, 2026-10-14): each reason says what, if anything, the reader can do.
    "cov.failed": ("실패 {n}", "{n} failed"), "cov.pending": ("처리 중 {n}", "{n} in progress"),
    "cov.not_queued": ("대기열 밖 {n}", "{n} not queued"),
    "cov.long": ("긴 메시지 {n}: 앞부분만", "{n} long: start only"),
    "cov.long_title": ("긴 메시지는 앞부분까지만 임베딩합니다(설계상 상한, K13). 기다리거나 다시 시도해도 바뀌지 않습니다.",
                       "A long message is embedded up to a cap (by design, K13); waiting or retrying changes nothing."),
    "start_only": ("앞부분만", "start only"),
    "start_only_title": ("메시지가 길어서 앞부분까지만 처리했습니다(설계상 상한). 다시 시도해도 바뀌지 않습니다.",
                         "The message is long, so only its start was processed (by design); a retry changes nothing."),
    "cov.failed_note": ("실패한 작업 {n}개. 마지막 오류:", "{n} failed jobs. Last errors:"),
    "cov.cap": ("메시지당 {n}자까지 읽음", "reads {n} characters per message"),
    "cov.cut_note": ("예전 상한에서 뒷부분이 잘린 채 읽힌 턴 {n}개. 패널의 [잘린 턴 다시 읽기]로 지금 상한({cap}자)까지 다시 읽을 수"
                     " 있습니다. 턴마다 추출 모델을 한 번씩 부르며, 입력은 대략 {low}~{high} 토큰입니다(추정).",
                     "{n} turns were read only in part at an earlier cap. The panel's [Read the cut turns again] reads them"
                     " up to the cap now ({cap} characters): one extraction call per turn, about {low}–{high} input tokens"
                     " (an estimate)."),
    "cov.cut_summaries": ("장면 요약 {n}개도 같이 다시 쓸 수 있습니다(입력 대략 {low}~{high} 토큰).",
                          "{n} scene summaries can be written again with them (about {low}–{high} input tokens)."),
    "cov.failed_hint": ("패널의 [실패한 작업 다시 시도]로 실패한 것만 다시 돌릴 수 있습니다. 같은 오류가 반복되면 설정 탭에서"
                        " 모델 주소와 키를 확인하세요.",
                        "The panel's [Retry failed] runs only the failed ones again. If the same error comes back, check"
                        " the model address and key in Settings."),
    "cov.not_queued_hint": ("대기열 밖: 처음 동기화할 때 최근 턴만 처리해서 남은 과거이거나, 모델을 바꾸기 전 세대가 읽어 둔"
                            " 턴입니다(그 턴은 이전 결과로 계속 쓰입니다). 패널의 [과거 전체 추출]로 지금 모델로 채울 수"
                            " 있습니다(모델 호출 비용이 듭니다).",
                            "Not queued: the past left out when the chat was first synced (recent turns only), or turns an"
                            " earlier generation read (still used as they are). The panel's [Extract all history] fills them"
                            " in with the current model (model calls cost money)."),
    "facts": ("현재 사실", "Current facts"),
    "negated": ("부정", "negated"), "legacy": ("이전 형식", "legacy"), "disputed": ("충돌", "disputed"),
    "conflicts": ("충돌 (이야기끼리, 원전과, 고정한 사실과)", "Conflicts (within the story, with canon, with a lock)"),
    "h.fact": ("현재 사실", "Current fact"), "h.against": ("맞지 않는 단언", "Contradicted by"),
    "threads": ("스레드 (약속·목표·질문·위협·빚)", "Threads (promises, goals, questions, threats, debts)"),
    "h.to": ("상대", "To"), "h.promise": ("내용", "What"), "h.kind": ("종류", "Kind"),
    "h.status": ("상태", "Status"), "h.closed": ("닫은 단언", "Closed by"), "h.restated": ("다시 말한 턴", "Restated in turn"),
    "unmatched": ("어느 스레드에도 맞지 않은 종료", "Ends matching no open thread"),
    "salience": ("중요도", "salience"),
    "items": ("아이템 이력", "Item timelines"), "h.item": ("아이템", "Item"), "h.timeline": ("이력 (오래된 순)", "Timeline (oldest first)"),
    "w.possesses": ("{s} 보유", "held by {s}"), "w.located_in": ("{o}에 있음", "at {o}"),
    "w.destroyed": ("소멸: {v}", "destroyed: {v}"), "w.not": ("아님", "not"),
    "o.current": ("현재", "current"), "o.superseded": ("대체됨", "superseded"), "o.ended": ("끝남", "ended"),
    "o.conflicting": ("충돌", "conflicting"),
    "claims": ("인물의 주장", "Claims by characters"), "h.by": ("말한 인물", "Said by"),
    "because": ("원인", "because"), "cause_event": ("그 사건", "that event"),
    "pairs": ("관계 (인물 쌍마다)", "Relationships"), "toc.pairs": ("관계", "Relationships"),
    "h.pair": ("두 인물", "Pair"), "h.relationship": ("관계", "Relationship"),
    "h.role": ("역할", "Role"), "h.feelings": ("감정", "Feelings"),
    "h.speech": ("말투·호칭", "Speech"), "before": ("이전", "before"), "first": ("처음", "first"),
    # how a feeling feels (PHASE-58 S4)
    "fe.faint": ("옅음", "faint"), "fe.clear": ("뚜렷함", "clear"), "fe.strong": ("강함", "strong"),
    "fe.positive": ("긍정적", "positive"), "fe.negative": ("부정적", "negative"), "fe.under": ("밑에", "under"),
    "fe.pos": ("긍정적인 감정", "a positive feeling"), "fe.neg": ("부정적인 감정", "a negative feeling"),
    "fe.mix": ("긍정과 부정이 섞인 감정", "positive and negative mixed"),
    "summaries": ("요약 (장면·지금까지의 이야기)", "Summaries (scenes, story so far)"), "sm.older": ("이전 모델이 쓴 요약", "written by an earlier model"), "toc.summaries": ("요약", "Summaries"),
    "story": ("지금까지의 이야기", "Story so far"), "h.turns": ("턴", "Turns"), "h.summary": ("요약", "Summary"),
    "sm.current": ("있음", "current"), "sm.waiting": ("대기", "waiting"), "sm.held": ("보류: 비밀을 담음", "held back: repeats a secret"),
    "sm.unlisted": ("보류: 뒤에 드러난 비밀, 다시 작성", "held back: a secret stated after it, written again"),
    "sm.near": ("{names} 앞에서는 쓰지 않음", "not used while {names} is in the scene"),
    "sm.queued": ("작성 대기", "queued"), "sm.running": ("작성 중", "writing"), "sm.dead": ("실패", "failed"),
    "sm.changed": ("장면이 바뀜: 다시 작성", "scene changed: written again"),
    "sm.secret": ("비밀", "secret"), "sm.generation": ("요약 세대", "Summary generation"),
    "sm.off": ("장면 요약이 꺼져 있습니다. 저장된 요약만 보여 주며, 어떤 패킷도 쓰지 않습니다.",
               "Scene summaries are off: the stored ones are shown, and no packet uses them."),
    "sm.narrator": ("화자 모드: 이 채팅의 패킷에는 <Story>가 들어가지 않습니다.", "Narrator mode: this chat's packets have no <Story>."),
    "sm.story_wait": ("모든 장면에 요약이 생기면 작성합니다 ({n}/{m}).", "Written once every scene has a summary ({n} of {m})."),
    "sm.behind": ("최신 장면은 아직 반영 안 됨", "the newest scenes are not in it yet"),
    "sm.story_covers": ("장면 {n}/{m}개", "scenes 1–{n} of {m}"), "sm.none": ("아직 요약할 장면이 없습니다 ({w}턴마다 한 장면, 뒤로 {l}턴이 더 지나면 요약).",
                                                      "No scene to summarize yet (one scene per {w} turns, summarized {l} turns later)."),
    "sm.arcs": ("아크 요약 ({n}개)", "Arc summaries ({n})"),
    "sm.next": ("다음 장면 요약 (t{a}–{b}): t{at} 응답 후 자동 작성 ({n}턴 남음).",
                "Next scene summary (t{a}–{b}): written after t{at} ({n} turns left)."),
    "sm.next_one": ("다음 장면 요약 (t{a}–{b}): t{at} 응답 후 자동 작성 (1턴 남음).",
                    "Next scene summary (t{a}–{b}): written after t{at} (1 turn left)."),
    "other": ("실제가 아닌 단언 (가정·꿈·미상)", "Not actual (hypothetical, dreamed, unknown)"),
    "h.modality": ("양태", "Modality"),
    "entities": ("엔티티", "Entities"), "h.type": ("종류", "Type"), "h.names": ("이름", "Names"),
    "h.mentions": ("언급", "Mentions"), "h.alias_turns": ("별칭이 나온 턴", "Alias stated in turn"),
    "h.owner_links": ("소유자가 합친 이름", "Joined by the owner"),
    "ambiguous": ("모호한 이름 (연결 안 함)", "Ambiguous names (not linked)"), "h.candidates": ("후보", "Candidates"),
    "h.subject": ("주어", "Subject"), "h.predicate": ("술어", "Predicate"), "h.object": ("대상 / 값", "Object / value"),
    "h.knowledge": ("아는 범위", "Knowledge"), "h.turn": ("턴", "Turn"), "h.versions": ("버전", "Versions"),
    "h.with": ("함께한 인물", "With"),
    "h.position": ("#", "#"),
    "known_by": ("아는 인물", "known by"), "hidden_from": ("모르는 인물", "hidden from"),
    "k.public": ("공개", "public"), "k.limited": ("일부만 앎", "limited"), "k.unknown": ("미상", "unknown"),
    "retrievals": ("최근 검색", "Recent retrievals"),
    "h.when": ("시각", "When"), "h.query": ("질의", "Query"), "h.fresh": ("최신 여부", "Fresh"),
    "h.cand": ("후보", "Cand."), "h.sel": ("선택", "Sel."), "h.in_ctx": ("이미 문맥", "In-ctx"),
    "h.tokens": ("토큰", "Tokens"), "h.facts_kept": ("사실 (넣음/후보)", "Facts (kept/offered)"),
    "h.reason": ("사유", "Reason"), "h.changes": ("변경", "Changes"), "h.kinds": ("종류", "Kinds"),
    "members": ("현재 메시지 (최신순)", "Head membership (newest first)"),
    "h.role": ("역할", "Role"), "h.lifecycle": ("상태", "Lifecycle"), "h.disabled": ("비활성", "Disabled"),
    "h.processed": ("처리", "Processed"), "h.text": ("내용", "Text"),
    "not_normalized": ("정규화 안 됨", "not normalized"),
    "raw": ("원문", "raw"), "clean": ("정리", "clean"), "emb": ("임베딩", "emb"), "ext": ("추출", "ext"),
    "full": ("전체", "full"),
    "job.queued": ("대기", "queued"), "job.running": ("실행 중", "running"), "job.done": ("완료", "done"),
    "job.dead": ("실패", "dead"), "job.obsolete": ("폐기", "obsolete"),
    # the first page's status (PHASE-23 Q8): what the tray's and the menu bar's "dashboard" opens
    "version": ("버전", "Version"),
    "refresh": ("새로고침", "Refresh"),
    "errors": ("최근 오류", "Recent errors"),
    "errors.none": ("실패했거나 다시 시도 중인 백그라운드 작업이 없습니다.", "No background job has failed or is retrying."),
    "h.job": ("작업", "Job"), "h.status": ("상태", "Status"), "h.attempts": ("시도", "Attempts"),
    "h.when": ("시각", "When"), "h.error": ("오류", "Error"),
    # the log of model calls (PHASE-61 S6, ADR 0089)
    "calls.title": ("모델 호출", "Model calls"),
    "calls.link": ("모델 호출 기록 (최근 200건)", "Model calls (the last 200)"),
    "calls.intro": ("워커와 사이드카가 요청 경로 밖에서 모델을 부른 기록입니다. 프롬프트와 답, 키는 남기지 않습니다.",
                    "Calls the worker and the sidecar made to a model outside the request path. No prompt, reply or "
                    "key is kept."),
    "calls.summary": ("최근 {m}분: {total}건, 성공 {ok}, 실패 {failed}", "Last {m} minutes: {total} calls, {ok} succeeded,"
                      " {failed} failed"),
    "calls.median": ("중앙값 {ms} ms", "median {ms} ms"),
    "calls.last_ok": ("마지막 성공 {when}", "last success {when}"),
    "calls.last_failed": ("마지막 실패 {when}", "last failure {when}"),
    "calls.none": ("기록된 모델 호출이 없습니다.", "No model call is logged."),
    "calls.http_other": ("다른 HTTP 오류", "other HTTP errors"),
    "h.ms": ("시간 (ms)", "Time (ms)"), "h.tokens_io": ("토큰 입력/출력", "Tokens in/out"), "h.model": ("모델", "Model"),
    "call.extract": ("추출", "extraction"), "call.reveal": ("공개 확인", "reveal check"),
    "call.summarize": ("요약", "summary"), "call.canon": ("설정 사실", "canon facts"),
    "call.embed": ("임베딩", "embedding"), "call.note": ("작가 노트", "author's note"),
    "call.test": ("설정 테스트", "settings test"),
    "outcome.ok": ("성공", "ok"), "outcome.http": ("HTTP 오류", "HTTP error"), "outcome.timeout": ("시간 초과", "timeout"),
    "outcome.transport": ("연결 실패", "transport failure"), "outcome.bad_reply": ("읽을 수 없는 답", "unreadable reply"),
    "ids": ("식별자", "Identifiers"),
    # contents: short names of the detail sections
    "toc.state": ("상태", "State"), "toc.coverage": ("처리 현황", "Coverage"), "toc.conflicts": ("충돌", "Conflicts"),
    "toc.threads": ("스레드", "Threads"), "toc.unmatched": ("맞지 않은 종료", "Unmatched"),
    "toc.facts": ("사실", "Facts"), "toc.items": ("아이템", "Items"), "toc.entities": ("엔티티", "Entities"),
    "toc.ambiguous": ("모호한 이름", "Ambiguous"), "toc.claims": ("주장", "Claims"), "toc.other": ("실제 아님", "Not actual"),
    "toc.retrievals": ("검색", "Retrievals"), "toc.commits": ("커밋", "Commits"), "toc.members": ("메시지", "Messages"),
    "toc.profile": ("프로필", "Profile"), "toc.held": ("소지품", "Belongings"), "toc.about": ("사실", "Facts"),
    "toc.takes_part": ("참여", "Takes part in"), "toc.packet": ("패킷", "Packet"),
    # Phase 9 (ADR 0027): the packet ledger of the latest request
    "packet": ("마지막 패킷: 들어간 줄과 빠진 이유", "Last packet: what went in, and why the rest did not"),
    "packet_intro": ("{when} 요청 · 정책 {policy} · {tokens}/{budget} 토큰 · 다음 응답: {reply}",
                     "Request at {when} · policy {policy} · {tokens}/{budget} tokens · next reply: {reply}"),
    "packet_echo": ("응답 반영 = 이 줄의 내용이 다음 응답에 다시 나온 정도(표면 비교, 사용 여부의 근사).",
                    "Echo = how much of the line's content reappears in the next reply (a surface measure of use)."),
    "h.kind": ("종류", "Kind"), "h.outcome": ("결과", "Outcome"), "h.echo": ("응답 반영", "Echo"),
    "h.placed": ("배치", "Placed"),
    "lk.source_time": ("원문 시점", "source clock"),
    "lk.state": ("상태", "state"), "lk.state_history": ("상태 변화", "state history"), "lk.thread": ("약속", "thread"), "lk.fact": ("사실", "fact"),
    "lk.claim": ("주장", "claim"), "lk.excerpt": ("원문", "excerpt"), "lk.quote": ("인용", "quote"),
    # what a line is for, and repetition (PHASE-34 Q1, Q7)
    "lb.required": ("필수", "required"), "lb.supportive": ("보조", "supportive"), "lb.risky": ("위험", "risky"),
    "lb.hidden": ("숨김", "hidden"),
    "rest_counts": ("이 요청에서 쉬느라 빠진 보조 줄 {n}개 · 문턱 아래라 빠진 원문 {m}개 (같은 줄이 {k}번 연속 들어갔는데 "
                    "답변이 쓰지 않으면 다음 2번 쉽니다).",
                    "This request left out {n} resting supportive lines and {m} excerpts under the threshold (a line "
                    "placed {k} times in a row that no reply used rests for the next two requests)."),
    "overuse": ("반복 (최근 요청 {n}개)", "Repetition (latest {n} requests)"), "toc.overuse": ("반복", "Repetition"),
    "ov.what": ("무엇", "What"), "ov.value": ("값", "Value"),
    "ov.repeat": ("직전 요청에도 들어간 줄의 비율", "Lines also placed in the request before"),
    "ov.stale": ("최근 3번 내리 들어간 줄이 차지한 토큰의 비율", "Tokens on lines placed in each of the three before"),
    "ov.sup_repeat": ("보조 줄 가운데 직전 요청에도 들어간 비율", "Supportive lines also placed in the request before"),
    "ov.sup_stale": ("보조 줄 토큰 가운데 최근 3번 내리 들어간 비율", "Supportive tokens on lines placed in each of the three before"),
    "ov.note": ("필수 줄(상태, 장면 인물, 질문이 가리킨 것, 지금까지의 이야기 등)은 매번 들어가는 게 정상입니다. 반복이 "
                "문제인 것은 보조 줄입니다.",
                "Required lines (state, the cast, what the question names, the story so far) belong in every packet; "
                "repetition matters for supportive lines."),
    # the source-turn page (PHASE-33 Q7)
    "turn.title": ("턴 {n}", "Turn {n}"), "turn.prev": ("← 턴 {n}", "← Turn {n}"), "turn.next": ("턴 {n} →", "Turn {n} →"),
    "turn.none": ("이 턴은 지금 헤드에 없습니다.", "This turn is not on the head."),
    "toc.source": ("원문", "Source"), "toc.made": ("이 턴의 사실", "Facts from this turn"),
    "toc.used": ("이 턴을 쓴 패킷 줄", "Packet lines that used it"),
    "turn.source_note": ("NMOS가 읽은 글(정규화한 본문)입니다. 굵은 글씨는 아래 사실의 근거로 확인된 구절입니다.",
                         "The text NMOS read (normalized). Bold: the words a fact below was checked against."),
    "turn.no_facts": ("이 세대가 이 턴에서 만든 사실이 없습니다.", "This generation made no facts from this turn."),
    "turn.generations": ("세대별 추출: {gens}", "Extractions by generation: {gens}"),
    "turn.stale": ("편집 전 내용", "before an edit"),
    "turn.no_uses": ("최근 {n}개 요청 가운데 이 턴을 쓴 줄이 없습니다.", "No line from this turn in the latest {n} requests."),
    "turn.uses_note": ("최근 {n}개 요청 기준, 새것부터.", "The latest {n} requests, newest first."),
    "h.evidence": ("근거", "Evidence"), "h.assertion": ("사실", "Fact"),
    "lk.summary": ("요약", "summary"), "lk.cast": ("인물 상태", "cast"),
    "pk.placed": ("들어감", "placed"), "pk.budget": ("예산 부족", "no budget"), "pk.state_cap": ("상태 상한", "state cap"),
    "pk.repeats": ("사실과 중복", "repeats a fact"), "pk.restates": ("앞 줄과 같은 내용", "says an earlier line again"),
    "pk.mode_withheld": ("기억 모드로 제외", "withheld by memory mode"),
    "pk.secret_gate": ("비밀 보호로 제외", "withheld by secret gate"),
    "fits_at": ("예산 {n}이면 모두", "all at {n}"),
    "pk.short": ("한 문장으로 줄임", "shortened to one sentence"), "pk.cut": ("잘라서 넣음", "cut to fit"),
    "rp.ok": ("있음", "present"), "rp.pending": ("아직 없음", "not yet"), "rp.changed": ("이후 앞부분이 바뀜", "story changed since"),
    "rp.not_a_reply": ("응답 아님", "not a reply"), "rp.not_recorded": ("원장 이전 기록", "recorded before the ledger"),
    "leak": ("숨긴 사실이 응답에 나옴", "a hidden fact reappears"),
    "toc.knows": ("아는 것", "Knows"), "toc.hidden": ("모르는 것", "Does not know"),
    # character view
    "who": ("캐릭터", "Character"), "who.all": ("전체", "All"),
    "who.gone": ("이 인물을 찾을 수 없습니다. 기억을 다시 만들었거나 이름이 다른 인물과 합쳐졌을 수 있습니다.",
                 "This character cannot be found. Memory may have been rebuilt, or the name merged with another."),
    "who.empty": ("이 인물에 대해 추출된 내용이 아직 없습니다.", "Nothing has been extracted about this character yet."),
    "now": ("지금 상태 (<Cast>)", "Current state (<Cast>)"), "toc.now": ("지금 상태", "Current state"),
    # PHASE-32: memory on a time axis
    "timeline": ("시간축", "Over time"), "toc.timeline": ("시간축", "Over time"),
    "people": ("등장인물 (시간축)", "Characters over time"), "toc.people": ("등장인물", "Characters"),
    # PHASE-39 Q3a: a status window's values over time
    "status": ("상태창 변화", "Status window over time"), "toc.status": ("상태창 변화", "Status over time"),
    "tl.status": ("상태창", "Status window"), "tl.steady_status": ("바뀐 적 없는 항목 {n}개", "Unchanged fields ({n})"),
    "tl.turn": ("그 턴 보기", "Open that turn"),
    "tl.status_cut": ("항목마다 최근 {n}개 값까지만 그렸어요.", "Each field draws its last {n} values."),
    "tl.all": ("전체", "Whole chat"), "tl.recent": ("최근 {n}턴", "Last {n} turns"),
    "tl.now": ("현재", "now"), "tl.now_at": ("현재 t{n}", "now t{n}"),
    "tl.state": ("사실", "Facts"), "tl.relations": ("이 인물에게서 나가는 관계", "Relationships from them"),
    "tl.threads": ("스레드", "Threads"), "tl.events": ("사건", "Events"), "tl.n_events": ("{n}건", "{n}"),
    "tl.threads_n": ("스레드 · 열린 {o} · 닫힌 {c}", "Threads · {o} open · {c} closed"),
    "tl.close": ("닫기", "Close"),
    "tl.more": ("+{n}개는 아래 표에 있어요", "+{n} more in the tables below"),
    "tl.row": ("아래 표에서 보기", "Show in the table below"),
    "tl.canon": ("설정(canon)에서 시작한 값이에요. 이야기가 바꾸면 그쪽이 이겨요.",
                 "Starts from the setting (canon); the story wins when it says otherwise."),
    "tl.owner": ("오너가 고친 값이에요.", "The owner's version."),
    "tl.hint": ("막대나 눈금을 누르면 여기에 자세히 나와요.", "Select a bar or a mark to see it here."),
    "tl.hint_tap": ("막대나 눈금을 누르면 바로 아래에 자세히 나와요.", "Tap a bar or a mark to see it right below."),
    "tl.empty": ("이 기간에 그릴 기억이 없어요.", "Nothing to draw in this window."),
    "tl.cast_note": ("눈금은 그 인물의 기억이 바뀐 턴이에요. 이름을 누르면 그 인물의 시간축으로 가요.",
                     "A tick is a turn where that character's memory changed. A name opens their timeline."),
    "tl.others": ("다른 인물 {n}명", "{n} more characters"), "tl.me": ("나", "you"),
    "tl.steady": ("변하지 않은 사실 {n}개", "Unchanged facts ({n})"),
    "tl.steady_canon": ("설정(로어북)에서 온 사실 {n}개", "From the setting (lorebook, card): {n}"),
    "setting_fold": ("설정(로어북·카드)에서만 온 것 {n}개", "Only from the setting (lorebook, card): {n}"),
    "tl.steady_canon_rel": ("설정(로어북)에서 온 관계 {n}개", "Relationships from the setting: {n}"),
    "tl.steady_rel": ("변하지 않은 관계 {n}개", "Unchanged relationships ({n})"), "tl.no_cast": ("아직 인물이 없어요.", "No characters yet."),
    "cs.located_in": ("있는 곳", "Place"), "cs.has_status": ("상태", "Condition"),
    "cs.feels_toward": ("페르소나에 대한 감정", "Feeling toward the persona"), "cs.possesses": ("지닌 것", "Carries"),
    "cs.goal": ("열린 목표", "Open goal"), "h.aspect": ("항목", "Aspect"),
    "cs.note": ("이 인물이 장면에 있을 때 패킷의 <Cast>가 말하는 내용입니다. 목표는 메시지가 이 인물을 부를 때만 {n}개까지 "
                "들어가고, 장면의 일부만 아는 줄은 <Private>에 남습니다.",
                "What the packet's <Cast> says of this character when they are in the scene. Open goals go in, up to {n}, "
                "only when the message names them, and a line only some of the scene know stays in <Private>."),
    "cs.empty": ("<Cast>에 넣을 현재 상태가 없습니다.", "No current state for <Cast>."),
    "profile": ("프로필", "Profile"), "held": ("지금 가진 것", "Holding now"),
    "about": ("이 인물에 대한 사실", "Facts about this character"),
    "takes_part": ("참여한 일 (주어나 대상이 아닌 사실)", "Takes part in (facts where they are neither subject nor object)"),
    "knows": ("아는 것", "What this character knows"), "hidden": ("모르는 것", "Kept from this character"),
    "knows_note": ("아는 범위는 추출 모델이 붙인 표시라 틀릴 수 있습니다.",
                   "Knowledge scopes are labels from the extraction model and may be wrong."),
    "who_claims": ("주장 (이 인물이 했거나 이 인물에 대한)", "Claims (by or about this character)"),
    "who_other": ("실제가 아닌 단언", "Not actual"),
    # the plugin build (ADR 0037)
    "plugin.none": ("플러그인: 이 사이드카가 시작된 뒤 아직 동기화한 플러그인이 없습니다. 다음 생성 뒤에 확인됩니다 (맞는 빌드 {want}). "
                    "생성했는데도 이대로라면 PocketRisu가 \"내용 교체\" 권한 거절을 기억하고 있을 수 있습니다: 설정 → 플러그인 → "
                    "NMOS 줄 메뉴 → 권한 응답 초기화, 새로 고침 후 예.",
                    "Plugin: none has synced since this sidecar started; the next generation shows it (matching build {want}). "
                    "If you have generated and it still says so, PocketRisu may remember a denied \"replace content\" "
                    "permission: Settings → Plugin → the NMOS row menu → reset permission responses, reload, and answer Yes."),
    "plugin.ok": ("플러그인: 사이드카와 같은 빌드 {build} ({when})", "Plugin: the sidecar's build {build} ({when})"),
    "plugin.old": ("⚠ 플러그인이 이 사이드카와 다른 빌드입니다: 사용 중 {build} ({when}), 맞는 빌드 {want}. 플러그인 파일을 교체하고 PocketRisu를 새로 고침하세요.",
                   "⚠ The plugin is not this sidecar's build: in use {build} ({when}), matching build {want}. Replace the plugin file and reload PocketRisu."),
    "plugin.get": ("맞는 파일: {link}", "Matching file: {link}"),
    "plugin.other": ("⚠ 다른 탭이나 기기에서 예전 플러그인({builds})이 동기화했습니다 ({when}). 그 화면을 새로 고침하세요.",
                     "⚠ An older plugin ({builds}) synced from another tab or device ({when}). Reload that screen."),
    "plugin.no_build": ("빌드 정보 없음(예전 플러그인)", "no build id (an older plugin)"),
    # secrets (PHASE-10 step 6, ADR 0033)
    "toc.secrets": ("비밀", "Secrets"), "toc.unrevealed": ("맞는 비밀 없는 발견", "Unmatched reveals"),
    "toc.found_out": ("알게 된 비밀", "Found out"),
    "secrets": ("비밀 (누구에게 숨기는지, 누가 언제 알게 됐는지)", "Secrets (kept from whom, who found out and when)"),
    "unrevealed": ("알게 됐다는 보고 중 맞는 비밀이 없는 것", "Reveals that matched no open secret"),
    "found_out": ("이 인물이 알게 된 비밀", "Secrets this character found out"),
    "h.secret": ("비밀", "Secret"), "h.holders": ("아는 인물", "Known by"), "h.kept_from": ("숨기는 상대", "Kept from"),
    "h.who": ("인물", "Who"), "h.listed": ("보고된 비밀", "Reported secret"), "h.evidence": ("근거", "Evidence"),
    "h.found": ("알게 된 턴", "Found out in turn"),
    "sec.open": ("아직 모름", "does not know yet"), "sec.ended": ("{turn}턴에 알게 됨", "found out in turn {turn}"),
    "or.closed": ("오너가 닫음", "closed by the owner"), "or.marked": ("오너 표시", "marked by the owner"),
    "or.corrected": ("오너가 고침", "corrected by the owner"),
    "rs.via": ("{names}을(를) 거쳐 아직 한 인물", "still one entity through {names}"),
    "attention": ("확인 필요", "Needs attention"), "toc.attention": ("확인 필요", "Needs attention"),
    "h.issue": ("무엇", "What"),
    "at.stale": ("{n}턴 넘게 다시 나오지 않은 열린 스레드", "open for more than {n} turns without a restatement"),
    "at.unmatched": ("짝이 맞는 열린 스레드가 없는 종료", "an end matching no open thread"),
    # PHASE-22 Q6: a narrated fact a re-extraction of the turn left out, which memory no longer holds anywhere
    "at.dropped": ("다시 추출하면서 사라진 사실 (복원하면 그 턴의 사실로 다시 기억)",
                   "dropped by a re-extraction (restore it to remember it at its turn again)"),
    "at.disputed": ("이야기가 엇갈린 사실", "a fact the story contradicts"),
    # PHASE-28 Q7: a role ending applied after its confirmation, or held by it (the model can be wrong both times)
    "at.role_auto": ("자동으로 끝난 역할 (철회하면 다시 현재 역할)",
                     "a role ended automatically (retract it to keep the role)"),
    "rs.batch": ("일괄 처리 {n}건", "{n} repairs at once"),
    "bk.stale": ("오래 열린 스레드", "Threads open a long time"), "bk.dropped": ("재추출에서 빠진 사실", "Facts a re-extraction dropped"),
    "bk.role_auto": ("자동 적용된 역할 종료", "Role endings applied automatically"),
    "bk.role_held": ("보류된 역할 종료", "Role endings held"), "bk.alias_held": ("보류된 별명", "Held aliases"),
    "bk.canon": ("원전과의 충돌", "Conflicts with the setting"),
    "bk.disputed": ("이야기 안의 충돌", "Conflicts within the story"),
    "bk.repair": ("아무것에도 맞지 않는 수정", "Repairs that match nothing"), "bk.state": ("상태 표시", "Status flags"),
    "at.role_held": ("확인되지 않아 보류된 역할 종료: {why} (복원하면 그 턴에 끝남)",
                     "a role ending held, not confirmed: {why} (restore it to end the role at its turn)"),
    # PHASE-29 Q5: an alias a confirmation held joins nothing; listed so a wrong hold (one person's two names apart) is seen
    "at.alias_held": ("확인되지 않아 보류된 별명: {why} (연결하면 한 사람으로 읽음)",
                      "an alias held, not confirmed: {why} (link it to read them as one person)"),
    "at.repair": ("지금 맞는 항목이 없는 수리", "a repair that matches nothing now"),
    # PHASE-39 Q4: a watched status value changed while the reply's story did not say so
    "at.state_added": ("상태창에 생긴 항목, 본문에는 없음", "a status item added that the reply never mentions"),
    "at.state_dropped": ("상태창에서 사라진 항목, 본문에는 없음", "a status item gone that the reply never mentions"),
    "at.state_number": ("상태창 숫자가 바뀜, 본문에는 없음", "a status number changed without the reply saying so"),
    "at.state_reverted": ("다시 쓴 답에서 상태창 값이 예전으로 돌아감",
                          "back to an earlier value in a rerolled, swiped or edited reply"),
    "at.split": ("아직 한 인물인 이름 분리", "a split whose names are still one entity"),
    "at.ambiguous": ("모호한 이름 (연결 안 함)", "an ambiguous name (not linked)"),
    "at.none": ("확인할 것이 없습니다.", "Nothing needs a look."),
    "at.note": ("NMOS가 이미 찾아낸 것 가운데 오너가 고칠 수 있는 것입니다. NMOS 화면의 인스펙터 탭에서 줄마다 고칠 수 있습니다.",
                "What NMOS already found that the owner can fix: the panel's Inspector tab fixes each line."),
    "repairs": ("수리 (오너가 고친 것)", "Repairs (what the owner fixed)"), "toc.repairs": ("수리", "Repairs"),
    "canon": ("원전 (카드·로어북·페르소나·작가 노트)", "Canon (card, lorebooks, persona, author's note)"),
    "toc.canon": ("원전", "Canon"), "h.source": ("원전", "Source"), "h.what": ("무엇", "What"),
    "h.chars": ("글자 수", "Chars"), "h.since": ("효력 시작", "In force since"),
    "h.held": ("프롬프트에 든 요청", "In prompts"), "cn.card": ("카드", "card"), "cn.note": ("작가 노트", "author's note"),
    "cn.about": (
        "호스트가 이 채팅에 보여 주는 원전입니다. 카드를 고치면 새 판이 생기고 옛 판은 이력으로 남습니다. 호스트가 이미 보내는 원전은 "
        "NMOS가 다시 보내지 않습니다.",
        "The canon the host shows this chat. A card edit makes a new version and keeps the old one. NMOS does not send "
        "again what the host already sends."),
    "cn.persona": ("페르소나", "persona"), "cn.lore": ("로어북", "lorebook"), "cn.keys": ("키 {n}개", "{n} keys"),
    "cn.held": ("{n}회, 마지막", "{n}×, last"), "cn.never": ("아직 없음", "not yet"),
    "cn.missing": ("텍스트가 아직 오지 않음", "text not received yet"),
    "h.read": ("사실 읽기", "Facts read"), "cn.read": ("읽음 (호출 {n}회)", "read ({n} calls)"),
    "cn.reading": ("읽는 중", "reading"), "cn.failed": ("실패", "failed"),
    "cn.unread": ("아직 안 읽음 (프롬프트에 든 적 없음)", "not read (no prompt held it yet)"),
    "cn.none": ("읽지 않음", "not read"),
    "cn.facts": ("원전에서 읽은 사실 {n}개가 기억에 들어 있습니다. 이야기가 새로 말하면 그 턴부터 이야기를 따릅니다. 호스트가 이미 "
                 "보낸 원전의 사실은 패킷에 다시 넣지 않습니다.",
                 "{n} facts read from the canon are in memory. The story supersedes them from the turn it says something "
                 "new. Facts of canon the host already sent are not sent again."),
    "cn.blocks": ("작가 노트에 NMOS 정리가 들어 있습니다 (원전으로 읽지 않음): {turns} 기준 · 지금 t{now}",
                  "The author's note holds NMOS's note (not read as canon): as of {turns} · now t{now}"),
    "canon_row": ("원전 사실", "Canon facts"),
    "us.title": ("모델 사용량", "Model usage"), "toc.usage": ("사용량", "Usage"),
    "us.intro": ("이 채팅의 기억에 NMOS가 부른 모델 호출과, 제공자가 보고한 토큰이에요. 추정하지 않아요. 다시 만들면서 버린 결과의 "
                 "호출도 셉니다. NMOS가 지금 가진 결과 기준이라, 임베딩 모델을 바꾸면 정리된 이전 임베딩의 호출은 빠져요.",
                 "The model calls NMOS made for this chat's memory, and the tokens the provider reported; nothing is "
                 "estimated. Calls whose results were discarded by a rebuild count too. It counts the results NMOS "
                 "still holds: after the embedding model changes, the earlier embeddings are cleaned up and their calls "
                 "no longer count."),
    "us.none": ("아직 기록된 모델 호출이 없어요.", "No model calls recorded yet."),
    "us.kind.extract": ("사실 추출", "Fact extraction"), "us.kind.canon": ("원전 읽기", "Canon reads"),
    "us.kind.summarize": ("요약", "Summaries"), "us.kind.embed": ("임베딩", "Embeddings"),
    "us.kind.reveal": ("비밀 확인", "Reveal checks"),
    "us.total": ("합계", "Total"), "us.active": ("사용 중", "active"),
    "us.h.calls": ("호출", "Calls"), "us.h.input": ("입력 토큰", "Input tokens"),
    "us.h.output": ("출력 토큰", "Output tokens"), "us.h.cached": ("캐시 입력", "Cached input"),
    "us.h.reported": ("보고된 호출", "Calls reported"),
    "us.not_reported": ("보고 없음", "not reported"),
    "us.partial": ("일부", "partly"),
    "us.no_generation": ("세대 없음 (이전 버전)", "no generation (older version)"),
    "us.not_recorded": ("기록 이전 결과 {n}개", "{n} results from before recording"),
    "canon_detail": ("모델 호출 {calls} · 대기 {pending} · 실패 {failed} · 안 읽은 글자 {unread}",
                     "model calls {calls} · pending {pending} · failed {failed} · characters not read {unread}"),
    "cf.disputed": ("이야기끼리", "story vs story"), "cf.canon": ("원전과 이야기", "canon vs story"),
    "cf.locked": ("고정한 사실과 이야기", "locked vs story"),
    "at.canon": ("원전과 다른 이야기 (고정하면 원전 유지, 철회하면 이야기 유지)",
                 "the story differs from canon (lock keeps canon's, retract keeps the story's)"),
    "at.canon_says": ("원전", "canon"), "at.story_says": ("이야기", "story"),
    "or.locked": ("오너가 고정", "locked by the owner"),
    "held_off": ("이야기 {n}건 보류", "{n} story statements held off"),
    "rk.fact_lock": ("사실 고정", "lock a fact"),
    "rk.thread_close": ("스레드 닫기", "close a thread"), "rk.thread_reopen": ("스레드 다시 열기", "reopen a thread"),
    "rk.secret_found_out": ("비밀을 알게 됨", "secret found out"), "rk.secret_keep": ("비밀 유지", "secret still kept"),
    "rk.fact_restore": ("사실 복원", "restore a fact"), "rk.fact_retract": ("사실 철회", "retract a fact"), "rk.fact_correct": ("사실 정정", "correct a fact"),
    "rk.name_split": ("이름 분리", "split two names"),
    "rk.entity_exclude": ("캐릭터 아님", "not a character"),
    "rk.entity_pin": ("고정", "pinned"),  # PHASE-60 S8: a character the owner pinned
    "ex.cast": ("인물 목록에서만", "out of the cast"), "ex.memory": ("기억에서도", "out of memory too"),
    "ex.hidden": ("가린 사실 {n}개", "{n} facts hidden"), "ex.now": ("캐릭터 아님으로 표시됨", "marked not a character"),
    "rk.state_dismiss": ("상태창 확인 표시 넘김", "status flag dismissed"),
    "rk.fact_add": ("사실 추가", "add a fact"),
    "rk.told_retract": ("전달 철회", "retract a told line"),
    "rk.fact_hidden": ("비밀 대상 변경", "change hidden-from"),
    "rk.attention_dismiss": ("확인 표시 넘김", "dismiss attention item"),
    "rk.entity_note": ("설명 메모", "entity note"),
    "en.title": ("설명 메모", "Note"),
    "rs.applied": ("적용됨", "applied"), "rs.unmatched": ("지금 맞는 항목 없음", "matches nothing now"),
    "rs.removed": ("되돌림", "taken back"),
    "h.repair": ("수리", "Repair"), "h.target": ("대상", "Target"), "h.value": ("내용", "Value"), "h.made": ("만든 때", "Made"),
    "or.note": ("오너가 고친 것은 재구축과 새 추출 세대에도 남습니다. 대상의 턴이 편집되거나 새 세대가 내용을 너무 다르게 적으면 "
                "'지금 맞는 항목 없음'이 됩니다.",
                "What the owner fixed survives rebuilds and new extractor generations. When the target's turn is edited, or a "
                "new generation words it too differently, the repair matches nothing."),
    "sec.note": ("추출 모델이 붙인 표시라 틀릴 수 있습니다. 같은 비밀이 여러 턴에 다시 기록되면 줄도 여러 개입니다. 알게 된 턴을 "
                 "지우거나 고치면 비밀이 다시 열립니다.",
                 "Marks from the extraction model may be wrong. A secret extracted again in later turns has a line for "
                 "each. Deleting or editing the turn that revealed it opens it again."),
    "unrevealed_note": ("추출 모델이 누군가 비밀을 알게 됐다고 보고했지만, 그 인물에게 숨긴 열린 비밀 중 맞는 것이 없었습니다. "
                        "아무 비밀도 끝내지 않았습니다.",
                        "The extraction model reported someone finding out a secret, but no open secret kept from them "
                        "matched. Nothing was ended."),
    "scene": ("장면 인물: {cast} · 기억 모드: {mode}", "Scene: {cast} · memory mode: {mode}"),
    "mode.default": ("기본", "default"), "mode.strict": ("엄격", "strict"), "mode.narrator": ("1인칭 화자 {n}", "narrator {n}"),
    "mode.withheld": ("모드로 빠지거나 바뀐 줄 {n}", "{n} withheld by the mode"),
    "lk.secret": ("비밀", "secret"),
    # stored values, shown translated (the raw value stays in the tooltip)
    "p.located_in": ("위치", "located in"), "p.has_status": ("상태", "status"), "p.identity": ("정체", "identity"),
    "p.has_trait": ("특징", "trait"), "p.relationship": ("관계", "relationship"),
    "p.role_toward": ("역할", "role toward"), "p.feels_toward": ("감정", "feels toward"),
    "p.addresses": ("말투·호칭", "addresses"),
    "p.possesses": ("소지", "possesses"), "p.member_of": ("소속", "member of"), "p.knows": ("앎", "knows"),
    "p.goal": ("목표", "goal"), "p.promised": ("약속", "promised"), "p.event": ("사건", "event"),
    "p.world_fact": ("세계 설정", "world fact"), "p.also_called": ("별칭", "also called"),
    "p.destroyed": ("소멸", "destroyed"),
    "l.provisional": ("임시", "provisional"), "l.accepted": ("확정", "accepted"), "l.retracted": ("철회", "retracted"),
    "l.superseded": ("대체됨", "superseded"),
    "r.import": ("가져오기", "import"), "r.branch": ("분기", "branch"), "r.edit": ("수정", "edit"),
    "r.delete": ("삭제", "delete"), "r.swipe": ("스와이프", "swipe"), "r.reroll": ("다시 생성", "reroll"),
    "r.disable": ("비활성화", "disable"), "r.reconciliation": ("동기화", "reconciliation"), "r.manual": ("수동", "manual"),
    "f.fresh": ("최신", "fresh"), "f.stale": ("오래됨", "stale"), "f.unknown_conversation": ("모르는 대화", "unknown chat"),
    "m.hypothetical": ("가정", "hypothetical"), "m.dreamed": ("꿈", "dreamed"), "m.unknown": ("미상", "unknown"),
    "m.actual": ("실제", "actual"),
    "t.open": ("열림", "open"), "t.kept": ("지킴", "kept"), "t.broken": ("깨짐", "broken"),
    "t.achieved": ("이룸", "achieved"), "t.abandoned": ("그만둠", "abandoned"), "t.failed": ("실패", "failed"),
    "t.answered": ("답이 나옴", "answered"), "t.averted": ("피함", "averted"), "t.paid": ("갚음", "paid"),
    "k.promise": ("약속", "promise"), "k.goal": ("목표", "goal"), "k.question": ("질문", "question"),
    "k.threat": ("위협", "threat"), "k.debt": ("빚", "debt"),
    "p.question": ("질문", "question"), "p.threat": ("위협", "threat"), "p.owes": ("빚", "owes"),
    "p.resolved": ("스레드 종료", "resolved"),
    "s.major": ("중요", "major"), "s.minor": ("사소", "minor"),
    "hz.scene": ("이번 장면", "this scene"), "hz.arc": ("이야기 줄기", "storyline"), "hz.lasting": ("오래 감", "lasting"),
    "p.fulfilled": ("약속 이행", "fulfilled"),
    "e.character": ("인물", "character"), "e.item": ("아이템", "item"), "e.place": ("장소", "place"),
    "e.group": ("집단", "group"), "e.concept": ("개념", "concept"),
    # when it happened, apart from when the turn told it (PHASE-60 S7)
    "happened_told": ("[일어난 때: {when}; t{turn}에 말함]", "[happened: {when}; told t{turn}]"),
    "happened_only": ("[일어난 때: {when}]", "[happened: {when}]"),
    # conditional forms of address fallback scope labels (PHASE-64)
    "ac.public": ("공적인 자리", "in public"),
    "ac.private": ("사적인 자리", "in private"),
    # extract-v21's own predicates and marks (PHASE-66 part 5); a chat without them never meets these strings
    "p.vital_status": ("생사", "vital status"), "p.lives_in": ("사는 곳", "lives in"),
    "p.cover_identity": ("위장 신분", "cover identity"), "p.disguised_as": ("변장", "disguised as"),
    "p.holds_rank": ("직위", "holds rank"), "p.contained_in": ("안에 있음", "contained in"),
    "p.believes": ("믿음", "believes"), "p.forgot": ("잊음", "forgot"),
    "k.public_except": ("모두 앎 (예외 있음)", "public, except"),
    "forgotten_by": ("잊은 인물", "forgotten by"),
    "c.audience": ("앞에서", "before"), "c.guise": ("변장한 모습", "as"),
    "fungible": ("여럿 중 하나", "one of many alike"),
    "beliefs": ("믿음 (사실이 아닐 수도 있음)", "Beliefs (may be untrue)"), "toc.beliefs": ("믿음", "Beliefs"),
    "h.believes": ("믿는 내용", "Believes"), "h.ended_by": ("끝낸 단언", "Ended by"),
    "bs.held": ("믿는 중", "held"), "bs.ended": ("끝남", "ended"),
    "forgotten": ("잊은 것", "Forgettings"), "toc.forgotten": ("잊은 것", "Forgotten"),
    "h.forgot": ("잊은 것", "Forgot"), "h.withdrew": ("거둬들인 것", "Withdrew"),
    "fg.all": ("모든 기억", "everything"), "fg.since": ("{n}턴부터의 기억", "everything since turn {n}"),
    "fg.fact": ("사실", "fact"), "fg.known_by": ("아는 인물에서 뺌", "taken from who knows"),
    "fg.none": ("거둬들인 것 없음", "nothing withdrawn"),
    "tg.toward": ("변장한 모습 {g}({of})를 향해", "toward the guise {g} (of {of})"),
    "disguises": ("변장 (변장한 모습을 향한 사실)", "Disguises (what is held toward a guise)"),
    "toc.disguises": ("변장", "Disguises"), "h.guise": ("변장한 모습", "Guise"),
    "h.revealed": ("알게 된 인물", "Found out"), "h.held_toward": ("변장한 모습을 향한 사실", "Held toward the guise"),
    "dg.current": ("유지 중", "holds"), "dg.over": ("끝남", "over"),
    "ep.note": ("믿음과 망각은 세계의 사실이 아닙니다: 철회하거나 내용을 정정할 수 있지만 고정할 수는 없습니다.",
                "A belief or a forgetting is no fact about the world: it can be retracted or its content corrected, "
                "never locked."),
}


def query(token: str | None, lang: str) -> str:
    """Query string kept on every inspector link: auth token (if any) and the chosen language."""
    parts = ([f"token={quote(token)}"] if token else []) + ([] if lang == "ko" else [f"lang={lang}"])
    return ("?" + "&".join(parts)) if parts else ""


def _t(lang: str, key: str) -> str:
    return T[key][0 if lang == "ko" else 1]


# The plugin's icon (`adapters/pocketrisu-plugin/src/icon.ts`): a one-stroke N with a memory node. Inline as a data
# URI, so the tab shows it whatever address the page is opened at (localhost, LAN, tailnet, behind a proxy's path);
# a favicon has no text colour to inherit, and a tab or a home screen may lay it on white: it brings its own tile, dark
# like the Inspector by default (a browser that ignores the media query keeps it), light in a light colour scheme.
FAVICON = ("data:image/svg+xml," + quote(
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke-width="1.9" stroke-linecap="round" '
    'stroke-linejoin="round"><style>rect{fill:#18181a}path,circle{stroke:#8ea2ff}circle{fill:#8ea2ff}'
    '@media (prefers-color-scheme:light){rect{fill:#fbfbfa}path,circle{stroke:#3b5bdb}circle{fill:#3b5bdb}}</style>'
    '<rect width="24" height="24" rx="5.5" stroke="none"/><g transform="translate(2.4 2.4) scale(.8)">'
    '<path d="M6 19V5l12 14V9.5"/><circle cx="18" cy="5.5" r="1.75"/></g></svg>',
    safe=" :/=\"'<>;(),.-{}*@"))  # '#' encoded: in a data URI it would start a fragment


def _v(value: Any) -> str:
    return escape("" if value is None else str(value))


def chip(lang: str, prefix: str, value: Any) -> str:
    """A stored value as a translated chip; the raw value stays in the tooltip."""
    key = f"{prefix}.{value}"
    return f"<span class=\"chip\" title=\"{_v(value)}\">{_v(_t(lang, key) if key in T else value)}</span>"


def timestamp(value: Any) -> str:
    """A time in UTC. The exact instant stays in the tooltip: the plugin panel shows it in local time."""
    if not isinstance(value, datetime):
        return _v(str(value or "")[:19])
    utc = value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return f"<span class=\"ts\" title=\"{utc.isoformat(timespec='seconds')}\">{utc:%Y-%m-%d %H:%M} UTC</span>"


def _knowledge(f: dict[str, Any], lang: str) -> str:
    scope = f.get("knowledge") or "unknown"
    detail = []
    if f.get("known_by"):
        detail.append(f"{_t(lang, 'known_by')}: " + ", ".join(f["known_by"]))
    if f.get("hidden_from"):
        detail.append(f"{_t(lang, 'hidden_from')}: " + ", ".join(f["hidden_from"]))
    if f.get("forgotten_by"):  # PHASE-66: who forgot it (their name left `known_by`)
        detail.append(f"{_t(lang, 'forgotten_by')}: " + ", ".join(f["forgotten_by"]))
    if f.get("knowledge_scope") == "public_except" and scope == "limited":  # PHASE-66: everyone but `hidden_from`
        scope = "public_except"
    chip = _t(lang, f"k.{scope}") if f"k.{scope}" in T else scope
    return f"<span class=\"chip\" title=\"{_v(scope)}\">{_v(chip)}</span> " + _v("; ".join(detail))


def _named(a: dict[str, Any], side: str) -> str:
    """The subject or object as the story names its entity ("서하늘" for a lorebook's "Seo Ha-neul": the resolver already
    joined them, owner 2026-10-07); the spelling as written when there is no entity or it is a persona placeholder."""
    if side == "object" and a.get("toward_guise"):  # PHASE-66: held toward the guise, named as the guise, never its wearer
        return a.get("object") or ""
    ref = a.get(f"{side}_entity") or {}
    name = ref.get("name") if isinstance(ref, dict) else None
    return name if name and norm(name) not in USER_NAMES else (a.get(side) or "")


def cond_label(row: dict[str, Any], lang: str | None = None) -> str | None:
    """A row's slot label, raw text: a conditional address's (PHASE-64) or an extract-v21 conditioned fact's, read
    from its `condition` the same way (PHASE-66, as `facts.fact_text` names it); None for a row without one."""
    if label := address_label(row, lang):
        return label
    cond = row.get("condition")
    if row.get("predicate") in CONDITIONED_PREDICATES and isinstance(cond, dict):
        return address_label({"predicate": "addresses", "address_condition": cond}, lang)
    return None


def cond_extra(row: dict[str, Any], lang: str) -> list[str]:
    """What an extract-v21 row adds beside its slot, raw text, each a plain mark (PHASE-66 part 5): before whom
    (`condition.audience`) and under which guise (`guise` or `condition.as_guise`; a `disguised_as` names its guise
    as its object already). Empty for a row of every earlier generation."""
    out = []
    cond = row.get("condition")
    if isinstance(cond, dict) and isinstance(cond.get("audience"), list) and cond["audience"]:
        out.append(f"{_t(lang, 'c.audience')}: " + ", ".join(str(n) for n in cond["audience"]))
    if tg := toward_guise(row, lang):  # the read side placed it toward a guise: that says the guise already
        out.append(tg)
    elif row.get("predicate") != "disguised_as" and (g := guise(row)):
        out.append(f"{_t(lang, 'c.guise')}: {g}")
    return out


def toward_guise(row: dict[str, Any], lang: str) -> str | None:
    """"toward the guise G (of X)", raw text, for a fact the read side holds toward a guise (`toward_guise`, PHASE-66):
    never a separate person, never the wearer's own; None for every other row."""
    tg = row.get("toward_guise")
    if not isinstance(tg, dict) or not tg.get("guise"):
        return None
    return _t(lang, "tg.toward").format(g=tg["guise"], of=tg.get("of") or "")


def _guise_grouped(facts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], set[int]]:
    """The facts with each one held toward a guise drawn right under its disguise when the disguise is in the same
    list (PHASE-66 part 5), and which ones are drawn under one. Unchanged without a `toward_guise` row."""
    held: dict[str, list[dict[str, Any]]] = {}
    for f in facts:
        if isinstance(tg := f.get("toward_guise"), dict) and tg.get("disguise") is not None:
            held.setdefault(str(tg["disguise"]), []).append(f)
    if not held:
        return facts, set()
    listed = {str(f["id"]) for f in facts}
    out, under = [], set()
    for f in facts:
        if isinstance(tg := f.get("toward_guise"), dict) and str(tg.get("disguise")) in listed:
            continue  # drawn under its disguise
        out.append(f)
        for g in held.get(str(f["id"]), ()):
            out.append(g)
            under.add(id(g))
    return out, under


def fact_line_text(a: dict[str, Any]) -> str:
    text = f"{_named(a, 'subject')} {a['predicate'].replace('_', ' ')}" + (f" {_named(a, 'object')}" if a.get("object") else "")
    if label := cond_label(a):
        text = f"{text} [{label}]"
    return f"{text}: {a['value']}" if a.get("value") else text


def _step(h: dict[str, Any], lang: str) -> str:
    """One whereabouts history entry: turn, what it said, and what became of it (PHASE-6)."""
    said = _t(lang, f"w.{h['predicate']}").format(s=h["subject"], o=h.get("object") or "", v=h.get("value") or "")
    if h.get("polarity") == "negative":
        said = f"{_t(lang, 'w.not')} {said}" if lang == "en" else f"{said} {_t(lang, 'w.not')}"
    turn = h["turn"] if h.get("turn") is not None else h["position"]
    outcome = h.get("outcome", "superseded")
    kind = f" <span class=\"chip\">{_v(_t(lang, 'fungible'))}</span>" if h.get("item_kind") == "fungible" else ""
    return (f"<span class=\"muted\">{_v(turn)}</span>{_happened_span(h, lang)} {_v(said)}{kind} "
            f"<span class=\"chip\" title=\"{_v(outcome)}\">{_v(_t(lang, f'o.{outcome}'))}</span>")


# While a page renders, a turn cell links to its source-turn page (PHASE-33 Q7): "/inspector/c/<id>/t/{turn}?…".
_TURN_HREF: ContextVar[str | None] = ContextVar("turn_href", default=None)


@contextmanager
def turn_links(conv_id: Any, token: str | None, lang: str) -> Iterator[None]:
    mark = _TURN_HREF.set(f"/inspector/c/{conv_id}/t/{{turn}}{query(token, lang)}")
    try:
        yield
    finally:
        _TURN_HREF.reset(mark)


def turn_link(turn: Any, text: str | None = None) -> str:
    """A turn index as a link to its page while a page renders; the plain index otherwise."""
    shown = _v(turn if text is None else text)
    href = _TURN_HREF.get()
    if href is None or not isinstance(turn, int) or isinstance(turn, bool):
        return shown
    return f"<a href=\"{href.replace('{turn}', str(turn))}\">{shown}</a>"


def _turn(a: dict[str, Any], lang: str | None = None) -> str:
    if a.get("canon"):  # before turn 0 (ADR 0047): the canon text it came from
        base = f"<span class=\"chip\" title=\"{_v(a['canon'])}\">canon</span>"
    else:
        base = turn_link(a["turn"]) if a.get("turn") is not None else _v(a["position"])
    return base + (_happened_span(a, lang) if lang else "")


def happened_text(row: dict[str, Any], lang: str) -> str:
    """When a fact or thread happened, apart from when its turn told it (PHASE-60 S7), plain text; "" when absent."""
    raw = row.get("when_happened")
    when = raw.strip() if isinstance(raw, str) else ""
    if not when:
        return ""
    turn = row.get("turn")
    if isinstance(turn, int) and not isinstance(turn, bool) and not row.get("canon"):
        return _t(lang, "happened_told").format(when=when, turn=turn)
    return _t(lang, "happened_only").format(when=when)


def happened_mark(row: dict[str, Any], lang: str) -> str:
    """HTML-escaped `[happened: …; told tN]` mark for a row with `when_happened` (PHASE-60 S7), or ""."""
    text = happened_text(row, lang)
    return _v(text) if text else ""


def _happened_span(row: dict[str, Any], lang: str) -> str:
    """Plain-text muted span for the Inspector's turn cells and history steps; never monospace."""
    mark = happened_mark(row, lang)
    return f' <span class="muted">{mark}</span>' if mark else ""


def _with(f: dict[str, Any], lang: str) -> str:
    """A fact's participants (PHASE-8): the entity's name, or the stored name when it does not resolve;
    groups carry a chip. Empty for facts without participants (older generations included)."""
    out = []
    for p in f.get("participant_entities") or []:  # set by with_participants() for the Inspector
        e = p.get("entity") or {}
        name = _v(e.get("name") or p["name"])
        if e.get("status") in ("ambiguous", "unresolved"):
            name = f"<span class=\"muted\" title=\"{_v(e['status'])}\">{name}</span>"
        out.append(name + (" " + chip(lang, "e", "group") if p["type"] == "group" else ""))
    return ", ".join(out)


def pairs(facts: list[dict[str, Any]], excluded: frozenset[str] = frozenset()) -> list[dict[str, Any]]:
    """How two characters stand, one entry per pair (PHASE-11 step 7, ADR 0038): the current relationship (one
    history for both directions), and each direction's current role (ADR 0059), feeling and speech level. Newest pair
    first. A pair with an end the owner left out of the cast (`excluded` entity ids, PHASE-47) is not one."""
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for f in facts:
        if f["predicate"] not in STANDING or not f.get("object"):
            continue
        ends = []
        for role in ("subject", "object"):
            e = f.get(f"{role}_entity") or {}
            ends.append((e.get("id") or norm(f[role]), e.get("name") or f[role]))
        if excluded and any(str(i) in excluded for i, _ in ends):
            continue
        key = tuple(sorted(i for i, _ in ends))
        p = out.setdefault(key, {"ids": key, "names": {}, "relationship": [], "role": [], "feels": [], "speech": [],
                                    "position": -1})
        p["names"].update(dict(ends))
        p["position"] = max(p["position"], f["position"])
        p[{"relationship": "relationship", "role_toward": "role", "feels_toward": "feels",
           "addresses": "speech"}[f["predicate"]]].append(f)
    return sorted(out.values(), key=lambda p: p["position"], reverse=True)


_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")  # an entity's id (a pair end with one)


def _exclude_marks(p: dict[str, Any], persona: frozenset[str]) -> str:
    """A pair row's "not a character" for each end but the persona (PHASE-47 Q2), named so the button says which."""
    return "".join(_act("entity_exclude", i, n) for i, n in sorted(p["names"].items(), key=lambda x: str(x[1]))
                   if str(i) not in persona and _UUID.fullmatch(str(i)))


SIGNS = {"positive": "pos", "negative": "neg"}


def feeling_sign(f: dict[str, Any]) -> str | None:
    """A feeling's colour class (PHASE-58 S4): `pos`, `neg`, `mix` when it and the feeling under it have opposite signs,
    or None when neither has a sign or the row has no detail."""
    d = f.get("feeling") or {}
    signs = {SIGNS[x["valence"]] for x in (d, d.get("under") or {}) if x.get("valence") in SIGNS}
    return "mix" if len(signs) > 1 else next(iter(signs), None)


def feeling_dot(f: dict[str, Any], lang: str) -> str:
    """The sign's dot before a feeling's value, its sign in words as the title; nothing without a sign."""
    sign = feeling_sign(f)
    return f'<span class="fd {sign}" title="{_v(_t(lang, "fe." + sign))}"></span>' if sign else ""


def feeling_detail(f: dict[str, Any], lang: str) -> str:
    """What follows a feeling's value (PHASE-58 S4), escaped: " (강함, 긍정적) · 밑에: 원망 (옅음, 부정적)"; "" for a row
    without detail, which reads as before. The sign is in words too, so the colour is never the only cue."""
    d = f.get("feeling")
    if not d or d.get("intensity") not in ("faint", "clear", "strong"):
        return ""

    def weighed(x: dict[str, Any]) -> str:
        words = [_t(lang, "fe." + x["intensity"])] + ([_t(lang, "fe." + x["valence"])] if x.get("valence") in SIGNS else [])
        return " (" + ", ".join(words) + ")"

    under = d.get("under") or {}
    rest = (f" · {_t(lang, 'fe.under')}: {under['value']}{weighed(under)}"
            if under.get("value") and under.get("intensity") in ("faint", "clear", "strong") else "")
    return _v(weighed(d) + rest)


def _secret_status(s: dict[str, Any], lang: str) -> str:
    """Per character it is kept from: still kept, or found out (turn; the evidence in the tooltip)."""
    out = []
    for name in s["kept_from"]:
        ended = s["ended"].get(name)
        if ended is None:
            out.append(f"{_v(name)}: <span class=\"warn\">{_v(_t(lang, 'sec.open'))}</span>"
                       + _act("secret_found_out", s["id"], name))
        else:
            turn = ended["turn"] if ended.get("turn") is not None else ended.get("position")
            owner = f" {chip(lang, 'or', 'marked')}" if ended.get("owner") else _act("secret_keep", s["id"], name)
            out.append(f"<span title=\"{_v(ended.get('evidence') or '')}\">{_v(name)}: "
                       f"{_v(_t(lang, 'sec.ended').format(turn=turn))}</span>{owner}")
    return "<br>".join(out)


STALE_TURNS = 30  # an open thread not restated for this long is suggested for closing (PHASE-13 Q6)


# By how long a thread is meant to last (PHASE-51 S3, Q4): a scene's business after 10 turns, a storyline's after 30, a
# lasting one never; a thread with no horizon (an older generation's) keeps STALE_TURNS.
HORIZON_TURNS: dict[str, int | None] = {"scene": 10, "arc": 30, "lasting": None}


def last_said(th: dict[str, Any]) -> int | None:
    """The last turn a thread was opened or restated at."""
    seen = [th.get("turn")] + [r.get("turn") for r in th.get("restated") or []]
    return max((x for x in seen if x is not None), default=None)


def stale_after(th: dict[str, Any]) -> int | None:
    """The turns a thread may go unsaid before it is stale: by its horizon (PHASE-51 Q4), else STALE_TURNS; None never."""
    horizon = th.get("horizon")
    return HORIZON_TURNS[horizon] if horizon in HORIZON_TURNS else STALE_TURNS


def stale(th: dict[str, Any], last_turn: int | None) -> bool:
    """An open thread not said again for longer than its horizon allows (`stale_after`): the Inspector suggests closing
    it (PHASE-13 Q6), and the author's note and the panel's memory leave it out (PHASE-50 amendment 3, PHASE-51 S3)."""
    latest, turns = last_said(th), stale_after(th)
    return (th["status"] == "open" and turns is not None and last_turn is not None and latest is not None
            and latest < last_turn - turns)


def _act(kind: str, item: Any, extra: str | None = None) -> str:
    """Where the panel puts a repair button (ADR 0044); nothing shows in a browser tab (H15)."""
    value = f"{kind}:{item}" + (f":{_enc(extra)}" if extra else "")
    return f"<span class=\"rp\" data-repair=\"{_v(value)}\"></span>"


def _fix(fact_id: Any, fields: list[str], lock: bool = False) -> str:
    """A conflict's correction buttons (PHASE-57 B2), one a field; canon's statement is kept, locked, as corrected."""
    return "".join(_act("fact_correct", fact_id, field + (".lock" if lock else "")) for field in fields)


def _undo(rep: dict[str, Any]) -> str:
    """An undo; a name split's is marked so the panel previews it like a join (PHASE-20 Q2)."""
    return _act("undo", rep["id"], rep["kind"] if rep.get("kind") in ("name_split", "entity_exclude") else None)


def _close(th: dict[str, Any]) -> str:
    """A close button with the endings of the thread's kind, its default first (ADR 0044 item 3, PHASE-52)."""
    return _act("thread_close", th["id"], ",".join(offered(th["kind"])))


def _who_to(t: dict[str, Any]) -> str:
    """A thread's maker, and its counterpart when it has one (a promise, a debt)."""
    return f"{t.get('by')} → {t['to']}" if t.get("to") else f"{t.get('by')}"


def _enc(text: str) -> str:
    """Percent-encode a mark's extra (a name can be any text); the panel decodes it as data only."""
    return "".join(c if c.isascii() and (c.isalnum() or c in "._~-,") else "".join(f"%{b:02X}" for b in c.encode())
                   for c in text)


def _corrections(f: dict[str, Any]) -> list[str]:
    """The fields a correction of this fact can set, as the API checks them (ADR 0044 item 8, PHASE-70): its holder
    (`subject`) for `possesses`, its object when its predicate has one, its value when it needs or has one."""
    pred = READ_REGISTRY.get(f["predicate"])  # REGISTRY and extract-v21's own predicates, as `repairs` reads them
    has_subject = f.get("predicate") == "possesses"
    has_object = pred.object_types is not None if pred is not None else bool(f.get("object"))
    has_value = (pred.needs_value if pred is not None else False) or bool(f.get("value"))
    return (["subject"] if has_subject else []) + (["object"] if has_object else []) + (["value"] if has_value else [])


def _repair_target(rep: dict[str, Any]) -> str:
    t = rep["target"] or {}
    if rep["kind"] == "name_split":
        return _v(f"{t.get('name')} ≠ {t.get('other')}")
    if rep["kind"] in ("entity_exclude", "entity_pin", "entity_note"):
        return _v(t.get("name"))
    if rep["kind"].startswith("thread_"):
        text = _who_to(t) + f": {t.get('text')}"
    else:
        text = t.get("text") or ""
    return f"<span class=\"muted\">{_v(t.get('turn'))}</span> {_v(text)}"


def _repair_value(rep: dict[str, Any], lang: str) -> str:
    v = rep.get("value") or {}
    parts = []
    if rep["kind"] == "entity_exclude":
        parts.append(chip(lang, "ex", (rep.get("target") or {}).get("scope") or "cast"))
        if rep.get("hidden"):
            parts.append(f"<span class=\"muted\">{_v(_t(lang, 'ex.hidden').format(n=rep['hidden']))}</span>")
    if rep["kind"] == "entity_note" and v.get("text"):
        parts.append(_v(v["text"]))
    if v.get("outcome"):
        parts.append(chip(lang, "t", v["outcome"]))
    for k in ("subject", "object", "value"):
        if v.get(k):
            parts.append(f"→ {_v(v[k])}")
    if v.get("character"):
        if rep["kind"] == "fact_hidden" and v.get("hidden") is not None:
            parts.append(f"{'+' if v['hidden'] else '−'} {_v(v['character'])}")
        else:
            parts.append(_v(v["character"]))
    if v.get("turn") is not None:
        parts.append(f"<span class=\"muted\">{_v(_t(lang, 'h.turn'))} {_v(v['turn'])}</span>")
    if rep.get("note"):
        parts.append(f"<span class=\"muted\">{_v(rep['note'])}</span>")
    return " ".join(parts)


def note_blocks(rows: list[dict[str, Any]], now: int | None, lang: str) -> str:
    """Whether the author's note carries NMOS's note and as of which turn (PHASE-50 S6), from the note's manifest
    metadata (the plugin leaves the block out of the note's canon text and names it there); empty without one."""
    note = next((r for r in rows if r.get("key") == "note"), None)
    blocks = [b for b in ((note or {}).get("metadata") or {}).get("nmos_blocks") or [] if isinstance(b, dict)]
    if not blocks:
        return ""
    turns = ", ".join(f"t{b.get('turn') or '?'}" for b in blocks)
    return f"<p class=\"muted\">{_v(_t(lang, 'cn.blocks').format(turns=turns, now=now))}</p>"


def _epistemic_acts(row: dict[str, Any]) -> str:
    """The repairs a belief or a forgetting takes (PHASE-66 part 5): a retraction, and a correction of its value (the
    belief's content, the forgotten matter); never a lock (`repairs._plan_lock` refuses one: it is no statement about
    the world a later one could replace), and none on the owner's own correction (its repair is taken back instead)."""
    if row.get("owner"):
        return ""
    return _act("fact_retract", row["id"]) + _act("fact_correct", row["id"], "value")


def _forgot_what(g: dict[str, Any], lang: str) -> str:
    """A forgetting's matter in plain words: everything, everything since a turn, or the memory it names."""
    if g.get("scope") == "all":
        return _t(lang, "fg.all")
    if g.get("scope") == "since" and g.get("since") is not None:
        return _t(lang, "fg.since").format(n=g["since"])
    return str(g.get("value") or "")
