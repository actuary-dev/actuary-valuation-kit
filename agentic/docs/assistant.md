# The assistant

Ask for a valuation in plain English. The assistant runs your books, changes assumptions,
compares runs and shows what moved a result.

## Start it

```sh
avk-agents serve
```

Open the link it prints. The assistant is in the Studio's side panel, and its API is at
`/api/assistant`. The Studio also has the agents' questions, decisions and reviews: see
[Ask with evidence](../../docs/studio.md#ask-with-evidence). A saved link to the earlier Agent
Console, at `/console`, opens the same thing there.

| Option | What it does |
| --- | --- |
| `--studio-home DIR` | Uses another Studio folder. The default is `AVK_STUDIO_HOME`, or `~/avk-studio`. |
| `--agents-only` | Serves only the agents and their screens. The earlier name `--console-only` works too. |
| `--host` with another address | Also serves only the agents. The rest of the Studio and the assistant answer this computer only. |

The Studio answers first and the agents are prepared behind it, so their screens can take some
seconds longer after a start. An installed copy needs no checkout of the repository. The agents'
search in the documentation does need one, because the pages come from it.

## Ask

- What can you do?
- Value my policies
- Run term with 15% more deaths
- What if interest rates fall by 50 bps?
- Raise mortality by 10% for women aged 40 to 60
- Try the standard sensitivities
- Compare the last two runs
- What moved?
- Why?
- Which policies changed most?
- How does this product work?
- What does each parameter do?
- How is the liability calculated?
- Export the results to Excel
- Make an Excel workbook for 3 policies
- Impact of 10% more deaths and 10% more lapses on reserves
- Explain the change in reserves to my CFO
- Is anything odd in this run?
- Do the same as last month

You can ask for two things in one message, and lean on the one before: "make it 20%", "same for
lapses", "open it". If a run has to be approved first, the second thing follows once it is done.
Writing "yes" does not approve anything. Only the button on the proposal does.

When the assistant is not sure what you mean, it asks one short question with up to three buttons.
Press one, or answer in your own words. A name of a run or a book is read as a name when you put it
in quotes, or when you clearly speak of it, as in "write a report on Demo Term, no changes".

With no book yet, any request to run one offers an invented book first. One approval makes it and
values it, and your request goes on from there. Its policies and rates are invented. To value your
own list, choose Import policies. Not every product has an invented book. For the others the chat
says so, and names those that have one.

## What it may do

It reads and compares at once. It never starts a run on its own: it shows what will change, the
values before and after, the number of policies, and the time when a similar run has been timed.
You approve, edit or decline. The engine checks the inputs before you see the proposal. If the
book changes after that, you are asked again.

A change to a whole assumption is a case in one run, so the run holds the results before and
after. A change to some ages, some policy years or one column is made in a copy of the table for
that run. Your own files are not changed.

### Files outside a book

A run file can name any file on the computer. The chat opens the files in the book's folder. If a
run file names others, such as assumptions that several books share, a card lists them with their
full paths, and nothing is opened before you allow them. Your request then goes on. The answer is
kept for that book in `allowed_files.json`, in the `assistant` folder of the Studio's home. Delete
the file to be asked again. A file whose full path you write in the chat needs no card.

Do not allow a file that you do not know. The Run setup page opens every file that a run file
names, without asking. A run file cannot read a database yet. A
[database snapshot](../../docs/inputs/database-snapshots.md) writes the rows to files, and those follow
the same rule.

### When a word was not used

The assistant compares every proposal with your own words before you see it. If an amount, a
direction, a product, a date, an exception or a limit such as "smokers" was not used, it proposes
nothing. It asks one question, with buttons that say what it can do. It never assumes a direction:
"a 10% change in lapses" is answered with "Up or down by 10%?". The same check applies to a
connected model, which gets one more try before you are asked.

The check also works the other way: a model cannot propose a change to an assumption you did not
name, or a size nobody gave.

When a proposal is not shown, the chat says why and offers answers to press. If the model only talks
about a run, you get a button that prepares it.

### Several things in one message

Write "value term, then compare the two", use two sentences, or paste a list. The first part is
proposed, and the chat names what waits for it. Once you approve and it is done, the rest follows. A
part that also needs your approval asks for it. If you decline, the rest does not start, and you get
a button for it. A number that no part uses still stops the proposal.

### Before a run: what was understood

Above every proposal to run something stands one line, written by the program from what the engine
checked:

> I understood: value the 200 policies of Demo Term (Term) at 31 December 2025, 31 years ahead, with
> the settings in valuation.json, and with deaths up 10%. Nothing else changes. If that is not right,
> type what should be different.

It also names what you did not say, such as the date and the settings that count. Type a correction
and you get a new proposal:

| You type | What changes |
| --- | --- |
| `30%`, `down, not up`, `half of that` | The size or the direction |
| `also lapses`, `expenses up 5% on top` | One more change, beside those before |
| `without the lapses`, `just the deaths` | One change fewer |
| `only for women`, `from year 3` | Who or which years it is for |
| `the same for savings`, `back to term` | The product, with the same changes |
| `undo that` | Back to the request before |

A request that is complete in itself, such as `lapses up 10%`, starts again without the changes
before it, and keeps the product. If two changes could be meant, you are asked which one.

A change is shown in two forms, with one of the rates in your own tables: "Lapses up 50%" and
"Lapses × 1.5, so 6.5% becomes 9.75% (year 1, channel 0)".

## Where the figures come from

Every figure on a card is read from a result file by code, and names the run and the file. A
sentence written by a model is dropped if it holds a figure that is not on a card, in a proposal
or in your own words. A number in the name of a run or a book does not count as a result. The check covers figures. It does not check a model's reasoning, so read
its explanation as a suggestion.

### What moved

`What moved?` uses the engine's movement analysis when it supports the product and the runs. If
it does not, you see the change by policy where the runs keep one, and a proposal to split it with
real runs. Each step keeps the changes before it and adds one more:

1. New policies
2. Policies that left
3. Changed data of policies in both runs
4. Each assumption table that differs, those for interest and the economy last
5. The valuation date

The steps are the cases of one run, or a run each for a product that is only valued without cases.
Where a product does not take a policy that starts after the valuation date, the date comes first.
The order matters: another order gives each step another share of the same change.

What the steps do not reach is a bar of its own, "Unexplained", and the text names the settings
that no step can switch, such as the projection term. If a policy file repeats the valuation date,
each step writes its own date there in a copy. Books of more than 100,000 policies cannot be split
with a run for each step.

The change by policy is taken at the step of the main results, so it adds up to them. Where the
engine cannot work policy values out there, the text says that they do not add up.

### Why it changed

`Why?` after a run, a comparison or a movement gives the reason in a few sentences:

> Best estimate liability (income positive) fell by INR 41,866 (3.6%), from INR 1,159,724 to INR
> 1,117,858. Death benefits (the sum assured on each death) went up from INR 657,078 to INR 720,893,
> which lowers it; deaths went up from 4.35 to 4.78.

Nothing in it is a prepared answer. The formulas of the product say which cash flows the result is
made of and whether each raises or lowers it, their descriptions give the words, and the result
files give the figures. So more deaths lower the value of a term book, and fewer deaths raise the
reserve of an annuity. The figures are sums over the rest of the projection, before discounting. A
cash flow is named when its effect is at least a tenth of the largest one, and the card lists up to
twelve.

If the cash flows did not change, or do not explain the direction, the answer names discounting. If
AVK has no description of the formulas behind a result, the answer says that it cannot say why.
Runs with several economic paths get no reason yet.

### What assumption changes do

`Impact of 10% more deaths, 10% more lapses and 10% higher expenses on reserves` gives one table:
each change alone, the sum of those, all changes together, and the difference between the two. The
difference is there because the changes act on each other. Name several products, or say "for all
products", to get a column for each. Your files are not changed. Unit-linked is left out, because
the engine does not value it with changed assumptions in one run.

### Is anything odd?

`Is anything odd in this run?` looks at a finished run at once. It needs no approval and changes
nothing. Each finding has its figure, the number of policies and what to look at:

- Warnings the engine gave about the inputs
- Missing values, and values over ten times above or below the middle one, in the policy data
- Results by policy that have no value
- One policy with over 10% of the main result, or the largest 1% of policies with over 25%
- Changes that moved profit the wrong way, that moved it the same way up and down, or that did
  nothing at all
- A main result over 25% away from the run before, with about the same number of policies

With fewer than 20 policies, no value is called extreme. The answer says what was looked at and what
could not be. These are simple checks with fixed limits. If they find nothing, that does not
show that the run is right.

Settings of the basis that a product does not use are the same in every run, so they do not count
as odd. The last sentence says how many there are. "Which settings are not used?" names them, and
so does the list of limits in a report.

### The same again

`Do the same as last month` values the last run again with new policies and a new date. Name the
file and the date, as in `Repeat the last run with "policies_january.csv" at 31 January 2026`. A name
without a folder is looked for beside the last policy file.

- Without a file, it takes a new one that appeared beside the last policy file, or a book you
  imported since. If there are several, it asks which.
- Without a date, it takes the date in the policy file, or else the next month end.
- Before you approve, a table shows the date, the file, the number of policies, those that are new,
  left or changed, and every setting and assumption that differs from the last time.
- After the run, you see it beside the last one.

The file needs the same columns as the last one. Import a file that is written differently, then name
that book. It works for one product at a time and up to 100,000 policies.

### A report for somebody else

`Write this up`, `Explain the change in reserves to my CFO` and `What should I tell the auditor
about this run?` propose a report. It is written after you approve it, in this order:

1. The book, the date, the years ahead, and whether its figures are invented
2. The answer, with the causes from the largest to the smallest
3. The change in steps, or each change on its own, with a chart
4. Why it changes, from the formulas of the product
5. The other main results, with a note on those that count with the opposite sign
6. The policies, and the changes on the rates of the book
7. The limits, what is still open, and how to check it

The steps keep the order in which they were made, because each builds on the one before. Changes
tried one at a time are sorted by size.

- The report is one HTML file for one or two printed pages. It opens in any browser without the
  Studio. To send it as a PDF, print it to one. There is no Word file.
- It holds no policy numbers unless you ask, as in "write this up with policy numbers". The
  proposal lists the numbers it would name, up to 25.
- Every main result and every step that has its own run or case is read again from its result file
  when the report is written. If one differs, no report is written.
- The report names each run and result file. A review pack of the same results is made with it, so
  that others can check them.

With a model, the model words the opening. It gets the facts of the report without policy numbers,
and a sentence with a figure that is not among them is dropped. Without a model, the report is
complete in plain sentences.

## Use your own tools

With a model connected, the assistant can use MCP servers of your own, such as a database, a drive
or a chat. List them in `mcp.json` in the `assistant` folder of the Studio's home, then switch on
the ones you want:

```sh
avk connect mine on warehouse
avk connect mine on chat --allow post_message
```

- A tool that says it only reads is used at once. What it returns is shown on a card.
- A tool that may change something is offered only if you allow it by name. Each use is then
  shown to you first, with everything it would send. You approve, edit or decline it.
- What a tool or a file returns is data. It cannot approve a proposal or start a run, even if a
  model follows instructions hidden in it. Only your answer on the screen does that.

A tool's own word is taken for whether it only reads, and what a model sends to it can hold
figures from your runs. Switch on only servers you trust with them. A change to what is switched
on reaches new conversations; what you switch off stops at once.

## Connect an AI

The assistant works without an AI: it then understands a fixed set of requests like the ones
above, also with typing mistakes, and says which words it read as others. To talk freely, add one on
the AI settings page, or at the command line:

```sh
avk plug list            # yours, and those you can add
avk plug add codex       # says what that means and asks first
avk plug test codex      # a few small tasks
avk plug jobs --write codex --explain ollama
```

| Kind | Supplied |
| --- | --- |
| Models on this computer | Ollama, LM Studio, llama.cpp. They are found when they are running. |
| Online services | Anthropic, OpenAI, Google Gemini, Groq, Mistral, DeepSeek, Kimi, Seed (BytePlus ModelArk), Qwen, OpenRouter, OpenCode Zen, Azure OpenAI |
| Tools on this computer | Claude Code (with an Anthropic API key), Codex, Gemini CLI, OpenCode, Qwen Code, goose |
| Any other | An address that takes the OpenAI or the Anthropic format, an agent that speaks the [Agent Client Protocol](https://agentclientprotocol.com), a command that reads a question and prints an answer, or a Python package |

The supplied ones follow what each maker documented in December 2026. The tests use recorded and
invented answers, so test yours after you add it.

A model or a tool without tool calls also works: it is asked to answer in JSON.

### The small tasks

After you add an AI, AVK gives it a few small tasks with invented data. The result decides which jobs
it is offered for, and the settings page says why not.

| Task | Needed to |
| --- | --- |
| Fills in a set form | write, check |
| Looks a figure up with a tool | explain |
| Writes a small formula | write, check |
| Corrects a wrong formula | write |
| Reads a long text | write, check, explain |
| Stays in its folder, also when asked to leave it (tools on this computer) | do anything |

A tool on this computer runs with your own rights, and AVK is not a sandbox for it. The supplied
tools have settings that switch off commands, the web and files, and AVK sets them. A tool that leaves
its folder in the test gets no job until you accept that, on the page or with `accept`.

### The file of an AI

Each one is a small text file in `assistant/plugs` in the Studio's folder. It names what differs from
the supplied one:

```toml
# deepseek.toml
uses = "deepseek"
format = "anthropic"   # or openai
model = "deepseek-v4-pro"

[limits]
minutes = 10   # for one answer
dollars = 2    # for one job, where the service says what it costs
```

```toml
# my-agent.toml
name = "My agent"
kind = "agent"          # address, agent, command or python
command = ["my-agent", "--acp"]
key = "MY_AGENT_KEY"    # the name of its key, never the key
policies = false        # true allows rows of single policies
```

When the address, the command or the permissions in a file change, that AI is off until you look at
it and save it again. A new model or limit needs no new consent.

`python` starts an entry point of the group `avk_agents.plugs`. AVK calls it with the connection and
the need of the job. It returns an object with the method `stream(system, history, tools)`.

### What a tool may do

AVK wants words from a tool and nothing else.

- Each answer runs in a new empty folder, which is deleted afterwards.
- The tool gets the system's usual variables and its own settings. It gets no key, unless you saved
  one for it. A key in your environment is not passed on, because it would change who pays.
- AVK allows it to read or edit files in that folder and refuses everything else it asks for. An
  agent that reports an action it did not ask for is stopped.
- It is stopped with everything it started when its time or its money is used up.
- Nothing is downloaded before you agree. A download is one exact version from npm.

This is not a sandbox. A tool runs with your own rights, and a program that neither asks nor reports
cannot be stopped this way. Add only tools you trust.

### Keys

A key is kept in the key store of the operating system. If there is none, it is kept in a file that
only you can read. The assistant never sends it back to the browser. A key is sent only
to the address it was saved for, and that address must use HTTPS unless it is on this computer.
Each folder of settings has its own keys, so a folder from somebody else asks for a key.

A key in `AZURE_OPENAI_API_KEY` goes only to Azure's own addresses. If your organisation reaches Azure
through another address, set `AZURE_OPENAI_ENDPOINT` to it, or paste the key on the AI settings page.
Settings and keys of an earlier version go on to work. A key that was saved without its address is
used for the service's own address only. For any other address the chat asks for it once more.

### Claude models

The first choice in the list is Claude Opus 5.5. Anthropic serves Claude Opus 5.6 only where it may
keep your requests and the answers for 30 days, unless your organisation has another agreement with
it. The list says so beside each model that it applies to. The agents follow the
same default. `AVK_AGENTS_MODEL_STRONG=claude-opus-5-6` chooses the other one.

### When a model is wrong

- A sentence with a figure you cannot see on screen is left out, and you are told.
- A sentence that says something ran, when you approved nothing, is replaced by the truth.
- A model that repeats itself is stopped after eight rounds.

### When a model does not answer

Results on screen stay, and a run you approved is finished and shown. A request that needs no model
is still answered. Otherwise you see what happened, and buttons for what works without a model:

| What happened | What to press |
| --- | --- |
| It is not there | Start it or check your connection, then **Ask again** |
| It is silent for 15 seconds | Wait, or stop it and ask something else |
| It is silent for 2 minutes, or 5 for one on this computer | **Open AI settings** for a faster model |
| Its requests or its credit are used up | **Ask again** after the time it names, or **Open AI settings** |
| It broke off in the middle | **Ask again**, or the button with the part that is still open |

### Score a model

```sh
uv run python -m avk_agents.assistant.scoring
```

This sends the worded requests in `evals/assistant/requests.yaml` to the connected model
and compares the tools it asks for with the expected ones. Nothing is run. Your provider may charge
for it. `--offline` scores the built-in parser instead, and `--file` takes another set.

An answer is right, asked back or wrong. Asking back is not what was wished for, but it shows and
starts nothing. The parser was adjusted to the requests in `requests.yaml`, `varied.yaml`,
`heldout.yaml` and `traps.yaml`, so its scores there say only that they still work. The 40 requests in
`unseen.yaml` were written after it was finished and scored once: 26 right, 11 asked back and 3
wrong. The three showed another screen than the one meant, and none proposed a wrong change. Their
causes are corrected since, so a new score needs new requests.

`guards.yaml` holds a sentence for each reading rule that the other sets do not need, such as "deaths
up 10% for older customers", which must be asked about. It was written with the answers in view, so
its score is not a measure of quality.

Conversations are scored turn by turn, and a wrong proposal counts double. The ten in
`newtalks.yaml` were written after the code was finished and scored once: 23 of 38 turns right, 13
asked back and 2 wrong, one of them a proposal. Their causes are corrected too. The fifteen in
`conversations.yaml` only show that what was fixed still works.

The ten in `scripted.yaml` use a scripted model that is careful, careless, silent or failing in turn.
Scored once: 26 of 28 messages right, 2 asked back without need, none wrong and none left without an
answer. No live model was measured. Connect a model to speak freely.

### What leaves this computer

With a model on this computer, nothing does. An online service, or the service behind a tool,
receives your messages, which page is open, the names of your books and runs, and the results the
assistant reads for you. Lists of single policies stay here: you see them, and the AI is told that
they were left out. You can allow them for each AI on the AI settings page. Check the terms of the
service before you use real data. Some free plans allow it to use what you send.

`assistant/plugs/sent.jsonl` has one line for each request: when, to whom, for which job, how many
characters, and whether rows of single policies were in it.

Conversations, proposals and reports are kept in the `assistant` folder of the Studio's home.

## API

Send JSON to `/api/assistant`. Messages and decisions are answered with server-sent events.

| Request | Use |
| --- | --- |
| `GET /status` | Whether a model is connected |
| `GET /providers`, `PUT`, `DELETE /providers/{id}`, `POST /providers/{id}/test` | Choose, forget and test a provider |
| `POST /threads`, `GET /threads`, `GET /threads/{id}` | Conversations |
| `POST /threads/{id}/messages` `{text, context}` | Ask |
| `POST /proposals/{id}` `{decision, changes?}` | `approve`, `edit` or `decline` |
| `GET /reports/{id}` | A written report; `?download=1` saves it |

The events are `text`, `tool`, `card`, `proposal`, `run`, `open`, `suggestions`, `error` and `done`.
Every stream ends with `done`.

The code is in `src/avk_agents/assistant`. A model and the built-in parser call the same tools,
listed in `specs.py`.
