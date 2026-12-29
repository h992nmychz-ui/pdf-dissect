"""Read line charts from the drawing itself.

Many PDF charts are stored as coordinates. Match the axis labels to their height
on the page and each point turns into a value, far closer than any reading by eye.
Values get a ~ because they are measured, not printed.
"""
import re
from common import MINUS, clean
from grid import lines_of

AXIS = re.compile(r"-?(\d{1,3}([,.]\d{3})+|\d+([.,]\d+)?)%?")


def axis_number(t):
    """'1,000' is a thousand, '2,5' and '0.125' are decimals."""
    t = t.rstrip("%")
    if re.fullmatch(r"-?[1-9]\d{0,2}([,.]\d{3})+", t):
        return float(re.sub(r"[,.]", "", t))
    return float(t.replace(",", "."))


def polylines(drawings):
    out = []
    for d in drawings:
        if not d.get("color") or min(d["color"]) > 0.95 or d["rect"].width < 40:  # white lines are decoration
            continue
        pts = {}
        for it in d["items"]:
            ends = it[1:3] if it[0] == "l" else (it[1], it[4]) if it[0] == "c" else ()
            for p in ends:
                pts[round(p.x, 0)] = (p.x, p.y)
        pts = sorted(pts.values())
        if len(pts) >= 4 and len({round(y) for _, y in pts}) > 2:
            gaps = [b[0] - a[0] for a, b in zip(pts, pts[1:])]
            if max(gaps) < 3 * min(gaps) + 1:  # evenly spaced, like time periods
                out.append((d["color"], pts))
    return out


def axis(words, x_edge, side, top, bottom):
    """Fit value = a + b*height from the numbers beside the plot."""
    near = []
    for w in words:
        t = clean(w[4]).translate(MINUS)
        dist = x_edge - w[2] if side == "left" else w[0] - x_edge
        mid = (w[1] + w[3]) / 2
        if AXIS.fullmatch(t) and -3 <= dist <= 30 and top - 150 <= mid <= bottom + 150:
            near.append((mid, axis_number(t), t.endswith("%")))
    near.sort()
    # Other numbers often sit close by, so keep the largest set that forms one even scale.
    best = []
    for i, p in enumerate(near):
        for q in near[i + 1:]:
            if abs(p[0] - q[0]) < 1 or p[1] == q[1]:
                continue
            slope = (q[1] - p[1]) / (q[0] - p[0])
            fits = [n for n in near if n[2] == p[2] and abs(p[1] + slope * (n[0] - p[0]) - n[1]) <= 0.03 * abs(q[1] - p[1])]
            if len(fits) > len(best):
                best = fits
    near = best
    if len(near) < 3:
        return None
    (y0, v0, _), (y1, v1, _) = near[0], near[-1]
    b = (v1 - v0) / (y1 - y0)
    return {"at": lambda y: v0 + b * (y - y0), "ys": [n[0] for n in near], "pct": near[0][2],
            "step": abs(v1 - v0) / (len(near) - 1)}


def show(v, ax):
    places = 0 if ax["step"] >= 50 else 1 if ax["step"] >= 2 else 2
    return "~" + f"{v:,.{places}f}" + ("%" if ax["pct"] else "")


def near_colour(a, b):
    return a and b and max(abs(p - q) for p, q in zip(a, b)) < 0.03


def line_charts(drawings, words):
    lines = polylines(drawings)
    groups = []
    for colour, pts in lines:
        for g in groups:
            if abs(g[0][1][0][0] - pts[0][0]) < 6 and abs(g[0][1][-1][0] - pts[-1][0]) < 6 and \
                    min(y for _, y in pts) < max(y for _, p in g for _, y in p) + 150 and \
                    max(y for _, y in pts) > min(y for _, p in g for _, y in p) - 150:
                if not any(near_colour(colour, c) and len(p) == len(pts) and
                           all(abs(a[1] - b[1]) < 1 for a, b in zip(p, pts)) for c, p in g):
                    g.append((colour, pts))
                break
        else:
            groups.append([(colour, pts)])

    text = lines_of(words)
    out = []
    for g in groups:
        x0, x1 = g[0][1][0][0], g[0][1][-1][0]
        top, bottom = min(y for _, p in g for _, y in p), max(y for _, p in g for _, y in p)
        axes = {s: a for s, a in (("left", axis(words, x0, "left", top, bottom)),
                                  ("right", axis(words, x1, "right", top, bottom))) if a}
        if not axes:
            continue
        # Axis labels sit slightly above or below their gridline. Measure that gap and remove it.
        grid_y = sorted({round(it[1].y, 1) for d in drawings for it in d["items"]
                         if it[0] == "l" and abs(it[1].y - it[2].y) < 0.5 and
                         abs(it[1].x - it[2].x) > 0.8 * (x1 - x0) and it[1].x < x1 and it[2].x > x0})
        shift = 0.0
        ys = next(iter(axes.values()))["ys"]
        offs = [min((gy - y for gy in grid_y), key=abs, default=99) for y in ys]
        if offs and max(offs) - min(offs) < 1.5 and max(map(abs, offs)) < 6:
            shift = sum(offs) / len(offs)

        base = max(max(ys), bottom)
        xs = [p[0] for p in g[0][1]]
        gap = (x1 - x0) / (len(xs) - 1)
        under = [w for w in words if base + 2 < (w[1] + w[3]) / 2 < base + 45]
        names = []
        for x in xs:
            hit = sorted((w for w in under if abs((w[0] + w[2]) / 2 - x) < min(0.45 * gap, 25)), key=lambda w: w[1])
            names.append(" ".join(clean(w[4]) for w in hit))

        head, cols = ["x"], []
        for colour, pts in g:
            hexa = "#%02x%02x%02x" % tuple(round(v * 255) for v in colour)
            label = ""
            for d in drawings:  # the legend dot has the line's colour, its name sits to the right
                r = d["rect"]
                if near_colour(d.get("fill") or d.get("color"), colour) and r.width < 14 and r.height < 14:
                    for l in text:
                        if l["y0"] - 2 <= (r.y0 + r.y1) / 2 <= l["y1"] + 2:
                            right = [c for c in l["cells"] if -2 <= c[0] - r.x1 < 12]
                            label = label or (right[0][2][:60] if right else "")
            for side, ax in axes.items():
                name = label or "unnamed line"
                head.append(f"{name} [{hexa}" + (f", {side} axis]" if len(axes) > 1 else "]"))
                at = {round(x): y for x, y in pts}
                cols.append([show(ax["at"](y - shift), ax) if y is not None else "" for y in
                             (next((yy for xx, yy in at.items() if abs(xx - x) < 0.3 * gap), None) for x in xs)])
        note = "Check that each colour got the right legend name, and complete the period labels."
        if len(axes) > 1:
            note += " There are two axes, so each line is given on both. Keep the column for the axis it belongs to."
        out.append({"box": (x0 - 45, min([top] + ys) - 8, x1 + 45, base + 45), "rows": [head] + [[names[i]] + [c[i] for c in cols] for i in range(len(xs))], "note": note})
    return out
