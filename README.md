# pdf-dissect

A Claude skill that takes a PDF apart into text, real tables, chart data and picture notes, and remembers where it put them.

Claude can read a PDF directly, but every page then takes up space in the chat, and dense tables and charts get misread. This skill gives the exact work to a free script, and the looking to cheap agents.

## How it works

1. **Script first.** Text, tables and line charts are pulled out with no AI at all. Line charts are measured from the drawing's own coordinates, not read by eye.
2. **Cheap readers for the rest.** Small Haiku agents look only at the pages the script could not handle: scans, pictures and unclear tables.
3. **Numbers checked.** Every number an agent wrote is looked up in the PDF's own text. Anything that does not match is flagged.
4. **Filed for later.** The result goes into `~/pdf-library`: a ten-line card per PDF, and the full contents behind it. Claude's memory holds one line for the whole library, however many PDFs are in it.

You get tables in the chat, and an Excel file with one sheet per table if you want it.

## What it did in testing

| Document | Result |
|---|---|
| Quarterly report, 28 pages | 21 pages needed no AI |
| Annual report, 540 pages | 410 pages needed no AI |
| Chart with 7 lines and no printed values | all 126 points filled in |
| Digits and minus signs changed on purpose | caught by the check |

## Install

You need Python 3.9 or later, and two libraries:

```
pip3 install pymupdf openpyxl
```

**Claude Code**

1. Copy the inner `pdf-dissect` folder into `~/.claude/skills/`.
2. Copy `agents/pdf-reader.md` into `~/.claude/agents/`. This is the cheap reader. Without it the skill still works, but each reader costs more.
3. Start a new session.

Then give Claude a PDF and ask for what you want: "put the tables in this report in Excel", or "what does the chart on page 8 say?" Weeks later: "what did that report say about capex?"

## Good to know

- Charts saved as pictures can only be read roughly. Those values are marked `~`.
- On scanned pages there is no text to check the digits against. The skill says so.
- The check proves that a number is on the page, not that it sits in the right row. Look at the page before you rely on a figure that matters.
- The library is plain files on your own computer. Delete a PDF's folder to forget it.
- Built and tested on a Mac.

MIT license. PyMuPDF, which you install yourself, has its own license (AGPL or commercial).
