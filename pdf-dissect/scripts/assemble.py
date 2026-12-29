#!/usr/bin/env python3
"""Step 3: check what the reader agents wrote, then join everything up.

Every number an agent wrote is looked up in the PDF's own hidden text for that
page. A cheap model that misreads a digit gets caught here.

Writes index.md (start here), full.md and tables.xlsx into the folder.
"""
import csv, glob, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import clean, decimal_mark, digits, is_negative, to_number

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


def load(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.reader(f) if any(c.strip() for c in r)]


TOKEN = re.compile(r"\(?[-\u2212\u2013]?(?:\d{1,3}(?:[ ']\d{3})+(?!\d)|\d[\d.,]*\d|\d)(?:[.,]\d+)?\)?")


def known_numbers(words):
    """digits -> set of signs seen on the page. Joins '1 234' split over words."""
    seen = {}
    for i in range(len(words)):
        for n in (1, 2, 3, 4):
            part = words[i:i + n]
            if n > 1 and not all(re.fullmatch(r"\(?[-\u2212\u2013]?\d+[.,]?\d*\)?%?", w) for w in part):
                break
            tok = "".join(part)
            for piece in [tok] + re.findall(r"[-\u2212\u2013(]?\d[\d.,]*\)?", tok):
                seen.setdefault(digits(piece), set()).add(is_negative(piece))
    return seen


def check(rows, page):
    """-> (exact, estimated, wrong cells, matched-but-sign-differs cells)"""
    seen = known_numbers(page["words"])
    exact, est, miss, sign = 0, 0, [], []
    for r in rows:
        for c in r:
            c = clean(c)
            if c.startswith(("~", "≈")):
                est += 1
                continue
            for tok in TOKEN.findall(c):
                if digits(tok) not in seen:
                    miss.append(c)
                elif is_negative(tok) not in seen[digits(tok)] and re.fullmatch(r"\W*[\d.,' ]+\W*", c):
                    sign.append(c)
                else:
                    exact += 1
    return exact, est, miss, sign


def main():
    out = os.path.abspath(sys.argv[1])
    man = json.load(open(f"{out}/manifest.json"))
    if not man.get("pages"):
        sys.exit("dissect.py did not finish for this folder. Run it again.")
    problems, entries, notes, titles, unchecked = [], [], {}, {}, []

    for p in man["pages"]:
        note = f"{out}/read/{p['id']}.md"
        if os.path.exists(note):
            notes[p["id"]] = open(note, encoding="utf-8").read().strip()
            for m in re.finditer(r"^#+\s*(p\d+-[tc]\d+)\s*[:.]\s*(.+)$", notes[p["id"]], re.M):
                titles[m[1]] = m[2].strip()
            if p["chars"] < 40 and p["eyes"]:
                unchecked.append(f"{p['id']} (scanned page)")
        elif p["eyes"]:
            problems.append(f"{p['id']}: no reader note. This page was not read by eye ({'; '.join(p['eyes'])}).")

        base = {t["name"]: t for t in p["tables"]}
        read = {os.path.basename(f)[:-4]: f for f in glob.glob(f"{out}/read/{p['id']}-*.csv")}
        for name in sorted(set(base) | set(read)):
            if name in read:
                try:
                    rows = load(read[name])
                except Exception as e:
                    problems.append(f"{name}: could not open the reader's file ({e}).")
                    continue
                if not rows:  # an empty file means the reader says it is not a table
                    continue
                exact, est, miss, sign = check(rows, p)
                total = exact + len(miss) + len(sign)
                wide = len(rows[0])
                slipped = [i for i, r in enumerate(rows, 1) if any(c.strip() for c in r[wide:])]
                if slipped:
                    problems.append(f"{name}: row {', '.join(map(str, slipped[:5]))} is longer than the header, columns may have slipped.")
                else:
                    rows = [(r + [""] * wide)[:wide] for r in rows]
                if total and len(miss) > 0.5 * total:
                    how = f"read from picture, {len(miss)} of {total} numbers cannot be checked"
                    unchecked.append(name)
                else:
                    how = f"read by agent, {exact} of {total} numbers match the PDF text" if total else "read by agent"
                    if miss:
                        problems.append(f"{name}: not in the PDF text: {', '.join(miss[:8])}")
                    if sign:
                        problems.append(f"{name}: plus/minus differs from the PDF text: {', '.join(sign[:8])}")
                if est:
                    how += f", {est} estimated (~)"
            else:
                rows = load(f"{out}/tables/{name}.csv")
                how = "exact PDF text"
                if base[name]["broken"]:
                    how += ", layout not confirmed"
                    problems.append(f"{name}: no reader confirmed the layout of this table.")
            entries.append({"name": name, "page": p["page"], "rows": rows, "how": how,
                            "title": titles.get(name) or base.get(name, {}).get("title") or p["title"]})

    if unchecked:
        problems.append("Read from a picture, no text to check the digits against: " + ", ".join(unchecked)
                        + ". Look at the picture before relying on these.")

    # Scans have no text of their own, so take the decimal style from what was read.
    dec = man["decimal"] if any(p["words"] for p in man["pages"]) else decimal_mark(
        "\n".join(c for e in entries for r in e["rows"] for c in r))

    wb = Workbook()
    top = wb.active
    top.title = "Contents"
    top.append(["Sheet", "Page", "Title", "How it was read"])
    for e in entries:
        top.append([e["name"], e["page"], e["title"], e["how"]])
        top.cell(top.max_row, 1).hyperlink = f"#'{e['name']}'!A1"
        ws = wb.create_sheet(e["name"])
        for i, r in enumerate(e["rows"], 1):
            for j, c in enumerate(r, 1):
                v = to_number(c, dec)
                cell = ws.cell(i, j)
                if v is None:
                    cell.value = clean(c)
                    cell.data_type = "s"  # text from a PDF must never run as a formula
                else:
                    cell.value = v
                    if clean(c).endswith("%"):
                        cell.number_format = "0.0%"
                    elif not (1900 <= v <= 2100):
                        cell.number_format = "#,##0.##" if isinstance(v, float) else "#,##0"
    for ws in wb:
        for c in ws[1]:
            c.font = Font(bold=True)
        for j in range(1, ws.max_column + 1):
            w = max((len(str(ws.cell(i, j).value or "")) for i in range(1, ws.max_row + 1)), default=8)
            ws.column_dimensions[get_column_letter(j)].width = min(max(w + 2, 9), 60)
    wb.save(f"{out}/tables.xlsx")

    with open(f"{out}/index.md", "w", encoding="utf-8") as f:
        f.write(f"# {os.path.basename(man['pdf'])}\n\n{len(man['pages'])} of {man['total_pages']} pages. "
                "Open pages/pNNN.md for text, read/pNNN.md for charts and pictures.\n\n## Check these\n\n")
        f.write("\n".join(f"- {x}" for x in problems) or "- Nothing flagged.")
        f.write("\n\n## Pages\n\n")
        for p in man["pages"]:
            mine = [e for e in entries if e["page"] == p["page"]]
            f.write(f"- {p['id']} {p['title']}" + (" [read by eye]" if p["id"] in notes else "") + "\n")
            for e in mine:
                f.write(f"  - {e['name']}: {e['title']} ({len(e['rows'])}x{len(e['rows'][0])}, {e['how']})\n")
    with open(f"{out}/full.md", "w", encoding="utf-8") as f:
        for p in man["pages"]:
            body = open(f"{out}/pages/{p['id']}.md", encoding="utf-8").read()
            f.write(re.split(r"\n## Table p\d+-t\d+", body)[0].strip() + "\n")
            for e in (e for e in entries if e["page"] == p["page"]):
                f.write(f"\n## {e['name']}: {e['title']} ({e['how']})\n\n")
                for k, r in enumerate(e["rows"]):
                    f.write("| " + " | ".join(clean(c).replace("\n", " ").replace("|", "/") for c in r) + " |\n")
                    if k == 0:
                        f.write("|" + "---|" * len(r) + "\n")
            if p["id"] in notes:
                f.write(f"\n## Seen by eye on page {p['page']}\n\n{notes[p['id']]}\n")
            f.write("\n---\n\n")

    print(f"{len(entries)} tables and charts in tables.xlsx. Start with {out}/index.md")
    print(f"{len(problems)} things to check:" if problems else "Nothing flagged.")
    for x in problems:
        print("  - " + x)


if __name__ == "__main__":
    main()
