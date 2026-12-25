# Use AVK from the tools you already have

AVK can work inside an assistant or a coding agent. You ask in plain words. The tool calls AVK,
and AVK calculates: the language model never works out a figure itself.

## 1. Install both packages

Connecting needs an installed copy, not the temporary one that `uvx` makes. Install
[uv](https://docs.astral.sh/uv/getting-started/installation/), then:

```sh
uv tool install "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" --with "avk-agents @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip#subdirectory=agentic"
```

If the terminal does not find `avk` afterwards, run `uv tool update-shell` and open a new one.

## 2. Connect your tool

| Your tool | Command | The tool's own instructions |
|---|---|---|
| Claude Desktop | `avk connect claude-desktop` | [Local MCP servers](https://modelcontextprotocol.io/docs/develop/connect-local-servers) |
| Claude Code | `avk connect claude-code` | [MCP](https://code.claude.com/docs/en/mcp) |
| Cursor | `avk connect cursor` | [MCP](https://cursor.com/docs/mcp) |
| VS Code with GitHub Copilot | `avk connect vscode` | [MCP configuration](https://code.visualstudio.com/docs/agents/reference/mcp-configuration) |
| OpenCode | `avk connect opencode` | [MCP servers](https://opencode.ai/docs/mcp-servers) |
| Gemini CLI | `avk connect gemini-cli` | [MCP servers](https://geminicli.com/docs/tools/mcp-server) |

The command shows the exact change to the tool's settings file and asks before it writes. The
old file is kept beside the new one, and the rest of your settings stay as they are.

- `--show` shows the change and writes nothing.
- `--undo` takes AVK out again.

Start the tool again afterwards.

**Claude Desktop without a terminal.** Releases that carry an `actuary-valuation-kit-….mcpb` file
can be installed from it: in Claude Desktop, open **Settings**, **Extensions** and choose the file.
It needs neither step 1 nor step 2. The first start downloads the Python packages, which can take
several minutes. Use the file or the command, not both.

## 3. Ask

- "Which AVK runs do I have?"
- "Value the run file at `~/books/valuation.json` and tell me the held reserve."
- "Compare the last two runs. Which policy groups explain the change?"
- "How does AVK calculate the held reserve? Show the formula."

A run started this way is stored on your computer in `~/avk-studio/assistant`.

**What leaves your computer.** AVK runs locally. The answers it gives to your tool go wherever
that tool sends its conversations, usually to a model provider. Follow your company's rules
before you use real policy data this way.

## Teach a coding agent

The skill is a short set of instructions for running, comparing, explaining and extending AVK.
Copy it into the folder where your agent looks for skills, for example:

```sh
avk connect skill .claude/skills
```

## Any other tool

Any tool that speaks the Model Context Protocol (MCP) can start the server with the command
`avk-mcp` and no arguments. For a tool that connects over HTTP, start it yourself:

```sh
avk-mcp --transport http
```

It listens on this computer only. When it starts, it says which file holds the access key.
`avk-mcp --help` lists the options, including `--all-tools` for the complete list of tools.

## Bring your own servers

You may have MCP servers of your own: a database, a document store, a spreadsheet. List them in
`~/avk-studio/assistant/mcp.json`, in the standard `mcpServers` format that their instructions use.
You can check them and choose their tools today. AVK's own assistant does not call them yet.

```sh
avk connect mine                 # what is listed, and what is on
avk connect mine try warehouse   # start it once and list its tools
avk connect mine on warehouse
avk connect mine off warehouse
```

- Every server is off until you switch it on.
- Only the tools that the server itself declares read-only are offered. Add another by name with
  `avk connect mine on warehouse --allow TOOL`.
- If an entry changes, it is off again until you have looked at it.

## If it does not work

| What you see | What to do |
|---|---|
| "AVK is running from uvx's temporary copy" | Do step 1, then connect again |
| The tool does not show AVK | Quit the tool completely and open it again. On Windows, also from the system tray; on a Mac, with Command and Q |
| The tool says that the server did not start in time | Wait a minute and start the tool again. The first start on a computer is the slowest |
| You moved or removed the installation | Run the `avk connect` command again |
