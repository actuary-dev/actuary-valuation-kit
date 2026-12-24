"""Closed SQL subset over entitled aggregate catalogue views (plan sections 6.2 and 15)."""

from __future__ import annotations

from collections.abc import Collection
from threading import Event, Timer
from unicodedata import normalize

import duckdb
import polars as pl
from sqlglot import ErrorLevel, exp, parse
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.scope import Scope, traverse_scope

from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.governance.redaction import contains_private_text, denied_field

MAX_ROWS = 1_000_000
PREVIEW_ROWS = 200
TIMEOUT_S = 10.0

# Permit deterministic built-ins. Unknown scalar functions can run dynamic queries, read
# settings, or disclose catalogue metadata even when FROM relations are checked.
_FUNCTIONS = frozenset(
    {
        "ABS",
        "AVG",
        "CASE",
        "CAST",
        "CEIL",
        "COALESCE",
        "COUNT",
        "DATE_TRUNC",
        "FLOOR",
        "GREATEST",
        "IF",
        "LEAST",
        "LENGTH",
        "LOWER",
        "MAX",
        "MIN",
        "NULLIF",
        "ROUND",
        "SQRT",
        "STDDEV",
        "STDDEV_POP",
        "SUM",
        "TRY_CAST",
        "UPPER",
        "VARIANCE",
        "EXTRACT",
        "TRIM",
        "YEAR",
        "MONTH",
        "DAY",
        "CONCAT",
    }
)


class SQLRefused(ValueError):
    pass


class SQLTimeout(TimeoutError):
    pass


def guard(sql: str, permitted_views: Collection[str]) -> tuple[str, set[str]]:
    """Parse the full query and return the executed SQL and names of physical sources."""
    if len(sql) > 32_000 or contains_private_text(sql):
        raise SQLRefused("Query is too long or contains personal information")
    try:
        statements = parse(sql, read="duckdb", error_level=ErrorLevel.RAISE)
        if len(statements) != 1 or not isinstance(statements[0], exp.Select):
            raise SQLRefused("A single SELECT or WITH SELECT is required")
        query = statements[0]
        for node in query.walk():
            if isinstance(node, exp.With) and node.args.get("recursive"):
                raise SQLRefused("Recursive CTEs are not allowed")
            if isinstance(node, exp.Identifier) and denied_field(normalize("NFKC", node.name)):
                raise SQLRefused("Personal fields are not allowed")
            if isinstance(node, exp.Dot):
                raise SQLRefused("Structured field and schema access are not allowed")
            if isinstance(node, exp.Star) and (
                not isinstance(node.parent, exp.Count) or any(node.args.values())
            ):
                raise SQLRefused("Name the output columns explicitly")
            if isinstance(node, exp.Func) and (
                isinstance(node, exp.Anonymous) or node.sql_name() not in _FUNCTIONS
            ):
                raise SQLRefused("This SQL function is not allowed")
            if isinstance(
                node, (exp.Into, exp.Command, exp.Lateral, exp.TableSample, exp.Parameter)
            ):
                raise SQLRefused("This SQL construct is not allowed")
            if isinstance(node, exp.Table) and (
                not isinstance(node.this, exp.Identifier)
                or node.db
                or node.catalog
                or set(node.args) - {"this", "db", "catalog", "alias"}
            ):
                raise SQLRefused("Use unqualified catalogue views or CTEs")
            if isinstance(node, exp.From) and not isinstance(node.this, (exp.Table, exp.Subquery)):
                raise SQLRefused("Table functions are not allowed")
            if isinstance(node, exp.Join) and not isinstance(node.this, (exp.Table, exp.Subquery)):
                raise SQLRefused("Table functions are not allowed")
            if isinstance(node, exp.Join) and node.method == "NATURAL":
                raise SQLRefused("Join on explicitly named public columns")
        allowed = {name.lower(): name for name in permitted_views}
        sources: set[str] = set()
        resolved = set()
        for scope in traverse_scope(query):
            for relation, source in scope.selected_sources.values():
                if isinstance(relation, exp.Table):
                    resolved.add(id(relation))
                if isinstance(source, Scope):
                    continue
                if not isinstance(source, exp.Table) or source.name.lower() not in allowed:
                    raise SQLRefused("Relation is outside the permitted aggregate catalogue")
                sources.add(allowed[source.name.lower()])
        if not sources or any(id(table) not in resolved for table in query.find_all(exp.Table)):
            raise SQLRefused("Every relation must resolve to a scoped view or CTE")
        order = query.args.get("order")
        group = query.args.get("group")
        grouping_keys = group.expressions if isinstance(group, exp.Group) else []
        if order is None and not grouping_keys:
            query.set("order", exp.Order(expressions=[exp.Var(this="ALL")]))
        else:
            if order is None:
                order = exp.Order(expressions=[])
                query.set("order", order)
            if not any(item.name.upper() == "ALL" for item in order.expressions):
                # Keep the caller's order and group keys before the projected tie-breakers.
                for key in grouping_keys:
                    order.append("expressions", exp.Ordered(this=key.copy()))
                for i in range(1, len(query.expressions) + 1):
                    order.append("expressions", exp.Ordered(this=exp.Literal.number(i)))
        limited = query.args.get("offset") is not None or query.args.get("limit") is not None
        if not limited:
            query = query.limit(MAX_ROWS + 1)
        core = query.sql(dialect="duckdb", comments=False, unsupported_level=ErrorLevel.RAISE)
        if limited:
            core = f'SELECT * FROM ({core}) AS "_avk_limited" LIMIT {MAX_ROWS + 1}'
        return core, sources
    except (SqlglotError, RecursionError) as err:
        raise SQLRefused("SQL could not be validated") from err


def execute(catalog: Catalog, sql: str) -> pl.DataFrame:
    """Execute on the catalogue's locked, single-thread read-only connection."""
    expired = Event()
    with catalog.connect_readonly() as connection:

        def interrupt() -> None:
            expired.set()
            connection.interrupt()

        timer = Timer(TIMEOUT_S, interrupt)
        timer.start()
        try:
            frame: pl.DataFrame = connection.sql(sql).pl()
        except duckdb.Error as err:
            if expired.is_set():
                raise SQLTimeout("The query exceeded the SQL time limit") from err
            raise SQLRefused("The query could not be executed") from err
        finally:
            timer.cancel()
            timer.join()
    if expired.is_set():
        raise SQLTimeout("The query exceeded the SQL time limit")
    if frame.height > MAX_ROWS:
        raise SQLRefused("The query exceeds one million result rows")
    return frame
