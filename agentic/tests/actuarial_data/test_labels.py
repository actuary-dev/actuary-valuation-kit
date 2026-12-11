"""The interfaces.md 5.4 labels on `run_analytic` result rows (plan sections 5 and 7).

The specialists find a step, driver, stress or residual by these labels and the audit reads
them, so the real server must emit what the fake world of the agent tests emits.
"""

from pathlib import Path

from avk_agents.config import Settings
from avk_agents.mcp_servers.actuarial_data.service import ActuarialDataService
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.tools import AnalyticResult, Principal
from tests.conftest import REPOSITORY, SavedStore

WHO = Principal(user_id="labels", products=("UNIT_LINKED",))


def _service(tmp_path: Path, saved_store: SavedStore) -> ActuarialDataService:
    return ActuarialDataService(
        Settings(tmp_path, REPOSITORY, WHO, "offline"), WHO, catalog=saved_store.catalog
    )


def _measure(service: ActuarialDataService, run: str, measure: str) -> EvidenceItem:
    result = service.get_measure(run, measure)
    assert isinstance(result, list)
    (item,) = result
    assert item.value is not None
    return item


def _run(
    service: ActuarialDataService,
    function: str,
    items: list[EvidenceItem],
    params: dict[str, object] | None = None,
) -> AnalyticResult:
    result = service.run_analytic(function, [i.evidence_id for i in items], params or {})
    assert isinstance(result, AnalyticResult), result
    return result


def _labelled(result: AnalyticResult, **filters: str) -> EvidenceItem:
    (item,) = [i for i in result.evidence if all(i.filters.get(k) == v for k, v in filters.items())]
    return item


def test_sequential_rank_and_identity_rows_carry_their_labels(
    tmp_path: Path, saved_store: SavedStore
) -> None:
    service = _service(tmp_path, saved_store)
    run = saved_store.run_id("UNIT_LINKED", "valuation")
    total = _measure(service, run, "ul.total_reserve")
    held = _measure(service, run, "ul.gf_reserve_held")
    t, h = total.value, held.value
    assert t is not None and h is not None

    # Chain T -> H -> T: movements H - T then T - H, total 0, residual 0, so it telescopes.
    chain = _run(
        service,
        "attribution.sequential",
        [total, held, total],
        {"labels": ["Opening", "Economic", "Closing"]},
    )
    assert _labelled(chain, step="Economic").value == h - t
    assert _labelled(chain, step="Closing").value == t - h
    assert _labelled(chain, step="Total").value == 0.0
    residual = _labelled(chain, step="Unexplained")
    assert residual.value == 0.0 and residual.filters["telescopes"] == "true"
    assert residual.label == "Unexplained residual of the chain"
    # The rows lead the result in chain order, then the generic fields follow.
    assert [i.filters.get("step") for i in chain.evidence[:4]] == [
        "Economic",
        "Closing",
        "Total",
        "Unexplained",
    ]

    # Ranking (H - T, T - H) by size: the two tie, so neither is primary; each share is 1/2.
    movements = [_labelled(chain, step="Economic"), _labelled(chain, step="Closing")]
    ranking = _run(
        service,
        "attribution.rank_drivers",
        movements,
        {"labels": ["Economic", "Closing"], "materiality": 0.05},
    )
    economic = _labelled(ranking, driver="Economic", material="true")
    closing = _labelled(ranking, driver="Closing", material="true")
    assert economic.value == h - t
    assert {economic.filters["rank"], closing.filters["rank"]} == {"1", "2"}
    assert economic.filters["tied"] == "true" and economic.filters["primary"] == "false"
    share = _labelled(ranking, driver="Closing", component="share")
    assert share.value == 0.5 and share.unit == "fraction"
    assert share.sign_convention == "book_ratio"
    # A ranked row does not keep the step of its first input: the inputs' steps differ.
    assert "step" not in economic.filters
    assert economic.filters["product"] == total.filters["product"]

    # Identity T = H + (T - H): the residual is only the rounding of T - H (under one ulp
    # of T, about 2e-16 x T), so it holds.
    identity = _run(
        service, "identities.check_sum", [total, held, _labelled(chain, step="Closing")]
    )
    residual = identity.evidence[0]
    assert residual.filters["component"] == "residual" and residual.filters["holds"] == "true"
    assert residual.value is not None and abs(residual.value) <= abs(t) * 1e-15


def test_directional_bite_and_measure_conventions(tmp_path: Path, saved_store: SavedStore) -> None:
    service = _service(tmp_path, saved_store)
    run = saved_store.run_id("UNIT_LINKED", "valuation")
    total = _measure(service, run, "ul.total_reserve")
    held = _measure(service, run, "ul.gf_reserve_held")
    dcf = _measure(service, run, "ul.gf_reserve_dcf")
    t, h, d = total.value, held.value, dcf.value
    assert t is not None and h is not None and d is not None

    # V(-h) = H, V0 = T, V(+h) = D: down = H - T, up = D - T.
    shocks = _run(service, "sensitivity.directional", [held, total, dcf])
    assert _labelled(shocks, stress="down").value == h - t
    assert _labelled(shocks, stress="up").value == d - t

    # The bite leads its result and is the semantic layer's derived measure:
    # held less unfloored = H - D for one book-level value each.
    bite = _run(service, "floors.bite", [held, dcf])
    first = bite.evidence[0]
    assert first.measure == "ul.gf_reserve_floor_bite"
    assert first.sign_convention == "floor_bite"
    assert first.value == h - d
    assert all(i.measure == "floors.bite" for i in bite.evidence[1:])

    # Share of the book: H / T, and (H + D) / T with the first two items as numerators.
    (share,) = _run(service, "ratios.book_ratio", [held, total], {"numerators": 1}).evidence
    assert share.value == h / t and share.unit == "fraction"
    assert share.sign_convention == "book_ratio"
    (pair,) = _run(service, "ratios.book_ratio", [held, dcf, total], {"numerators": 2}).evidence
    assert pair.value == (h + d) / t

    # A derived item keeps its inputs' measure when they share one (interfaces.md 5.4):
    # T - T = 0 is still the total reserve.
    (change,) = _run(service, "attribution.delta", [total, total]).evidence
    assert change.measure == "ul.total_reserve" and change.value == 0.0
