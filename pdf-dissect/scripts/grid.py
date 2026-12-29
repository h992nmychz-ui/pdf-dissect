"""Rebuild tables from where each word sits on the page.

Numbers in one column overlap left-to-right, so grouping overlapping numbers
gives the columns. That works with or without printed lines or shading.
"""
import re
from common import MINUS, clean

NUMERIC = re.compile(
    r"^[(<>~≈]?\s?[-+]?\s?[$€£]?\d[\d.,' ]*\s?(%|x|bn|m|k|pp|bps)?\)?\s?[*¹²³]?$|^[-]$|^n/?[am]\.?$", re.I)


YEAR = re.compile(r"(19|20)\d\d")
PERIOD = re.compile(r"(3|6|9|12)M")  # "6M 2026" is six months, not six million


def is_num(t):
    t = clean(t)
    return bool(NUMERIC.match(t.translate(MINUS))) and not PERIOD.fullmatch(t)


def lines_of(words):
    """Words -> lines -> cells. A cell is (x0, x1, text). A wide gap starts a new cell."""
    words = sorted((w for w in words if clean(w[4])), key=lambda w: (w[1] + w[3]) / 2)
    lines = []
    for w in words:
        mid, h = (w[1] + w[3]) / 2, w[3] - w[1]
        if lines and abs(mid - lines[-1]["mid"]) < 0.4 * min(h, lines[-1]["h"]):
            lines[-1]["w"].append(w)
        else:
            lines.append({"mid": mid, "h": h, "w": [w]})
    for l in lines:
        cells = []
        for w in sorted(l["w"], key=lambda w: w[0]):
            t = clean(w[4])
            if cells:
                gap = w[0] - cells[-1][1]
                both = is_num(t) and is_num(cells[-1][2])
                joined = both and re.fullmatch(r"\d{3}([.,]\d+)?%?\)?", t) and re.search(r"(^|\D)\d{1,3}( \d{3})*$", cells[-1][2])
                # Two numbers side by side are two columns, unless it is "1 234".
                if gap < (0.3 if both and joined else 0.18 if both else 0.55) * l["h"]:
                    cells[-1] = (cells[-1][0], w[2], cells[-1][2] + " " + t, cells[-1][3] + [(w[0], w[2], t)])
                    continue
            cells.append((w[0], w[2], t, [(w[0], w[2], t)]))
        l["cells"] = cells
        l["y0"], l["y1"] = min(w[1] for w in l["w"]), max(w[3] for w in l["w"])
        l["nums"] = sum(is_num(c[2]) for c in cells)
    return lines


def split_headings(cells, cols):
    """'Q2 Change' above two columns is two headings when each word ends where a column ends."""
    out = []
    for c in cells:
        ends = [next((k for k, e in enumerate(cols) if abs(w[1] - e[1]) < 1.2), None) for w in c[3]]
        if len(ends) > 1 and None not in ends and len(set(ends)) == len(ends):
            out += [(*w, [w]) for w in c[3]]
        else:
            out.append(c)
    return out


def spans(cells, pad=0.0):
    out = []
    for x0, x1 in sorted((c[0], c[1]) for c in cells):
        if out and x0 < out[-1][1] - pad:
            out[-1][1] = max(out[-1][1], x1)
        else:
            out.append([x0, x1])
    return out


def build(lines):
    """Lines of one table -> (rows, trusted)."""
    data = [l for l in lines if l["nums"] >= 1]
    numeric = [c for l in data for c in l["cells"] if is_num(c[2])]
    if len(numeric) < 4:
        return None, False
    # A year centred over two columns would glue them together, so leave years out.
    plain = [c for c in numeric if not YEAR.fullmatch(c[2])]
    cols = spans(plain if len(plain) >= 4 else numeric, pad=0.5)
    first = cols[0][0]
    labels = [c for l in data for c in l["cells"] if not is_num(c[2]) and c[1] <= first + 2]
    left = spans(labels, pad=0.5) if labels else [[0, first]]
    every = left + cols
    rows, clash = [], 0
    seen_data = False
    for l in lines:
        row = [""] * len(every)
        if not seen_data:
            l = {**l, "cells": split_headings(l["cells"], cols)}
        heads = [c for c in l["cells"] if c[0] > first - 25 and (not is_num(c[2]) or YEAR.fullmatch(c[2]))]
        mid = lambda c: (c[0] + c[1]) / 2
        between = any(sum(c[0] < e[1] and c[1] > e[0] for e in cols) != 1 and
                      not any(abs(c[1] - e[1]) < 4 for e in cols) for c in heads)
        # A heading centred over several columns ("Revenue" over 2026 and 2025) applies to each of them.
        if not seen_data and 2 <= len(heads) < len(cols) and between:
            for q, e in enumerate(cols):
                row[len(left) + q] = min(heads, key=lambda c: abs(mid(c) - mid(e)))[2]
            row[0] = " ".join(c[2] for c in l["cells"] if c not in heads)
            rows.append(row)
            continue
        for c in l["cells"]:
            over = [min(c[1], e[1]) - max(c[0], e[0]) for e in every]
            j = max(range(len(every)), key=lambda q: over[q])
            if over[j] <= 0:
                j = min(range(len(every)), key=lambda q: min(abs(c[0] - every[q][1]), abs(c[1] - every[q][0])))
            if row[j]:
                clash += is_num(c[2])
                row[j] += " " + c[2]
            else:
                row[j] = c[2]
        years = all(YEAR.fullmatch(c[2]) for c in l["cells"] if is_num(c[2]))
        seen_data = seen_data or (l["nums"] > 0 and not years)
        rows.append(row)
    has_heading = any(not any(is_num(c) and not YEAR.fullmatch(c) for c in r) for r in rows[:2])
    return rows, clash == 0 and has_heading and looks_right(rows)


def looks_right(rows):
    """False when row names are missing or a cell mixes several things."""
    body = [r for r in rows if sum(is_num(c) and not YEAR.fullmatch(c) for c in r[1:]) >= 1]
    named = lambda r: any(re.search(r"[^\W\d_]{2}", c) and not is_num(c) for c in r[:3])
    if not body or sum(named(r) for r in body) < 0.7 * len(body):
        return False
    for r in body:
        for c in r[1:]:
            parts = c.split()
            if len(parts) > 1 and not is_num(c) and any(is_num(p) for p in parts) and (
                    len(parts) > 3 or sum(is_num(p) for p in parts) > 1):
                return False
    return True


def stacked(lines):
    """Cut where a second heading row appears below data: that is the next table down."""
    nums = [c[0] for l in lines for c in l["cells"] if is_num(c[2]) and not YEAR.fullmatch(c[2])]
    if not nums:
        return [lines]
    left = min(nums) - 25
    parts, cur, data = [], [], 0
    for l in lines:
        real = sum(is_num(c[2]) and not YEAR.fullmatch(c[2]) for c in l["cells"])
        heads = [c for c in l["cells"] if c[0] > left and (YEAR.fullmatch(c[2]) or not is_num(c[2])) and len(c[2]) <= 30]
        if data >= 2 and not real and len(heads) >= 2:
            back = len(cur)
            while back and not cur[back - 1]["nums"] and len(cur) - back < 2:
                back -= 1  # the title just above belongs to the new table
            parts.append(cur[:back])
            cur, data = cur[back:], 0
        cur.append(l)
        data += real > 0
    return parts + [cur]


def frames(rules):
    """Tables are often drawn as a stack of horizontal lines of equal width. Return those boxes."""
    rows = []
    for x0, y0, x1, y1 in sorted(rules, key=lambda r: (round(r[1]), r[0])):
        if rows and abs(rows[-1][1] - y0) < 1.5 and x0 <= rows[-1][2] + 14:
            rows[-1][2] = max(rows[-1][2], x1)  # one line drawn in pieces
        else:
            rows.append([x0, y0, x1])
    stacks = []
    for x0, y, x1 in rows:
        for s in stacks:
            if abs(s[0] - x0) < 4 and abs(s[2] - x1) < 4 and y - s[3] < 180:
                s[3] = y; s[4] += 1
                break
        else:
            stacks.append([x0, y, x1, y, 1])
    return [tuple(s[:4]) for s in stacks if s[4] >= 3 and s[3] - s[1] > 15]


def loose_regions(words, blocked):
    """Tables with no lines around them: runs of rows holding 2+ separate numbers."""
    free = [w for w in words if not any(b[0] <= (w[0] + w[2]) / 2 <= b[2] and b[1] <= (w[1] + w[3]) / 2 <= b[3] for b in blocked)]
    lines = lines_of(free)
    for l in lines:  # body text next to a table is not part of it
        l["cells"] = [c for c in l["cells"] if len(c[2]) <= 60]
        l["nums"] = sum(is_num(c[2]) for c in l["cells"])
    groups, cur = [], []
    for l in lines:
        if l["nums"] >= 2:
            if cur and l["y0"] - cur[-1]["y1"] > 2.5 * l["h"]:
                groups.append(cur); cur = []
            cur.append(l)
    groups.append(cur)
    out = []
    for g in groups:
        if len(g) < 3:
            continue
        top, bottom, h = g[0]["y0"], g[-1]["y1"], g[0]["h"]
        block = [l for l in lines if top - 2.2 * h <= l["y0"] and l["y1"] <= bottom + 1 and l["cells"]]
        for part in side_by_side(block):
            if sum(l["nums"] >= 2 for l in part) >= 3:
                xs = [c for l in part for c in l["cells"]]
                out.append(((min(c[0] for c in xs), part[0]["y0"], max(c[1] for c in xs), bottom), part))
    return out


def side_by_side(block):
    """Cut where a new row name starts to the right of numbers, at the same place on most rows."""
    rows = [l for l in block if l["nums"] >= 2]
    starts = []
    for l in rows:
        for a, b in zip(l["cells"], l["cells"][1:]):
            if is_num(a[2]) and not is_num(b[2]) and b[0] - a[1] > l["h"]:
                starts.append(b[0])
    cuts = sorted({round(x / 6) * 6 for x in starts if sum(abs(x - y) < 6 for y in starts) >= 0.6 * len(rows)})
    edges = [-1e9] + [c - 6 for i, c in enumerate(cuts) if i == 0 or c - cuts[i - 1] > 20] + [1e9]
    out = []
    for lo, hi in zip(edges, edges[1:]):
        part = []
        for l in block:
            cells = [c for c in l["cells"] if lo <= c[0] < hi]
            if cells:
                part.append({**l, "cells": cells, "nums": sum(is_num(c[2]) for c in cells)})
        if part:
            out.append(part)
    return out


def heading_above(words, bbox):
    """The printed frame often starts below a row such as 'Revenue | EBITDA'. Fetch that row."""
    x0, y0, x1, _ = bbox
    inside = lines_of([w for w in words if x0 - 2 <= (w[0] + w[2]) / 2 <= x1 + 2 and y0 - 2 <= (w[1] + w[3]) / 2 <= y0 + 60])
    nums = [c[0] for l in inside for c in l["cells"] if is_num(c[2])]
    if not nums:
        return []
    band = [w for w in words if x0 - 2 <= w[0] and w[2] <= x1 + 2 and y0 - 5 * (w[3] - w[1]) <= w[1] and (w[1] + w[3]) / 2 < y0 - 2]
    out, edge = [], y0
    for l in reversed(lines_of(band)):
        over = [c for c in l["cells"] if c[0] > min(nums) - 25]
        if edge - l["y1"] > 1.5 * l["h"] or len(over) < 2 or any(len(c[2]) > 30 for c in over):
            break
        out.insert(0, l)
        edge = l["y0"]
    return out
