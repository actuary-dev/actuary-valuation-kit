# Your first ten minutes, without programming

You will value a book of 1,000 policies, change an assumption, see why the value moved, and open the
calculation in Excel. You only click and type sentences. The policies and rates are invented, and
everything stays on your computer.

**You need** Windows 10 or 11 with an internet connection, about 1 GB of free disk space, and Excel
for the last step. On Linux or a Mac, use the second command in [getting started](../getting-started.md)
instead of step 1.

## 1. Start AVK (2 to 3 minutes, mostly waiting)

1. Open [`Start AVK.cmd`](../../packaging/Start%20AVK.cmd) on GitHub and press the download button
   above the text, **Download raw file**.
2. Double-click the downloaded file. Windows may ask whether you trust it. It is a short text file, and
   you have just seen all of it.
3. If a black window asks to install uv, press `Y`. uv is a small free program that fetches AVK.
4. Wait until your browser opens. **Keep the black window open:** closing it stops AVK.

## 2. Read the value (1 minute)

The browser shows **Results** of the run *Demo valuation with higher mortality*.

- **Best estimate liability 5.73m** is the value of the whole book on 31 December 2025, in INR. Below it
  AVK says what the sign means here: the policies are expected to bring in more than they pay out.
- **With Mortality increase (321.1k)** is what 15% more deaths do to that value. Brackets mean less.

## 3. Change an assumption (2 minutes)

1. Press **Ask** at the top right. The assistant opens beside the page.
2. Type *What if deaths go up by 10%?* and press Enter.
3. The assistant repeats what it understood and shows the change: *Deaths, multiplied by 1 → 1.1*.
   Nothing has run yet. Press **Run it**.

After some seconds it answers: the best estimate liability fell by INR 214,270 (3.7%), from 5,734,422
to 5,520,151. The table above the answer has the other figures. The page behind now shows this run too.

## 4. Ask why (2 minutes)

1. Press **Why?** under the answer. The table lists each cash flow before and after. Death benefits rise
   from 3,356,711 to 3,683,075, and that lowers the value. Premiums fall a little, because fewer people
   are left to pay them.
2. Press **Which policies changed most?** Policy DEMO202 comes first, with 1,501 less.
3. Close the assistant with the cross. On the page, press the large figure **5.73m**. You see its
   formula in words, the policies that weigh most, and the tables that were read.

## 5. Take it to Excel (3 minutes)

**The results.** Press **Excel** at the top of **Results**. The file has the figures before and after
on its first sheet, and a sheet for each table.

**The calculation, with formulas.**

1. Press **Audit workbook** at the top of **Results**, then **Make the workbook**. It takes the first
   five policies and is ready in less than a minute. Press **Download**.
2. Open the file. If Excel shows a yellow bar, press **Enable Editing**. Before that the figures are 0.
3. On the sheet **Control**, *Agreement with AVK* says **PASS**: Excel has worked out the same figures.
4. Choose another policy in the cell beside **Policy**. Every sheet calculates again.

## Stop, and come back

Close the black window. Your work is kept in the folder `avk-studio` in your user folder. Double-click
the same file to go on where you stopped.

## Next

- Try *what if interest falls by 1%*, or *what if 25% fewer people surrender*.
- [An hour for people who work in Excel](../first-hour/excel.md) ends with your own policy list.
- [What was checked independently](../validation-report.md), before you rely on a figure.
- A figure looks wrong, or a step is not as written?
  [Tell us](https://github.com/actuary-dev/actuary-valuation-kit/issues/new/choose).
