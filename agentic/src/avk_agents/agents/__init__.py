"""LangGraph orchestration (plan section 8).

Nothing here may import the engine, the catalogue, the job queue, the MCP servers, the service or
DuckDB: data and compute arrive only through MCP tools (the import contract "Agents reach data and
compute only through MCP"). Runtime dependencies (tool gateway, ledger, models) are injected.
"""
