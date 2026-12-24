# Methodology docs MCP

Run `uv run avk-docs-mcp` from `agentic/` for stdio. The entry point indexes
the repository's current HEAD before serving. To prepare the index for another
revision or for an in-process server, call `build_index(settings, commit)`
from `avk_agents.mcp_servers.methodology_docs.server`. The builder returns the
full commit ID. Pass that ID to searches and section lookups for historical
runs. Each build adds a snapshot to `Settings.docs_index`.

An explicit product filters to passages tagged with that product. Omit the
product to include general methodology. Long sections can have multiple
passages at the same heading. `get_section` returns the first passage and
`get_passage` resolves any individual citation. Clients should treat the
`text` field as quoted source data.

## Licensed regulatory extracts

Set `AVK_AGENTS_REGULATORY_CORPUS` to a directory containing JSON or YAML
manifests. Each file contains one record or a list of records. For example, this
manifest describes an invented fixture.

```yaml
regime: solvency_ii
citation: 2015/35 Article 39
version: synthetic-fixture-v1
text_file: extracts/synthetic-article-39.md
```

Use `ifrs17` for IFRS 17 and a citation such as `Paragraph B119`. Use
`2009/138/EC` in the citation for the Solvency II Directive. Supply either
`text_file`, a UTF-8 file within the corpus, or `text`, the literal extract.
For direct lookups, configure the edition applicable to the analysis. If the
same citation resolves to multiple editions, the tool asks for an unambiguous
corpus. Include an edition ID in `version` to keep its citations distinct.
Keep historical extracts and manifests with `active: false` to make their
citations resolvable by ID while the direct lookup uses the applicable edition.

## Governance sources

Set `AVK_AGENTS_GOVERNANCE_STORE` to the record directory, or use the
`governance/` directory under `AVK_AGENTS_HOME`. JSON and YAML records use
the fields in `GovernanceRecord`. The loader derives `passage` from
`summary`. Optional `products` and `legal_entities` lists restrict the
record to principals with those entitlements. Both ends of a file record's
effective date interval are inclusive. Preserve superseded records and their
original summaries under distinct record IDs so earlier citations can resolve.

For the demo, point `AVK_AGENTS_GOVERNANCE_STORE` to
`agentic/demo/governance/` and look up `demo-ul-be@1` as of
`2025-06-30` or `2025-07-01`. The server also reads the engine approval
register and resolves its decisions at the end of the requested UTC day.
