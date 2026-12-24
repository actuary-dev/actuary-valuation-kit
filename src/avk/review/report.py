"""The pack's readable report: one HTML file with no script and no external resource."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from html import escape
from typing import Any

from avk.outputs.labels import in_currency, product_label, run_type_label
from avk.review.controls import FAILS, TIES, UNKNOWN, ControlTotal
from avk.review.figures import (
    ROLL_FORWARD,
    Difference,
    Figure,
    Movement,
    PolicyCounts,
    measure_label,
)
from avk.review.findings import BLOCKER, INFO, REVIEW, Decision, Finding
from avk.review.ifrs17 import ALL, AMOUNTS, BALANCES, LABELS, OUT_OF_SCOPE, STEPS, Line, Section

NO_APPROVAL = (
    "This pack records no approval. The file hashes show that nothing changed after it was "
    "written; they do not show who wrote it."
)
_STYLE = """
:root{--ink:#0f1f1e;--text:#1c1b18;--soft:#55514a;--line:#e3ded3;
--paper:#f5f3ee;--accent:#0f6e66;--accent-soft:#e1f0ed;--accent-text:#0b5a53;
--signal:#f0a73c;--good:#1a7f37;--good-soft:#e5f3e8;
--bad:#b3261e;--bad-soft:#fbeae7;--wait:#8a5c00;--wait-soft:#faf1dd}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--text);
font:15px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
header{background:var(--ink);color:#fff;border-bottom:4px solid var(--signal)}
header>div,main{max-width:1180px;margin:0 auto;padding:28px 32px}
header p{color:#a9c4bf;margin:4px 0 0}
.kind{font-size:12px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#f0a73c}
h1{font:600 30px/1.2 Georgia,"Iowan Old Style",serif;letter-spacing:-.01em;margin:6px 0 4px}
main{padding-top:20px;padding-bottom:64px}
h2{font:600 20px/1.3 Georgia,"Iowan Old Style",serif;margin:36px 0 10px;color:var(--accent-text)}
h3{font-size:15px;margin:20px 0 4px}
p,li{max-width:78ch}p{margin:6px 0}ul{margin:6px 0;padding-left:22px}
.soft{color:var(--soft)}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;
margin:0 0 14px}
.tile{background:#fff;border:1px solid var(--line);border-top:3px solid var(--accent);
border-radius:8px;padding:12px 16px}
.tile strong{display:block;font:600 28px/1.2 Georgia,serif;
font-variant-numeric:lining-nums tabular-nums}
.tile span{color:var(--soft);font-size:13px}
.tile.bad{border-top-color:var(--bad)}.tile.bad strong{color:var(--bad)}
.tile.wait{border-top-color:var(--signal)}
.wide{overflow-x:auto;background:#fff;border:1px solid var(--line);border-radius:8px;
margin:8px 0 16px}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:8px 12px;border-bottom:1px solid var(--line)}
th{font-size:12.5px;font-weight:600;color:var(--accent-text);background:var(--accent-soft);
vertical-align:bottom}
tbody tr:last-child td{border-bottom:0}
tbody tr:hover td{background:#faf9f5}
.total td{font-weight:600;background:#faf9f5}.total~tr:not(.total) td:first-child{padding-left:28px}
.n{text-align:right;white-space:nowrap}
.strong{font-weight:600}
.mark{display:inline-block;padding:1px 9px;border-radius:99px;font-size:12.5px;font-weight:600;
white-space:nowrap}
.good{background:var(--good-soft);color:var(--good)}
.mark.bad{background:var(--bad-soft);color:var(--bad)}
.mark.wait{background:var(--wait-soft);color:var(--wait)}
code{font:13px/1.4 Consolas,ui-monospace,monospace;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:max-content 1fr;gap:6px 24px;margin:8px 0;background:#fff;
border:1px solid var(--line);border-radius:8px;padding:14px 16px}
dt{color:var(--soft)}dd{margin:0;overflow-wrap:anywhere}
@media print{body{background:#fff;font-size:11px}header>div,main{max-width:none;padding:12px 0}
header{background:#fff;color:var(--ink)}header p,.kind{color:var(--soft)}
.tile,.wide,dl{border-radius:0}thead{display:table-header-group}
tr,.tile{break-inside:avoid}h2,h3{break-after:avoid}.wide{overflow:visible}}
"""


def number(value: Any, *, exact: bool = False) -> str:
    """A figure in full: thousands separators, two decimals for amounts, more when small."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, int) or (exact and float(value).is_integer()):
        return f"{int(value):,}"
    text = f"{value:,.6f}" if 1e-6 <= abs(value) < 1 else f"{value:,.2f}"
    return text.lstrip("-") if abs(value) < 1e-6 else text


def moment(value: str | None) -> str:
    """A recorded time to the minute, in UTC."""
    if not value:
        return ""
    return f"{datetime.fromisoformat(value).astimezone(UTC):%Y-%m-%d %H:%M} UTC"


def percent(value: float | None) -> str:
    return "" if value is None else f"{value * 100:+,.2f}%"


# States a reader scans for, by the tone of their mark.
TONES = {
    TIES: "good",
    "same": "good",
    FAILS: "bad",
    BLOCKER: "bad",
    REVIEW: "wait",
    "changed": "wait",
    "only in a": "wait",
    "open": "wait",
}


class _Named(str):
    """A plain name in a table cell, which shows the variable behind it on hover."""

    variable: str

    def __new__(cls, measure: str, after: str = "") -> "_Named":
        return cls.of(measure_label(measure) + after, measure)

    @classmethod
    def of(cls, text: str, measure: str) -> "_Named":
        named = super().__new__(cls, text)
        named.variable = measure.removeprefix(ROLL_FORWARD).upper()
        return named


def _tile(figure: int | str, label: str, tone: str) -> str:
    return (
        f"<div class='tile {tone}'><strong>{escape(str(figure))}</strong><span>{label}</span></div>"
    )


def table(
    headers: Sequence[str],
    rows: Iterable[Sequence[Any]],
    numeric: Iterable[int] = (),
    marks: Iterable[int] = (),
    totals: Iterable[int] = (),
) -> str:
    """Rows of plain text; the columns in `numeric` are aligned right, and those in `marks`
    hold a state, shown as a coloured mark. The word always carries the meaning too. The rows
    in `totals` stand out, and the rows below each are set in as its parts."""
    right, marked, whole = set(numeric), set(marks), set(totals)

    def content(tag: str, i: int, cell: Any) -> str:
        text = escape(str(cell))
        if isinstance(cell, _Named):
            return f"<span title='Variable: {escape(cell.variable)}'>{text}</span>"
        tone = TONES.get(str(cell).lower()) if tag == "td" and i in marked else None
        return f"<span class='mark {tone}'>{text}</span>" if tone else text

    def cells(tag: str, row: Sequence[Any]) -> str:
        return "".join(
            f"<{tag}{' scope=col' if tag == 'th' else ''}"
            f"{' class=n' if i in right else ''}>{content(tag, i, cell)}</{tag}>"
            for i, cell in enumerate(row)
        )

    body = "".join(
        f"<tr{' class=total' if i in whole else ''}>{cells('td', row)}</tr>"
        for i, row in enumerate(rows)
    )
    return (
        f"<div class=wide><table><thead><tr>{cells('th', headers)}</tr></thead>"
        f"<tbody>{body}</tbody></table></div>"
    )


def _facts(pairs: Iterable[tuple[str, Any]]) -> str:
    body = "".join(
        f"<dt>{escape(name)}</dt><dd>{escape(str(value))}</dd>"
        for name, value in pairs
        if value not in (None, "")
    )
    return f"<dl>{body}</dl>"


def _scope(scope: Mapping[str, Any], label: str) -> str:
    products = [
        (
            product_label(item["product"]),
            "not recorded" if item["policies"] is None else number(item["policies"]),
            f"{item['economic_paths']['count']:,} ({item['economic_paths']['measure']})",
            (item["kernel_identity"] or "not recorded")[:12],
        )
        for item in scope["products"]
    ]
    return (
        (f"<h3>{escape(label)}</h3>" if label else "")
        + _facts(
            [
                ("Run type", run_type_label(scope["run_type"])),
                ("Valuation date", scope["valuation_date"]),
                ("Projection term", f"{scope['projection_term_years']} years"),
                ("Cases", ", ".join(scope["cases"])),
                ("AVK version", scope["engine_version"]),
                ("Finished", moment(scope["finished"])),
            ]
        )
        + table(("Product", "Policies valued", "Economic paths", "Formulas"), products, (1,))
    )


def _results(figures: Sequence[Figure], currency: str | None) -> str:
    shown = [figure for figure in figures if figure.headline]
    parts = []
    for product, case in dict.fromkeys((f.product, f.case) for f in shown):
        rows = [
            (
                _Named(f.measure),
                number(f.value) if f.value is not None else f"no value: {f.reason}",
                # A case with a book of its own can be in a currency that the run does not state.
                in_currency(f.units, currency) if f.case == "Base" else f.units,
                f.kind,
                "" if f.step is None else f.step,
                f.sign,
                f.definition.replace("`", ""),
            )
            for f in shown
            if (f.product, f.case) == (product, case)
        ]
        parts.append(
            f"<h3>{escape(product_label(product))}, {escape(case)}</h3>"
            + table(
                ("Measure", "Value", "Units", "Kind", "Step", "Sign", "What it measures"),
                rows,
                (1, 4),
            )
        )
    rest = len(figures) - len(shown)
    note = (
        "Step 1 is the valuation-date row. A ratio is never added or averaged. "
        f"results.csv holds these and {rest:,} further measures, with how each may be combined."
    )
    return f"<p class=soft>{escape(note)}</p>" + "".join(parts)


def _differences(
    rows: Sequence[Difference], counts: Sequence[PolicyCounts], movements: Sequence[Movement]
) -> str:
    shown = [row for row in rows if row.headline]
    body = [
        "<p>A is the reference run and B the new run. A change is B less A, and the percentage is "
        "of the size of A.</p>",
        table(
            ("Product", "Case", "Measure", "A", "B", "Change", "Change %", "Note"),
            [
                (
                    product_label(d.product),
                    d.case,
                    _Named(d.measure),
                    number(d.a),
                    number(d.b),
                    number(d.change),
                    percent(d.relative),
                    "" if d.status == "ok" else d.status,
                )
                for d in shown
            ],
            (3, 4, 5, 6),
        ),
    ]
    if counts:
        body += [
            "<h3>Policies</h3>",
            table(
                ("Product", "Case", "In A", "Left", "Entered", "In B", "In both"),
                [
                    (
                        product_label(c.product),
                        c.case,
                        number(c.a),
                        number(-c.left),
                        number(c.entered),
                        number(c.b),
                        number(c.continuing),
                    )
                    for c in counts
                ],
                range(2, 7),
            ),
        ]
    if movements:
        body += [
            "<h3>Where the change comes from</h3>",
            "<p class=soft>A, less policies that left, plus policies that entered, plus the change "
            "on policies in both runs, equals B. Values are at the step each policy-level "
            "measure is written for.</p>",
            table(
                ("Product", "Case", "Measure", "A", "Left", "Entered", "In both", "B"),
                [
                    (
                        product_label(m.product),
                        m.case,
                        _Named(m.measure, f", step {m.step}"),
                        number(m.a),
                        number(-m.left),
                        number(m.entered),
                        number(m.continuing_change),
                        number(m.b),
                    )
                    for m in movements
                ],
                range(3, 8),
            ),
        ]
    return "".join(body)


def _import(record: Mapping[str, Any]) -> str:
    rows, mapping = record["rows"], record.get("mapping") or {}
    confirmed = mapping.get("confirmed_by")
    matching = f"{mapping.get('name')}, version {mapping.get('version')}"
    return (
        "<h3>From the source file to the policies valued</h3>"
        + _facts(
            [
                ("Source file", record["source"].get("name")),
                (
                    "Column matching",
                    matching + (f", confirmed by {confirmed}" if confirmed else ""),
                ),
                ("Currency", record.get("currency") or "not recorded"),
            ]
        )
        + table(
            ("Total", "Source", "Left out", "Rejected", "Accepted", "In the policy file", "Units"),
            [
                (
                    "Rows with data",
                    number(int(rows["source"]) - int(rows["blank"])),
                    number(rows["excluded"]),
                    number(rows["rejected"]),
                    number(rows["written"]),
                    number(rows["written"]),
                    "rows",
                ),
                *(
                    (
                        t["field"],
                        *(
                            number(t[key], exact=True)
                            for key in ("source", "excluded", "rejected", "accepted", "written")
                        ),
                        f"{t['unit']} to {t['written_unit']}",
                    )
                    for t in record["totals"]
                    if t["field"] != "rows"
                ),
            ],
            range(1, 6),
        )
    )


def _product_check(record: Mapping[str, Any]) -> str:
    return (
        "<h3>How the formulas behaved when checked</h3>"
        + _facts(
            (
                f"{product_label(item['product'])}, policies checked one by one",
                f"{number(item['policies'])} of {number(item['policies_in_book'])}",
            )
            for item in record["products"]
        )
        + table(
            ("Product", "Case", "Check", "Result", "Detail"),
            [
                (
                    product_label(item["product"]),
                    item["case"],
                    item["check"],
                    item["outcome"],
                    item["detail"],
                )
                for item in record["findings"]
            ],
        )
    )


_SHOWN_GROUPS = 12


def _rolled(lines: Mapping[tuple[str, str], Line], groups: Sequence[str]) -> str:
    """Opening, movements and closing: every balance in total, then the groups that have one."""
    rows: list[tuple[str, ...]] = []
    totals = []
    for balance in BALANCES:
        for group in (ALL, *groups):
            found = [lines.get((group, f"{balance} {step}")) for step in STEPS]
            closing = found[-1]
            if closing is None or (group != ALL and not any(x and x.value for x in found)):
                continue
            if group == ALL:
                totals.append(len(rows))
            rows.append(
                (
                    f"{LABELS[balance]}, all groups" if group == ALL else group,
                    *("" if x is None else number(x.value) for x in found),
                    number(closing.difference),
                    closing.result,
                )
            )
    if not rows:
        return ""
    steps = [step.replace("_", " ").capitalize() for step in STEPS]
    headers = ("Balance and group", *steps, "Residual", "Result")
    return table(headers, rows, range(1, 9), (9,), totals)


def _released(lines: Mapping[tuple[str, str], Line], groups: Sequence[str]) -> str:
    """The units and outflows behind each release, and the share released."""
    names = (
        "provided_coverage_units",
        "future_coverage_units",
        "release_fraction",
        "released_outflows",
        "future_outflows",
        "loss_release_fraction",
    )
    rows = [
        (group, *(number(x.value) if (x := lines.get((group, name))) else "" for name in names))
        for group in groups
        if (group, names[0]) in lines
    ]
    return (
        "<p>Margins are released with coverage units. Losses and loss recovery are released with "
        "the expected outflows.</p>"
        + table(("Group", *(n.replace("_", " ").capitalize() for n in names)), rows, range(1, 7))
        if rows
        else ""
    )


def _worded(measure: str) -> str:
    name, _, rest = measure.partition(" ")
    return (
        f"{LABELS[name]}, {rest.replace('_', ' ')}"
        if name in LABELS
        else measure.replace("_", " ").capitalize()
    )


def _largest(lines: Iterable[Line]) -> float | None:
    """The largest difference; a figure that is well within a limit is no difference."""
    return max(
        (
            abs(x.difference)
            for x in lines
            if x.difference is not None
            and (x.result == FAILS or abs(x.difference) <= (x.tolerance or 0.0))
        ),
        default=None,
    )


def _checked(lines: Sequence[Line]) -> str:
    """How many groups were held against what, and the largest difference."""
    found: dict[str, list[Line]] = {}
    for line in lines:
        if line.result in (TIES, FAILS, UNKNOWN) and line.portfolio != ALL:
            found.setdefault(line.measure, []).append(line)
    return table(
        ("Check", "Groups", "Tie", "Do not tie", "Not available", "Largest difference"),
        [
            (
                _worded(measure),
                len(part),
                *(sum(x.result == result for x in part) for result in (TIES, FAILS, UNKNOWN)),
                number(_largest(part)),
            )
            for measure, part in found.items()
        ],
        range(1, 6),
    )


def _ifrs17(section: Section, pair: bool) -> str:
    parts = [
        "<h2>IFRS 17 measurement and roll-forward</h2>",
        f"<p>{'Run B, the new run. ' if pair else ''}This section shows arithmetic, not "
        "compliance. It reads only the tables the run published. ifrs17.csv holds every figure "
        "by group with its file and column.</p>",
    ]
    for product in dict.fromkeys(line.product for line in section.lines):
        lines = [line for line in section.lines if line.product == product]
        # The same measure can stand in two parts; the first is the roll-forward's own.
        by_name = {(ALL if x.portfolio == ALL else x.group, x.measure): x for x in reversed(lines)}
        groups = sorted({x.group for x in lines if x.portfolio != ALL})
        states = [x.result for x in lines if x.part == "groups"]
        few = groups if len(groups) <= _SHOWN_GROUPS else []
        counted = ", ".join(f"{states.count(s)} {s}" for s in ("continuing", "new", "gone"))
        parts += [
            f"<h3>{escape(product_label(product))}</h3>",
            f"<p>{len(groups)} group{'' if len(groups) == 1 else 's'}"
            f"{f': {counted}' if states else ''}."
            + ("" if few else " They are too many to list here: see ifrs17.csv.")
            + "</p>",
            _rolled(by_name, few),
            table(
                ("Estimate, all groups", "Current rates", "Locked-in rates", "Difference", "Note"),
                [
                    (
                        LABELS[amount],
                        number(x.value),
                        number(x.against),
                        number(x.difference),
                        x.result,
                    )
                    for amount in AMOUNTS
                    if (x := by_name.get((ALL, f"{amount} current less locked"))) is not None
                ],
                (1, 2, 3),
            ),
            _released(by_name, few),
            _checked(lines),
        ]
    return "\n".join(
        [
            *(part for part in parts if part),
            "<h3>What this section does not cover</h3>",
            "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in OUT_OF_SCOPE) + "</ul>",
            "<p>Your company approves its own methodology. Nothing here does that.</p>",
        ]
    )


def render(
    *,
    title: str,
    created: str,
    prepared_by: str | None,
    scopes: Sequence[tuple[str, Mapping[str, Any]]],
    findings: Sequence[Finding],
    controls: Sequence[ControlTotal],
    figures: Sequence[Figure],
    differences: Sequence[Difference],
    counts: Sequence[PolicyCounts],
    movements: Sequence[Movement],
    inputs: Sequence[Mapping[str, Any]],
    decisions: Sequence[Decision],
    import_record: Mapping[str, Any] | None,
    product_check: Mapping[str, Any] | None,
    currency: str | None,
    measured: Section | None = None,
) -> str:
    """The whole report. Every text is escaped; nothing is fetched or run."""
    attention = [f for f in findings if f.severity != INFO]
    notes = [f for f in findings if f.severity == INFO]
    failing = [c for c in controls if c.status == FAILS]
    stated = currency or "$ (the run records no currency)"
    tied = sum(c.status == "ties" for c in controls)
    points = "1 point needs" if len(attention) == 1 else f"{len(attention)} points need"
    summary = (
        f"{points} attention. {tied} of {len(controls)} control totals tie"
        + (f" and {len(failing)} do not." if failing else ".")
        + f" {len(decisions)} decisions are open. Amounts: {stated}."
    )
    pair = len(scopes) > 1
    sections = [
        "<div class=tiles>"
        + _tile(len(attention), "to look at", "wait" if attention else "")
        + _tile(f"{tied} of {len(controls)}", "control totals tie", "bad" if failing else "")
        + _tile(len(decisions), "decisions open", "wait" if decisions else "")
        + "</div>",
        f"<p class=strong>{escape(summary)}</p>",
        "<h2>What was valued</h2>",
        *(_scope(scope, label if pair else "") for label, scope in scopes),
        "<h2>What needs attention</h2>",
        table(
            ("Severity", "Finding", "What to do"),
            [(f.severity.capitalize(), f.message, f.remedy) for f in attention],
            marks=(0,),
        )
        if attention
        else "<p>No finding needs a decision beyond the sign-offs.</p>",
        table(("For information",), [(f.message,) for f in notes]) if notes else "",
        "<h2>Control totals</h2>",
        table(
            ("Control", "Expected", "Found", "Difference", "Result"),
            [
                (
                    _Named.of(c.name, c.variable) if c.variable else c.name,
                    number(c.expected, exact=True),
                    number(c.found, exact=True),
                    "" if c.difference is None else number(c.difference, exact=True),
                    c.status,
                )
                for c in controls
            ],
            (1, 2, 3),
            (4,),
        ),
        _import(import_record) if import_record is not None else "",
        _product_check(product_check) if product_check is not None else "",
        "<h2>Results</h2>",
        f"<p>{'Run B, the new run. ' if pair else ''}Amounts: {escape(stated)}.</p>",
        _results(figures, currency),
        _ifrs17(measured, pair) if measured is not None else "",
        "<h2>Differences</h2>" + _differences(differences, counts, movements) if pair else "",
        "<h2>Inputs</h2>",
        table(
            ("Input", "File", "Role", "SHA-256", *(("Against A", "SHA-256 in A") if pair else ())),
            [
                (
                    item["name"],
                    item["file"],
                    item["role"],
                    item["sha256"],
                    *(
                        (
                            item["against_a"],
                            "" if item["against_a"] == "same" else item["sha256_in_a"],
                        )
                        if pair
                        else ()
                    ),
                )
                for item in inputs
            ],
            marks=(4,) if pair else (),
        ),
        "<h2>Decisions still open</h2>",
        f"<p>{escape(NO_APPROVAL)}</p>",
        table(
            ("No.", "Decision", "Why", "Who decides", "State"),
            [(d.id, d.question, d.why, d.role, "Open") for d in decisions],
            marks=(4,),
        ),
        "<h2>How to check this pack</h2>",
        "<p>Run <code>avk pack verify</code> on the pack, or <code>python verify_pack.py</code> "
        "inside it. Either one prints the pack digest. Compare it with the digest you received "
        "another way. If you do not trust the sender, use your own copy of the checker.</p>",
        "<p>README.txt says how to rebuild the run from this pack and the original inputs.</p>",
    ]
    return (
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        "<meta http-equiv=Content-Security-Policy "
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>{escape(title)}</title><style>{_STYLE}</style></head><body>"
        "<header><div><div class=kind>Actuary Valuation Kit · Review pack</div>"
        f"<h1>{escape(title)}</h1><p>Written {escape(moment(created))}"
        + (f", prepared by {escape(prepared_by)} (as stated)" if prepared_by else "")
        + "</p></div></header><main>"
        + "\n".join(part for part in sections if part)
        + "</main></body></html>\n"
    )
