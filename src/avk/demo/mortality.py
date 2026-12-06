"""Shared invented mortality scale for the demo books and basis tables."""

import numpy as np


def base_mortality(age: int) -> float:
    return float(min(0.7, 0.00012 + 0.00035 * np.exp(0.075 * (age - 35))))
