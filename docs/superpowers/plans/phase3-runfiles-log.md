# Phase 3: versioned run files and migration (work log)

## Plan

1. Version dispatch at the run-file loader: no `Version` = version 1, read as
   before; `Version: 2` = canonical keys; both normalize to one `RunConfig`.
2. `avk config migrate` and `avk.api.migrate_run_file`: separate destination,
   dry run, `--force`, JSON/YAML kept, relative paths rebased, verified first.
3. Path-resolution docs, explicit retirement of `Stream_Parquet_Path`.
4. Tests for every run type, edge cases, and byte-identical outputs.

## Done

- `src/avk/runs/run_file.py`: reading (repeated keys rejected), version
  dispatch, key map, run-folder path sites, rebasing helpers.
- `src/avk/runs/config.py`: loader and `RunConfig` before-validator use the
  dispatch; `stream_parquet_path` field removed.
- `src/avk/runs/registry.py`: failure evidence reads either version's
  `Output_Path` / `Root_Folder`.
- `src/avk/runs/migrate.py`, `avk.api` exports (`migrate_run_file`,
  `RunFileMigration`, `run_file_settings`), CLI group `avk config migrate` in
  its own functions (`_add_config_arguments`, `_config_command`).
- Tests: `tests/runs/test_run_file_versions.py` (33),
  `tests/runs/test_run_file_migration.py` (67: every run file of the TERM,
  CREDIT_LIFE, UNIT_LINKED and PARTICIPATING demos plus Sensitivities, cases
  CSV, Scenario_Summary, multi-asset generator, cost-of-capital IFRS 17 and
  Dynamic_Lapse variants, JSON and YAML, same folder and another folder, and
  back to version 1), `tests/runs/test_run_file_parity.py` (5 TERM modes run
  from another working directory via JSON, YAML and both migrated files:
  ordered outputs byte-identical).
- Docs: `docs/run-files.md` (key table, path table, examples, proposed
  retirement), generated `docs/reference/run-file.md` gains a version 2 column,
  how-tos, README, CHANGELOG.

## Decisions made (defaults chosen)

- Version 2 renames five top-level keys only: `fiscal_start_month` ->
  `Fiscal_Start_Month`, `Products_to_run` -> `Products_To_Run`, `Output_path`
  -> `Output_Path`, `Output_seriatim_cf_flag` -> `Output_Seriatim_Cashflows`
  (value stays 0/1), `root_folder` -> `Root_Folder`. Nested keys unchanged.
  Version 2 rejects field-name spellings (`valuation_date`, `Inputs.replace`).
- `Version` must be the integer 1 or 2.
- `Stream_Parquet_Path` was read by nothing (only declared in `RunConfig`):
  version 1 ignores it with a `FutureWarning`; version 2 rejects it; migration
  drops it.
- Two spellings of one setting were already rejected (as an extra input);
  now the message names both. A key repeated in one JSON/YAML mapping is now
  rejected (previously the last value silently won). YAML merge keys allowed.
- `Output_Path` and `Root_Folder` resolve against `--root`/working directory,
  not the run folder, so migration never rebases them.
- Paths inside a separate stress-set file or a cases CSV resolve against the
  run file's folder; relocating such a run file is refused with the paths
  named (e.g. the PARTICIPATING demo `capital.json`). Settings of an unknown
  scenario generator are treated as possible file names (relocation refused).
  Known generator path settings: `MultiAssetLognormalESG` Assets, Correlations
  (`GENERATOR_PATH_SETTINGS` in `run_file.py`; a new generator with file
  settings should be added there).
- YAML migration edits the text (comments and layout kept) when only
  top-level renames and path values change, verified by re-parsing; otherwise
  rewrites with `yaml.safe_dump` and says so. Line endings kept.
- The demo generator still writes version 1 files.

## Decisions left for the maintainer

1. The key map above (names, and whether `Projection_Term` should state its
   unit in version 2).
2. The version 1 retirement schedule proposed in `docs/run-files.md`.
3. Whether the demo generator, examples and tutorials should write version 2.
4. Whether rejecting repeated keys in one mapping is acceptable for version 1.

## Checks (on 4235ce1, after merging feature/phase3 at a11505a)

- `ruff check`, `ruff format --check`: pass. `mypy`: no issues (189 files).
  `lint-imports`: 15 contracts kept. `generate_reference.py --check`: current.
- New tests: `test_run_file_versions.py` 33, `test_run_file_migration.py` 67,
  `test_run_file_parity.py` 5: all pass.
- Existing touched tests (scenario summary, dynamic lapse, documentation,
  demo-suite audit tests, run-path validation, scenarios CLI): 44 pass.
- Full `pytest` through the lock: 1210 passed, 11 deselected (default
  markers), 25 min 53 s.
- `scripts/check_clean_install.py` and `uv build`: pass.
- Not run: `pytest -m slow` (no projection or source-layout change).

## Status

Complete on the worker branch; ready for the orchestrator's review and merge.
