"""Defensive SQL guard regression tests (plan sections 6.2 and 15)."""

import pytest

from avk_agents.mcp_servers.actuarial_data.sql_guard import SQLRefused, guard

VIEW = "r_0123456789abcdef__aggregate_output"
OTHER = "r_fedcba9876543210__aggregate_output"


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT Product FROM {VIEW}; SELECT 1",
        f"COPY (SELECT Product FROM {VIEW}) TO 'test.csv'",
        "ATTACH 'other.db' AS remote",
        "INSTALL fts",
        "LOAD fts",
        "PRAGMA version",
        "SET threads=3",
        "CREATE VIEW v AS SELECT 1",
        "EXPORT DATABASE 'output'",
        f"SELECT * FROM {VIEW}",
        f'SELECT "Policy_Number" FROM {VIEW}',
        f'SELECT "Ｐｏｌｉｃｙ＿Ｎｕｍｂｅｒ" FROM {VIEW}',
        f"SELECT Policy_Number AS public_column FROM {VIEW}",
        f"SELECT Product FROM {VIEW} WHERE EXISTS (SELECT 1 FROM {OTHER})",
        f"WITH safe AS (SELECT Product FROM {OTHER}) SELECT Product FROM safe",
        f"WITH {VIEW} AS (SELECT Product FROM {OTHER}) SELECT Product FROM {VIEW}",
        f"SELECT Product FROM {VIEW} JOIN information_schema.tables ON true",
        f"SELECT v.Product FROM {VIEW} v NATURAL JOIN {VIEW} w",
        f"SELECT Product FROM {VIEW} JOIN duckdb_tables() ON true",
        f"SELECT Product FROM {VIEW} JOIN read_parquet('missing.parquet') ON true",
        f"SELECT Product FROM {VIEW} JOIN query('SELECT ' || '* FROM runs') ON true",
        f"SELECT current_setting('threads') FROM {VIEW}",
        f'SELECT Product FROM "{VIEW}\u200b"',
        f"SELECT Product FROM main.{VIEW}",
        f"SELECT Product FROM {VIEW} ORDER BY random()",
    ],
)
def test_refuses_unapproved_statements_relations_columns_and_functions(sql: str) -> None:
    with pytest.raises(SQLRefused):
        guard(sql, {VIEW})


def test_cte_and_comments_keep_only_the_authorised_source() -> None:
    sql = f"""
        -- harmless comment referencing {OTHER}
        WITH sub AS (SELECT Product FROM {VIEW})
        SELECT Product, COUNT(*) AS records FROM sub GROUP BY Product
    """
    guarded, sources = guard(sql, {VIEW})
    assert sources == {VIEW}
    assert OTHER not in guarded
    assert "ORDER BY Product" in guarded and guarded.endswith("LIMIT 1000001")
