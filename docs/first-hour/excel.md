# Your first hour, if you work in Excel

You need no Python and no data of your own. Every figure below comes from the invented demo book, and
every step was tried as written.

Start AVK as [getting started](../getting-started.md) shows. The browser opens on a finished result.

## 1. Read the result (10 minutes)

1. **Results** shows the run *Demo valuation with higher mortality*: first the best estimate liability,
   then what 15% more deaths do to it (it falls by 5.6%), then the policies that drive the change.
2. **Charts** shows the projection month by month.
3. **Download CSV** opens any table in Excel.

A positive amount is not always income. [Output conventions](../output-conventions.md) gives the sign
of each result.

## 2. Change an assumption (10 minutes)

1. In the list at the top of **Results**, choose *Demo valuation* and press **Edit and rerun**.
2. Open **Assumptions**, then **Mortality**. The table looks like a sheet: you can type in a cell.
3. Press **Adjust values**, keep *Multiply by* 1.1, and press **Apply**.
4. Press **Check and run**. AVK lists what you changed. Press **Approve and run**.

**Results** opens the new run and says what changed since the run before. With 10% more deaths, the
gross reserve per policy goes from 337.63 to 386.62, and the present value of future profits falls
from 4,758,967 to 4,706,447. Your change is kept with the run; the original table stays as it was.

## 3. Check it in Excel (15 minutes)

1. Open **Audit workbook** and choose the run.
2. Press **Make the workbook**. It takes the first 5 policies; **Policies to include** lets you choose
   others. Ten policies took about a minute here. Press **Download**.
3. In the workbook, open **Control** and choose a policy. Every sheet recalculates, because the cells
   hold formulas, not pasted values.
4. **Checks** compares each figure with AVK's own.

Follow a premium or a death benefit from **Monthly** through the **Proj** sheets, as you would in a
spreadsheet model. [More about the workbook](../excel-replica.md).

## 4. Bring an Excel file (20 minutes)

Use an invented or anonymous extract first: one row per policy, one header row.

1. **File.** Open **Import policies**, drop the file, choose the product and press **Read the file**.
2. **Columns.** One table shows how each column is read. The marked lines need a choice from you: AVK
   asks what it cannot know, for example whether a premium is for a year or for one instalment, and
   how age is counted. A file of 200 policies with unfamiliar headings had 6 marked lines. Enter your
   name and press **Use these columns**. The next file with the same headings has none.
3. **Value.** Choose the assumptions and, if you have them, enter the totals from your source system.
   Press **Check the policies**: rows, sum assured and premium must tie. Then press **Value these
   policies**. With the demo's assumptions, tick the box that says they are invented.

## Next

- [Valuation Studio](../studio.md) explains each screen.
- [What was checked independently](../validation-report.md), before you rely on a figure.
