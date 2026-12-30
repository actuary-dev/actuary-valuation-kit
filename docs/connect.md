# Use AVK from the tools you already have

AVK can work inside an assistant or a coding agent. You ask in plain words.
AVK calculates the run results. A separate AI conversation can calculate figures for a product check.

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
| Codex | `avk connect codex` | [MCP](https://learn.chatgpt.com/docs/extend/mcp) |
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

## 4. Make a product

Describe the product in your own words: "Build a term policy whose cover falls by a tenth each year.
A new conversation may work the figures out again." Your tool's AI writes it, and AVK asks the
questions, checks each answer and sends faults back.

1. The AI writes a specification. It asks you when an answer changes the product.
2. It writes the formulas. AVK compiles them, runs an invented example and checks the result.
3. A new conversation works the figures out again without seeing the formulas. AVK compares them. Some
   tools open one only when you ask for it, so say it in your request or answer yes when your tool
   asks. AVK cannot see whether the conversation is new, so the label says that this is the tool's
   own word. To have it done later, ask for only the second calculation.
4. You read the report and put the product in use, on the **New products** page of `avk start` or with
   `avk extend enable NAME --workspace ~/avk-studio`. AVK's tools cannot do this step. A coding tool
   with a terminal could type that command, so do not let your tool run it for you.
5. Ask for a run of the invented example or your own run file. If you supply a file, it
   chooses which products run. Check that it includes the product you want.

AVK writes a Markdown table in the workspace's `results` folder and asks the AI to show it
unchanged. If the reply would be too long, AVK gives the file path instead. Use the file
for the figures.

Read each case and scenario separately. The table shows the aggregate values at the reporting
step printed for each product. It leaves out zeros, individual policies, other steps and other
tables. A blank value appears as **Missing**. Ask for the original table if a value or row is
missing. Do not treat it as zero.

A build has the same limits as one on the New products page: 45 minutes and eight corrections. The
AI may read a product, compare it with the one it was made from, and check it again after a change.
When a current comparison is available, AVK subtracts the base total from the new total
for each changed shared column. It sums over all policies and steps in the invented example,
skipping missing values. If the comparison is missing, ask AVK to check the product again.
A zero change can mean that increases and decreases cancelled out. The comparison excludes
your own data and columns found in only one product. Each comparison replaces the previous
file for that product.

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
The assistant in the Studio can then use them.

```sh
avk connect mine                 # what is listed, and what is on
avk connect mine try warehouse   # start it once and list its tools
avk connect mine on warehouse
avk connect mine on warehouse --builds   # new products may read from it too
avk connect mine off warehouse
```

- Every server is off until you switch it on.
- Only the tools that the server itself declares read-only are offered. Add another by name with
  `avk connect mine on warehouse --allow TOOL`.
- If an entry changes, it is off again until you have looked at it.
- With `--builds`, the AI that writes a new product may look facts up there before it writes the
  specification. It gets read-only tools only, and the report lists each look-up. What the server
  returns goes to that AI, so give it no server that holds policies.

A web API works too, if it has an [OpenAPI](https://www.openapis.org/) description in JSON. Give its
address and the description. Each operation becomes a tool, and a `GET` counts as read-only:

```json
{"mcpServers": {"rates": {
  "url": "https://rates.example.com/v1",
  "openapi": "https://rates.example.com/openapi.json",
  "headers": {"Authorization": "Bearer ${RATES_KEY}"}
}}}
```

`${RATES_KEY}` is read from the environment, so the key stays out of the file.

## If it does not work

| What you see | What to do |
|---|---|
| "AVK is running from uvx's temporary copy" | Do step 1, then connect again |
| The tool does not show AVK | Quit the tool completely and open it again. On Windows, also from the system tray; on a Mac, with Command and Q |
| The tool says that the server did not start in time | Wait a minute and start the tool again. The first start on a computer is the slowest |
| You moved or removed the installation | Run the `avk connect` command again |
