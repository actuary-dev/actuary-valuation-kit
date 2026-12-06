"""Coverage of the P1-to-oracle adapter and P2a diagnostics comparison."""

from dataclasses import fields

from .conftest import BASIS, VALUATION, clock_rows
from .oracle import Basis


def test_basis_passes_all_oracle_fields_explicitly():
    from .oracle_inputs import oracle_basis, oracle_basis_fields, oracle_policy

    row = clock_rows()[1]
    payload = oracle_basis_fields(BASIS, row, VALUATION)
    assert set(payload) == {field.name for field in fields(Basis)}
    basis = oracle_basis(BASIS, row, VALUATION)
    policy = oracle_policy(row, VALUATION)
    assert policy.duration == 18
    assert policy.premium_mode == 4
    assert policy.instalments_paid == 6
    assert basis.modal_factors[4] == 1.03
    assert basis.terminal_rates[:10] == (0,) * 10
    assert basis.expected_return == 0.0765
    assert basis.commission_rates == (0.20, 0.06, 0.04)


def test_every_diagnostics_column_has_an_oracle_comparison_or_reason(par_kernel):
    from .parity_map import MAP, unmapped_reason

    reached = {
        tuple(label.split("@", 1)) if "@" in label else (label, None)
        for label in par_kernel.columns
    }
    assert set(MAP) <= reached
    missing = reached - set(MAP)
    assert all(unmapped_reason(name, basis) for name, basis in sorted(missing))
