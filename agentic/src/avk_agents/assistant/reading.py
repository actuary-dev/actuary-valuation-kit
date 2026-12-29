"""Tools that read: books, runs, products, tables, terms and figures."""

from __future__ import annotations

import re
from typing import Any

import anyio
from avk import api

from . import cards, changes, meaning, reserves
from .cards import Json, Measure, NotFound
from .specs import (
    Context,
    FigureArgs,
    ListRuns,
    NoArgs,
    OneRun,
    ParameterArgs,
    ProductArgs,
    Result,
    RunArgs,
    ScreenArgs,
    TableArgs,
    TermArgs,
)
from .studio import Studio

MODELS = {"GMM": "general measurement model", "VFA": "variable fee approach"}


def listed(items: list[str]) -> str:
    """ "a, b and c"."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


KINDS = {
    "amount": "Money",
    "rate": "Fraction or percent",
    "years": "Years",
    "months": "Months",
    "count": "Whole number",
    "quantity": "Number",
    "date": "Date",
}


def _allowed(field: Json) -> str:
    """The values or the unit of a policy column, and what its note adds."""
    values = [
        str(told) if str(key) == str(told) else f"{key} ({told})"
        for key, told in field["values"].items()
    ]
    first = ", ".join(values) or KINDS.get(field["kind"], "Text")
    return f"{first}. {field['note']}" if field["note"] else first


def _plain(words: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", words.lower()).strip()


def _shown(parameter: str) -> str:
    """`prudent_margin_lapse` as "Prudent margin lapse"; a name in words stays as it is."""
    if " " in parameter:
        return parameter
    return parameter[:1].upper() + parameter[1:].replace("_", " ")


def _some(names: list[str], most: int = 4) -> str:
    more = len(names) - most
    return "; ".join(names[:most]) + (f"; and {more} more" if more > 0 else "")


MOST_LINES = 8  # on one chart
OWN = "Import my own policies"  # a button, and a request like any other


class NoBook(NotFound):
    """Nothing here can be valued yet, for this product or at all."""

    def __init__(self, message: str, product: str | None) -> None:
        super().__init__(message)
        self.product = product


class Reader:
    def __init__(self, studio: Studio) -> None:
        self.studio = studio

    # Finding what is meant ------------------------------------------------------------------

    async def _product(self, words: str | None) -> Json:
        known = await self.studio.products()
        if words:
            plain = _plain(words)
            for code, info in known.items():
                if plain in (_plain(code), _plain(info["label"])):
                    return info
            near = [i for c, i in known.items() if plain and plain in _plain(c)]
            if len(near) == 1:
                return near[0]
        names = ", ".join(info["label"] for info in known.values())
        raise NotFound(f"Which product? The Studio has: {names}.")

    async def _open_product(self, words: str | None, context: Context) -> Json:
        """The product named, else the one on the page, in the open run or in every book."""
        if words is None:
            words = context.product
        if words is None and context.run_id:
            words = (await self.studio.run(context.run_id))["run"]["products"][0]
        if words is None:
            books = [context.workspace_id] if context.workspace_id else []
            books = books or [book["id"] for book in await self.studio.books()]
            files = [file for book in books for file in await self.studio.run_files(book)]
            held = {code for file in files for code in file.get("products") or ()}
            words = held.pop() if len(held) == 1 else None
        return await self._product(words)

    def steps_ends(self, run_id: str | None) -> Json | None:
        """Set for a run that only splits the change between two others: it is never what
        `latest` or `previous` means."""
        return None

    async def _run_id(self, words: str | None, context: Context, fallback: str | None) -> str:
        runs = await self.studio.runs()
        done = [r for r in runs if r["status"] == "completed" and not self.steps_ends(r["id"])]
        if not done:
            raise NotFound("There are no finished runs yet. Ask me to run a book first.")
        words = (words or fallback or "").strip()
        lowered = words.lower()
        if re.fullmatch(r"(?:it|this|that|current|open)(?: (?:run|one))?", lowered):
            lowered = words = context.run_id or ""
        if re.fullmatch(r"(?:the )?(?:previous|one before|run before)(?: (?:run|one))?", lowered):
            lowered = "previous"
        if lowered in ("", "latest", "last", "newest"):
            return str(done[0]["id"])
        if lowered == "previous":
            if len(done) < 2:
                raise NotFound("There is only one finished run. Make a second one to compare.")
            return str(done[1]["id"])
        for run in runs:
            if words == run["id"] or lowered == run["label"].lower():
                if run["status"] != "completed":
                    raise NotFound(f"That run has not finished: it is {run['status']}.")
                return str(run["id"])
        near = [run for run in done if lowered in run["label"].lower()]
        if near:
            return str(near[0]["id"])
        raise NotFound(f'There is no run called "{words}". Ask me to list your runs.')

    async def _book(self, args: Any, context: Context) -> tuple[str, str, Json]:
        """The book, run file and product a run is about."""
        books = await self.studio.books()
        if not books:
            raise NoBook("You have no policies here yet.", args.product)
        wanted = args.product
        if wanted:
            wanted = (await self._product(wanted))["code"]
        named = args.book or None
        if named:
            books = [b for b in books if named.lower() in (b["id"].lower(), b["name"].lower())]
            if not books:
                raise NotFound(f'There is no book called "{named}". Ask me to list your books.')
        order: list[tuple[str, str | None]] = []
        if context.run_id and not named:
            meta = next((r for r in await self.studio.runs() if r["id"] == context.run_id), None)
            if meta is not None and any(b["id"] == meta["workspace"] for b in books):
                order.append((meta["workspace"], meta["run_file"]))
        order += [(context.workspace_id, None)] if context.workspace_id and not named else []
        order += [(b["id"], None) for b in sorted(books, key=lambda b: b["created"], reverse=True)]
        for book, file in order:
            files = [f for f in await self.studio.run_files(book) if not f["problem"]]
            if args.run_file:
                files = [f for f in files if f["file"] == args.run_file]
            else:
                files = [
                    f
                    for f in files
                    if f["run_type"] in ("Valuation", "Sensitivities")
                    and not f["cases"]
                    and not f["roll_forward"]
                ]
                files.sort(key=lambda f: (f["file"] != file, f["run_type"] != "Valuation"))
            for item in files:
                if wanted and wanted not in item["products"]:
                    continue
                held = item["products"]
                code = wanted or (context.product if context.product in held else held[0])
                return book, item["file"], (await self.studio.products())[str(code)]
        name = (await self._product(wanted))["label"] if wanted else "these policies"
        if named or args.run_file:
            raise NotFound(f"I found no valuation of {name} there. Ask me to list your books.")
        raise NoBook(f"None of your books has a valuation of {name}.", wanted)

    async def _name(self, run_id: str) -> str:
        return next((r["label"] for r in await self.studio.runs() if r["id"] == run_id), run_id)

    # Reading --------------------------------------------------------------------------------

    async def list_books(self, args: NoArgs, context: Context) -> Result:
        rows = []
        for book in await self.studio.books():
            files = await self.studio.run_files(book["id"])
            codes = sorted({code for item in files for code in item["products"]})
            rows.append(
                {
                    "book": book["name"],
                    "id": book["id"],
                    "products": ", ".join(api.product_label(code) for code in codes),
                    "run_files": len(files),
                }
            )
        if not rows:
            return Result("You have no books of policies yet. I can make one with invented data.")
        columns = (
            ("book", "Book", "text"),
            ("products", "Products", "text"),
            ("run_files", "Run files", "integer"),
            ("id", "Id", "text"),
        )
        count = f"{len(rows)} book{'s' if len(rows) > 1 else ''}"
        return Result(f"You have {count}.", [cards.table("Your books", columns, rows)])

    async def list_runs(self, args: ListRuns, context: Context) -> Result:
        runs = (await self.studio.runs())[: args.count]
        if not runs:
            return Result("There are no runs yet. Ask me to run a book.")
        rows = [
            {
                "run": run["label"],
                "products": ", ".join(api.product_label(code) for code in run["products"]),
                "type": api.run_type_label(run["run_type"]),
                "date": run["valuation_date"],
                "status": run["status"],
                "id": run["id"],
            }
            for run in runs
        ]
        columns = (
            ("run", "Run", "text"),
            ("products", "Products", "text"),
            ("type", "Type", "text"),
            ("date", "Valuation date", "date"),
            ("status", "Status", "text"),
            ("id", "Id", "text"),
        )
        say = "Here are your latest runs, newest first."
        return Result(say, [cards.table("Your runs", columns, rows)])

    async def describe_run(self, args: OneRun, context: Context) -> Result:
        run_id = await self._run_id(args.run, context, context.run_id)
        detail = await self.studio.run(run_id)
        meta = detail["run"]
        shown_cards = []
        for line in detail["headline"]:
            known = cards.measures(line["product"], meta["run_type"])
            rows = [
                {"figure": known[n].label if n in known else api.column_label(n), "value": value}
                for n, value in line["values"].items()
            ]
            case = "" if line["case"] in (None, "Base") else f": {line['case']}"
            held = cards.table(
                f"{api.product_label(line['product'])}{case}",
                (("figure", "Result", "text"), ("value", "Value", "number")),
                rows,
            )
            held["unit"] = meta["currency"] or ""
            held["sources"] = [
                cards.source(run_id, line["file"], None, line["step"], line["case"] or "")
            ]
            shown_cards.append(held)
        if held_rows := await self._reserves(detail):
            told, first = reserves.overview(held_rows, meta)
            return Result(f"{meta['label']}: {told}", [*first, *shown_cards][:4])
        say = f"{meta['label']}: {self._main(detail)}"
        return Result(say, shown_cards[:4])

    async def _reserves(self, detail: Json) -> list[Json]:
        """The rows of the reserves file, when the run made one."""
        if detail["run"]["run_type"] not in reserves.RUN_TYPES:
            return []
        return (await self.studio.rows(detail["run"]["id"], reserves.FILE)).to_dicts()

    async def _reserve(self, words: str | None, run_id: str | None) -> Result | None:
        """The amount that the words mean, when the run is one of statutory reserves."""
        if run_id is None:
            return None
        detail = await self.studio.run(run_id)
        run = detail["run"]
        annuity = run["run_type"] == reserves.ANNUITY_RUN_TYPE
        item = reserves.named(words, annuity=annuity) if words else reserves.MINIMUM
        if item is None:
            return None
        if not (rows := await self._reserves(detail)):
            return None
        say, shown = reserves.figure(item, rows, run)
        later = reserves.LATER_MONTH.search((words or "").lower())
        return Result(f"{reserves.RUN_DATE} {say}" if later else say, shown)

    @staticmethod
    def _main(detail: Json) -> str:
        """The leading result of a run in a sentence."""
        meta, lines = detail["run"], detail["headline"]
        if not lines:
            return f"valued at {meta['valuation_date']}, with no summary figures."
        line = lines[0]
        known = cards.measures(line["product"], meta["run_type"])
        lead = cards.pick(None, list(line["values"]), known)
        whose = f" of {api.product_label(line['product'])}" if len(meta["products"]) > 1 else ""
        case = f' in the case "{line["case"]}"' if line["case"] not in (None, "Base") else ""
        value = cards.money(line["values"][lead.name], lead.unit(meta["currency"]))
        changed = " This run used changed inputs." if detail["changes"] else ""
        return f"{lead.label}{whose}{case} is {value} at {meta['valuation_date']}.{changed}"

    async def describe_product(self, args: ProductArgs, context: Context) -> Result:
        info = await self._open_product(args.product, context)
        known = cards.measures(info["code"])
        rows = [
            {"name": item["name"], "about": item["category"]}
            for item in sorted(info["tables"], key=lambda item: item["category"])
        ]
        names = [
            known[n].label if n in known else api.column_label(n) for n in info["headline_metrics"]
        ]
        changed = listed([changes.FAMILIES[n][0].lower() for n in info["supported_shocks"]])
        say = (
            f"IFRS 17 measures {info['label']} with the "
            f"{MODELS.get(info['measurement_model'], info['measurement_model'])}. "
            f"A run projects each policy month by month, with the rates in the input tables "
            f"shown here and {len(info['parameters'])} parameters, and adds the policies up. "
            f"You can change {changed}. "
            f"Its main results are: {'; '.join(names)}.\n\n{meaning.links(info['code'])}"
        )
        columns = (("name", "Input table", "text"), ("about", "Holds", "text"))
        return Result(say, [cards.table(f"{info['label']}: input tables", columns, rows)])

    async def policy_columns(self, args: ProductArgs, context: Context) -> Result:
        """What the import asks for, so the answer is the same as on the Import policies page."""
        info = await self._open_product(args.product, context)
        known = await self.studio.get("/api/import/products")
        found = next((p for p in known["products"] if p["product"] == info["code"]), None)
        if found is None:
            raise NotFound(f"The policy columns of {info['label']} cannot be listed.")
        rows = [
            {
                "column": field["name"],
                "needed": "Yes" if field["required"] else "No",
                "meaning": field["meaning"],
                "allowed": _allowed(field),
                "added": "Added by this product" if field["own"] else "",
            }
            for field in found["fields"]
        ]
        needed = sum(row["needed"] == "Yes" for row in rows)
        own = [str(row["column"]) for row in rows if row["added"]]
        said = f"The policy file of {info['label']} has {len(rows)} columns. {needed} are needed."
        if own:
            said += f" This product adds {listed(own)}."
        if found["parts"]:
            said += f" It also reads {listed([part['label'].lower() for part in found['parts']])}."
        said += " Import policies matches your own column names to these."
        columns = [
            ("column", "Column", "text"),
            ("needed", "Needed", "text"),
            ("meaning", "Meaning", "text"),
            ("allowed", "Unit or values", "text"),
        ]
        columns += [("added", "From", "text")] if own else []
        return Result(said, [cards.table(f"{info['label']}: policy columns", columns, rows)])

    async def explain_parameters(self, args: ParameterArgs, context: Context) -> Result:
        info = await self._open_product(args.product, context)
        used = await anyio.to_thread.run_sync(meaning.goes_into, info)
        if args.parameter:
            words = _plain(args.parameter)
            used = {name: into for name, into in used.items() if words in _plain(name)}
            if not used:
                raise NotFound(
                    f'{info["label"]} has no parameter like "{args.parameter}". '
                    "Ask what each parameter does to see them all."
                )
        rows = [
            {
                "name": _shown(name),
                "into": _some(into) if into else "Not read by the formulas of a valuation",
            }
            for name, into in used.items()
        ]
        without = " The others are read by another run type, or before the run starts."
        say = (
            f"These are the parameters of {info['label']} and the results each goes into first, "
            f"read from the formulas.{'' if all(used.values()) else without} "
            f"Change their values on the Product page.\n\n{meaning.links(info['code'])}"
        )
        columns = (("name", "Parameter", "text"), ("into", "Goes into", "text"))
        return Result(say, [cards.table(f"{info['label']}: parameters", columns, rows)])

    async def show_table(self, args: TableArgs, context: Context) -> Result:
        book, run_file, info = await self._book(
            RunArgs(product=args.product, book=args.book), context
        )
        table = changes.table_for(args.table, info)
        if table is None:
            names = ", ".join(item["name"] for item in info["tables"])
            raise NotFound(f'{info["label"]} has no table called "{args.table}". It has: {names}.')
        held = await self.studio.table(book, run_file, table, 2000)
        columns, rows = held["columns"], held["rows"]
        where = f"{table} in {book}, {run_file}"
        axis = next((name for name in ("age", "year") if name in columns), None)
        if axis and set(columns) - {axis, "value"} and "value" in columns and len(rows) > 12:
            key = next(name for name in columns if name not in (axis, "value"))
            x = sorted({line[columns.index(axis)] for line in rows})
            lines: dict[str, dict[Any, Any]] = {}
            for line in rows:
                lines.setdefault(str(line[columns.index(key)]), {})[line[columns.index(axis)]] = (
                    line[columns.index("value")]
                )
            data = {
                "x": x,
                "lines": [
                    {
                        "label": name if not name.isdigit() else f"{key} {name}",
                        "values": [v.get(i) for i in x],
                    }
                    for name, v in lines.items()
                ],
            }
            title = f"{table.replace('_', ' ').capitalize()} by {axis}"
            return Result(f"This is {where}.", [cards.card("series", title, "", data, [])])
        heads = [
            (
                n,
                n.replace("_", " ").capitalize(),
                "number" if held["dtypes"].get(n) == "float" else "text",
            )
            for n in columns
        ]
        body = [dict(zip(columns, line, strict=True)) for line in rows[:50]]
        more = f" It has more rows than the {len(body)} shown." if held["total"] > len(body) else ""
        return Result(f"This is {where}.{more}", [cards.table(table, heads, body)])

    async def explain_term(self, args: TermArgs, context: Context) -> Result:
        code = context.product
        if args.product:
            code = (await self._product(args.product))["code"]
        elif code is None and context.run_id:
            code = (await self.studio.run(context.run_id))["run"]["products"][0]
        if code in reserves.PRODUCTS and reserves.DETERMINISTIC_EXCLUSION.search(args.term):
            always = code == cards.US_UNIVERSAL_LIFE
            return Result(reserves.US_UL_DETERMINISTIC if always else reserves.LEAVE_OUT)
        if not args.product and (found := await self._reserve(args.term, context.run_id)):
            return found
        info = (await self.studio.products())[code or "TERM"]
        known = cards.measures(info["code"])
        words: str | None = args.term
        if code in reserves.PRODUCTS:
            words, absent = reserves.in_valuation(args.term, known)
            if absent:
                return Result(reserves.meaning(absent))
        if code == cards.US_UNIVERSAL_LIFE and words == cards.US_UL_NPR:
            if context.run_id and not args.product:
                return await self.trace_figure(FigureArgs(measure=args.term), context)
        if code in cards.ANNUITY_PRODUCTS and (item := reserves.annuity_valuation_item(words)):
            return Result(reserves.missing(item, reserves.ANNUITY_RUN_TYPE))
        if code in cards.ANNUITY_PRODUCTS and (column := cards.annuity_column(words)):
            if context.run_id and not args.product and column != "VALUATION_RATE":
                return await self.trace_figure(FigureArgs(measure=column), context)
            words = column
        measure = cards.pick(words, info["headline_metrics"], known)
        formula = f" Its formula in the engine is `{measure.formula}`." if measure.formula else ""
        return Result(f"{measure.label}: {measure.description}{formula}")

    async def trace_figure(self, args: FigureArgs, context: Context) -> Result:
        run_id = await self._run_id(args.run, context, context.run_id)
        if found := await self._reserve(args.measure, run_id):
            return found
        run_id, line, measure, currency = await self._figure(args, context)
        opening_npr = line["product"] == cards.US_UNIVERSAL_LIFE and measure.name == cards.US_UL_NPR
        if opening_npr:
            line = line | {"step": 0}
        seen = await self.studio.get(
            f"/api/runs/{run_id}/trace",
            product=line["product"],
            measure=measure.name,
            step=line["step"],
            case=None if line["case"] in (None, "Base") else line["case"],
        )
        case = line["case"] or ""
        at = cards.source(run_id, line["file"], measure.name, line["step"], case)
        unit = measure.unit(currency)
        shown_cards = [
            cards.card(
                "metric",
                measure.label,
                unit,
                {"value": seen["amount"], "note": f"Projection month {line['step']}"},
                [at],
            )
        ]
        rows = [
            {
                "part": item.get("description") or item["name"],
                "name": item["name"],
                "amount": item.get("amount"),
            }
            for item in seen["components"]
        ]
        if rows:
            columns = (
                ("part", "Made from", "text"),
                ("name", "Formula name", "text"),
                ("amount", "Amount", "number"),
            )
            held = cards.table("What it is made from", columns, rows)
            held["unit"], held["sources"] = unit, [at]
            shown_cards.append(held)
        inputs = [item["name"] for item in seen["tables"]]
        say = f"{measure.label} is {cards.money(seen['amount'], unit)}. "
        if opening_npr and reserves.LATER_MONTH.search(args.measure or ""):
            say = f"{reserves.NPR_DATE} {say}"
        if measure.description:
            say += f"{measure.description} "
        say += f"Its formula is `{seen['expression']}`, in the model part {seen['owner']}."
        if inputs:
            say += f" It uses these input tables: {listed(inputs)}."
        return Result(say, shown_cards)

    async def show_series(self, args: FigureArgs, context: Context) -> Result:
        run_id, line, measure, currency = await self._figure(args, context)
        if line["product"] == cards.US_UNIVERSAL_LIFE and measure.name == cards.US_UL_NPR:
            figure = await self.trace_figure(args, context)
            return Result(f"{reserves.NPR_DATE} {figure.say}", figure.cards)
        held = await self.studio.get(
            f"/api/runs/{run_id}/series",
            path=line["file"],
            columns=["Projection_Step", "Scenario", measure.name],
        )
        months = held["Projection_Step"]
        paths = held.get("Scenario") or [None] * len(months)
        lines: dict[Any, dict[int, Any]] = {}
        for path, month, value in zip(paths, months, held[measure.name], strict=True):
            if (month - months[0]) % 12 == 0:
                lines.setdefault(path, {})[month] = value
        x = sorted({month for one in lines.values() for month in one})
        data = {
            "x": x,
            "lines": [
                {
                    "label": measure.label if len(lines) == 1 else f"Scenario {path}",
                    "values": [one.get(month) for month in x],
                }
                for path, one in list(lines.items())[:MOST_LINES]
            ],
        }
        at = cards.source(run_id, line["file"], measure.name, None, line["case"] or "")
        title = f"{measure.label} by projection month"
        say = f"This is {measure.label} at the start of each projection year."
        if len(lines) > 1:
            most = f"first {MOST_LINES} of " if len(lines) > MOST_LINES else ""
            say += f" It has one line for each of the {most}{len(lines)} scenarios."
        return Result(say, [cards.card("series", title, measure.unit(currency), data, [at])])

    async def _figure(
        self, args: FigureArgs, context: Context
    ) -> tuple[str, Json, Measure, str | None]:
        run_id = await self._run_id(args.run, context, context.run_id)
        detail = await self.studio.run(run_id)
        lines = [item for item in detail["headline"] if item["values"]]
        if not lines:
            raise NotFound("That run has no headline results to read.")
        if args.case:
            lines = [i for i in lines if (i["case"] or "").lower() == args.case.lower()] or lines
        line = next((i for i in lines if i["product"] == context.product), lines[0])
        known = cards.measures(line["product"], detail["run"]["run_type"])
        words = args.measure
        if line["product"] in reserves.PRODUCTS:
            words, absent = reserves.in_valuation(args.measure, known)
            if absent:
                raise NotFound(reserves.missing(absent))
        if line["product"] in cards.ANNUITY_PRODUCTS:
            if item := reserves.annuity_valuation_item(words):
                raise NotFound(reserves.missing(item, reserves.ANNUITY_RUN_TYPE))
            words = cards.annuity_column(words) or words
        measure = cards.pick(words, list(line["values"]), known)
        return run_id, line, measure, detail["run"]["currency"]

    async def open_screen(self, args: ScreenArgs, context: Context) -> Result:
        target: Json = {"screen": args.screen}
        if args.screen in ("results", "compare", "audit"):
            fallback = context.other_run_id if args.screen == "compare" else None
            target["run_id"] = await self._run_id(args.run, context, context.run_id)
            if args.screen == "compare":
                other = args.other_run or fallback
                if other is None:
                    target["run_id"] = await self._run_id("previous", context, None)
                target["other_run_id"] = await self._run_id(other, context, None)
        if args.export and args.screen == "results":
            return Result(
                "Opening the results. Press Excel at the top of that page: the file holds the "
                "figures and tables of this run.",
                open=target,
            )
        return Result("Opening it now.", open=target)
