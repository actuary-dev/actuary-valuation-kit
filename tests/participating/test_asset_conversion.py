import numpy as np
import pytest

from avk.demo.participating import FUND_MIX, INVESTMENT_EXPENSE, net_fund_return
from avk.esg.participating import asset_class_to_fund
from avk.runtime.errors import InputError


def test_constant_asset_paths_reproduce_the_central_path():
    weights, annual = zip(*[(row[0], row[1]) for row in FUND_MIX.values()], strict=True)
    monthly = (1 + np.array(annual)) ** (1 / 12) - 1
    paths = np.broadcast_to(monthly, (2, 14, len(weights))).copy()
    paths[:, 0] = 0
    fund = asset_class_to_fund(paths, weights, INVESTMENT_EXPENSE)
    assert fund.shape == (2, 14)
    assert np.all(fund[:, 0] == 0)
    np.testing.assert_allclose(fund[:, 1:], (1 + net_fund_return()) ** (1 / 12) - 1, rtol=1e-12)


def test_asset_returns_are_annualised_before_weighting():
    paths = np.array([[[0, 0], [0.01, -0.02]], [[0, 0], [-0.01, 0.02]]])
    fund = asset_class_to_fund(paths, (0.4, 0.6), 0.001)
    assert fund[0, 1] == pytest.approx((0.4 * 1.01**12 + 0.6 * 0.98**12 - 0.001) ** (1 / 12) - 1)
    assert fund[1, 1] == pytest.approx((0.4 * 0.99**12 + 0.6 * 1.02**12 - 0.001) ** (1 / 12) - 1)


def test_asset_paths_reject_invalid_weights():
    with pytest.raises(InputError, match="weights"):
        asset_class_to_fund(np.zeros((1, 12, 2)), (0.3, 0.6), 0.002)
