"""Evidence ledger, answer records, audit checks, rendering, redaction and pseudonymisation.

Modules the graph imports (audit, render, answer_record, redaction, pseudonymise, ledger) must stay
free of DuckDB and the engine; the DuckDB ledger implementation is `ledger_store`, injected by the
service wiring."""
