# Describe a reserving basis or a product

Say what you want in your own words. AVK gives you the formulas and works out the same figures a
second time. Your runs can use the result only if the two agree.

The example below is one reserving basis, from the request to the reserve on a book. Everything in it
is invented. The figures come from a real build with the settings shown. The settings were typed in
for this page, not read from the sentence by a live AI model.

## What you need

Start AVK [with the assistant](getting-started.md#2-start-avk) and choose an AI model on the
**AI settings** page. The model reads your sentence. For a reserving basis it writes no formula and
works out no figure.

## Example: a gross premium reserve

**1. Ask.** Press **Ask** and write:

> Add a gross premium reserve to term assurance: the valuation curve less half a point, 20% more
> deaths, 20% fewer lapses and 10% more expenses.

**2. Check the settings.** The proposal lists all of them, also those you did not mention:

| Setting | Value |
|---|---:|
| Added to the interest curve, percentage points | -0.5 |
| Lowest interest, % a year | -5 |
| Added to the death rates, % | 20 |
| Added to the lapse rates, % | -20 |
| Added to the renewal expenses, % | 10 |
| Expense inflation, % a year | 0 |

It also says that a reserve is never below zero. Change a number, or press **Build it**.

**3. Read the formulas.** AVK fills them in from the settings, as ordinary Python that you can read
and change later. This is the death rate:

```python
def gpr_mortality(self, t):
    """The annual death rate of the table with the margin, never above 1."""
    return min(
        self.mortality[self.age(t), self.policy.Gender_Code]
        * self.policy.EMR
        * (1 + self.gpr_mortality_margin),
        1.0,
    )
```

**4. Check the check.** One reserve is worked out by hand, step by step, for a policy with one month
left:

1. Death rate at age 45: 0.000860950 a year. With 20% more: 0.001033140. For one month: 0.0000861358.
2. A death pays 100,000, so 8.613580 is expected. With the cost of settling a claim: 8.614226.
3. Interest: 3.2% from the curve less half a point is 2.7% a year. One month back: 8.595122.
4. The reserve is **8.5951**.

A separate calculation in plain Python then works out every policy of the example in every month. Here
5,208 figures agreed, and the 78 results that term assurance already had did not move.

**5. Use it.** Open **New products**, read the report and press **Use this product**. Then ask "Show the
bases on my book". This is the invented book of 1,000 term policies:

| Basis | After 1 month | After 5 years | After 10 years |
|---|---:|---:|---:|
| Gross premium reserve, new | 394,715 | 1,152,999 | 1,385,115 |
| Reserve held | 304,876 | 965,679 | 1,202,393 |
| Best estimate liability | -5,734,422 | -1,337,588 | 199,925 |

The new basis is before reinsurance, and the other two are after it. The best estimate is written here
as a liability: below zero, the policies are expected to bring in more than they pay out. **Results**
shows the same figure with the opposite sign.

## What happens when a formula is wrong

We took the finished [decreasing term](tutorials/extending.md) and removed one formula, the cost of
settling a claim. The cover then falls each year, but that small cost does not. The test found it:

```text
FAIL  The second calculation agrees. CASHFLOWS_GROSS_RESERVE_PP_RESERVING differs, most for policy
      LIMITED at step 62: the product gives 1784.535098, the second calculation 1784.285812.
```

AVK then refused to enable the product.

## A whole new product

Ask for it in the same way, for example "Build a term product whose cover falls each year". This works
differently, because here the model does write the formulas:

1. One author writes a specification in plain English and the formulas. AVK's own checks have to pass.
2. A second author gets the specification, but never the formulas, and works out the figures again. You
   can choose the same AI, other AIs or nobody for this.
3. AVK compares both and sends each difference back. The label of the product says what came of it, and
   you decide whether to use the product.

[Add a product](extending.md) explains the limits on time and cost, and what is sent to the model. You
can also write the formulas yourself: [nine finished examples](tutorials/extending.md) show how.

## Honest limits

- **Agreement is not approval.** The check shows that two calculations of one description agree. Only
  you can say whether the description is the product or basis you meant, and whether it meets your rules.
- **For a basis, both calculations come with AVK** and are filled in from the same settings. A setting
  that was misread is wrong in both, so read the list in step 2.
- **For a whole product, the same model may play both authors.** Both can misread a sentence in the
  same way. That route has been tested with prepared answers, not yet with a live model.
- **A basis described in the chat** works for term assurance, the savings endowment and the immediate
  annuity. The [table of products](extending.md#which-products-can-take-a-basis) shows what each can
  take. A basis does not move when a run has shocks.
- **A new product** runs in valuations and cases. Only products made from term assurance also run
  stress capital, the IFRS 17 measurement and its roll-forward.
- **Do not describe real policies or confidential rates.** What you write is sent to the model.

Next: [start AVK with the assistant](getting-started.md#2-start-avk), or
[add a product by hand](extending.md#by-hand).
