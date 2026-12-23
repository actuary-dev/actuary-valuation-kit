"""The pack's readable report: one HTML file with no script and no external resource."""

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from html import escape
from typing import Any

from avk.review.controls import FAILS, TIES, UNKNOWN, ControlTotal
from avk.review.figures import Difference, Figure, Movement, PolicyCounts
from avk.review.findings import INFO, Decision, Finding
from avk.review.ifrs17 import ALL, AMOUNTS, BALANCES, LABELS, OUT_OF_SCOPE, STEPS, Line, Section

NO_APPROVAL = (
    "This pack records no approval. The file hashes show that nothing changed after it was "
    "written; they do not show who wrote it."
)
_STYLE = """
:root{--ink:#16201f;--soft:#55625f;--line:#cfd8d5;--accent:#0f766e}
*{box-sizing:border-box}
body{margin:0 auto;max-width:1120px;padding:32px 28px 64px;background:#fff;color:var(--ink);
font:15px/1.5 "Segoe UI",system-ui,-apple-system,sans-serif}
h1{font-size:26px;line-height:1.25;margin:0 0 4px}
h2{font-size:19px;margin:36px 0 8px;padding-top:12px;border-top:2px solid var(--accent)}
h3{font-size:15px;margin:20px 0 4px}
p{margin:6px 0;max-width:78ch}
.soft{color:var(--soft)}
.wide{overflow-x:auto}
table{border-collapse:collapse;width:100%;margin:8px 0 16px;font-variant-numeric:tabular-nums}
th,td{text-align:left;vertical-align:top;padding:6px 10px;border-bottom:1px solid var(--line)}
th{font-weight:600;border-bottom:2px solid var(--ink)}
.n{text-align:right;white-space:nowrap}
.strong{font-weight:700}
code{font:13px/1.4 Consolas,ui-monospace,monospace;overflow-wrap:anywhere}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 20px;margin:8px 0}
dt{color:var(--soft)}dd{margin:0}
@media print{body{max-width:none;padding:0;font-size:11px}thead{display:table-header-group}
tr{break-inside:avoid}h2,h3{break-after:avoid}.wide{overflow:visible}}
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


def table(
    headers: Sequence[str], rows: Iterable[Sequence[Any]], numeric: Iterable[int] = ()
) -> str:
    """Rows of plain text; the columns in `numeric` are aligned right."""
    right = set(numeric)

    def cells(tag: str, row: Sequence[Any]) -> str:
        return "".join(
            f"<{tag}{' scope=col' if tag == 'th' else ''}"
            f"{' class=n' if i in right else ''}>{escape(str(cell))}</{tag}>"
            for i, cell in enumerate(row)
        )

    body = "".join(f"<tr>{cells('td', row)}</tr>" for row in rows)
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
            item["product"],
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
                ("Run type", scope["run_type"]),
                ("Valuation date", scope["valuation_date"]),
                ("Projection term", f"{scope['projection_term_years']} years"),
                ("Cases", ", ".join(scope["cases"])),
                ("AVK version", scope["engine_version"]),
                ("Finished", moment(scope["finished"])),
            ]
        )
        + table(("Product", "Policies valued", "Economic paths", "Formulas"), products, (1,))
    )


def _results(figures: Sequence[Figure]) -> str:
    shown = [figure for figure in figures if figure.headline]
    parts = []
    for product, case in dict.fromkeys((f.product, f.case) for f in shown):
        rows = [
            (
                f.measure,
                number(f.value) if f.value is not None else f"no value: {f.reason}",
                f.units,
                f.kind,
                "" if f.step is None else f.step,
                f.sign,
                f.definition.replace("`", ""),
            )
            for f in shown
            if (f.product, f.case) == (product, case)
        ]
        parts.append(
            f"<h3>{escape(product)}, {escape(case)}</h3>"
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
                    d.product,
                    d.case,
                    d.measure,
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
                        c.product,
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
                        m.product,
                        m.case,
                        f"{m.measure} (step {m.step})",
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
                f"{item['product']}, policies checked one by one",
                f"{number(item['policies'])} of {number(item['policies_in_book'])}",
            )
            for item in record["products"]
        )
        + table(
            ("Product", "Case", "Check", "Result", "Detail"),
            [
                (item["product"], item["case"], item["check"], item["outcome"], item["detail"])
                for item in record["findings"]
            ],
        )
    )


_SHOWN_GROUPS = 12


def _rolled(lines: Mapping[tuple[str, str], Line], groups: Sequence[str]) -> str:
    """Opening, movements and closing: every balance in total, then the groups that have one."""
    rows = []
    for balance in BALANCES:
        for group in (ALL, *groups):
            found = [lines.get((group, f"{balance} {step}")) for step in STEPS]
            closing = found[-1]
            if closing is None or (group != ALL and not any(x and x.value for x in found)):
                continue
            rows.append(
                (
                    LABELS[balance],
                    "All groups" if group == ALL else group,
                    *("" if x is None else number(x.value) for x in found),
                    number(closing.difference),
                    closing.result,
                )
            )
    if not rows:
        return ""
    steps = [step.replace("_", " ").capitalize() for step in STEPS]
    return table(("Balance", "Group", *steps, "Residual", "Result"), rows, range(2, 10))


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
            f"<h3>{escape(product)}</h3>",
            f"<p>{len(groups)} group(s){f': {counted}' if states else ''}."
            + ("" if few else " They are too many to list here: see ifrs17.csv.")
            + "</p>",
            _rolled(by_name, few),
            table(
                ("Estimate, all groups", "Current rates", "Locked-in rates", "Difference", ""),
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
    stated = currency or "currency not recorded"
    tied = sum(c.status == "ties" for c in controls)
    summary = (
        f"{len(attention)} point(s) need attention. {tied} of {len(controls)} control totals tie"
        + (f" and {len(failing)} do not." if failing else ".")
        + f" {len(decisions)} decisions are open. Amounts: {stated}."
    )
    pair = len(scopes) > 1
    sections = [
        f"<h1>{escape(title)}</h1>",
        f"<p class=soft>Written {escape(moment(created))}"
        + (f", prepared by {escape(prepared_by)} (as stated)" if prepared_by else "")
        + "</p>",
        f"<p class=strong>{escape(summary)}</p>",
        "<h2>What was valued</h2>",
        *(_scope(scope, label if pair else "") for label, scope in scopes),
        "<h2>What needs attention</h2>",
        table(
            ("Severity", "Finding", "What to do"),
            [(f.severity.capitalize(), f.message, f.remedy) for f in attention],
        )
        if attention
        else "<p>No finding needs a decision beyond the sign-offs.</p>",
        table(("For information",), [(f.message,) for f in notes]) if notes else "",
        "<h2>Control totals</h2>",
        table(
            ("Control", "Expected", "Found", "Difference", "Result"),
            [
                (
                    c.name,
                    number(c.expected, exact=True),
                    number(c.found, exact=True),
                    "" if c.difference is None else number(c.difference, exact=True),
                    c.status,
                )
                for c in controls
            ],
            (1, 2, 3),
        ),
        _import(import_record) if import_record is not None else "",
        _product_check(product_check) if product_check is not None else "",
        "<h2>Results</h2>",
        f"<p>{'Run B, the new run. ' if pair else ''}Amounts: {escape(stated)}.</p>",
        _results(figures),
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
        ),
        "<h2>Decisions still open</h2>",
        f"<p>{escape(NO_APPROVAL)}</p>",
        table(
            ("No.", "Decision", "Why", "Who decides", "State"),
            [(d.id, d.question, d.why, d.role, "Open") for d in decisions],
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
        + "\n".join(part for part in sections if part)
        + "</body></html>\n"
    )
