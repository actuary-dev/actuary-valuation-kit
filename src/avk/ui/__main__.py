"""`python -m avk.ui`: start the operator app with Streamlit (the `ui` extra)."""

import sys
from pathlib import Path


def main() -> int:
    from streamlit.web import cli

    app = Path(__file__).with_name("app.py")
    sys.argv = ["streamlit", "run", str(app), *sys.argv[1:]]
    return int(cli.main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
