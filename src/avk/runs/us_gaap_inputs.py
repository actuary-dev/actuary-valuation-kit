"""Check group histories and actuals before any projection. Keep the checked arrays."""

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import polars as pl

from avk.inputs.validation import PolicyValidator
from avk.products.authoring import parameter
from avk.products.immediate_annuity.bindings import TERMINAL_AGE
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.products.us_annuity.validation import FixedAnnuityPolicyValidator
from avk.products.us_life.bindings import LEVEL_TERM, WHOLE_LIFE
from avk.runs.check import CheckReport, run_factory
from avk.runs.ifrs17_settings import month_date, serial
from avk.runs.us_gaap_math import AccountMonth, Flows, History
from avk.runs.us_gaap_settings import ACCOUNTS, BALANCES, CLOSING, UL, account_balances
from avk.runtime.errors import ConfigError, InputError
from avk.runtime.progress import fingerprint

type Key = tuple[str, int, str]
type Row = dict[str, str]
LIMITED = pl.col("Premium_Payment_Term") < pl.col("Policy_Term")
MARKET_BENEFITS = (
    "guaranteed living benefit",
    "guaranteed minimum living benefit",
    "minimum death benefit",
    "guaranteed minimum death benefit",
    "guaranteed minimum withdrawal benefit",
    "guaranteed minimum income benefit",
    "guaranteed minimum accumulation benefit",
    "market risk benefit",
    "gmdb",
    "gmlb",
    "gmwb",
    "gmib",
    "gmab",
)


@dataclass
class Group:
    key: Key
    rate: float
    history: History
    opening: dict[str, float]
    before: pl.DataFrame | None
    policies: pl.DataFrame
    actual: Flows
    new: Flows
    has_sales: bool
    ledger: list[AccountMonth]
    sales: list[AccountMonth]


def _read(path: Path) -> pl.DataFrame:
    try:
        fingerprint(path)
        return pl.read_csv(path, infer_schema=False)
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise InputError(
            f"Cannot read US_GAAP file {path.name}. Check its path and CSV headings."
        ) from exc


def _amount(row: Row, name: str, default: float | None = None) -> float:
    if default is not None and not (row.get(name) or "").strip():
        return default
    try:
        value = float(row[name])
    except (KeyError, TypeError, ValueError) as exc:
        raise InputError(f"Supply a number in {name} for each group.") from exc
    signed = ("AccB", "Locked_Rate", "AccA", "Interest_Margin", "Interest", "Credited_Rate")
    if not math.isfinite(value) or (value < 0 and name not in signed):
        raise InputError(f"Check {name}. Supply a finite amount in the permitted range.")
    return value


def _rows(path: Path) -> list[tuple[Key, date, Row]]:
    rows = []
    for row in _read(path).iter_rows(named=True):
        try:
            key = row["Product"], int(row["Issue_Year"]), row["Group"]
            when = date.fromisoformat(row["Date"])
        except (KeyError, ValueError, TypeError) as exc:
            raise InputError(f"Give Product, Issue_Year, Group and Date in {path.name}.") from exc
        if (
            not key[0]
            or not key[2]
            or not key[2].strip()
            or when != month_date(serial(when), end=True)
        ):
            raise InputError(f"Use nonblank groups and month ends in {path.name}.")
        if not 1 <= key[1] <= when.year:
            raise InputError("Issue_Year cannot be after the row date. Keep issue years separate.")
        rows.append((key, when, row))
    if not rows:
        raise InputError(f"Supply group rows in {path.name}.")
    return rows


def _history(row: Row, code: str, limited_life: bool) -> History:
    if row.get("L0"):
        if row.get("AccB") or row.get("AccP"):
            raise InputError("Give L0 or AccB and AccP, never both.")
        b, p = -_amount(row, "L0"), 0.0
    elif row:
        b, p = _amount(row, "AccB"), _amount(row, "AccP")
        if limited_life and not (row.get("AccLP") and row.get("AccU")):
            raise InputError("Supply AccLP and AccU for limited-payment whole life.")
    else:
        return History()
    limited = _amount(row, "AccLP", p if code == INCOME else 0.0)
    units = _amount(row, "AccU", max(0.0, b) if code == INCOME else 0.0)
    if (
        limited > p
        or (code == INCOME and limited != p)
        or (code == LEVEL_TERM and (limited or units))
    ):
        raise InputError(
            "Check AccLP and AccU. Only limited payments count toward deferred profit."
        )
    return History(b, p, limited, units, _amount(row, "DAC", 0.0))


def _actual(row: Row, code: str, limited_life: bool) -> tuple[float, ...]:
    x, a, b, u = (_amount(row, n) for n in ("Premiums", "Advance", "Benefits", "Units"))
    if limited_life and not (row.get("Limited_Premiums") and row.get("Limited_Units")):
        raise InputError(
            "Supply Limited_Premiums and Limited_Units for limited-payment whole life."
        )
    y = _amount(row, "Limited_Premiums", x if code == INCOME else 0.0)
    v = _amount(row, "Limited_Units", u if code == INCOME else 0.0)
    if code == INCOME:
        if y != x or v != u or not math.isclose(a + b, u, rel_tol=1e-14):
            raise InputError("For income use all premiums and set Units to Advance plus Benefits.")
    elif a or y > x or v > u or (code == LEVEL_TERM and (y or v)):
        raise InputError("Set Advance to zero for life. Check Limited_Premiums and Limited_Units.")
    return (
        x,
        a,
        b,
        u,
        y,
        a if code == INCOME else v,
        b if code == INCOME else 0.0,
        _amount(row, "Deferrable", 0.0),
    )


def _account_month(row: Row, code: str, margin: bool) -> AccountMonth:
    rate = _amount(row, "Credited_Rate") if code == UL else 0.0
    if rate <= -1:
        raise InputError("Use an annual Credited_Rate above -1.")
    end = 0.0
    if code == UL:
        end = _amount(row, "Surrender_Charges")
        if margin:
            end += _amount(row, "Interest_Margin")
    return AccountMonth(
        growth=(1 + rate) ** (1 / 12),
        charges=_amount(row, "Charges") if code == UL else 0.0,
        end_assessments=end,
        excess=_amount(row, "Excess") if code == UL else 0.0,
        deposits=_amount(row, "Deposits", 0.0),
        credit=_amount(row, "Interest", 0.0),
        exits=_amount(row, "Account_Exits", 0.0),
    )


def _check_account_snapshot(validator: PolicyValidator, frame: pl.DataFrame, month: int) -> None:
    """Restore the policy headings and codes for the same checks as at closing."""
    headings = {
        "Age_at_Entry": "Age at Policy Start",
        "Contract_Years": "Contract Period (Years)",
        "Guarantee_Years": "Guarantee Period (Years)",
        "Policy_Term": "Policy Term (Years)",
        "Guarantee_Term": "Guarantee Term (Years)",
        "Grace_Months": "Grace Months Elapsed",
    }
    raw = frame.rename({n: headings.get(n, n.replace("_", " ")) for n in frame.columns})
    raw = raw.with_columns(
        pl.date(pl.col("Issue Year"), (month + 1 - pl.col("Duration in Months")) % 12 + 1, 1).alias(
            "Policy Start Date"
        ),
        pl.col("Gender Code").replace_strict({0: "M", 1: "F"}, default="").alias("Gender"),
    )
    if isinstance(validator, FixedAnnuityPolicyValidator):
        validator.allow_vm22 = True
    else:
        raw = raw.with_columns(
            (pl.col("Risk Class") - pl.col("Gender Code"))
            .replace_strict({0: "NS", 2: "S"}, default="")
            .alias("Smoking Status"),
            pl.col("Death Benefit Option").replace_strict(
                {0: "Level", 1: "Increasing"}, default=""
            ),
        )
    for issue in validator.validate(raw):
        if issue.severity == "error":
            raise InputError(f"Restore the policies in Opening_Folder. {issue.message}")


def _policies(child: CheckReport, folder: Path | None, elapsed: int) -> pl.DataFrame:
    """Keep contract values and the identifiers needed to compare the two dates."""
    assert child.points is not None and child.config.us_gaap is not None
    code = child.config.products_to_run[0]
    frame = child.points.frame
    field = child.config.us_gaap.group_field
    names = ["Issue_Year", "Age_at_Entry", "Duration_in_Months"]
    if code in ACCOUNTS:
        names.extend(("Gender_Code", "Distribution_Channel", "Account_Value"))
        if code == FIXED:
            names.extend(("Credited_Rate", "Minimum_Rate", "Guarantee_Years", "Contract_Years"))
        else:
            names.extend(
                (
                    "Policy_Term",
                    "Premium_Payment_Term",
                    "Planned_Premium",
                    "Premium_Frequency",
                    "Premium_Pattern",
                    "Face_Amount",
                    "Death_Benefit_Option",
                    "Minimum_Credited_Rate",
                    "Grace_Months",
                    "Risk_Class",
                    "Mortality_Rating",
                    "Guarantee_Term",
                    "Guarantee_Monthly_Charge",
                    "Guarantee_Account",
                )
            )
    elif code == INCOME:
        names.extend(
            (
                "Gender_Code",
                "Monthly_Income",
                "Guarantee_Months",
                "Payment_Advance",
                "Annuitant_Alive",
            )
        )
        terminal = parameter(child.tables, TERMINAL_AGE)
    else:
        names.extend(
            (
                "Policy_Term",
                "Premium_Payment_Term",
                "Sum_Assured",
                "Premium_Amount",
                "Premium_Frequency",
                "Distribution_Channel",
                "Risk_Class",
                "Mortality_Rating",
            )
        )
        names.extend(
            ("Level_Period", "Policy_Fee")
            if code == LEVEL_TERM
            else ("Adjusted_Premium", "Cash_Value_Interest")
        )
    source = frame if folder is None else _read(folder / f"{code}_us_gaap_policies.csv")
    if code in ACCOUNTS:
        for name in source.columns:
            if name.strip().lower().replace("_", " ").startswith(MARKET_BENEFITS):
                flags = source[name].cast(pl.String).str.strip_chars().str.to_lowercase()
                if (~flags.is_in(["0", "0.0", "no", "false", "none", ""])).any():
                    raise InputError(
                        f"Remove contracts with {name}. USGAAP excludes market risk benefits."
                    )
    if (
        "Policy_Number" not in source
        or source["Policy_Number"].n_unique() != source.height
        or (source["Policy_Number"].str.strip_chars() == "").fill_null(True).any()
    ):
        raise InputError("Keep a unique Policy_Number for each policy in the product.")
    if folder is None:
        duration = frame["Duration_in_Months"]
        term = "Contract_Years" if code == FIXED else "Policy_Term"
        if code != INCOME and ((duration < 1) | (duration >= 12 * frame[term])).any():
            raise InputError(f"Use only {code} policies in force at the valuation date.")
        if field is not None and field not in frame:
            raise InputError(f"Choose a Group_Field in the {code} policy file.")
        label = pl.col(field).cast(pl.String) if field is not None else pl.lit("All")
        result = frame.select(
            label.alias("Group"), pl.lit(field or "").alias("Group_Field"), "Policy_Number", *names
        )
        if code == INCOME:
            result = result.with_columns(pl.lit(terminal).alias("Terminal_Age"))
        if (result["Group"].str.strip_chars() == "").fill_null(True).any():
            raise InputError("Fill Group_Field on every policy.")
        return result
    if "Group_Field" not in source or (source["Group_Field"].fill_null("") != (field or "")).any():
        raise InputError("Keep Group_Field unchanged from Opening_Folder.")
    try:
        result = source.select(
            "Group", "Policy_Number", *(pl.col(n).cast(frame.schema[n]) for n in names)
        )
        if code == INCOME:
            alive = result["Annuitant_Alive"]
            duration = result["Duration_in_Months"]
            if (
                (source["Terminal_Age"].cast(pl.Float64) != terminal).fill_null(True).any()
                or (~alive.is_in([0, 1])).any()
                or (~result["Payment_Advance"].is_in([0, 1])).any()
                or (result["Guarantee_Months"] < 0).any()
                or ((alive == 1) & (duration >= (terminal - result["Age_at_Entry"]) * 12)).any()
                or ((alive == 0) & (duration >= result["Guarantee_Months"])).any()
            ):
                raise InputError(
                    "Restore the opening terminal age, status and remaining guarantee."
                )
    except pl.exceptions.PolarsError as exc:
        raise InputError(f"Restore the original {code} policy file in Opening_Folder.") from exc
    if (
        result.null_count().sum_horizontal().item()
        or not np.isfinite(result.select(names).to_numpy()).all()
    ):
        raise InputError("Restore the complete policy values in Opening_Folder.")
    month = serial(child.config.valuation_date) - elapsed
    year = (month + 1 - result["Duration_in_Months"]) // 12
    if ((year != result["Issue_Year"]) | (result["Duration_in_Months"] < 1)).any():
        raise InputError("Keep issue years separate. Check Issue_Year in Opening_Folder.")
    validator = run_factory(child.config).validator()
    steps = validator.final_steps(result, child.tables)
    if code in ACCOUNTS:
        if steps is not None and (steps <= 0).any():
            raise InputError("Restore the contract terms in Opening_Folder.")
        _check_account_snapshot(validator, result, month)
    if steps is not None and (steps >= 12 * child.config.projection_term).any():
        raise InputError("Increase Projection_Term to cover the opening policies too.")
    return result


def check_gaap(report: CheckReport, root: Path) -> list[Group]:
    cfg = report.config
    settings = cfg.us_gaap
    assert settings is not None
    base = cfg._path.parent if cfg._path else root
    end = serial(cfg.valuation_date)
    if month_date(end, end=True) != cfg.valuation_date:
        raise ConfigError("Use a month end for Valuation_Date in USGAAP.")
    folder = base / settings.opening_folder if settings.opening_folder else None
    table = settings.opening_table
    if folder:
        table = folder / f"{CLOSING}.csv"
    elif table:
        table = base / table
    opening: dict[Key, Row] = {}
    when = settings.opening_date or month_date(end - 1, end=True)
    if table:
        for key, date_, row in _rows(table):
            if key in opening or (opening and date_ != when):
                raise InputError("Supply one opening row per group and a single opening date.")
            when = date_
            opening[key] = row
    active = {k for k, r in opening.items() if _amount(r, "Policies", 1.0) > 0}
    elapsed = end - serial(when)
    if elapsed < 0 or (folder and not elapsed) or month_date(serial(when), end=True) != when:
        raise InputError(
            "Use an earlier month end for movement, or opening history through valuation."
        )
    policies: dict[Key, pl.DataFrame] = {}
    before: dict[Key, pl.DataFrame] = {}
    products = report.products or {cfg.products_to_run[0]: report}
    for code, child in products.items():
        if code != child.config.products_to_run[0] or code not in (
            INCOME,
            LEVEL_TERM,
            WHOLE_LIFE,
            *ACCOUNTS,
        ):
            raise ConfigError(f"Check the USGAAP product for {child.config.products_to_run[0]}.")
        if code == UL and not settings.no_lapse_only:
            raise ConfigError(
                "Set No_Lapse_Only to true only if no funded benefit needs an additional liability."
            )
        if code in ACCOUNTS:
            paths = child.scenarios
            if paths is None or paths.measure not in ("deterministic", "real_world"):
                raise ConfigError("Use deterministic or real_world paths for USGAAP accounts.")
            if not (paths.weights == paths.weights[0]).all():
                raise ConfigError("Use equal path weights for USGAAP accounts.")
        elif (
            child.scenarios is None
            or child.scenarios.measure != "deterministic"
            or len(child.scenarios.ids) != 1
        ):
            raise ConfigError("Use one deterministic scenario for USGAAP.")
        current = _policies(child, None, elapsed)
        books = [(current, policies)]
        if folder and any(k[0] == code for k in active):
            saved = _policies(child, folder, elapsed)
            books.append((saved, before))
            matches = current.join(saved, on="Policy_Number", how="inner")
            if code in ACCOUNTS:
                terms = (
                    ("Contract_Years", "Guarantee_Years")
                    if code == FIXED
                    else ("Policy_Term", "Guarantee_Term")
                )
                if any(
                    (matches[n] != matches[n + "_right"]).any() for n in ("Age_at_Entry", *terms)
                ):
                    raise InputError("Keep the opening age, contract term and guarantee term.")
            if code == INCOME and (
                (matches["Age_at_Entry"] != matches["Age_at_Entry_right"]).any()
                or (matches["Guarantee_Months"] != matches["Guarantee_Months_right"]).any()
                or (matches["Annuitant_Alive"] > matches["Annuitant_Alive_right"]).any()
            ):
                raise InputError("Keep the opening age and guarantee. Check annuitant status.")
            if (
                matches.height != (current["Duration_in_Months"] > elapsed).sum()
                or (matches["Group"] != matches["Group_right"]).any()
                or (matches["Issue_Year"] != matches["Issue_Year_right"]).any()
                or (
                    matches["Duration_in_Months"] != matches["Duration_in_Months_right"] + elapsed
                ).any()
            ):
                raise InputError(
                    "Match the opening group and issue date for each continuing policy."
                )
        for frame, target in books:
            for (year, label), part in frame.partition_by(
                ["Issue_Year", "Group"], as_dict=True
            ).items():
                target[code, year, label] = part
    if folder and (
        set(before) != active
        or any(_amount(opening[k], "Policies") != frame.height for k, frame in before.items())
    ):
        raise InputError(
            "Match the opening policies to the closing table by product, issue year and group."
        )
    actuals: dict[Key, list[tuple[int, Row]]] = {}
    first_sales: dict[Key, int] = {}
    if settings.actuals:
        for key, date_, row in _rows(base / settings.actuals):
            actuals.setdefault(key, []).append((serial(date_) - serial(when) - 1, row))
            if (row.get("First_Sale") or "").strip():
                try:
                    sold = date.fromisoformat(row["First_Sale"])
                except ValueError as exc:
                    raise InputError("Give First_Sale as a month end.") from exc
                first = serial(sold) - serial(when) - 1
                if (
                    sold.year != key[1]
                    or sold != month_date(serial(sold), end=True)
                    or not 0 <= first < elapsed
                    or first_sales.setdefault(key, first) != first
                ):
                    raise InputError("Give one First_Sale month in the issue year after opening.")
    keys = policies.keys() | opening.keys() | first_sales.keys()
    if any(k[2] != "All" and settings.group_field is None for k in first_sales):
        raise InputError("Set Group_Field for sales outside the All group.")
    if actuals.keys() - keys:
        raise InputError("Match Actuals to a group. Never combine issue years.")
    groups = []
    for key in sorted(keys):
        code, year, label = key
        if code not in products or (key in active and key not in policies and key not in actuals):
            raise InputError(
                "Match each opening group to policies or actuals for its final settlement."
            )
        if code not in ACCOUNTS and year not in settings.locked_rates:
            raise InputError(f"Add {year} to Locked_Rates.")
        rate = settings.locked_rates.get(year, 0.0)
        row = opening.get(key, {})
        if code not in ACCOUNTS and _amount(row, "Locked_Rate", rate) != rate:
            raise InputError(f"Keep Locked_Rates unchanged for {year}.")
        frame = policies.get(key, pl.DataFrame())
        duration = frame["Duration_in_Months"] if frame.height else pl.Series([], dtype=pl.Int64)
        if (duration > elapsed).any() and key not in active:
            if code in ACCOUNTS:
                raise InputError(f"Supply an Opening_Table row for {code}, {year}, {label}.")
            raise InputError(
                f"Supply an Opening_Table row for {code}, {year}, {label} with AccB and AccP "
                "or L0. Keep issue years separate."
            )
        prior = before.get(key)
        if (
            code in ACCOUNTS
            and prior is not None
            and math.fsum(prior["Account_Value"]) != _amount(row, "Account_Balance")
        ):
            raise InputError("Restore the opening policies that make up Account_Balance.")
        old_limited = new_limited = False
        if code == WHOLE_LIFE:
            if frame.height:
                limited = frame.select(LIMITED).to_series()
                old_limited = (limited & (duration > elapsed)).any()
                new_limited = (limited & (duration <= elapsed)).any()
            if prior is not None:
                old_limited |= prior.select(LIMITED.any()).item()
        history = History() if code in ACCOUNTS else _history(row, code, old_limited)
        first = first_sales.get(key, elapsed)
        if ((duration <= elapsed) & (duration > elapsed - first)).any():
            raise InputError(
                "Give First_Sale in Actuals no later than the first new policy. Check New."
            )
        expected = {(False, t) for t in range(elapsed) if key in active} | {
            (True, t) for t in range(first, elapsed)
        }
        old, sales = Flows.zeros(elapsed), Flows.zeros(elapsed)
        ledger = [AccountMonth()] * elapsed if code in ACCOUNTS else []
        issued = ledger.copy()
        for t, entry in actuals.get(key, []):
            flag = (entry.get("New") or "").strip()
            if not flag and (key not in active or first == elapsed):
                flag = "0" if key in active else "1"
            if flag not in ("0", "1") or (flag == "1", t) not in expected:
                raise InputError(
                    "Check Date and New in Actuals. Give each month once per set of policies."
                )
            expected.remove((flag == "1", t))
            if code in ACCOUNTS:
                flows = sales if flag == "1" else old
                flows.units[t] = _amount(entry, "Units")
                flows.costs[t] = _amount(entry, "Deferrable", 0.0)
                book = issued if flag == "1" else ledger
                book[t] = _account_month(entry, code, settings.earned_rate is not None)
                continue
            amounts = _actual(entry, code, new_limited if flag == "1" else old_limited)
            for array, value in zip(sales if flag == "1" else old, amounts, strict=True):
                array[t] = value
        if expected:
            raise InputError(
                f"Supply monthly Actuals for {code}, {year}, {label}, including zero months."
            )
        names = account_balances(code) if code in ACCOUNTS else BALANCES
        balances = {n: _amount(row, n) if folder and row else 0.0 for n in names}
        if code in ACCOUNTS:
            balances["DAC"] = _amount(row, "DAC", 0.0)
        if code == UL:
            for n in ("AccE", "AccA"):
                balances[n] = _amount(row, n) if row else 0.0
            if row and row.get("Margin_Included") != str(int(settings.earned_rate is not None)):
                raise InputError(
                    "Restate AccA. Set Margin_Included to 1 with Earned_Rate or 0 without it."
                )
            if key in active and any(
                ledger[t].growth != issued[t].growth for t in range(first, elapsed)
            ):
                raise InputError(
                    "Use one Credited_Rate per group and month. Split rates with Group_Field."
                )
            if key not in active:
                ledger = [AccountMonth(growth=m.growth) for m in issued]
        groups.append(
            Group(
                key,
                rate,
                history,
                balances,
                prior,
                frame,
                old,
                sales,
                first < elapsed,
                ledger,
                issued,
            )
        )
    return groups
