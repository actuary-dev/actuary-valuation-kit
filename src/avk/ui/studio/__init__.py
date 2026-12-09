"""AVK Valuation Studio: a local web front end over the public API.

`avk-studio` serves a React application (built into `static/`) and a JSON API. Every run
is composed as an ordinary run file with edited input copies, executed by `avk.api` in a
worker process and kept with its inputs, outputs and audit workbooks. Imports are
restricted to `avk.api` and `avk.runtime.progress`.
"""
