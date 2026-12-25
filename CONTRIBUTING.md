# Contributing to Actuary Valuation Kit

You do not have to write code to help:

- **Check a figure.** Work one policy by hand or in Excel, and open an issue with both answers.
- **Report what stopped you.** A confusing message or a missing step in
  [getting started](docs/getting-started.md) is a real fault.
- **Take a small task.** [Good first issues](docs/good-first-issues.md) lists five, each with
  where to look and how you know it is done.

**Never share real policies, assumption tables or company results**, in an issue, a change or an
attachment. `avk demo generate` writes an invented book for any product.

## Report a problem

Open an [issue](https://github.com/actuary-dev/actuary-valuation-kit/issues/new/choose) and fill in
the form: what you did, what you expected, what happened, and your versions.

## Set up to change the code

You need Git, Python 3.13 or 3.14 and uv 0.12.19 or newer. Install from the project root with the
[Linux guide](docs/LINUX.md) or the [Windows guide](docs/WINDOWS.md). The
[developer guide](docs/developer/README.md) explains the layout, and
[adding a product](docs/developer/adding-a-product.md) shows a complete extension.

## Make a change

For a change, write a failing product-level check using `avk check`, `avk run`
or `avk compile`, then make it pass. State which product and run types you
verified. If numbers are affected, show the first stage that differs and
give a worked example. Maintainers review saved-result changes and their
explanation before accepting them. See [output conventions](docs/output-conventions.md)
and the [saved demo guide](docs/developer/saved-demo.md).

## Check it

Run the [project checks](CLAUDE.md#checks) and include their results when you
submit your change. Regenerate reference pages with
`uv run python scripts/generate_reference.py` when a documented contract changes.
`python scripts/check_links.py` follows every link between the Markdown files, and
`uvx mkdocs@1.6.1 serve` shows the documentation as a site on your computer. If a screen in the
README changes, remake its recording with [`scripts/record_demo.py`](scripts/record_demo.py).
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
