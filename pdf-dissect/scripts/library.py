#!/usr/bin/env python3
"""The PDF library: every PDF that was read once stays findable, outside Claude's memory.

  library.py find WORDS...   which PDF and page mentions this (all PDFs, or --in NAME)
  library.py list            one line per PDF
  library.py save OUT        file a finished dissect folder (needs OUT/note.md)

Lives in ~/pdf-library, or in $PDF_LIBRARY. One folder per PDF:
  card.md      what it is and the key facts, about ten lines
  index.md     every page and table
  pages/ read/ tables/ charts/ tables.xlsx   the contents
INDEX.md is rebuilt from the cards, so deleting a folder is all it takes to forget a PDF.
"""
import argparse, datetime, glob, json, os, re, shutil, sys, unicodedata

ROOT = os.path.expanduser(os.environ.get("PDF_LIBRARY", "~/pdf-library"))
KEEP = ("pages", "read", "tables", "charts")
FILES = ("index.md", "tables.xlsx", "manifest.json")


def plain(s):
    """Lower case without accents, so 'Överskott' and 'overskott' both match."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def read(path):
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def entries():
    out = []
    for card in sorted(glob.glob(f"{ROOT}/*/card.md")):
        folder = os.path.dirname(card)
        try:
            man = json.loads(read(f"{folder}/manifest.json"))
        except (OSError, ValueError):
            continue
        out.append({"name": os.path.basename(folder), "folder": folder, "man": man, "card": read(card)})
    return out


def find_copy(sha):
    """The saved copy of exactly this file, if there is one."""
    return next((e for e in entries() if sha and e["man"].get("sha256") == sha), None)


def rebuild_index():
    lines = ["# PDF library", "", "One line per PDF. Open its card.md first, then index.md, then single pages.", ""]
    for e in entries():
        m = e["man"]
        lines.append(f"- {e['name']}: {m.get('about', '')} ({len(m['pages'])} of {m['total_pages']} pages, filed {m.get('filed', '?')})")
    with open(f"{ROOT}/INDEX.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def save(out, name):
    out = os.path.abspath(out)
    if not os.path.exists(f"{out}/index.md"):
        sys.exit("Run assemble.py on this folder first.")
    if not os.path.exists(f"{out}/note.md") or not read(f"{out}/note.md").strip():
        sys.exit(f"Write {out}/note.md first: one line saying what the PDF is, then 3 to 8 key facts with page numbers.")
    note = read(f"{out}/note.md").strip()
    if len(note) > 2500:
        sys.exit("note.md is too long to be a quick card. Keep it under 2,500 characters. The details are in the pages.")
    man = json.loads(read(f"{out}/manifest.json"))
    base = plain(name or os.path.splitext(os.path.basename(man["pdf"]))[0])
    base = re.sub(r"[^a-z0-9]+", "-", base).strip("-")[:60] or "pdf"

    old = find_copy(man.get("sha256"))
    if old and len(old["man"]["pages"]) > len(man["pages"]):
        sys.exit(f"{old['folder']} already holds more pages of this PDF. Nothing was changed.")
    slug, n = (old["name"], 1) if old else (base, 1)
    while not old and os.path.exists(f"{ROOT}/{slug}"):
        n += 1
        slug = f"{base}-{n}"

    # Build the new copy next to the old one and swap at the end, so a failure loses nothing.
    os.makedirs(ROOT, exist_ok=True)
    new = f"{ROOT}/.new-{slug}"
    shutil.rmtree(new, ignore_errors=True)
    os.makedirs(new)
    for d in KEEP:
        if os.path.isdir(f"{out}/{d}"):
            shutil.copytree(f"{out}/{d}", f"{new}/{d}")
    for f in FILES:
        shutil.copy(f"{out}/{f}", new)
    today = datetime.date.today().isoformat()
    man["filed"] = today
    man["about"] = re.sub(r"^[#\-*\s]+", "", note.splitlines()[0])[:160]
    with open(f"{new}/manifest.json", "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False)
    flagged = re.search(r"## Check these\n\n(.*?)\n\n## Pages", read(f"{out}/index.md"), re.S)
    with open(f"{new}/card.md", "w", encoding="utf-8") as f:
        f.write(f"{note}\n\nPDF: {man['pdf']}\nRead: {len(man['pages'])} of {man['total_pages']} pages, {today}\n\n"
                f"Not fully checked:\n{flagged[1] if flagged else '- unknown'}\n")
    if old:
        shutil.rmtree(old["folder"])
    os.rename(new, f"{ROOT}/{slug}")
    rebuild_index()
    size = sum(os.path.getsize(f) for f in glob.glob(f"{ROOT}/{slug}/**", recursive=True) if os.path.isfile(f))
    print(f"{'Updated' if old else 'Filed'} {ROOT}/{slug} ({size / 1e6:.1f} MB). The library holds {len(entries())} PDFs.")


def find(words, only, limit):
    want = [plain(w) for w in " ".join(words).split()]
    hits = []
    for e in entries():
        if only and only not in e["name"]:
            continue
        about = plain(e["name"] + " " + e["card"])
        for p in e["man"]["pages"]:
            text = ""
            for path in [f"{e['folder']}/pages/{p['id']}.md"] + sorted(glob.glob(f"{e['folder']}/read/{p['id']}*")):
                if os.path.exists(path):
                    text += read(path) + "\n"
            low = plain(text)
            here = [w for w in want if w in low]
            # Words such as the company name may only be on the card, not on every page.
            total = len({*here, *(w for w in want if w in about)})
            if here:
                telling = [w for w in here if w not in about] or here  # not the company name
                line = max(text.splitlines(), key=lambda l: (sum(w in plain(l) for w in telling), bool(re.search(r"\d", l)), -len(l)))
                hits.append((total, len(here), sum(low.count(w) for w in here), e["name"], p, line.strip()))
    if not hits:
        print("Nothing found in the library.")
        return
    hits.sort(key=lambda h: h[:3], reverse=True)
    best = hits[0][0]
    if best < len(want):
        print(f"No page has all the words. Closest ({best} of {len(want)}):")
    hits = [h for h in hits if h[0] == best]
    for _, _, _, name, p, line in hits[:limit]:
        tables = " ".join(t["name"] for t in p["tables"])
        print(f"{name}/pages/{p['id']}.md  [{p['title'][:45]}]" + (f"  tables: {tables}" if tables else ""))
        print(f"    {line[:160]}")
    if len(hits) > limit:
        print(f"... and {len(hits) - limit} more pages. Add a word, or use --in NAME.")
    print(f"Folder: {ROOT}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("save"); s.add_argument("out"); s.add_argument("--name")
    f = sub.add_parser("find"); f.add_argument("words", nargs="+"); f.add_argument("--in", dest="only")
    f.add_argument("--limit", type=int, default=8)
    sub.add_parser("list")
    a = ap.parse_args()
    if a.cmd == "save":
        save(a.out, a.name)
    elif a.cmd == "find":
        find(a.words, a.only, a.limit)
    elif entries():
        rebuild_index()
        print(read(f"{ROOT}/INDEX.md"))
    else:
        print("The library is empty.")


if __name__ == "__main__":
    main()
