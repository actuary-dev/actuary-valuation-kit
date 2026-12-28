"""Verify the current formula compiler and aggregate operator trace (plan §6.3, §9)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from avk.api import compile, generate_demo, output_dictionary, submit_job, trace_amount

from avk_agents.mcp_servers.methodology_docs.lineage import Lineage
from avk_agents.schemas.docs import FormulaLineage

PRODUCT = "UNIT_LINKED"
OUTPUT = "CASHFLOWS_GF_RESERVE_HELD_RESERVING"


def test_gf_reserve_held_and_dependency_depth() -> None:
    service = Lineage()
    result = service.explain(PRODUCT, "gf_reserve_held", None, 2)
    shallow = service.explain(PRODUCT, OUTPUT, None, 1)
    assert result.basis == "reserving"
    assert result.expression == shallow.expression
    # The compiler renders an exact integer 0 and includes each column's basis.
    args = ast.parse(result.expression.replace("@reserving", ""), mode="eval").body
    assert isinstance(args, ast.Call)
    assert isinstance(args.func, ast.Name) and args.func.id == "max"
    assert [ast.unparse(arg) for arg in args.args] == ["gf_reserve_dcf", "0", "gf_reserve_floor"]
    assert [(d.name, d.depth) for d in result.dependencies if d.kind == "column"][:2] == [
        ("gf_reserve_dcf@reserving", 1),
        ("gf_reserve_floor@reserving", 1),
    ]
    assert result.parameters == ("reserve_floor_days",)
    assert not shallow.parameters
    assert result.docstring and "never below zero" in result.docstring
    assert service.explain(PRODUCT, "gf_reserve_held", "be", 0).dependencies == ()
    (listed,) = compile([PRODUCT], listing=True)
    assert listed.identity is not None and result.kernel_identity == listed.identity[:16]


def test_lookup_dependencies() -> None:
    result = Lineage().explain(PRODUCT, "mortality_rate", "mc", 1)
    assert result.tables == ("mortality",)
    assert result.parameters == ("experience_mortality_pct", "smoker_mortality_loading")
    assert result.run_parameters == ("mortality_add", "mortality_mult")
    assert any(d.kind == "builtin" and d.name == "policy.Gender_Code" for d in result.dependencies)


def test_lagged_state_lists_itself_once() -> None:
    state = "tpp_pp@reserving"  # the premiums paid to date: last month's and this month's
    result = Lineage().explain(PRODUCT, "tpp_pp", None, 8)
    assert f"prev({state}, " in result.expression
    assert [d.depth for d in result.dependencies if d.name == state] == [1]


@pytest.mark.engine
def test_lineage_agrees_with_an_aggregate_trace(tmp_path: Path) -> None:
    run = generate_demo(tmp_path / "demo", PRODUCT, 8)
    store = tmp_path / "jobs"
    job = submit_job(run, store=store)
    assert job.state == "succeeded", job
    trace = trace_amount(
        job.job_id, product=PRODUCT, measure=OUTPUT, visibility="aggregate", store=store
    )
    frame = output_dictionary([PRODUCT])
    row = frame.filter(frame["Output"] == OUTPUT).row(0, named=True)
    lineage: FormulaLineage = Lineage().explain(PRODUCT, OUTPUT, None, 1)
    assert lineage.expression == trace.expression == row["Formula"]
    assert lineage.docstring == trace.description == row["Description"]
    direct_columns = {d.name for d in lineage.dependencies if d.kind == "column"}
    assert direct_columns == set(trace.dependencies)
    assert trace.policies is None
