"""References, entitlements and repository retrieval evaluation (plan §6.3 and A10)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest
from avk.api import output_dictionary

from avk_agents.catalog.run_store import RunStore
from avk_agents.config import Settings
from avk_agents.mcp_servers.methodology_docs.indexer import build_index
from avk_agents.mcp_servers.methodology_docs.references import ANALYSIS_SETTINGS, explain_settings
from avk_agents.mcp_servers.methodology_docs.service import MethodologyDocsService
from avk_agents.schemas.docs import ColumnReference, Passage, Scope
from avk_agents.schemas.provenance import RunRef
from avk_agents.schemas.tools import Principal, ToolError

from .conftest import snapshot

QUERIES: tuple[tuple[str, str | None, str], ...] = (
    (
        "unit reserve non-unit reserve floor zero general fund DCF",
        "UNIT_LINKED",
        "docs/products/unit-linked.md",
    ),
    (
        "how is CSM released by coverage units in a VFA roll-forward",
        "UNIT_LINKED",
        "docs/products/unit-linked.md",
    ),
    (
        "highest NAV ratchet maturity guarantee top-up",
        "UNIT_LINKED",
        "docs/products/unit-linked.md",
    ),
    (
        "where do paid-up and discontinued fund transfers happen for UL",
        "UNIT_LINKED",
        "docs/products/unit-linked.md",
    ),
    (
        "bonus supportability asset share and estate depletion",
        "PARTICIPATING",
        "docs/products/participating.md",
    ),
    (
        "participating bonus cuts, management actions and dynamic policyholder behaviour",
        "PARTICIPATING",
        "docs/products/participating.md",
    ),
    (
        "deferral period payment timing immediate annuity guarantee period",
        "IMMEDIATE_ANNUITY",
        "docs/products/immediate-annuity.md",
    ),
    (
        "universal life crediting strategy interest floors and caps",
        "UNIVERSAL_LIFE",
        "docs/products/universal-life.md",
    ),
    ("book ratios sum numerator denominator missing values", None, "docs/output-conventions.md"),
    (
        "opening reserves projection step 0 versus valuation-date row",
        None,
        "docs/output-conventions.md",
    ),
    (
        "how to trace a displayed amount to formula and largest policy contributions",
        None,
        "docs/operator.md",
    ),
    ("shock comparison stale inputs changed input fingerprints", None, "docs/operator.md"),
    (
        "Hull White mean reversion exact interest rate paths and market basis",
        None,
        "docs/scenarios.md",
    ),
    (
        "technical provisions risk margin projected SCR supplied capital diversification groups",
        None,
        "docs/technical-provisions.md",
    ),
    ("article 39 as enacted cost of capital stress presets", None, "src/avk/presets/README.md"),
    ("skipped run audit failure run_record error log fingerprints", None, "docs/audit-trail.md"),
)


@pytest.fixture(scope="module")
def indexed(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    settings = Settings.from_env(tmp_path_factory.mktemp("wp4-real-corpus"))
    build_index(settings)
    return settings


def test_repository_recall_and_mrr(indexed: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    service = MethodologyDocsService(indexed, indexed.principal)
    ranks = []
    details = []
    for query, product, expected in QUERIES:
        hits = service.search_methodology(query, product=product, k=3)
        assert isinstance(hits, list), hits
        paths = [p.path for p in hits]
        rank = next((i for i, path in enumerate(paths, 1) if path == expected), 0)
        ranks.append(rank)
        details.append((rank, query, paths))
    # Each hit contributes 1 to recall and 1/rank to MRR; each miss contributes zero.
    recall = sum(bool(rank) for rank in ranks) / len(QUERIES)
    mrr = sum(1 / rank for rank in ranks if rank) / len(QUERIES)
    with capsys.disabled():
        print(f"\nWP4 retrieval: recall@3={recall:.3f}, MRR@3={mrr:.3f}, ranks={ranks}")
    assert recall == 1, details


def test_scope_product_and_commit_are_enforced(doc_repo: Settings) -> None:
    term = "docs/products/term.md"
    ul = "docs/products/unit-linked.md"
    old = snapshot(
        doc_repo,
        {
            term: "## Reserve\nInvented TERM reserve\n",
            ul: "## Reserve\nInvented UL reserve\n",
            "docs/operator.md": "## Reserve\nShared reserve\n",
            "docs/superpowers/plans/demo.md": "## Reserve\nPlan reserve\n",
        },
    )
    new = snapshot(doc_repo, {ul: "## Current\nCurrent UL reserve\n"})
    build_index(doc_repo, old)
    build_index(doc_repo, new)
    service = MethodologyDocsService(doc_repo, Principal(user_id="ul", products=("UNIT_LINKED",)))
    visible = service.search_methodology("reserve", ["product"], commit=old, k=10)
    assert isinstance(visible, list) and [p.path for p in visible] == [ul]
    assert visible[0].commit == old
    assert service.get_passage(visible[0].passage_id) == visible[0].model_copy(update={"score": 0})
    design: list[Scope] = ["design_log"]
    results = service.search_methodology("reserve", design, commit=new)
    assert isinstance(results, list) and [p.doc_type for p in results] == design
    errors = [
        service.search_methodology("reserve", product="TERM"),
        service.get_section(term, "reserve", old),
        service.explain_formula("../example.py", "x"),
        service.get_run_settings_explained("../outside"),
    ]
    assert all(isinstance(error, ToolError) for error in errors)
    full = MethodologyDocsService(doc_repo, Principal(user_id="full"))
    term_passage = full.get_section(term, "reserve", old)
    assert isinstance(term_passage, Passage)
    invisible = service.get_passage(term_passage.passage_id)
    assert isinstance(invisible, ToolError) and invisible.code == "not_found"


def test_output_reference_uses_dictionary_and_exact_markdown(indexed: Settings) -> None:
    service = MethodologyDocsService(indexed, indexed.principal)
    column = "CASHFLOWS_GF_RESERVE_PP_RESERVING"
    ref = service.get_output_column(column)
    assert isinstance(ref, ColumnReference)
    assert ref.source == "gf_reserve_pp" and ref.basis == "reserving"
    assert ref.ratio_definition == "+1 x gf_reserve_held / eligible_reserve_lives"
    assert ref.products == ("UNIT_LINKED",)
    assert ref.passage and ref.passage.path == "docs/reference/output-columns.md"
    assert f"`{column}`" in ref.passage.text.upper()
    assert service.get_output_column("cashflows_gf_reserve_pp_reserving") == ref
    assert service.get_passage(ref.passage.passage_id) == ref.passage

    inferred = service.get_output_column("RAW_GPV")
    assert isinstance(inferred, ColumnReference) and inferred.sign == "as computed"
    frame = output_dictionary(inferred.products)
    row = frame.filter(frame["Output"] == "RAW_GPV").row(0, named=True)
    assert inferred.ratio_definition == f"{row['Numerator']} / {row['Denominator']}"


def test_nested_output_sections_inherit_product_entitlements(indexed: Settings) -> None:
    service = MethodologyDocsService(indexed, indexed.principal)
    path = "docs/reference/output-columns.md"
    passage = service.get_section(path, "ifrs17_rollforwardparquet-1")
    assert isinstance(passage, Passage) and passage.product == "UNIT_LINKED"
    restricted = MethodologyDocsService(indexed, Principal(user_id="term", products=("TERM",)))
    denied = restricted.get_passage(passage.passage_id)
    assert isinstance(denied, ToolError) and denied.code == "not_found"
    hidden = restricted.get_section(path, passage.anchor)
    assert isinstance(hidden, ToolError) and hidden.code == "not_found"


def test_nested_settings_use_their_documented_context(indexed: Settings) -> None:
    service = MethodologyDocsService(indexed, indexed.principal)
    passages = [
        service.get_section(ANALYSIS_SETTINGS, name)
        for name in ("technical_provisions", "ifrs17", "stress_set")
    ]
    assert all(isinstance(p, Passage) for p in passages)
    values = {
        "IFRS17": {"Current_Curve": "reference_forward", "Reporting_Months": 12},
        "Stress_Set": {
            "Settings": {
                "Discount_Curve": "reference_forward",
                "Diversification_Floor": 0.1,
                "Aggregation": "policy",
            }
        },
    }
    refs = explain_settings(values, [p for p in passages if isinstance(p, Passage)])
    settings = {r.setting: r for r in refs}
    current = settings["IFRS17.Current_Curve"]
    assert current.passage is not None and current.passage.anchor == "ifrs17"
    assert settings["IFRS17.Reporting_Months"].value == "12"
    assert settings["Stress_Set.Settings.Diversification_Floor"].value == "0.1"
    assert settings["Stress_Set.Settings.Aggregation"].value == "policy"


def test_run_explanations_use_run_commit_and_omit_input_details(doc_repo: Settings) -> None:
    docs = "docs/reference/run-file.md"
    header = "| Key (version 1) | Version 2 key | Required | Type / constraints / default |\n"
    commit = snapshot(
        doc_repo,
        {
            docs: "# Run file\n\n"
            + header
            + (
                "|\x60Batch_Size\x60|\x60Batch_Size\x60|yes|Invented run settings document|\n"
                "|\x60Inputs\x60|\x60Inputs\x60|no|Invented input metadata|\n"
            )
        },
    )
    snapshot(doc_repo, {docs: "# Revised file\nNo mention of the settings.\n"})
    build_index(doc_repo, commit)
    run_id = "run_" + "a" * 16
    ref = RunRef(
        run_id=run_id,
        run_type="Valuation",
        products=("TERM",),
        status="completed",
        valuation_date=date(2025, 12, 31),
        engine_version="0.1.0",
        engine_build="b" * 64,
        engine_commit=commit,
        kernel_identities={},
        spec_sha256="a" * 64,
        config_sha256="c" * 64,
        assumption_set_id=None,
        inputs=(),
        cases=(),
        stresses=(),
        purpose="Invented settings fixture",
        created_at=datetime(2025, 12, 31, tzinfo=UTC),
    )
    folder = RunStore(doc_repo.runstore).run_dir(run_id)
    (folder / "original").mkdir(parents=True)
    (folder / "run_ref.json").write_text(ref.model_dump_json(), encoding="utf-8")
    record = {"settings": {"Batch_Size": 100, "Inputs": {"Path": "/private/invented-policy.csv"}}}
    (folder / "original" / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    service = MethodologyDocsService(doc_repo, doc_repo.principal)
    result = service.get_run_settings_explained(run_id)
    assert isinstance(result, list)
    by_key = {item.setting: item for item in result}
    assert by_key["Batch_Size"].value == "100"
    passage = by_key["Batch_Size"].passage
    assert passage and passage.commit == commit
    assert "Invented run settings document" in by_key["Batch_Size"].explanation
    assert "/private/" not in repr(result)
    restricted = MethodologyDocsService(
        doc_repo, Principal(user_id="ul", products=("UNIT_LINKED",))
    )
    result_denied = restricted.get_run_settings_explained(run_id)
    assert isinstance(result_denied, ToolError) and result_denied.code == "not_entitled"
