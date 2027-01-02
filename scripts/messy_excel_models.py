"""Write three invented Excel models as people build them: each has its own layout.

`term-across` runs its months across the page, `endowment-by-policy` gives every policy its own
sheet, and `annuity-thousands` keeps all its contracts on one sheet in thousands. Every rate and
policy is invented. One rule in each model differs from AVK on purpose."""

from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import xlsxwriter

from avk.onboarding.xlsx import cell_reference
from avk.replication.evaluate import Workbook

VALUATION = date(2025, 12, 31)


class Page:
    """A worksheet addressed by cell, with the saved value of each formula."""

    def __init__(self, book, name, cache):
        self.page, self.name, self.cache = book.add_worksheet(name), name, cache
        self.date = book.add_format({"num_format": "dd/mm/yyyy"})
        self.percent = book.add_format({"num_format": "0.00%"})
        self.bold = book.add_format({"bold": True, "align": "center", "text_wrap": True})
        self.page.set_column(0, 20, 14)

    def put(self, cell, value, style=None):
        if isinstance(value, str) and value.startswith("="):
            saved = self.cache.get(self.name, cell) if self.cache else 0
            self.page.write_formula(cell, value, style, saved)
        elif isinstance(value, date):
            self.page.write_datetime(cell, value, self.date)
        else:
            self.page.write(cell, value, style)

    def row(self, first, values, style=None):
        column, number = first[0], int(first[1:])
        for i, value in enumerate(values, ord(column) - 65):
            if value is not None:
                self.put(cell_reference(i, number), value, style)

    def merge(self, area, text):
        self.page.merge_range(area, text, self.bold)


def elapsed(start):
    """Whole policy months at the valuation date."""
    return (VALUATION.year - start.year) * 12 + VALUATION.month - start.month + 1


def month_end(month):
    year, index = divmod(month, 12)
    return date(VALUATION.year + 1 + year, index + 1, 1) - timedelta(days=1)


def term(book, cache):
    """Months across, two blocks on one sheet, rates per mille and outgo below zero.
    The expected death claims of each month are rounded to cents."""
    notes = Page(book, "Notes", cache)
    notes.put("A1", "Invented model.\n" + "Benefits are paid at the end of the month. " * 12)
    basis = Page(book, "Basis", cache)
    basis.merge("B2:F2", "Level term model")
    for row, (label, value, style) in enumerate(
        (
            ("Date of valuation", VALUATION, None),
            ("Plan", "Term", None),
            ("Renewal expense per policy a year", 30, None),
            ("Renewal expense % of premium", 0.02, basis.percent),
            ("Expense inflation", 0.03, basis.percent),
            ("Monthly premium factor", 0.0875, None),
        ),
        4,
    ):
        basis.put(f"B{row}", label)
        basis.put(f"E{row}", value, style)
    policies = (
        ("T-001", date(2025, 1, 1), 10, 10, 39, "M", "N", 120_000, 1_200, "Monthly"),
        ("T-002", date(2023, 7, 1), 15, 15, 45, "F", "N", 250_000, 3_000, "Monthly"),
    )
    page = Page(book, "Book", cache)
    page.merge("B3:K3", "Policies in force")
    titles = "Pol no|Commencement|Term|PPT|Entry age|Sex|Smoker|Sum insured|Annual prem|Mode"
    page.row("B5", titles.split("|"), page.bold)
    for i, policy in enumerate(policies):
        page.row(f"B{7 + 2 * i}", policy)

    page = Page(book, "Qx", cache)
    page.merge("C4:D4", "Annual rate per mille")
    page.row("B5", ("Age x", "Males", "Females"), page.bold)
    ages = {}
    for age in range(30, 71):
        ages[age] = 7 + age - 30 + (age - 30) // 10
        rates = (round(0.8 * 1.08 ** (age - 30), 4), round(0.6 * 1.08 ** (age - 30), 4))
        page.row(f"B{ages[age]}", (age, *rates))
    page = Page(book, "Lapses", cache)
    page.row("B3", ("Policy year", *range(1, 10), "10+"), page.bold)
    page.row("B4", ("Lapse % a year", 9, 7, 6, 5, 4.5, 4, 3.5, 3, 2.5, 2))

    page = Page(book, "Flows", cache)
    page.merge("B2:G2", "Cash flows by month")
    titles = (
        ("In force at start", "Deaths", "Lapses", "In force at end", None)
        + ("Premium income", "Death claims", "Renewal expenses", "Running total")
    )  # fmt: skip
    for i, policy in enumerate(policies):
        top = 4 + 14 * i
        page.row(f"B{top}", ("Policy", policy[0]))
        page.merge(f"B{top + 1}:D{top + 1}", "Month")
        for j, title in enumerate(titles):
            if title:
                page.merge(f"B{top + 3 + j}:D{top + 3 + j}", title)
        line = 7 + 2 * i
        for month in range(1, 19):
            here = cell_reference(month + 3, 1)[:-1]
            years = (elapsed(policy[1]) + month - 1) // 12
            rate = f"Qx!{'C' if policy[5] == 'M' else 'D'}{ages[policy[4] + years]}"
            lapse = f"Lapses!{cell_reference(2 + years, 4)}"
            start, deaths, lapses, end, _, premium, claims, costs, total = (
                f"{here}{top + 3 + j}" for j in range(9)
            )
            before = cell_reference(month + 2, 1)[:-1]
            page.put(f"{here}{top + 1}", month)
            page.put(start, 1 if month == 1 else f"={before}{top + 6}")
            page.put(deaths, f"={start}*(1-(1-{rate}/1000)^(1/12))")
            page.put(lapses, f"=({start}-{deaths})*(1-(1-{lapse}/100)^(1/12))")
            page.put(end, f"={start}-{deaths}-{lapses}")
            page.put(premium, f"=Book!J{line}*Basis!E9*{start}")
            page.put(claims, f"=-INT(Book!I{line}*{deaths}*100+0.5)/100")
            growth = f"(1+Basis!E8)^(({here}{top + 1}-1)/12)"
            page.put(costs, f"=-(Basis!E6+Basis!E7*Book!J{line})/12*{growth}*{start}")
            earlier = "" if month == 1 else f"{before}{top + 11}+"
            page.put(total, f"={earlier}{premium}+{claims}+{costs}")


def endowment(book, cache):
    """One sheet per policy with its data above the table, month ends down, titles on two lines.
    Renewal expenses are charged on the policies left at the end of the month."""
    page = Page(book, "Basis", cache)
    page.merge("B1:D1", "Endowment model")
    for row, (label, value, style) in enumerate(
        (
            ("Valuation date", VALUATION, None),
            ("Product", "Endowment", None),
            ("Renewal expense per policy", 36, None),
            ("Renewal expense % of premium", 0.01, page.percent),
            ("Inflation", 0.025, page.percent),
        ),
        3,
    ):
        page.put(f"B{row}", label)
        page.put(f"C{row}", value, style)
    page.row("B11", ("Policy year", "Surrender rate %"), page.bold)
    for year, rate in enumerate((9, 7, 5), 1):
        page.row(f"B{12 + year}", (year, rate))
    page = Page(book, "Mortality", cache)
    page.row("A2", ("Age", "Male per mille", "Female per mille"), page.bold)
    for age in range(35, 66):
        page.row(
            f"A{age - 31}", (age, round(1.1 ** (age - 35), 3), round(0.7 * 1.1 ** (age - 35), 3))
        )

    labels = (
        ("Policy number", "Start date", "Policy term", "Premium term", "Age at entry", "Gender")
        + ("Annual premium", "Premiums a year", "Maturity sum assured", "Death sum assured")
        + ("Premiums paid to date", "Currency")
    )  # fmt: skip
    for policy in (
        ("2001", date(2025, 1, 1), 2, 2, 39, "Male", 1_200, 1, 3_600, 12_000, 1_200, "EUR"),
        ("2002", date(2024, 4, 1), 3, 3, 50, "Female", 1_800, 1, 5_500, 20_000, 3_600, "EUR"),
    ):
        page = Page(book, f"Pol {policy[0]}", cache)
        page.merge("B2:H2", "Policy projection")
        for row, pair in enumerate(zip(labels, policy, strict=True), 4):
            page.row(f"B{row}", (pair[0], None, pair[1]))
        page.merge("C18:E18", "Lives")
        page.put("F18", "Income", page.bold)
        page.merge("G18:H18", "Outgo")
        titles = "Month end|Deaths|Surrenders|In force|Premiums|Expenses|Maturity"
        page.row("B19", titles.split("|"), page.bold)
        last = policy[2] * 12 - elapsed(policy[1])
        before = "1"
        for month in range(1, last + 1):
            row = 20 + month + (month - 1) // 6
            years, due = divmod(elapsed(policy[1]) + month - 1, 12)
            rate = f"Mortality!{'B' if policy[5] == 'Male' else 'C'}{policy[4] + years - 31}"
            page.put(f"B{row}", month_end(month))
            page.put(f"C{row}", f"={before}*(1-(1-{rate}/1000)^(1/12))")
            left = f"({before}-C{row})"
            leave = f"={left}*(1-(1-Basis!C{13 + years}/100)^(1/12))"
            page.put(f"D{row}", 0 if month == last else leave)
            page.put(f"E{row}", 0 if month == last else f"={left}-D{row}")
            page.put(f"F{row}", f"={before}*D10" if due == 0 else 0)
            costs = f"(Basis!C5+Basis!C6*D10)/12*(1+Basis!C7)^({month - 1}/12)"
            page.put(f"G{row}", f"=-{costs}*E{row}")
            page.put(f"H{row}", f"=-{left}*D12" if month == last else 0)
            before = f"E{row}"


def annuity(book, cache):
    """All contracts on one sheet, amounts in thousands, rates in per cent with ages across.
    Income is paid at the start of the month although the contracts say the end."""
    page = Page(book, "Setup", cache)
    for row, (label, value, style) in enumerate(
        (
            ("Valuation date", VALUATION, None),
            ("Product", "Deferred annuity", None),
            ("Annual management charge", 0.0075, page.percent),
            ("Policy fee a month", 2, None),
            ("Annuity factor at vesting", 480, None),
        ),
        2,
    ):
        page.put(f"A{row}", label)
        page.put(f"C{row}", value, style)
    page = Page(book, "Annuitants", cache)
    page.merge("A1:O1", "Contracts")
    titles = (
        "Contract number|Start date|Entry age|Sex|Deferral period|Premium (000s)|"
        "Premium frequency|Payment term|Crediting rate %|Fund value (000s)|Premiums paid (000s)|"
        "Guarantee months|Timing|Status|Monthly annuity (000s)"
    )
    page.row("A3", titles.split("|"), page.bold)
    start = date(2021, 2, 1)
    page.row("A5", ("DA1", start, 60, "M", 5, 1.2, 1, 5, 2, 6.24, 6, 0, "Arrears", "Deferred", 0))
    page.row("A6", ("DA2", start, 60, "F", 5, 1.8, 1, 5, 2, 9.36, 9, 0, "Arrears", "Deferred", 0))
    page = Page(book, "Mortality", cache)
    page.row("A3", ("Age", *range(60, 76)), page.bold)
    page.row("A5", ("Males %", *(round(0.6 * 1.09**i, 4) for i in range(16))))
    page.row("A6", ("Females %", *(round(0.4 * 1.09**i, 4) for i in range(16))))

    page = Page(book, "Projection", cache)
    page.merge("D1:F1", "Income")
    titles = "Contract|Projection month|Vestings|Annuity a month (000s)|Alive at start|Paid (000s)"
    page.row("A2", titles.split("|"), page.bold)
    for i, number in enumerate(("DA1", "DA2")):
        first, line = 4 + 6 * i, 5 + i
        page.merge(f"A{first}:A{first + 3}", number)
        fund = f"(Annuitants!J{line}*(1-Setup!C4/12)-Setup!C5/1000)"
        for month in range(1, 5):
            row = first + month - 1
            age = "F" if month == 1 else "G"
            page.put(f"B{row}", month)
            stay = f"(1-Mortality!{age}{line}/100)^(1/12)"
            page.put(f"C{row}", f"={stay}" if month == 1 else 0)
            income = f"={fund}*(1+Annuitants!I{line}/100)^(1/12)/Setup!C6"
            page.put(f"D{row}", income if month == 1 else f"=D{first}")
            alive = f"=C{first}" if month == 2 else f"=E{row - 1}*{stay}"
            page.put(f"E{row}", 0 if month == 1 else alive)
            # The contract says arrears.
            page.put(f"F{row}", 0 if month == 1 else f"=-D{row}*E{row}")


MODELS = {"term-across": term, "endowment-by-policy": endowment, "annuity-thousands": annuity}


def generate(folder: Path, name: str) -> Path:
    """Write the model twice: its own formulas give the values saved in the second copy."""
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}.xlsx"
    with TemporaryDirectory() as temporary:
        draft = Path(temporary) / "draft.xlsx"
        for path in (draft, target):
            cache = Workbook.load(draft) if path == target else None
            with xlsxwriter.Workbook(path) as book:
                book.calc_on_load = False
                MODELS[name](book, cache)
    return target
