# For coding tools that work on AVK

Read [CLAUDE.md](CLAUDE.md) first, whatever tool you are. It holds the layout of the engine, the
rules that keep its figures right, and the checks to run. This page holds only what is not there.

## Is a change to AVK needed?

- **A new product, benefit or reserving basis** needs none. Make a package outside this repository:
  `avk extend new NAME --from TERM`, then follow [Extending AVK](docs/extending.md). With AVK's tools
  connected, call `build_product` ([how to connect](docs/connect.md)).
- **A change to the engine, a screen or a document** belongs here.
  [CONTRIBUTING.md](CONTRIBUTING.md#make-a-change) says what to show with it.

## The three projects

| Folder | What it is | Set up | Check it from that folder |
|---|---|---|---|
| `.` | The engine and the `avk` command | See CLAUDE.md | See CLAUDE.md |
| `agentic/` | The assistant, the product builder and the MCP server | `uv sync --locked` | `uv run ruff check .`, `uv run mypy`, `uv run lint-imports`, `uv run pytest` |
| `studio/` | The web app, built into `src/avk/ui/studio/static` | `npm ci` | `npm run typecheck`, `npm test` |

`agentic/` installs a copy of the engine. After a change in `src/avk`, run this in `agentic/`:
`uv sync --reinstall-package actuary-valuation-kit`.

## How to work

1. Run the tests of the part that you change, and the complete checks once at the end.
2. If a figure moves and nobody asked for it, stop and say which figure and why. Do not change a saved
   table, a tolerance or a test to make it pass.
3. Do not edit what is generated: `docs/reference`, `src/avk/ui/studio/static` and `uv.lock`. Change
   the source and run its command.
4. Write for an actuary who does not program: short sentences, and what to do next.
5. Leave commits, pushes and releases to the person, unless they ask for them.
