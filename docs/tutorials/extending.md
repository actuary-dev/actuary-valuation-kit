# Three products made as packages

Each example is a finished package in [extending/extensions](extending/extensions): the formulas,
an invented book, a hand calculation and a second calculation in plain Python. Start in the
project root after the [Linux](../LINUX.md) or [Windows](../WINDOWS.md) installation.

| Product | Starts from | What is different |
|---|---|---|
| [Decreasing term](extending/extensions/decreasing-term/checks/hand.md) | Term assurance | The cover falls by an equal amount at each anniversary |
| [Term with return of premium](extending/extensions/term-return-of-premium/checks/hand.md) | Term assurance | Survivors get their premiums back, and a net premium reserve is added |
| [Whole life](extending/extensions/whole-life/checks/hand.md) | Savings endowment | Cover to age 100, with additions of 2 % a year |

## Check one of them

```sh
uv run avk extend test decreasing-term --workspace docs/tutorials/extending
```

It builds the product, runs the example and compares it with both sets of figures. The first run
compiles the formulas and takes longer than the next ones.

## Make the first one yourself

1. Start a package in a new folder:

   ```sh
   uv run avk extend new decreasing-term --from TERM --label "Decreasing term" --workspace work
   ```

2. Open `work/extensions/decreasing-term/src/avk_ext_decreasing_term/formulas.py`. Replace the
   death benefit and every other formula that used the level sum assured. The finished
   [formulas](extending/extensions/decreasing-term/src/avk_ext_decreasing_term/formulas.py) show
   which ones: claims, claim expenses, coverage units and reinsurance.
3. Check it:

   ```sh
   uv run avk extend check decreasing-term --workspace work
   ```

4. Copy `example/` and `checks/` from the finished package, then test it:

   ```sh
   uv run avk extend test decreasing-term --workspace work
   ```

Leave one of the replacements out and run `test` again: the second calculation differs, and the
report names the result, the policy and the month. That is what the second calculation is for.

## The added reserving basis

The net premium reserve of the second example comes from a description of a few lines,
[net-premium.toml](extending/net-premium.toml). Its formulas were written by `avk extend new`:

```sh
uv run avk extend new my-term --from TERM --basis docs/tutorials/extending/net-premium.toml --workspace work
```

The [hand calculation](extending/extensions/term-return-of-premium/checks/hand.md) works out the
net premium and the reserve for one policy.

Next: [add your own product](../extending.md).
