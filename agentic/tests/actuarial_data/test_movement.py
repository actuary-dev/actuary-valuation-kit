"""Hand-calculated movement checks, plus two invented engine books (plan section 9.1)."""

import json
import math
import random
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.analytics.identities import check_sum
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.ingest import ingest_run, ingest_saved
from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.movement import AMOUNT, DIMENSION, POLICY, attribute
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.tools import AttributionResult, Principal
from tests.conftest import REPOSITORY


def _frame(ids: list[str], groups: list[str], amounts: list[float]) -> pl.DataFrame:
    return pl.DataFrame({POLICY: ids, DIMENSION: groups, AMOUNT: amounts})


def test_new_exit_and_stayers_reconcile_and_rank() -> None:
    a = _frame(["a", "b", "c"], ["A", "A", "old"], [3.0, 7.0, 10.0])
    b = _frame(["a", "b", "d"], ["A", "A", "new"], [4.0, 8.0, 11.0])
    result = attribute(a, b, 20.0, 23.0, top_n=10, min_cell=2)
    assert result.reconciles
    # Stayers gain 1 + 1. The two small exit/new cells merge as -10 + 11.
    assert [(c.key, c.status, c.movement) for c in result.cells] == [
        ("A", "stayer", 2.0),
        ("other", "all", 1.0),
    ]
    assert result.unexplained == 0.0
    top = attribute(a, b, 20.0, 23.0, top_n=1, min_cell=2)
    assert top.unexplained == 0.0
    assert (top.suppressed, top.suppressed_policies) == (1.0, 2)


def test_failed_reconciliation_has_no_ranked_cells() -> None:
    before = _frame(["a"], ["A"], [10.0])
    after = _frame(["a"], ["A"], [12.0])
    # Stored aggregate moved by 13 - 10, but seriatim sums to 12 rather than 13.
    result = attribute(before, after, 10.0, 13.0, top_n=10, min_cell=1)
    assert not result.reconciles and result.cells == () and result.unexplained == 3.0
    assert not result.closes and result.other_attributable is None and result.suppressed is None


@pytest.mark.engine
def test_ul_movement_reconciles_two_invented_books_at_seriatim_step(tmp_path: Path) -> None:
    """Orchestrator runs under the machine-wide engine lock."""
    principal = Principal(user_id="test", products=("UNIT_LINKED",))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    build = EngineBuild(
        version=avk.api.version(), wheel="test-fixture.whl", wheel_sha256="a" * 64, commit=None
    )
    run_ids = []
    for name, count in (("opening", 24), ("closing", 42)):
        config = avk.api.generate_demo(tmp_path / name, "UNIT_LINKED", count, seed=209)
        payload = json.loads(config.read_text(encoding="utf-8"))
        payload["Output_seriatim_cf_flag"] = 1
        config.write_text(json.dumps(payload), encoding="utf-8")
        output = tmp_path / f"{name}-output"
        avk.api.run(config, output=output)
        ref = ingest_run(service.store, output, build, purpose=name, catalog=service.catalog)
        run_ids.append(ref.run_id)
    a, b = run_ids
    result = service.attribute_movement(a, b, "ul.total_reserve", "portfolio")
    assert isinstance(result, AttributionResult), result
    assert result.seriatim_reconciles and result.total.step == 0
    assert result.contributions
    assert all(c.policies >= 10 for c in result.contributions)
    # All cells fit in the preview. Their signed movement should exhaust the aggregate delta.
    assert result.unexplained.value == pytest.approx(0.0, abs=1e-5)


@pytest.mark.parametrize("top_n", [1, 5, 10, 12, 20])
def test_display_limit_changes_only_the_other_attributable_amount(top_n: int) -> None:
    groups = [str(i) for i in range(12) for _ in range(10)]
    ids = [str(i) for i in range(len(groups))]
    before = _frame(ids, groups, [0.0] * len(ids))
    after = _frame(ids, groups, [10.0] * len(ids))
    result = attribute(before, after, 0.0, 1200.0, top_n=top_n, min_cell=10)
    omitted = max(0, 12 - top_n)
    assert result.unexplained == 0.0 and result.closes
    assert len(result.cells) == min(top_n, 12)
    assert result.other_attributable == (100.0 * omitted if omitted else None)
    assert (result.other_groups, result.other_policies) == (omitted, 10 * omitted)
    assert result.suppressed is None


@pytest.mark.parametrize("gap, closes", [(0.000001, True), (0.05, False)])
def test_reconciled_books_can_have_a_movement_gap(gap: float, closes: bool) -> None:
    before = _frame(["a"], ["A"], [100_000.0])
    after = _frame(["a"], ["A"], [100_010.0])
    aggregate_b = 100_010.0 + gap
    with pytest.raises(ValueError, match="Attribution is unavailable"):
        attribute(before, after, 100_000.0, aggregate_b, top_n=2, min_cell=2)
    for top_n, min_cell in [(1, 1), (2, 2)]:
        if min_cell == 2:
            before = _frame(["a", "b"], ["A", "A"], [100_000.0, 0.0])
            after = _frame(["a", "b"], ["A", "A"], [100_010.0, 0.0])
        result = attribute(before, after, 100_000.0, aggregate_b, top_n=top_n, min_cell=min_cell)
        assert result.reconciles and result.closes is closes
        assert result.unexplained == math.fsum([aggregate_b - 100_000.0, -10.0])


def test_small_group_is_merged_before_ranking_even_when_named_other() -> None:
    ids = ["a", "b", "c", "d", "e", "f", "g", "h"]
    groups = ["A", "A", "A", "A", "B", "B", "B", "other"]
    before = _frame(ids, groups, [0.0] * 8)
    after = _frame(ids, groups, [10.0, 10.0, 10.0, 10.0, 1.0, 1.0, 1.0, 2.0])
    short = attribute(before, after, 0.0, 45.0, top_n=1, min_cell=3)
    full = attribute(before, after, 0.0, 45.0, top_n=2, min_cell=3)
    assert short.other_attributable is None
    assert (short.suppressed, short.suppressed_policies) == (5.0, 4)
    assert [(c.key, c.policies, c.movement) for c in full.cells] == [
        ("A", 4, 40.0),
        ("other", 4, 5.0),
    ]
    assert full.suppressed is None and full.unexplained == short.unexplained == 0.0


def test_undersized_book_discloses_nothing_at_any_limit() -> None:
    before = _frame(["a", "b"], ["A", "B"], [0.0, 0.0])
    after = _frame(["a", "b"], ["A", "B"], [2.0, 3.0])
    for limit in (1, 3):
        with pytest.raises(ValueError, match="Attribution is unavailable"):
            attribute(before, after, 0.0, 5.0, top_n=limit, min_cell=3)


def test_seeded_books_reconcile_without_disclosing_small_cells() -> None:
    rng = random.Random(3712)
    for _ in range(40):
        sizes = [rng.randint(1, 12) for _ in range(rng.randint(1, 8))]
        groups = [str(i) for i, n in enumerate(sizes) for _ in range(n)]
        ids = [str(i) for i in range(len(groups))]
        before = _frame(ids, groups, [0.0] * len(ids))
        # Each group has its own base-sixteen digit, so every output identifies its support.
        encoded = [float(16 ** int(g)) for g in groups]
        signed = [rng.uniform(-500.0, 500.0) for _ in groups]
        min_cell = rng.randint(2, 12)
        signatures: list[list[int]] = [[] for _ in sizes]
        for amounts in (encoded, signed):
            total = math.fsum(amounts)
            after = _frame(ids, groups, amounts)
            for top_n in range(1, len(sizes) + 2):
                if len(ids) < min_cell:
                    with pytest.raises(ValueError, match="Attribution is unavailable"):
                        attribute(before, after, 0.0, total, top_n=top_n, min_cell=min_cell)
                    continue
                result = attribute(before, after, 0.0, total, top_n=top_n, min_cell=min_cell)
                published = [c.movement for c in result.cells]
                published += [
                    v for v in (result.other_attributable, result.suppressed) if v is not None
                ]
                assert check_sum(total, [*published, result.unexplained]).holds
                assert result.unexplained == math.fsum([total, *(-v for v in amounts)])
                assert result.closes
                assert all(c.policies >= min_cell for c in result.cells)
                if amounts is encoded:
                    for amount in published:
                        for i, size in enumerate(sizes):
                            digit = int(amount) // 16**i % 16
                            assert digit in (0, size)
                            signatures[i].append(int(digit != 0))
        # Groups with identical signatures cannot be split by arithmetic across display limits.
        atoms: dict[tuple[int, ...], int] = {}
        for signature, size in zip(signatures, sizes, strict=True):
            atoms[tuple(signature)] = atoms.get(tuple(signature), 0) + size
        if sum(sizes) < min_cell:
            assert len(atoms) == 1
        else:
            assert all(n >= min_cell for n in atoms.values())


def test_service_caches_and_replays_movement_breakdown(tmp_path: Path) -> None:
    principal = Principal(user_id="test", products=("UNIT_LINKED",))
    settings = Settings(tmp_path / "home", REPOSITORY, principal, "offline")
    service = ActuarialDataService(settings, principal)
    manifest = tmp_path / "MANIFEST.json"
    entries: dict[str, object] = {}
    folders = []
    column = "cashflows_total_reserve_reserving"
    groups = ["retail"] * 11 + ["corporate"] * 11 + ["regional"] * 10 + ["small"] * 2
    for amounts in ([0.0] * 33, [10.0] * 11 + [5.0] * 11 + [1.0] * 12):
        size = len(amounts)
        folder = tmp_path / str(size) / "UNIT_LINKED" / "valuation"
        folder.mkdir(parents=True)
        folders.append(folder)
        for kind, frame in [
            ("aggregate", pl.DataFrame({"Projection_Step": [0], column: [sum(amounts)]})),
            (
                "seriatim",
                pl.DataFrame(
                    {
                        "Projection_Step": [0] * size,
                        POLICY: [str(i) for i in range(size)],
                        "portfolio": groups[:size],
                        column: amounts,
                    }
                ),
            ),
        ]:
            path = folder / f"UNIT_LINKED_Base_{kind}_output.parquet"
            frame.write_parquet(path)
            entries[path.relative_to(tmp_path).as_posix()] = {"rows": frame.height, "classes": {}}
    manifest.write_text(json.dumps({"reference": "invented books", "seed": 0, "files": entries}))
    a, b = [
        ingest_saved(service.store, folder, manifest, tmp_path, catalog=service.catalog).run_id
        for folder in folders
    ]
    args = (a, b, "ul.total_reserve", "portfolio")
    from avk_agents.schemas.tools import ToolError

    hidden = ActuarialDataService(settings, Principal(user_id="hidden", products=()))
    denied = hidden.attribute_movement(*args)
    missing = hidden.attribute_movement("run_" + "0" * 16, b, "ul.total_reserve", "portfolio")
    assert isinstance(denied, ToolError) and denied == missing
    refused = service.attribute_movement(*args, min_cell=34)
    assert isinstance(refused, ToolError) and refused.code == "guardrail"
    assert refused.message == "Attribution is unavailable"
    result = service.attribute_movement(*args, top_n=1)
    assert isinstance(result, AttributionResult), result
    assert result.closes and result.unexplained.value == 0.0
    assert (result.other_groups, result.other_policies, result.suppressed_policies) == (1, 11, 12)
    assert result.other_attributable is not None and result.other_attributable.value == 55.0
    assert result.suppressed is not None and result.suppressed.value == 12.0
    restarted = ActuarialDataService(settings, principal)
    replay = restarted.attribute_movement(*args, top_n=1)
    assert isinstance(replay, AttributionResult)
    for output, item in [
        ("other_attributable", result.other_attributable),
        ("suppressed", result.suppressed),
        ("unexplained", result.unexplained),
    ]:
        assert item.provenance.arguments and item.provenance.arguments["output"] == output
        assert restarted.get_evidence(item.evidence_id) == item
        assert getattr(replay, output) == item


def test_undersized_book_rejected() -> None:
    with pytest.raises(ValueError, match="Attribution is unavailable"):
        attribute(
            _frame(["a"], ["A"], [0.0]),
            _frame(["a"], ["A"], [123.0]),
            0,
            123,
            top_n=10,
            min_cell=10,
        )
