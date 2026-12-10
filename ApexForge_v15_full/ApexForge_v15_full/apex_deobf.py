"""apex_deobf: repair the scrambled direction words some servers send ('nUorth', 'sPoutheast', 'eTast').
The game puts a decoy capital letter inside every direction word and hides it on screen with a cursor move; a program that reads the text
stream instead of the screen sees the junk. Real game text never has a capital inside a lower-case direction word, so we can mend it."""
import re

DIRWORDS = ("north", "south", "east", "west", "up", "down", "northeast", "northwest", "southeast", "southwest")
TOKEN = re.compile(r"\b([nsewud])([a-zA-Z]{1,11})\b")


def _dist1(a, b):
    """True when a and b differ by at most one inserted, deleted or replaced letter."""
    if a == b: return True
    if abs(len(a) - len(b)) > 1: return False
    if len(a) > len(b): a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]: i += 1
    if len(a) == len(b): return a[i + 1:] == b[i + 1:]
    return a[i:] == b[i + 1:]


def fix_word(w):
    """'nUorth' -> 'north'; anything that is not a scrambled direction word comes back unchanged."""
    if len(w) < 3 or w.islower(): return w
    ups = [c for c in w[1:] if c.isupper()]
    if len(ups) != 1 or not w[0].islower(): return w
    rest = "".join(c for c in w[1:] if not c.isupper()); core = w[0] + rest
    for d in DIRWORDS:
        if d[0] == w[0] and _dist1(core, d) and abs(len(d) - len(w)) <= 1: return d
    return w


SPACED_THE = re.compile(r"\b(to|from)\s+t\s*h\s*e\s+(?=\S)")


def fix_text(text):
    """Also mends 'left to t he eJast' / 'to th e norGth' (a decoy space inside 'the')."""
    if not text: return text
    if "he" in text or "th" in text: text = SPACED_THE.sub(r"\1 the ", text)
    if text.islower(): return text
    return TOKEN.sub(lambda m: fix_word(m.group(0)), text)
