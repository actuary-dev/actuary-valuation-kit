"""`python -m avk.ui` starts Valuation Studio, as `avk-studio` does (the `ui` extra)."""

from avk.ui.studio.server import main

if __name__ == "__main__":
    raise SystemExit(main())
