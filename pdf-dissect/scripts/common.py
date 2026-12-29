"""Shared helpers: find the libraries, normalise numbers."""
import re, site, sys, unicodedata

# Run with `python3 -I` so a planted module next to a PDF is never imported.
# -I also hides the user's own installed packages, so add those back by hand.
sys.path.append(site.getusersitepackages())

INVISIBLE = dict.fromkeys(map(ord, "\u200a\u200b\u200c\u200d\u2060\ufeff\u00ad"))
SPACES = str.maketrans({c: " " for c in "\u00a0\u2002\u2003\u2007\u2009\u202f"})
MINUS = str.maketrans({c: "-" for c in "\u2212\u2012\u2013\u2014"})
NUM = re.compile(r"\(?[-+]?\d(?:[\d.,' ]*\d)?\)?")


# LaTeX slides often store "ä" as a loose accent plus "a". Put them back together.
LOOSE = {"\u00a8": "\u0308", "\u02da": "\u030a", "\u00b4": "\u0301", "\u02c6": "\u0302"}


def join_accents(s):
    return re.sub("([\u00a8\u02da\u00b4\u02c6])([A-Za-z\u0131])",
                  lambda m: unicodedata.normalize("NFC", m[2].replace("\u0131", "i") + LOOSE[m[1]]), s)


def clean(s):
    return join_accents(s or "").translate(INVISIBLE).translate(SPACES).strip()


def digits(tok):
    return re.sub(r"\D", "", tok)


def is_negative(tok):
    t = tok.strip().translate(MINUS)
    return t.startswith("-") or t.startswith("(") and t.endswith(")")


def decimal_mark(text):
    """'.' or ',' for the whole document. Swedish and German reports write 1 234,5."""
    comma = len(re.findall(r"\d,\d{1,2}(?!\d)", text))
    point = len(re.findall(r"\d\.\d{1,2}(?!\d)", text))
    return "," if comma > point else "."


def to_number(cell, dec):
    """Turn '1,234', '(56)', '12.5%' into a number. Anything unclear stays text."""
    s = clean(cell).translate(MINUS)
    pct = s.endswith("%")
    s = s.rstrip("%").strip()
    neg = is_negative(s)
    s = s.strip("()").lstrip("+-").strip()
    thou = "," if dec == "." else "."
    pat = r"(\d{1,3}(?:[%s ']\d{3})+|\d+)(?:%s\d+)?" % (re.escape(thou), re.escape(dec))
    if not re.fullmatch(pat, s) or (len(s) > 1 and s[0] == "0" and s[1].isdigit()):
        return None
    v = float(re.sub(r"[%s ']" % re.escape(thou), "", s).replace(dec, "."))
    v = -v if neg else v
    if pct:
        return round(v / 100, 10)
    return int(v) if v.is_integer() and dec not in s else v
