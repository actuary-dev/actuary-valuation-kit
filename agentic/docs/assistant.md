# The assistant

Ask for a valuation in plain English. The assistant runs your books, changes assumptions,
compares runs and shows what moved a result.

## Start it

```sh
avk-agents serve
```

Open the link it prints. The Studio is at `/`, the Agent Console at `/console`, and the
assistant is in both the Studio's side panel and its API at `/api/assistant`.

| Option | What it does |
| --- | --- |
| `--studio-home DIR` | Uses another Studio folder. The default is `AVK_STUDIO_HOME`, or `~/avk-studio`. |
| `--console-only` | Serves only the Agent Console, at `/`. |
| `--host` with another address | Also serves only the Console. The Studio and the assistant answer this computer only. |

The Studio answers first and the Console is prepared behind it, so `/console` can take some seconds
longer after a start. An installed copy needs no checkout of the repository. Searching the
documentation from the Console does need one, because the pages come from it.

## Ask

- What can you do?
- Value my policies
- Run term with 15% more deaths
- What if interest rates fall by 50 bps?
- Raise mortality by 10% for women aged 40 to 60
- Try the standard sensitivities
- Compare the last two runs
- What moved?
- Which policies changed most?
- How does this product work?
- What does each parameter do?
- How is the liability calculated?
- Make an Excel workbook for 3 policies

You can ask for two things in one message, and lean on the one before: "make it 20%", "same for
lapses", "open it". If a run has to be approved first, the second thing follows once it is done.
Writing "yes" does not approve anything. Only the button on the proposal does.

With no book yet, any request to run one offers an invented book first. One approval makes it and
values it, and your request goes on from there. Its policies and rates are invented. To value your
own list, choose Import policies.

## What it may do

It reads and compares at once. It never starts a run on its own: it shows what will change, the
values before and after, the number of policies, and the time when a similar run has been timed.
You approve, edit or decline. The engine checks the inputs before you see the proposal. If the
book changes after that, you are asked again.

A change to a whole assumption is a case in one run, so the run holds the results before and
after. A change to some ages, some policy years or one column is made in a copy of the table for
that run. Your own files are not changed.

## Where the figures come from

Every figure on a card is read from a result file by code, and names the run and the file. A
sentence written by a model is dropped if it holds a figure that is not on a card, in a proposal
or in your own words. The check covers figures. It does not check a model's reasoning, so read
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

## Connect a model

The assistant works without a model: it then understands a fixed set of requests like the ones
above, also with typing mistakes, and says which words it read as others. To talk freely, choose a provider on the AI settings page.

| Kind | Providers |
| --- | --- |
| On this computer | Ollama, LM Studio, llama.cpp. They are found when they are running. |
| Hosted | Anthropic, OpenAI, Google Gemini, Groq, Mistral, OpenRouter, OpenCode Zen, Azure OpenAI |
| Any other | An address that follows the OpenAI chat format |

A model without tool calls also works: it is asked to answer in JSON.

An API key is kept in the key store of the operating system. If there is none, it is kept in a
file that only you can read. The assistant never sends it back to the browser. A key is sent only
to the address it was saved for, and that address must use HTTPS unless it is on this computer.

### Claude models

The first choice in the list is Claude Opus 5.5. Anthropic serves Claude Opus 5.6 only where it may
keep your requests and the answers for 30 days, unless your organisation has another agreement with
it. The list says so beside each model that it applies to. The agents of the Console follow the
same default. `AVK_AGENTS_MODEL_STRONG=claude-opus-5-6` chooses the other one.

### When a model is wrong

- A sentence with a figure you cannot see on screen is left out, and you are told.
- A sentence that says something ran, when you approved nothing, is replaced by the truth.
- A model that repeats itself is stopped after eight rounds.
- If the service fails, a request that needs no model is still answered.

### Score a model

```sh
uv run python -m avk_agents.assistant.scoring
```

This sends the worded requests in `evals/assistant/requests.yaml` to the connected model
and compares the tools it asks for with the expected ones. Nothing is run. Your provider may charge
for it. `--offline` scores the built-in parser instead.

### What leaves this computer

With a model on this computer, nothing does. With a hosted provider, it receives your messages,
which page is open, the names of your books and runs, and the results the assistant reads for
you. That can include policy numbers and values by policy. Check the provider's terms before you
use real data. Some free plans allow the provider to use what you send.

Conversations and proposals are kept in the `assistant` folder of the Studio's home.

## API

Send JSON to `/api/assistant`. Messages and decisions are answered with server-sent events.

| Request | Use |
| --- | --- |
| `GET /status` | Whether a model is connected |
| `GET /providers`, `PUT`, `DELETE /providers/{id}`, `POST /providers/{id}/test` | Choose, forget and test a provider |
| `POST /threads`, `GET /threads`, `GET /threads/{id}` | Conversations |
| `POST /threads/{id}/messages` `{text, context}` | Ask |
| `POST /proposals/{id}` `{decision, changes?}` | `approve`, `edit` or `decline` |

The events are `text`, `tool`, `card`, `proposal`, `run`, `open`, `suggestions`, `error` and `done`.
Every stream ends with `done`.

The code is in `src/avk_agents/assistant`. A model and the built-in parser call the same tools,
listed in `specs.py`.
