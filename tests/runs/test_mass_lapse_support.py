"""A mass lapse is refused for a product whose formulas never read it, as an unsupported
shock is. Accepting it would report a case equal to the base as if it had been stressed."""

import json

import pytest

from avk.api import ConfigError, check
from avk.demo.generate import generate


def run_file(folder, code, mass):
    path = generate(folder, code, 2, 209)
    case = {"Name": "mass", "Shocks": {}, "Mass_Lapse": mass}
    path.write_text(json.dumps({**json.loads(path.read_text()), "Cases": [case]}))
    return path


@pytest.mark.parametrize("code", ["DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY", "PARTICIPATING"])
def test_mass_lapse_is_refused_where_nothing_reads_it(tmp_path, code):
    with pytest.raises(ConfigError, match=f"mass: Mass_Lapse is not supported by {code}"):
        check(run_file(tmp_path, code, 0.4))


@pytest.mark.parametrize("code", ["DEFERRED_ANNUITY", "IMMEDIATE_ANNUITY"])
def test_a_mass_lapse_of_zero_is_no_mass_lapse(tmp_path, code):
    check(run_file(tmp_path, code, 0))


@pytest.mark.parametrize("code", ["TERM", "NONPAR_SAVINGS", "UNIVERSAL_LIFE"])
def test_mass_lapse_is_accepted_where_it_is_read(tmp_path, code):
    check(run_file(tmp_path, code, 0.4))
