# Getting started

Use invented policies to [find the reserve](#find-the-reserve), [ask the assistant](#ask-the-assistant)
or [connect your own AI](#connect-your-own-ai). Only the last two need the extra package.

## 1. Install uv

On Windows, run `winget install --id astral-sh.uv -e`. On Linux, use the command on
[uv's installation page](https://docs.astral.sh/uv/getting-started/installation/). Open a new PowerShell window on Windows or a new terminal on Linux.
Run `uvx --version` to check it works.

AVK is tested on Windows and Linux. Nobody has tried it on a Mac. It needs an Apple chip (M1 or
later) and macOS 12 or later.

The first start downloads AVK and its dependencies. It may also download Python. On one laptop with a
fast connection and nothing stored from before, the result was ready 64 seconds after the command on Windows,
and after 63 seconds on Linux.

## 2. Start AVK

For the first reserve, paste this command on either system.

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" avk start
```

Keep the terminal open. On a fresh start, AVK creates and values 1,000 invented term policies.
It also starts a second run with 15% more deaths. Later starts reuse the existing demo book
and completed runs. AVK opens **Results** in your browser. Press **Ctrl+C** in the terminal
to stop. AVK keeps your work in the `avk-studio` folder in your home folder.

### Find the reserve

1. In **Results**, the large figure is the **Best estimate liability**: what the future cash flows of the
   whole book are worth. Beside it is the effect of 15% more deaths.
2. Further down, under **Also on this date**, read **Reserves (best estimate)**: **311,989.29**. This is the
   reserve held for the whole book after reinsurance, on the valuation date.
3. Press a figure to see its formula, its inputs and the policies that weigh most.
4. Open **Home**, type *what if deaths go up by 10%?* and press Enter. AVK values the book again and shows the
   answer.

[How to read the figures](output-conventions.md#dates-and-opening-reserves) explains the difference between the
two amounts. For every month, open **Tables** and **Totals by month**.
This demo is a term valuation. See the separate runs and limits for
[Solvency II](solvency-ii.md) and the [United States](united-states.md).

### Ask the assistant

Stop the first session with **Ctrl+C**. Start Studio with the assistant included.

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" --with "avk-agents @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip#subdirectory=agentic" avk start
```

Press **Ask** at the top right. Type *What if deaths go up by 10%?*
and press Enter. Check the proposed change, then press **Run it**. This works without an AI model.
For longer requests, see [AI settings](studio.md#ask-the-assistant).

On Windows you can download [`Start AVK.cmd`](../packaging/Start%20AVK.cmd) and double-click it
instead of typing this command. [Ten minutes without programming](tutorials/ten-minutes.md) goes on
from there.

### Connect your own AI

Follow [Install both packages](connect.md#1-install-both-packages) to keep AVK installed.
Choose [the command for your tool](connect.md#2-connect-your-tool), review the settings change
and restart the tool. Ask *Which AVK runs do I have?* Then [try a product wish](ten-wishes.md).
Your tool may send the conversation and AVK's answers to its model provider.

## When a step fails

| What you see | What to do |
|---|---|
| The terminal cannot find `uvx` | Open a new terminal. If that fails, check the uv installation. |
| The download fails in an office network | Ask your IT team for the proxy setting and set `HTTPS_PROXY`. Uv also needs `UV_SYSTEM_CERTS=true` when the network inspects secure connections. |
| `numba` or `llvmlite` cannot be installed | This computer has no ready package: an Intel Mac, for example, or Alpine Linux. Use Windows, another Linux or a Mac with an Apple chip. |
| AVK runs on another computer, over SSH | On your own computer, run `ssh -L 8765:127.0.0.1:8765 USER@COMPUTER`, with the port that AVK names. Then open the address in your own browser. |
| No browser opens or Studio asks for access | Copy the full address from the terminal, including everything after `#`. Keep it private. |
| Ask is unavailable | Stop the running Studio and use the [assistant command](#ask-the-assistant). |
| No demo results | Read the message in the terminal. Open **Books** to generate an invented book. |

Next, [import policies](inputs/importing-policies.md) or try the first hour for
[Excel](first-hour/excel.md), [Python](first-hour/python.md) or [Prophet and AXIS](first-hour/prophet-axis.md).
