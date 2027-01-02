# Add a product, a feature or a reserving basis

A new product is a small package in your own workspace. It starts from an existing product and
holds only the formulas that differ. AVK's own source is never edited.

Two ways lead to the same package and the same checks:

- **By hand**, with `avk extend`. See the [worked examples](tutorials/extending.md).
- **From a description**, with the [builder](#describe-it-and-let-a-model-build-it).

Read [one worked example](describe-a-product.md) first, if you want to see what you get.

## By hand

Run these from your workspace folder:

```sh
uv run avk extend new my-term --from TERM --label "My term plan"
uv run avk extend check my-term
uv run avk extend test my-term     # optional: also a second calculation
uv run avk extend enable my-term
```

1. `new` writes `extensions/my-term/` with the formulas to change and an invented example.
2. `check` reads the code, compiles the product and runs the example.
3. `test` also compares the results with your hand figures and with a second calculation.
4. `enable` lets your runs use the product. It works only for the exact code that
   passed AVK's own checks, and it prints the product's label: whether a second calculation agrees,
   differs or was not made.

`avk extend list` shows the label of each product and whether it is enabled. `avk extend disable
my-term` stops the use of a product and keeps its files.

### What is in the package

| Place | Holds |
|---|---|
| `src/avk_ext_my_term/formulas.py` | The formulas that replace or add to the starting product's |
| `src/avk_ext_my_term/factory.py` | The product's parameters, input checks and results |
| `example/` | An invented book and run that every check uses |
| `checks/hand.csv`, `checks/hand.md` | Figures worked out by hand, with the steps |
| `checks/independent.py` | The same results calculated again in plain Python, without AVK |

`hand.csv` has the columns `Column`, `Step`, `Value`, `Tolerance` and `Policy`. `independent.py`
defines `calculate(policies, tables, run)` and returns rows with `Policy`, `Column`, `Step` and
`Value`. Every new result needs both kinds of figure, or `test` does not pass. At least one
result that moved against the starting product needs a second figure too.

## A policy column of your own

A waiting period or a second life needs a fact that the policy file of the starting product does
not have. Describe each new column in a file, for example `columns.toml`:

```toml
[[column]]
name = "Waiting Months"
type = "months"
description = "Months from the policy start in which a death is not paid."
maximum = 60
default = 0

[[column]]
name = "Second Life Gender"
type = "choice"
description = "The gender of the second life."
values = { 1 = "Male", 2 = "Female" }
```

```sh
uv run avk extend new my-term --from TERM --columns columns.toml
```

| Setting | Meaning |
|---|---|
| `name` | Words that start with a capital. `Waiting Months` is `self.policy.Waiting_Months` in a formula |
| `type` | `amount` (money), `number`, `whole number`, `fraction` (0.25 is 25%), `years`, `months` or `choice` |
| `description` | One sentence for the person who fills it in |
| `values` | For a choice: each number and what it means |
| `minimum`, `maximum` | The allowed range. It starts at 0 unless you say otherwise, except for a `number`. A `fraction` ends at 1 |
| `default` | Used where a policy has no value. Without it, every policy must have one |

`new` writes the columns into `factory.py` and the example book. Then use one in `formulas.py`:

```python
    @override
    def death_benefits(self, t):
        """The sum assured on each death after the waiting period."""
        return (
            self.policy.Sum_Assured
            * self.deaths(t)
            * (t > 0)
            * (self.policy_month(t) > self.policy.Waiting_Months)
        )
```

Follow the benefit through the starting product: reinsurance, claim expenses, capital and the
IFRS 17 coverage units may use the sum assured too. If your formulas change a benefit and not
`sum_assured` (`sa_on_death` in a participating product), `avk extend check` names the reinsurance
and capital results that stay with the unchanged amount, and the label keeps that.

- **A run checks every row first.** It refuses a missing column, a blank without a default, a value
  that is not a number and a value outside the range. The message names the column, the rows and
  what is allowed. When a default is used, the run says so and counts the policies.
- **Import policies asks for the column**, and suggests the number for a word such as `Female`.
- **The Product page and the chat list it.** Ask "Which columns does my product need?"
- `avk extend test` does not pass while no formula reads the column.

There are no date or free-text columns. Use months, years or a choice. To add a column to a product
that you have already, write it in `own_columns` in `factory.py` and in `FIELDS` in `formulas.py`,
as `new` does.

## A reserving basis without writing formulas

Describe the basis in a small file and pass it to `new`:

```toml
name = "Net premium reserve"
key = "npr"
method = "net premium"      # or "gross premium"
floor = "zero"              # or "surrender value", "none"
held = false                # true: this basis is the reserve that is held
reinsurance = false         # true: after reinsurance, for term assurance only
capital = false             # true: also the capital this basis would require

[interest]
rate = 0.03                 # or curve = "vroi" with margin and minimum

[mortality]
margin = 0.10

[zillmer]
rate = 0.02
```

```sh
uv run avk extend new my-term --from TERM --basis net-premium.toml
```

`[lapse]`, `[expenses]` and `[benefits]` are optional. A gross premium basis that counts expenses must
say how fast they rise, for example `inflation = 0.025` under `[expenses]`. The product then has two more results per
basis, the reserve per policy and in total, and for a net premium also the premium itself.

- **After reinsurance.** The product's ceded share of the cover above its retention and above this
  basis's own reserve is ceded, at the reinsurer's own death rates. With a share of 0.75, a cover of
  100,000 and a retention of 60,000 cede 30,000 before the reserve is taken off. The reserve before
  reinsurance stays a result, `..._GROSS_RESERVE_...`. The savings endowment has no reinsurance and
  refuses the setting.
- **Capital.** `CASHFLOWS_REQUIRED_CAPITAL_<KEY>` is the product's own capital rule with this basis
  in the place of the reserve held. It is a figure to compare: the capital in the other results
  changes only when the basis is held.
- **Held.** The basis replaces the reserve held. Profit, capital and, for term assurance, the cover
  ceded and the best estimate liability move with it.

### Which products can take a basis

| Product | Today | Why |
|---|---|---|
| Term assurance | gross and net premium, reinsurance, capital, held | |
| Non-participating savings endowment | gross and net premium, capital, held | it has no reinsurance |
| Immediate annuity | gross premium only | the one premium is already paid, and no other result reads its reserve |
| Deferred annuity | no | premiums build an account that becomes an income: a basis needs a rule for the account and for the change to income |
| Universal life | no | benefits follow an account: a basis needs a rule for the rate credited to it |
| Unit-linked | no | benefits follow unit funds: a basis needs a rule for fund growth and charges |
| Participating endowment | no | benefits depend on bonuses not yet declared: a basis needs a rule for them |
| Credit life | no | the cover follows the loan and the one premium is already paid: a basis needs its own formulas for both |
| Accidental death rider | no | the claims follow accident rates: a basis needs a setting for them |
| Critical illness rider | no | a basis needs a setting for illness rates, and a claimant needs a value of their own |
| Disability rider | no | a basis needs a setting for disability rates, and a claimant needs a value of their own |

`new` writes the formulas of the basis, a reserve worked out by hand and a second calculation, so you can
run `avk extend test` at once. Two cases need your own figures in `checks/` first: a basis with its own
`[benefits]`, and a product whose other formulas you change too.

### Ask for a basis in the chat

Say what you want, for example "Add a gross premium reserve to term assurance: the valuation
curve less half a point, 20% more deaths, 20% fewer lapses and 10% more expenses".

1. The proposal shows every setting, also the ones you did not mention. Change a number, or press
   **Build it**.
2. AVK writes the formulas, a second calculation and one reserve worked out by hand, all from
   those settings. No model writes formulas. The basis is ready only when all of them agree.
3. Read the report on the **New products** page. Press **Use this product** if it is the basis you
   meant.
4. Ask "Show the bases on my book". After you approve, your book is valued once, and you see the
   new basis beside the reserve held and the best estimate, as a table and by month. Your files
   stay as they are.

The product you started from does not change. For term assurance, say "after reinsurance" if you
want that. Say "show the capital too" to see the capital the basis would require.

### Make it the reserve held

Once the basis is in use, ask "Make it the reserve held".

1. The chat lists every result that will move, before anything is built.
2. After you approve, AVK builds one more product and compares it with the one you started from.
   The build stops if a result moves that was not in the list.
3. Read the report and press **Use this product**. Both earlier products stay as they are.

## Describe it and let a model build it

In the app, ask the assistant for the product you want, for example "Build a term product whose
cover falls each year". The app uses the AI model you chose on the AI page.

1. You see what will be sent. Change the wording, or press **Build it**.
2. Answer its questions, if it has any, in the chat.
3. Follow the build in the chat or on the **New products** page.
4. Read the report there. Press **Use this product** if it is what you meant.
5. The product comes with an invented book, "<name> example". Choose it on the home page and run
   it, or ask the assistant to value the new product and compare it with the one it started from.
   The book has a second run file for the starting product: run both, then compare.

Without a model the page says so, and you can write the product yourself as described above.

You can also build from the command line. Write what you want in a text file and run:

```sh
uv run --project agentic python -m avk_agents.builder path/to/workspace path/to/description.txt
```

What happens:

1. It asks questions, only when an answer changes the model.
2. One author writes a specification in plain English, and from it the formulas.
3. AVK checks them: the code keeps to the rules, it compiles, amounts and rates are not mixed, and the
   example runs. These checks need no AI and always run. A fault goes back to the author.
4. If you want a second check, another author gets the specification and the example, never the code,
   and works out the same figures. A difference goes back to each author in turn.
5. You get a report: the checks, the specification, what was decided without asking, the
   corrections and the estimated cost.

You choose who works the figures out again, on the AI settings page or with
`avk plug jobs`:

| Choice | What happens |
|---|---|
| `fresh`, the usual one | The same AI does it in a fresh conversation. It never sees the formulas |
| `others` | One or more other AIs do it. New formulas are compared with all of them |
| `none` | Nobody does it |

**Every product has a label** that says what was checked, by whom and when. It stays with the product
in `label.json`, and `avk extend check` and `test` bring it up to date. It also says when the second
calculation differs or was not finished, and when the formulas were changed later. It never stops you from using a product that passes AVK's own checks.

**The product is not used until you say so.** Read the specification in the report first. Only you
can say that it describes the product you meant.

A build ends after 8 corrections, 45 minutes or an estimated 10 US dollars, whichever comes
first. If the product does not pass AVK's own checks by then, it says what is still wrong. If only the
second check is open, the product is ready and its label says so.

### Choose the AI on the command line

The AI that writes products on the AI settings page is used here as well. Without the page:

| You have | Do this |
|---|---|
| A key of an AI service | `avk plug add anthropic`, or another name that `avk plug list` shows |
| Claude Code and an Anthropic API key | `avk plug add claude-code` |
| opencode | Set it up there, then `avk plug add opencode-cli` |

The command says what is sent and to whom, and asks before it saves. `--model` names another model.
The usual one of the first two is `claude-opus-5-6`. Anthropic keeps requests to this model for 30 days. If your organisation has agreed zero data
retention, use `claude-opus-5-5`. Where a service or tool does not say what an answer costs, only the
time and the number of corrections are limited.

Your description, the example and the formulas are sent to the model. Do not put real policy data
or confidential rates in the description or the example.

### What a build may do

- The model has no tools. It returns text, and AVK writes it to a fixed list of files in the
  package.
- Code that asks for files, the network or other processes is refused before it runs.
- The rest runs in a separate process with a time limit, without your keys, without network access
  and without writing outside the package's build folder.

These limits lower the risk; they are not a sandbox against a determined attacker. Read code from
other people before you enable it.

## Limits

- The builder starts from term assurance, the non-participating savings endowment or the
  participating endowment. By hand you can start from every built-in product.
- A new product runs in valuations and cases. One made from term assurance, with or without an added
  reserving basis, also runs stress capital, the IFRS 17 measurement and its roll-forward. Technical
  provisions do not offer new products yet.
- The IFRS 17 files show an added basis beside the reserve held. A stress capital run writes capital
  only, so it shows no reserve on any basis.
- A new product keeps the limits of the product it was made from: a run that the starting product
  refuses is refused for the new one too. Its policies are imported with the same columns
  and those that it [adds](#a-policy-column-of-your-own).
- A product made from a rider keeps the `Rider Option` of that rider in its policy file.
- A roll-forward needs opening balances. Give them the code of the new product, not the code of the
  product it was made from.
- A new kind of run cannot be added this way.
