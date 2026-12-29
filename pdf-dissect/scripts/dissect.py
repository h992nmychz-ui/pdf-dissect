#!/usr/bin/env python3
"""Step 1: take a PDF apart without using any model.

Writes to OUT:
  pages/p004.md       exact text of each page, plus tables the script trusts
  tables/p004-t1.csv  each table found
  charts/p008-c1.csv  line charts, measured from the drawing
  images/p008.png     only pages that need eyes (charts, scans, broken tables)
  manifest.json       everything the later steps need
Prints which pages need a reader agent, already split into batches.
"""
import argparse, contextlib, csv, hashlib, io, json, os, re, shutil, sys
from multiprocessing import Pool
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import charts
import grid
import library
from common import NUM, clean, decimal_mark, join_accents

import fitz

PAGES_PER_AGENT = 4
MAX_IMAGE_EDGE = 1560  # bigger images get shrunk before the model sees them


def size(r):
    return max(0, r.x1 - r.x0) * max(0, r.y1 - r.y0)


def page_title(page):
    best = (0, "")
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = clean("".join(s["text"] for s in l["spans"]))
            size = max((s["size"] for s in l["spans"]), default=0)
            if len(re.findall(r"[^\W\d_]", t)) >= 4 and size > best[0] + 0.5:
                best = (size, t)
    return best[1][:90]


def text_above(page, bbox):
    x0, y0, x1, _ = bbox
    words = page.get_text("words", clip=fitz.Rect(x0 - 3, max(0, y0 - 32), x1, y0 + 1))
    if not words:
        return ""
    last = max(w[3] for w in words)
    line = sorted((w for w in words if abs(w[3] - last) < 4), key=lambda w: w[0])
    return clean(" ".join(w[4] for w in line))[:90]


def tidy(rows):
    rows = [[clean(c) for c in r] for r in rows]
    rows = [r for r in rows if any(r)]
    if not rows:
        return []
    keep = [i for i in range(len(rows[0])) if any(r[i] for r in rows)]
    return [[r[i] for i in keep] for r in rows]


def eyes_reasons(s):
    """Why a page needs a model to look at it. An empty list means the script is enough."""
    why = []
    if s["chars"] < 40 and (s["image_share"] > 0.05 or s["drawings"] > 5):
        return ["scan: no text layer"]
    if s["garbled"]:
        why.append("text layer is garbled")
    if s["broken_tables"]:
        why.append("table without a clear frame")
    if s["chart_areas"]:
        why.append(f"{s['chart_areas']} chart or drawing")
    if s["image_share"] > 0.08:
        why.append("picture")
    return why


def do_page(job):
    path, i, out = job
    doc = fitz.open(path)
    page = doc[i]
    area = abs(page.rect.width * page.rect.height) or 1
    pid = f"p{i + 1:03d}"
    text = join_accents(page.get_text()).translate(dict.fromkeys(map(ord, "\u200a\u200b\u2060\ufeff\u00ad")))
    words = page.get_text("words")
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            found = page.find_tables().tables
        except Exception:
            found = []

    tables, boxes = [], []

    def add(rows, bbox, ok):
        rows = tidy(rows or [])
        # One-column or number-free grids are page layout, not data.
        if len(rows) < 2 or len(rows[0]) < 2 or sum(bool(NUM.search(c)) for r in rows for c in r) < 3:
            return
        name = f"{pid}-t{len(tables) + 1}"
        with open(f"{out}/tables/{name}.csv", "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(rows)
        boxes.append(fitz.Rect(bbox))
        tables.append({"name": name, "title": text_above(page, bbox), "rows": len(rows),
                       "cols": len(rows[0]), "broken": not ok, "data": rows})

    drawn = page.get_drawings()
    rules = []  # horizontal lines, also when several are stored in one drawing
    for d in drawn:
        for it in d["items"]:
            if it[0] == "l" and abs(it[1].y - it[2].y) < 1 and abs(it[1].x - it[2].x) > 15:
                rules.append((min(it[1].x, it[2].x), it[1].y, max(it[1].x, it[2].x), it[2].y))
            elif it[0] == "re" and it[1].height < 2 and it[1].width > 15:
                rules.append(tuple(it[1]))
    def within(x0, y0, x1, y1):
        return [w for w in words if x0 - 2 <= (w[0] + w[2]) / 2 <= x1 + 2 and y0 - 2 <= (w[1] + w[3]) / 2 <= y1 + 2]

    def taken(box):
        r = fitz.Rect(box)
        return any(size(r & b) > 0.4 * min(size(r), size(b)) for b in boxes)

    # First choice: tables drawn as stacked lines, because those show the full width.
    for box in grid.frames(rules):
        if taken(box):
            continue
        for part in grid.stacked(grid.heading_above(words, box) + grid.lines_of(within(*box))):
            rows, ok = grid.build(part)
            if ok:
                add(rows, (box[0], part[0]["y0"], box[2], part[-1]["y1"]), True)
    for t in found:
        if taken(t.bbox):
            continue
        rows, ok = grid.build(grid.heading_above(words, t.bbox) + grid.lines_of(within(*t.bbox)))
        if rows is None:  # mostly words, so the printed lines are the better guide
            rows, ok = t.extract(), True
        if not ok and sum(grid.is_num(c) for r in rows for c in r) < 8:
            continue  # a slide header or a formula, not a table. The text is kept anyway.
        add(rows, t.bbox, ok)
    try:
        lines, failed = charts.line_charts(drawn, words), False
    except Exception:  # one odd drawing must not stop a 500-page job; a reader looks instead
        lines, failed = [], True
    for bbox, block in grid.loose_regions(words, [tuple(b) for b in boxes] + [c["box"] for c in lines]):
        rows, _ = grid.build(block)
        # No printed frame to confirm the edges, so a reader compares it with the picture.
        add(rows, bbox, False)

    def outside(r):
        r = fitz.Rect(r)
        return not any(size(r & b) > 0.4 * max(size(r), 0.1) for b in boxes)

    # A chart is a cluster of drawn shapes, outside tables, with slanted lines,
    # curves, or bars of many different heights.
    chart_count = 0
    shapes = [d for d in drawn if outside(d["rect"])]
    try:
        clusters = page.cluster_drawings(drawings=shapes, x_tolerance=12, y_tolerance=12)
    except Exception:
        clusters = []
    for c in clusters:
        if not 0.015 * area < size(c) < 0.9 * area:
            continue
        inside = [d for d in shapes if c.contains(d["rect"])]
        curves = slants = 0
        heights, widths = set(), set()
        for d in inside:
            for it in d["items"]:
                if it[0] == "c":
                    curves += 1
                elif it[0] == "l" and abs(it[1].x - it[2].x) > 1 and abs(it[1].y - it[2].y) > 1:
                    slants += 1
                elif it[0] == "re":
                    heights.add(round(it[1].height)); widths.add(round(it[1].width))
        if curves > 12 or slants > 5 or max(len(heights), len(widths)) >= 5:
            chart_count += 1

    for n, c in enumerate(lines, 1):
        with open(f"{out}/charts/{pid}-c{n}.csv", "w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(c["rows"])

    pics = sum(size(fitz.Rect(b["bbox"]) & page.rect) for b in page.get_image_info())
    odd = sum(1 for ch in text if ch == "\ufffd" or 0xE000 <= ord(ch) <= 0xF8FF)
    why = eyes_reasons({
        "chars": len(text.strip()), "garbled": odd > 0.05 * max(len(text), 1) and odd > 20,
        "image_share": min(pics / area, 1), "drawings": len(shapes), "chart_areas": max(chart_count, len(lines), int(failed)),
        "broken_tables": sum(t["broken"] for t in tables),
    })
    if why:
        zoom = MAX_IMAGE_EDGE / max(page.rect.width, page.rect.height)
        page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).save(f"{out}/images/{pid}.png")

    title = page_title(page)
    with open(f"{out}/pages/{pid}.md", "w", encoding="utf-8") as f:
        f.write(f"# Page {i + 1}: {title}\n\n{text.strip()}\n")
        for t in tables:
            f.write(f"\n## Table {t['name']}: {t['title']}" + (" (DRAFT, compare with the picture)" if t["broken"] else "") + "\n\n")
            for k, r in enumerate(t["data"]):
                f.write("| " + " | ".join(c.replace("\n", " ").replace("|", "/") for c in r) + " |\n")
                if k == 0:
                    f.write("|" + "---|" * len(r) + "\n")
        for n, c in enumerate(lines, 1):
            f.write(f"\n## Chart {pid}-c{n} (DRAFT, line positions measured by script)\n\n{c['note']}\n\n")
            f.write("\n".join(", ".join(r) for r in c["rows"]) + "\n")
    for t in tables:
        del t["data"]
    return {"page": i + 1, "id": pid, "title": title, "chars": len(text.strip()),
            "words": [clean(w[4]) for w in words if re.search(r"\d", w[4])],
            "tables": tables, "eyes": why}, text


def page_list(spec, n):
    if not spec:
        return list(range(n))
    out = set()
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out.update(range(int(a) - 1, min(int(b or a), n)))
    return sorted(p for p in out if 0 <= p < n)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("--out", required=True)
    ap.add_argument("--pages", help="e.g. 1-20,35")
    ap.add_argument("--again", action="store_true", help="read it even if the library has it")
    a = ap.parse_args()
    pdf, out = os.path.abspath(a.pdf), os.path.abspath(a.out)
    doc = fitz.open(pdf)
    if doc.needs_pass:
        sys.exit("This PDF is locked with a password. Ask the user for an unlocked copy.")
    with open(pdf, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    old = library.find_copy(sha)
    if old and not a.again:
        have = {p["page"] - 1 for p in old["man"]["pages"]}
        if set(page_list(a.pages, len(doc))) <= have:
            print(f"Already read on {old['man'].get('filed')}. Nothing to do.\nOpen {old['folder']}/card.md")
            return
        print(f"Note: {old['folder']} holds {len(have)} pages of this PDF, but not all the pages asked for. "
              f"To file them together, read pages {min(have) + 1}-{max(max(have), *page_list(a.pages, len(doc))) + 1}.")
    # Only ever clear a folder this script made.
    if os.path.isdir(out) and os.listdir(out):
        if not os.path.exists(f"{out}/manifest.json"):
            sys.exit(f"{out} already has other files in it. Pick an empty folder.")
        for d in ("pages", "tables", "charts", "images", "read"):
            shutil.rmtree(f"{out}/{d}", ignore_errors=True)
    for d in ("pages", "tables", "charts", "images", "read"):
        os.makedirs(f"{out}/{d}", exist_ok=True)
    open(f"{out}/manifest.json", "w").write("{}")  # marks the folder as ours, even if a run fails

    jobs = [(pdf, i, out) for i in page_list(a.pages, len(doc))]
    with Pool(min(8, os.cpu_count() or 2)) as pool:
        res = pool.map(do_page, jobs, chunksize=2)
    pages = [r[0] for r in res]
    eyes = [p for p in pages if p["eyes"]]
    batches = [eyes[k:k + PAGES_PER_AGENT] for k in range(0, len(eyes), PAGES_PER_AGENT)]
    json.dump({"pdf": pdf, "sha256": sha, "total_pages": len(doc), "decimal": decimal_mark("\n".join(r[1] for r in res)),
               "pages": pages, "batches": [[p["page"] for p in b] for b in batches]},
              open(f"{out}/manifest.json", "w"), ensure_ascii=False)

    print(f"{len(pages)} of {len(doc)} pages, {sum(p['chars'] for p in pages) // 4:,} tokens of text, "
          f"{sum(len(p['tables']) for p in pages)} tables")
    print(f"Script was enough for {len(pages) - len(eyes)} pages. {len(eyes)} need eyes:")
    for n, b in enumerate(batches, 1):
        print(f"Batch {n}")
        for p in b:
            print(f"  {p['id']}  {'; '.join(p['eyes'])}  [{p['title'][:50]}]")


if __name__ == "__main__":
    main()
