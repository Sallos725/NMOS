"""Phase 74 (W2-5) structural & zero-behavior-change invariance tests."""

from __future__ import annotations

import ast
from pathlib import Path
import time
import types

import pytest

from nmos_sidecar import (
    api,
    canonfacts,
    extraction,
    inspector,
    memorymap,
    normtext,
    packet,
    policies,
    rerank,
    retrieval,
    reveals,
    routes,
    scene,
    summaries,
    ui_common,
    vectors,
)
from nmos_sidecar.config import Settings
from nmos_sidecar.retrieval import embedding as ret_embedding
from nmos_sidecar.retrieval import lexical as ret_lexical
from nmos_sidecar.retrieval import pipeline as ret_pipeline
from nmos_sidecar.retrieval import runner as ret_runner

SRC_DIR = Path(__file__).resolve().parents[1] / "src" / "nmos_sidecar"


# ---------------------------------------------------------------------------
# 1. Declarative PolicySpec Registry (`policies.py` <-> `packet.py`)
# ---------------------------------------------------------------------------

EXPECTED_POLICY_SETS: dict[str, tuple[str, int]] = {
    "PRIVATE_POLICIES": ("private", 3),
    "FOLD_POLICIES": ("fold", 4),
    "ABOUT_POLICIES": ("about", 4),
    "BEFORE_POLICIES": ("before", 5),
    "CAUSE_POLICIES": ("cause", 6),
    "TURN_POLICIES": ("turn", 7),
    "STORY_POLICIES": ("story", 8),
    "CAST_POLICIES": ("cast", 8),
    "FILL_POLICIES": ("fill", 9),
    "GROW_POLICIES": ("grow", 10),
    "SPAN_POLICIES": ("span", 11),
    "CHANGE_POLICIES": ("change", 12),
    "QUOTE_POLICIES": ("quote", 13),
    "UNEXTRACTED_POLICIES": ("unextracted", 13),
    "LABEL_POLICIES": ("label", 14),
    "REST_POLICIES": ("rest", 14),
    "ANCHOR_POLICIES": ("anchor", 15),
    "NAMED_POLICIES": ("named", 16),
    "STATE_HISTORY_POLICIES": ("state_history", 17),
    "PERSONA_QUESTION_POLICIES": ("persona_question", 18),
    "STATUS_CHANGE_POLICIES": ("status_change", 18),
    "SOURCE_CLOCK_POLICIES": ("source_clock", 18),
    "KEYWORD_PARTICLE_POLICIES": ("keyword_particle", 18),
    "RELATED_FILL_POLICIES": ("related_fill", 19),
    "COVERAGE_POLICIES": ("coverage", 20),
    "GONE_POLICIES": ("gone", 20),
    "RETURN_GAP_POLICIES": ("return_gap", 20),
    "SETTLED_POLICIES": ("settled", 20),
    "PIN_POLICIES": ("pin", 20),
    "SEM_QUERY_POLICIES": ("sem_query", 20),
    "HAPPENED_POLICIES": ("happened", 20),
    "TOLD_POLICIES": ("told", 20),
    "CARRY_POLICIES": ("carry", 20),
    "ENTITY_NOTE_POLICIES": ("entity_note", 20),
    "V21_POLICIES": ("v21", 21),
    "V22_POLICIES": ("v22", 22),
}


def test_policy_spec_registry_matches_all_35_legacy_policy_sets():
    assert len(EXPECTED_POLICY_SETS) == 36
    assert policies.POLICIES == tuple(f"packet-v{i}" for i in range(23))
    assert packet.POLICIES is policies.POLICIES
    assert api.POLICIES is packet.POLICIES
    assert packet.DEFAULT_POLICY == policies.DEFAULT_POLICY == "packet-v22"
    assert packet._V8 is policies._V8
    assert packet._V8 == tuple(f"packet-v{i}" for i in range(8, 23))
    assert packet.NON_ASCII is policies.NON_ASCII
    assert packet.POLICY_SPECS is policies.POLICY_SPECS
    assert packet.PolicySpec is policies.PolicySpec
    assert packet.policy_spec is policies.policy_spec

    # Exact *_POLICIES attribute set on packet (no stray *_POLICIES globals)
    packet_policy_globals = {k for k in vars(packet) if k.endswith("_POLICIES")}
    assert packet_policy_globals == set(EXPECTED_POLICY_SETS)

    # Every policy spec matches its exact version flags and non_ascii estimate
    for ver in range(23):
        name = f"packet-v{ver}"
        spec = policies.policy_spec(name)
        assert spec.name == name
        assert spec.version == ver
        assert spec.reserving is (ver >= 1)
        assert spec.non_ascii == (1.5 if ver < 2 else 1.2)
        assert policies.NON_ASCII[name] == spec.non_ascii

    for set_name, (flag, since) in EXPECTED_POLICY_SETS.items():
        expected = frozenset(f"packet-v{v}" for v in range(since, 23))
        pol_val = getattr(policies, set_name)
        pkt_val = getattr(packet, set_name)
        assert isinstance(pol_val, frozenset)
        assert pkt_val is pol_val
        assert pol_val == expected
        assert frozenset(s.name for s in policies.POLICY_SPECS.values() if getattr(s, flag)) == expected

    # Unregistered policy string returns conservative fallback
    unknown = policies.policy_spec("packet-unknown-999")
    assert unknown.reserving is True
    assert unknown.non_ascii == 1.5
    assert unknown.fill is False
    assert unknown.v21 is False
    assert packet.fill(4000, "packet-unknown-999") == 1.0


def test_policies_module_is_pure_stdlib_leaf():
    tree = ast.parse((SRC_DIR / "policies.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"policies.py must not perform relative imports (L{node.lineno})"
            assert (node.module or "").split(".")[0] in {"__future__", "dataclasses", "types", "typing"}


# ---------------------------------------------------------------------------
# 2. `retrieval/` 6-layer acyclic package & monkeypatch sync
# ---------------------------------------------------------------------------

def test_retrieval_package_dag_and_monkeypatch_sync(monkeypatch):
    assert hasattr(retrieval, "__path__"), "nmos_sidecar.retrieval must be a package"
    assert not (SRC_DIR / "retrieval.py").exists()

    expected_layers = {
        "options": 0,
        "embedding": 0,
        "lexical": 1,
        "casting": 1,
        "forensic": 2,
        "stale": 2,
        "gating": 2,
        "cast_section": 3,
        "epistemic": 3,
        "graph": 3,
        "pipeline": 4,
        "runner": 5,
    }
    ret_dir = SRC_DIR / "retrieval"
    for mod_name, layer in expected_layers.items():
        tree = ast.parse((ret_dir / f"{mod_name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                assert node.module in expected_layers
                assert expected_layers[node.module] < layer, (
                    f"retrieval.{mod_name} (L{layer}) imported higher/same layer retrieval.{node.module}"
                )

    # Re-exported sibling module identities preserved
    assert retrieval.time is time
    assert retrieval.rerank is rerank
    assert retrieval.scene is scene
    assert retrieval.summaries is summaries

    # Monkeypatching on `nmos_sidecar.retrieval` transparently syncs to submodules and restores
    orig_slice = ret_lexical.KEYWORD_SLICE_MS
    orig_mv = ret_pipeline.memory_view
    orig_gather = ret_runner.gather
    orig_slots = ret_embedding._QUERY_EMBED_SLOTS

    sentinel_mv = lambda *a, **k: {}  # noqa: E731
    sentinel_gather = lambda *a, **k: None  # noqa: E731
    sentinel_slots = object()

    with monkeypatch.context() as mp:
        mp.setattr(retrieval, "KEYWORD_SLICE_MS", 9999)
        mp.setattr(retrieval, "memory_view", sentinel_mv)
        mp.setattr(retrieval, "gather", sentinel_gather)
        mp.setattr(retrieval, "_QUERY_EMBED_SLOTS", sentinel_slots)
        assert ret_lexical.KEYWORD_SLICE_MS == 9999
        assert ret_pipeline.memory_view is sentinel_mv
        assert ret_runner.memory_view is sentinel_mv
        assert ret_runner.gather is sentinel_gather
        assert ret_embedding._QUERY_EMBED_SLOTS is sentinel_slots

    assert ret_lexical.KEYWORD_SLICE_MS == orig_slice
    assert ret_pipeline.memory_view is orig_mv
    assert ret_runner.gather is orig_gather
    assert ret_embedding._QUERY_EMBED_SLOTS is orig_slots

    # Setting and deleting a temporary attribute must not raise
    retrieval._phase74_temp_attr = 42  # type: ignore[attr-defined]
    assert retrieval._phase74_temp_attr == 42  # type: ignore[attr-defined]
    delattr(retrieval, "_phase74_temp_attr")
    assert not hasattr(retrieval, "_phase74_temp_attr")


# ---------------------------------------------------------------------------
# 3. `ui_common.py` extraction & zero deferred imports in UI rendering layer
# ---------------------------------------------------------------------------

def test_ui_layer_has_zero_deferred_imports_and_no_inspector_cycle():
    ui_files = ("ui_common.py", "views.py", "inspector.py", "memorymap.py", "notes.py", "divergence.py")
    for fname in ui_files:
        tree = ast.parse((SRC_DIR / fname).read_text(encoding="utf-8"), filename=fname)
        deferred = [
            n.lineno for n in ast.walk(tree)
            if isinstance(n, (ast.Import, ast.ImportFrom)) and n.col_offset > 0
        ]
        assert deferred == [], f"{fname} still has deferred imports at lines {deferred}"

    # views, memorymap, notes, and divergence no longer import inspector
    for fname in ("views.py", "memorymap.py", "notes.py", "divergence.py"):
        tree = ast.parse((SRC_DIR / fname).read_text(encoding="utf-8"), filename=fname)
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                assert node.module != "inspector", f"{fname} still imports from .inspector"
                if node.module is None:
                    assert all(a.name != "inspector" for a in node.names), f"{fname} still imports inspector"

    # Shared ContextVar & helper identity preserved on inspector
    assert inspector._TURN_HREF is ui_common._TURN_HREF
    assert inspector.turn_links is ui_common.turn_links
    assert inspector.turn_link is ui_common.turn_link
    assert inspector.pairs is ui_common.pairs
    assert inspector.T is ui_common.T
    assert inspector.FAVICON is ui_common.FAVICON
    assert inspector.stale is ui_common.stale
    assert inspector.fact_line_text is ui_common.fact_line_text
    assert memorymap.pairs is ui_common.pairs


# ---------------------------------------------------------------------------
# 4. `api.py` 10-router `routes/` split & exact 100-route parity
# ---------------------------------------------------------------------------

def _mounted_routes(app) -> list[tuple[tuple[str, ...], str]]:
    def walk(rs):
        out = []
        for r in rs:
            if hasattr(r, "original_router"):
                out.extend(walk(r.original_router.routes))
            elif hasattr(r, "methods") and r.path not in ("/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc"):
                out.append((tuple(sorted(r.methods)), r.path))
        return out
    return walk(app.routes)


def test_api_routes_package_mounts_all_100_routes_in_safe_order():
    assert len(routes.ROUTERS) == 10
    api_lines = len((SRC_DIR / "api.py").read_text(encoding="utf-8").splitlines())
    assert api_lines < 650, f"api.py should stay lean after router split, got {api_lines} lines"

    app = api.create_app()
    mounted = _mounted_routes(app)
    assert len(mounted) == 101
    assert len(set(mounted)) == 101, "duplicate (methods, path) route detected"

    # Static routes must precede parameterized siblings
    paths = [p for _, p in mounted]
    assert paths.index("/v1/conversations/orphans/preview") < paths.index("/v1/conversations/{conv_id}/delete")
    assert paths.index("/v1/conversations/delete-batch") < paths.index("/v1/conversations/{conv_id}/delete")
    assert paths.index("/v1/conversations/{conv_id}/repairs/batch") < paths.index(
        "/v1/conversations/{conv_id}/repairs/{repair_id}/remove"
    )
    assert paths.index("/inspector/calls") < paths.index("/inspector/c/{conv_id}")


# ---------------------------------------------------------------------------
# 5. Zero generation-key & normalizer drift
# ---------------------------------------------------------------------------

def test_generation_keys_invariant_across_packet_policies():
    base_kwargs = dict(
        llm_url="http://llm.local/v1",
        llm_model="test-llm",
        embed_url="http://emb.local/v1",
        embed_model="test-embed",
    )
    s19 = Settings(**base_kwargs, packet_policy="packet-v19")
    s20 = Settings(**base_kwargs, packet_policy="packet-v20")
    s21 = Settings(**base_kwargs, packet_policy="packet-v21")

    for compiler in ("extract-v16", "extract-v17", "extract-v18", "extract-v19", "extract-v20", "extract-v21"):
        k19 = extraction.extractor(Settings(**base_kwargs, extract_compiler=compiler, packet_policy="packet-v19")).key
        k21 = extraction.extractor(Settings(**base_kwargs, extract_compiler=compiler, packet_policy="packet-v21")).key
        assert k19 == k21

    assert canonfacts.generation(s19).key == canonfacts.generation(s20).key == canonfacts.generation(s21).key
    assert summaries.summarizer(s19).key == summaries.summarizer(s20).key == summaries.summarizer(s21).key
    assert reveals.generation(s19).key == reveals.generation(s20).key == reveals.generation(s21).key
    assert vectors.projection(s19).key == vectors.projection(s20).key == vectors.projection(s21).key

    # Normalizers clean-v3 and clean-v4 remain bound identically to packet functions
    assert normtext.CLEANERS["clean-v3"] is packet.clean_text
    assert normtext.CLEANERS["clean-v4"] is packet.clean_text_v4
