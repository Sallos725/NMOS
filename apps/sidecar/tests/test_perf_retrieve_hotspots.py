"""Parity and safety regression tests for warm retrieval CPU hotspot optimizations."""

from __future__ import annotations

from uuid import uuid4

from nmos_sidecar import facts, spans, summaries
from nmos_sidecar.entities import norm, resolve
from nmos_sidecar.retrieval.gating import _leak_margin, present_leaks
from nmos_sidecar.retrieval.options import RecallOptions
from nmos_sidecar.retrieval.stale import _replaced_judge, states_marked, states_replaced


def test_spans_reuse_prepared_matches_reuse_exact():
    cases = [
        ("비밀번호가 4819이다", "그가 비밀번호는 4819이다라고 말했다", ("비밀번호가", "윤서하", "서유진", "강해린", "한도겸", "백이안")),
        ("등대", "남방파제 등대에 불이 켜졌다", ("남방파제", "유진", "서하", "해린", "도겸")),
        ("old silver lantern", "She carried the old silver lantern upstairs", ("carried", "upstairs", "Hana", "Kaito", "Ren", "Sora")),
        ("42", "Room 42 was locked", ("Room", "locked", "A", "B", "C", "D")),
        ("남방파제 관측소 열쇠", "남방파제 관측소 열쇠를 건넸다", ("오 영감", "서유진", "윤서하", "강해린", "한도겸")),
        ("", "anything", ("foo",)),
        ("anything", "", ("foo",)),
    ]
    for content, reply, req in cases:
        expected = spans.reuse(content, reply, req)
        actual = spans.reuse_prepared(
            spans.prepare_text(content),
            spans.prepare_text(reply),
            spans.prepare_request(req),
        )
        assert actual == expected, f"mismatch for ({content!r}, {reply!r}, {req!r}): {actual} != {expected}"


def test_summaries_leaks_and_mask_leaks_preserve_exact_semantics_including_spaced_names(monkeypatch):
    secrets = [
        {
            "text": "오 영감 knows: 남방파제 창고 지하에 1974년 원본 해도를 숨겨 두었다",
            "holders": ["오 영감", "윤서하"],
            "open": ["한도겸"],
            "turn": 10,
        },
        {
            "text": "유진 possesses: 놋쇠 열쇠",
            "subject": "유진",
            "predicate": "possesses",
            "object": "놋쇠 열쇠",
            "value": None,
            "holders": ["유진"],
            "open": ["강해린"],
            "turn": 12,
        },
    ]
    present = frozenset({norm("한도겸"), norm("강해린")})
    prose = (
        "아침 해무가 서서히 걷혔다. "
        "오 영감은 남방파제 창고 지하에 1974년 원본 해도를 숨겨 두었다고 말했다. "
        "유진은 놋쇠 열쇠를 주머니에 넣었다. "
        "모두가 항구로 향했다."
    )
    leaked = summaries.leaks(prose, secrets, present)
    assert len(leaked) == 2
    cleaned, masked = summaries.mask_leaks(prose, secrets, present)
    assert len(masked) == 2
    assert "원본 해도" not in cleaned
    assert "놋쇠 열쇠" not in cleaned
    assert "아침 해무가 서서히 걷혔다." in cleaned
    assert "모두가 항구로 향했다." in cleaned
    assert summaries.leaks(cleaned, secrets, present) == []
    assert _leak_margin(prose, secrets, present) >= 1.0
    assert present_leaks(prose, secrets, frozenset({norm("강해린")})) == [secrets[1]]
    assert present_leaks(prose, secrets, frozenset()) == []

    # Monkeypatching summaries.leaks is still respected by mask_leaks.
    calls: list[str] = []
    orig = summaries.leaks

    def spy(t: str, s: list, p: frozenset = frozenset()):
        calls.append(t)
        return orig(t, s, p)

    monkeypatch.setattr(summaries, "leaks", spy)
    cleaned2, _ = summaries.mask_leaks(prose, secrets, present)
    assert cleaned2 == cleaned
    assert calls


def test_stale_v21_short_circuits_unmentioned_subjects_and_keeps_exact_results():
    conv = uuid4()
    f = {
        "id": 10,
        "subject": "윤서하",
        "subject_type": "character",
        "predicate": "located_in",
        "object": "관측소",
        "object_type": "place",
        "value": None,
        "turn": 50,
        "position": 100,
        "history": [
            {
                "id": 2,
                "subject": "윤서하",
                "subject_type": "character",
                "predicate": "located_in",
                "object": "갈매기 여관",
                "object_type": "place",
                "value": None,
                "turn": 5,
                "position": 10,
                "outcome": "superseded",
            }
        ],
    }
    r = resolve(conv, [f])
    view = {"facts": [f], "claims": [], "other": [], "threads": [], "resolution": r}
    judge = _replaced_judge(view, [f], "서하 어디 있어?", "", RecallOptions(policy="packet-v22"), {})
    assert judge is not None
    # Unmentioned subject does not trigger stale_v21 for replaced values (and does not fail on None turn).
    assert judge("다른 사람이 갈매기 여관 앞에 서 있었다.", None) is False
    # Mentions subject with superseded value at earlier turn -> stale.
    assert judge("윤서하가 갈매기 여관에 머물고 있었다.", 10) is True
    # Current turn or newer -> not stale.
    assert judge("윤서하가 갈매기 여관에 머물고 있었다.", 50) is False
    # Mentions current value too -> not stale unless ignore_now=True.
    assert judge("윤서하는 갈매기 여관을 떠나 관측소로 옮겼다.", 10, False) is False
    assert judge("윤서하는 갈매기 여관을 떠나 관측소로 옮겼다.", 10, True) is True
    # Direct helpers remain compatible.
    assert states_replaced("윤서하가 갈매기 여관에 있다.", 10, [(50, ("갈매기 여관",), ("관측소",))], ("윤서하",)) is True
    assert states_marked("갈매기 여관 앞", 10, [(50, set(), {"갈매기", "여관"}, set(), {"관측소"})]) is True


def test_readonly_memory_view_context_manager_reentrancy():
    assert getattr(facts._READONLY_VIEW, "depth", 0) == 0
    with facts.readonly_memory_view():
        assert facts._READONLY_VIEW.depth == 1
        with facts.readonly_memory_view():
            assert facts._READONLY_VIEW.depth == 2
        assert facts._READONLY_VIEW.depth == 1
    assert facts._READONLY_VIEW.depth == 0
