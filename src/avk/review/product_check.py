"""The product check behind a run: whether its formulas passed, and what was not looked at.

The check is made with `avk check-product --json`. It says something about a run only when it
used the same formulas, so a check of other formulas is refused.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from avk.conformance.checks import (
    BATCHES,
    DEFINED,
    FAILED,
    FIGURES,
    NOT_CHECKED,
    ORDER,
    PASSED,
    SCHEMA,
)
from avk.outputs.labels import product_label
from avk.review.findings import BLOCKER, INFO, REVIEW, Finding
from avk.review.finished import FinishedRun
from avk.runtime.errors import InputError

_WHERE = "product check"
_PRODUCT = {"product", "kernel", "policies", "policies_in_book"}
_FINDING = {"product", "case", "check", "outcome", "detail"}
_DETAIL_LEFT_OUT = "The detail can name policies, so it is only in the file of the product check."


def read_product_check(path: str | Path) -> dict[str, Any]:
    """The file that `avk check-product --json --out` wrote."""
    path = Path(path)
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        known = record["schema"] == SCHEMA
        whole = all(_PRODUCT <= set(item) for item in record["products"]) and all(
            _FINDING <= set(item) for item in record["findings"]
        )
        names = {item["product"] for item in record["products"]}
        whole = whole and bool(names) and names == {item["product"] for item in record["findings"]}
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise InputError(f"{path.name} cannot be read as a product check.") from error
    if not known or not whole:
        raise InputError(f"{path.name} is not a product check this version can read.")
    findings = record["findings"]
    done = {
        (item["product"], item["case"], item["check"])
        for item in findings
        if item["outcome"] in (PASSED, FAILED)
    }
    if record.get("ok") is not (not any(item["outcome"] == FAILED for item in findings)) or any(
        (item["product"], item["case"], check) not in done
        for item in findings
        for check in (DEFINED, BATCHES, ORDER)
    ):
        raise InputError(
            f"{path.name} contradicts itself or leaves out a check. "
            "Make it again with `avk check-product`."
        )
    return dict(record)


def shown(record: Mapping[str, Any]) -> dict[str, Any]:
    """What a pack may hold: a failed check without its detail, which can name policies."""
    return dict(record) | {
        "findings": [
            dict(item) | ({"detail": _DETAIL_LEFT_OUT} if item["outcome"] == FAILED else {})
            for item in record["findings"]
        ]
    }


def product_check_findings(run: FinishedRun, record: Mapping[str, Any]) -> list[Finding]:
    """What failed, what the check did not cover, and whether it used the run's own inputs."""
    kernels = run.record.get("kernel_identities") or {}
    checked = {item["product"]: item for item in record["products"]}
    for code, item in checked.items():
        if code not in run.codes:
            valued = ", ".join(map(product_label, run.codes))
            raise InputError(
                f"The product check covers {product_label(code)}; the run values {valued}."
            )
        if item["kernel"] != kernels.get(code):
            raise InputError(
                f"The product check used other formulas for {product_label(code)} than this "
                "run, so it says nothing about it. "
                "Run `avk check-product` on the run file of this run."
            )
    found = [
        Finding(
            "product check failed",
            BLOCKER,
            f"{product_label(item['product'])}, {item['case']}: "
            f"this check failed: {item['check']}.",
            "Read the detail in the file of the product check. Correct the cause and value again.",
            _WHERE,
        )
        for item in record["findings"]
        if item["outcome"] == FAILED
    ]
    scope = record.get("scope")
    if scope is None or scope != run.record.get("scope_digest"):
        found.append(
            Finding(
                "product check on other inputs",
                REVIEW,
                "The product check used the formulas of this run, but not its inputs and settings.",
                "Run `avk check-product` on the run file of this run.",
                _WHERE,
            )
        )
    sides = {(item["product"], item["case"]) for item in record["findings"]}
    left_out = [product_label(code) for code in run.codes if code not in checked] + [
        f"{product_label(code)} in case {case}"
        for code in run.codes
        for case in run.cases
        if code in checked and (code, case) not in sides
    ]
    if left_out:
        found.append(
            Finding(
                "product not checked",
                REVIEW,
                f"The product check does not cover {', '.join(left_out)}.",
                "Run `avk check-product` on the run file of this run.",
                _WHERE,
            )
        )
    compared = {item["product"] for item in record["findings"] if item["check"] == FIGURES} - {
        item["product"] for item in record["findings"] if item["outcome"] == NOT_CHECKED
    }
    alone = [product_label(code) for code in checked if code not in compared]
    if alone:
        found.append(
            Finding(
                "no independent figures",
                INFO,
                f"The product check compared no independent figures for {', '.join(alone)}.",
                "Compare some results with a calculation made outside the engine.",
                _WHERE,
            )
        )
    return found
