# AVK agents

The assistant for [Actuary Valuation Kit](https://github.com/actuary-dev/actuary-valuation-kit), a free and open
engine for life insurance valuations. It sets up runs, compares them and explains what moved, in plain words.
It also lets your own AI tool use AVK.

## Start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), open a new terminal and run:

```sh
uvx --from "actuary-valuation-kit[ui]" --with avk-agents avk start
```

Your browser opens on an invented book. Press **Ask** and type *What if deaths go up by 10%?* The assistant shows
what it will run and waits for your approval. This works without an AI model.

- [Ask the assistant](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/agentic/docs/assistant.md), and choose an AI
  for longer requests.
- [Connect your own AI tool](https://github.com/actuary-dev/actuary-valuation-kit/blob/main/docs/connect.md): Claude Desktop, Claude
  Code, Codex, Cursor, VS Code, OpenCode or Gemini CLI. Your tool may send the conversation and AVK's answers to
  its model provider.

AVK calculates the results of a run. An AI model does not.

Under Apache 2.0, for Python 3.13 and 3.14 on Windows and Linux.
