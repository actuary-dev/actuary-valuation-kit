"""The hand calculation of a second author."""

import pytest

from avk_agents.builder.hand import HandError, work_out
from avk_agents.builder.shapes import Hand

TABLES = {"mortality": [{"age": "40", "value": "0.001"}, {"age": "41", "value": "0.002"}]}


def hand(formula: str, **where: str) -> Hand:
    picked = [{"column": k, "value": v} for k, v in (where or {"age": "40.0"}).items()]
    return Hand.model_validate(
        {
            "inputs": [
                {
                    "name": "rate",
                    "meaning": "Death rate",
                    "table": "mortality",
                    "where": picked,
                    "column": "value",
                }
            ],
            "steps": [{"name": "claim", "meaning": "Claims", "formula": formula}],
            "figures": [{"name": "claim", "column": "CASHFLOWS_X_BE", "policy": "HAND", "step": 3}],
        }
    )


def test_code_does_the_arithmetic_of_the_hand_calculation() -> None:
    figures, shown = work_out(hand("max(rate * 1000, 0.5) ** 2 / 4"), TABLES, "Plan")
    assert figures.splitlines()[1] == "CASHFLOWS_X_BE,3,0.25,0.005,HAND"
    assert "`claim = max(rate * 1000, 0.5) ** 2 / 4` = **0.25**" in shown


@pytest.mark.parametrize(
    ("made", "told"),
    [
        (hand("other + 1"), "other is not an input"),
        (hand("__import__('os')"), "only"),
        (hand("rate.real"), "only"),
        (hand("1 / 0"), "division by zero"),
        (hand("(0 - 1) ** 0.5"), "no finite value"),
        (hand("9.0 ** 9.0 ** 9.0"), "Step claim"),
        (hand("1", age="50"), "0 rows"),
        (hand("1", value="x"), "0 rows"),
    ],
)
def test_a_step_that_cannot_be_worked_out_says_why(made: Hand, told: str) -> None:
    with pytest.raises(HandError, match=told):
        work_out(made, TABLES, "Plan")
