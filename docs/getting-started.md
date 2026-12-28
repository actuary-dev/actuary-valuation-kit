# Getting started

One command takes you from nothing to a valuation in your browser. You need an internet connection
the first time, no administrator rights, and no policy data: AVK writes an invented book.

## 1. Install uv

[uv](https://docs.astral.sh/uv/getting-started/installation/) fetches AVK and, if you have none, a
suitable Python. On Windows:

```powershell
winget install --id astral-sh.uv -e
```

On Linux or macOS, use the command on uv's installation page. Then open a new terminal.

AVK is tested on Windows and Linux. Nobody has tested macOS yet. It needs an Apple chip (M1 or later) and
macOS 12 or later, because the compiler that AVK uses has no package for Intel Macs.

## 2. Start AVK

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" avk start
```

To add [the assistant](studio.md#ask-the-assistant), which works through longer requests with you, use:

```sh
uvx --from "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip" --with "avk-agents @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip#subdirectory=agentic" avk start
```

On Windows you can download [`Start AVK.cmd`](../packaging/Start%20AVK.cmd) and double-click it
instead. It runs the second command. [Ten minutes without programming](tutorials/ten-minutes.md)
goes on from there.

AVK says what it is doing at each step:

1. It starts Valuation Studio on a free port, on your computer only.
2. It writes an invented book of 1,000 term policies.
3. It values the book and opens the result in your browser.
4. It values the book again with 15% more deaths, so that you have something to compare.

On a Windows laptop with only uv installed, the first result was there after 54 seconds, and after 76
with the assistant, most of it downloading and installing. That includes Python, the packages and compiling the formulas, but not the
download of AVK itself, which is under 10 MB. Compiling and valuing took 4 of those seconds. A slower computer or connection takes longer.
Everything together uses about 560 MB of disk, or 760 MB with the assistant. The next start took 6
and 10 seconds. On Ubuntu 26.04, on the same laptop and with the packages already downloaded, the first
result was there after 7 seconds, and after 10 with the assistant.

**Keep the terminal window open while you work.** Ctrl+C in it stops AVK (on a Mac also Control, not Command). Your work is kept in the
`avk-studio` folder in your home folder, and the same command brings it back.

## 3. Look around

1. **Home**: type *what if interest falls by 1%* and press **Go**. AVK runs that case and opens the
   answer in **Results**. [What Home understands](studio.md#what-home-understands) lists more.
2. **Edit and rerun** opens the setup of that run. Change the valuation date, a case or a rate, then
   press **Check and run**. The original stays as it was.
3. **Compare**: choose the two runs to see which settings, figures and policies differ.
4. **Audit workbook**: choose a few policies and press **Make the workbook**. You get an Excel
   workbook that recalculates their projection in live formulas.
5. **Books** writes an invented book for every other product.

Then spend an hour on the page that fits you: [you work in Excel](first-hour/excel.md),
[you write Python](first-hour/python.md), or [you come from Prophet or AXIS](first-hour/prophet-axis.md).

## 4. Use your own data

In the Studio, **Import policies** takes a CSV, Excel or Parquet extract, matches its columns with
you, checks the totals and rejected rows, and writes a book that AVK can value. Your files stay on
your computer. [Importing policies](inputs/importing-policies.md) shows each step.

Check [what each product supports](capability-manifest.md) and
[which options have been proved independently](reference-cases.md) before you rely on a figure.

## Keep it installed

`uvx` keeps a temporary copy. To have `avk` as an ordinary command, also for scripts and for
[your other tools](connect.md):

```sh
uv tool install "actuary-valuation-kit[ui] @ https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip"
```

Then use the command line, or [Python](how-tos.md#python-api):

```sh
avk demo generate demo --product TERM --count 1000
avk check demo/valuation.json
avk run demo/valuation.json
```

To change AVK itself, install from a copy of the project: [Windows](WINDOWS.md),
[Linux](LINUX.md).

## When a step fails

| What you see | What to do |
|---|---|
| `uvx` is not recognised, or the command is not found | Open a new terminal. If that does not help, install uv again |
| The download fails in an office network | Ask your IT team for the proxy setting and set `HTTPS_PROXY`. Uv also needs `UV_SYSTEM_CERTS=true` when the network inspects secure connections |
| `numba` or `llvmlite` cannot be installed | There is no ready package for this computer: an Intel Mac, for example, or Alpine Linux. Use Windows, another Linux or a Mac with an Apple chip |
| No browser opens | Copy the address from the terminal into your browser, including the part after `#` |
| AVK runs on another computer, over SSH | On your own computer, run `ssh -L 8765:127.0.0.1:8765 USER@COMPUTER`, with the port that AVK names. Then open the address in your own browser |
| The browser asks for a key, or refuses the address | Use the full address from the terminal. A bookmark without the key works only until the browser closes |
| The demo was not prepared | The Studio still works: read the reason in the terminal, or generate a demo book on the first page |
| Something else | Open an [issue](https://github.com/actuary-dev/actuary-valuation-kit/issues/new/choose) with the text from the terminal, without the address |
