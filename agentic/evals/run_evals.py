"""Run the evaluation suite and check the release thresholds (plan section 14).

    uv run python evals/run_evals.py                      # the demo world, no engine
    uv run python evals/run_evals.py --target all         # also the demo workspace
    uv run python evals/run_evals.py --target all --planted-books

Same as `avk-agents evals`; see `avk_agents.evals.run` for the options.
"""

from __future__ import annotations

import sys

from avk_agents.evals.run import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
