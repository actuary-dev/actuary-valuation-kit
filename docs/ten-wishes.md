# Ten wishes for a connected AI

On 29 December 2026, we tried ten one-sentence requests on one Windows laptop.
We used invented policies and rates. **Nine wishes passed.** Eight produced a checked product
or change. One passed because the AI explained why it could not build the product.
The remaining product was right, but the AI copied a figure incorrectly.

## What came out

The last column counts figures that agreed with our own calculations. A repair could mean a
fix to AVK, a clearer description or, for wish 7, the AI correcting its own work.

| # | Wish | What the AI did | Figures that agreed |
|---|---|---|---|
| 1 | Cover falls by a tenth of the first amount each year | Sol built the falling cover. Passed after one repair. | 838 of 838 |
| 2 | Endowment that also pays a fifth after 5 and after 10 years | Sol paid both amounts if maturity fell on a payment date. The final answer failed. | 1,920 of 1,920 |
| 3 | All premiums back if the person is alive at the end | Sol added the refund at maturity. Passed after one repair. | 486 of 486 |
| 4 | Only the premiums back for a death in the waiting period | Astra added the refund. Clarifying the valuation date resolved a difference. Passed. | 2,332 of 2,332 |
| 5 | Cover grows by 5% of the first amount each year | Sol built the rising cover. Passed. | 384 of 384 |
| 6 | Ten yearly payments after a death instead of one sum | Astra built the payments with 108 helper formulas. Passed. | 4,176 of 4,176 |
| 7 | Term cover with a second reserve: 3% interest, 10% more deaths | Sol added the reserve and corrected expense growth. Passed. | 1,793 of 1,793 |
| 8 | Double pay for a death by accident before age 65 | Astra added the benefit and clarified how claim expenses follow it. Passed within the limits below. | 1,564 of 1,564 |
| 9 | 2% more at maturity for policies that never lapsed | Astra added the increase. Passed. | 12 of 12, with 40 other results unchanged |
| 10 | Group health cover that repays hospital bills | Astra declined and explained why. Passed. | No product to check |

## What the checks caught and missed

- **2.** For interest on the ordinary endowment's reserve, AVK recorded **750.30**.
  Sol wrote **748.30**. This was the only error in 125 figures in that answer.
  Across the nine builds, 735 of 736 quoted figures matched. Take figures from AVK's file.
  The wish left the treatment of payments at maturity open. Sol stated its choice.
- **6.** The interest table ended too soon. Astra shortened the longest example policy.
  The formulas could look back only one month, hence the extra formulas.
- **7.** The second calculation caught an error. The product gave **35.42** instead of **37.75**.
  AVK had assumed zero expense growth. Sol corrected it and every month agreed.
  For a new gross-premium reserve basis that includes expenses, AVK now asks you to
  specify annual expense growth.
- **8.** The solvency margin still used ordinary cover. Its sum at risk was about **4% too low**
  on 200 invented policies. Neither AVK nor Astra flagged it then. Stress capital included
  the extra benefit. AVK now names the capital and reinsurance results a change leaves untouched.

## How far the evidence goes

Sol and Astra used Codex 0.180 with AVK connected. Each got one sentence without hints or examples.
We tried each wish once. Claude prepared the test and
control figures. Login and usage limits kept it from trying the wishes as an author.

For a build to pass, AVK's checks, a second calculation in a fresh conversation, our controls
and the quoted totals all had to agree. The AI also had to leave the decision to put the
product in use to the user. Wish 10 passed because the AI explained why it could not build
the product.

Our controls covered benefits and only one reserve, wish 7. The other reserves relied on
the second calculation.
We wrote the controls before reading the formulas, adapting column names for wish 2 after
the first turn. We corrected five errors in our scripts.

The second conversation reported that it had not seen the new formulas. We could not verify
that. For wishes 1 and 7 the first conversation relayed the question. For the other builds the
second conversation read it directly, but messages between conversations were encrypted.
For wish 3 it also requested six starting formulas.

Two turns started without AVK's tools. Wishes 1, 3 and 4 initially lacked a finished second
calculation because Codex needed permission. AVK changed how it starts, including when two
servers start together. A second conversation can now connect separately.

## Try wish 1

[Install both packages](connect.md#1-install-both-packages). With Codex installed, run this in
PowerShell or a Linux terminal.

```sh
avk connect codex
```

Review the proposed settings and confirm the change. Restart Codex and ask it to build this product.

> Cover falls by a tenth of the first amount each year

Allow a new conversation to check the figures without seeing the formulas. Review the
[checks and limits](connect.md#4-make-a-product) before deciding whether to put it into use.
