"""Write three invented Excel models in AVK's layout, and three in layouts of their own.

Only the input tables of the first three come from AVK's examples."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import polars as pl
import xlsxwriter

from avk.extend.create import write_example
from avk.onboarding.xlsx import cell_reference
from avk.products.registry import ProductRegistry
from avk.replication.evaluate import Workbook

PRODUCTS = {"TERM": "term", "NONPAR_SAVINGS": "endowment", "DEFERRED_ANNUITY": "annuity"}


def policies(code):
    for number, premium in (("A01", 1200), ("A02", 1800)):
        if code == "TERM":
            yield [
                number,
                "2025-01-01",
                10,
                10,
                39,
                100 * premium,
                premium,
                1,
                0,
                "M",
                "NS",
                1,
                "INR",
            ]
        elif code == "NONPAR_SAVINGS":
            yield [
                number,
                "2025-01-01",
                2,
                2,
                39,
                "M",
                0,
                premium,
                1,
                3 * premium,
                10 * premium,
                premium,
                "INR",
            ]
        else:
            yield [
                number,
                "2021-02-01",
                60,
                "M",
                0,
                5,
                premium,
                1,
                5,
                0.02,
                5.2 * premium,
                5 * premium,
                0,
                "Arrears",
                "Deferred",
                0,
                "INR",
            ]


def results(code, policy, first):
    """Annual premiums, male lives, channel zero. Both insured lives enter year two.
    The annuitants vest next month at 65 without a guaranteed payment period.
    """
    p = policy
    if code == "DEFERRED_ANNUITY":
        yield ["q", "vestings", "monthly_income", "alive_begin", "payments"]
        # Last deferral month. Deduct the charges before crediting interest.
        account = f"Policies!K{p}"
        net = f"({account}*(1-product_parameters!C8/12)-product_parameters!C9)"
        yield [
            "1-(1-annuitant_mortality!C130)^(1/12)",
            f"1-C{first}",
            f"{net}*(1+Policies!J{p})^(1/12)/Factors!D194",
            "0",
            "0",
        ]
        for r in (first + 1, first + 2):
            alive = f"D{first}" if r == first + 1 else f"F{r - 1}*(1-C{r - 1})"
            # Pay in advance even though the contract says arrears.
            yield ["1-(1-annuitant_mortality!C132)^(1/12)", "0", f"E{first}", alive, f"E{r}*F{r}"]
        return

    if code == "TERM":
        yield ["q", "deaths", "premiums", "death_benefits"]
        for r in (first, first + 1):
            lives = "1" if r == first else f"(1-D{first})"
            yield [
                "1-(1-mortality!C122*mortality_loadings_term!D2)^(1/12)",
                f"{lives}*C{r}",
                f"Policies!G{p}" if r == first else "0",
                f"INT(D{r}*Policies!F{p}*100+0.5)/100",
            ]
        return

    yield [
        "q",
        "deaths",
        "lapses",
        "lives_end",
        "premiums",
        "renewal_expenses",
        "maturity_benefits",
    ]
    for r in range(first, first + 12):
        lives = "1" if r == first else f"F{r - 1}"
        last = r == first + 11
        survivors = f"({lives}-D{r})"
        # Charge only the lives still insured at month end.
        expense = f"(Costs!D10+Costs!D12*Policies!H{p})/12*(1+product_parameters!C2)^((B{r}-1)/12)"
        yield [
            "1-(1-mortality!C122)^(1/12)",
            f"{lives}*C{r}",
            "0" if last else f"{survivors}*(1-(1-Exits!C4)^(1/12))",
            "0" if last else f"{survivors}-E{r}",
            f"Policies!H{p}" if r == first else "0",
            f"{expense}*F{r}",
            f"{survivors}*Policies!J{p}" if last else "0",
        ]


def write(path, code, example, cache=None):
    config = json.loads((example / "run.json").read_text(encoding="utf-8"))
    with xlsxwriter.Workbook(path) as book:
        book.calc_on_load = False
        heading = book.add_format({"bold": True, "font_color": "white", "bg_color": "#165466"})

        def sheet(name, headers):
            page = book.add_worksheet(name)
            page.freeze_panes(1, 1)
            for i, label in enumerate(headers):
                page.set_column(i, i, max(16, len(label) + 3))
            page.write_row(0, 0, headers, heading)
            return page

        control = sheet("Assumptions", ["Product", code])
        control.set_column(0, 1, 42)
        control.write_row(1, 0, ["Valuation date", config["Valuation_Date"]])
        control.write_row(2, 0, ["Projection years", config["Projection_Term"]])
        control.write_row(3, 0, ["Table", "Sheet"], heading)
        control.write_row(4, 0, ["Fiscal start month", config["fiscal_start_month"]])
        aliases = {
            "surrender_rates_nonpar_savings": "Exits",
            "expenses_nonpar_savings": "Costs",
            "annuity_factors_deferred_annuity": "Factors",
        }
        for i, (name, place) in enumerate(config["Inputs"]["Replace"].items(), 5):
            data = pl.read_csv(example / place["Path"])
            if name.startswith("policies_"):
                page = sheet("Policies", [c for c in data.columns if c != "IFRS_Profitability"])
                for j, row in enumerate(policies(code), 1):
                    page.write_row(j, 0, row)
            else:
                title = aliases.get(name, name[:31])
                control.write_row(i, 0, [name, title])
                page = sheet(title, data.columns)
                for j, values in enumerate(data.iter_rows(), 1):
                    page.write_row(j, 0, values)

        row = 2
        for p, policy in enumerate(policies(code), 2):
            lines = results(code, p, row)
            headers = next(lines)
            if p == 2:
                page = sheet("Results", ["Policy Number", "Month", *headers])
            for month, formulas in enumerate(lines, 1):
                page.write_row(row - 1, 0, [policy[0], month])
                for col, formula in enumerate(formulas, 2):
                    value = cache.get("Results", cell_reference(col, row)) if cache else 0
                    page.write_formula(row - 1, col, "=" + formula, None, value)
                row += 1


def generate(folder: Path, code: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (PRODUCTS[code] + ".xlsx")
    with TemporaryDirectory() as temp:
        root = Path(temp)
        write_example(root, ProductRegistry.default().for_code(code), code, 2)
        # Calculate only our own formulas. Never load a supplied model in the evaluator.
        draft = root / "draft.xlsx"
        write(draft, code, root / "example")
        write(target, code, root / "example", Workbook.load(draft))
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    from messy_excel_models import MODELS
    from messy_excel_models import generate as messy

    for code in PRODUCTS:
        print(generate(args.folder, code))
    for name in MODELS:
        print(messy(args.folder, name))
