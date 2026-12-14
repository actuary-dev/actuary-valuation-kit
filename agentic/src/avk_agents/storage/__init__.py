"""Production storage on Postgres (plan sections 8.5 and 12).

`AVK_AGENTS_DATABASE_URL` selects Postgres for the checkpoints, the evidence ledger and the job
queue; unset, every store stays a local file. Nothing here imports psycopg at module level, so
the default install (without the `postgres` extra) never needs it.
"""
