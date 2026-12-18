# Contributing to Actuary Valuation Kit

Use Python 3.13 or 3.14 and uv 0.12.19 or newer. Install from the project root
using the [Linux guide](docs/LINUX.md) or [Windows guide](docs/WINDOWS.md).

For an issue, describe the product, run type, expected result and observed
result. Include the command and a small invented example that reproduces the
issue. Use `avk demo generate` to create inputs. Keep actual policy books and
assumption tables out of issues, changes and attachments.

For a change, write a failing product-level check using `avk check`, `avk run`
or `avk compile`, then make it pass. State which product and run types you
verified. If numbers are affected, show the first stage that differs and
give a worked example. Maintainers review saved-result changes and their
explanation before accepting them. See [output conventions](docs/output-conventions.md)
and the [saved demo guide](docs/developer/saved-demo.md).

Run the [project checks](CLAUDE.md#checks) and include their results when you
submit your change. Regenerate reference pages with
`uv run python scripts/generate_reference.py` when a documented contract changes.
GitHub checks a pull request on Linux only, with every test except the heavy
ones listed in `tests/heavy_tests.txt` (`uv run pytest -m heavy` runs just those).
The complete suite, the installed-wheel check and Windows run when a maintainer
starts the workflow from the Actions tab. Run the complete suite locally before
asking for review, and add a test that takes 3 s or more to `tests/heavy_tests.txt`.
Add `-n auto --dist loadfile` to `uv run pytest` to spread the tests over your
cores, as CI does; each worker then gets its share of the Numba threads.

A change to the engine, the agent package or either front end also starts the cross-stack
checks: the engine names and arguments the agents use, one small job carried into the agents'
run store, the kernel baseline, and a fresh build of the front end that changed, which must
equal the files the package ships. Run them with `uv run pytest tests/contract`, and from
`agentic/` with `uv run pytest -c pyproject.toml --rootdir .. ../tests/contract`; after
`npm --prefix studio run build`, run
`python scripts/check_frontend.py src/avk/ui/studio/static`. The 100,000-policy regressions
run monthly, or when a maintainer asks for them when starting the workflow.
