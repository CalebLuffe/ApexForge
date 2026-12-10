"""Status effects (poison, fear, paralysis, blind ...) read from the game's own messages.md.
Each entry there is:  name:flags:n:  then the text you see when it hits, then the text when it wears off.
Nothing here sends a command; it only tells the engine what state the character is in."""
import os, re

ENTRY_RE = re.compile(r"^([^:{}]+):([0-9A-Fa-f]{4}):(\d+):(.*)$")
KINDS = (   # (kind, regex on the onset text) - first match wins; flags are only a fallback
    ("blind", r"\bblind|can see|vision"),
    ("fear", r"afraid|terror|fear"),
    ("paralyzed", r"paralyz|frozen|entangle|webbing|cocoon|petrif|solid stone|stone|incased|\bheld\b|\bnet\b|trapped"),
    ("asleep", r"asleep|slumber|unconscious"),
    ("stunned", r"stunned|shock"),
    ("poisoned", r"poison|venom|\bsick\b|ill\b|nause|dizzy"),
    ("diseased", r"disease|rotting|plague"),
    ("confused", r"confus|hallucinat"),
)
FALLBACK = [("blind", "You are blind", "You can see again"), ("fear", "You are afraid", "The effects of fear wear off"),
            ("paralyzed", "Your legs are paralyzed", "You can move again"), ("paralyzed", "You are paralyzed", "The paralysis wears off"),
            ("poisoned", "You are poisoned!", "The effects of the poison wear off"), ("poisoned", "Poison burns through your veins", "The effects of the poison wear off"),
            ("diseased", "You are diseased", "The disease dies down"), ("asleep", "You are fast asleep", "You awaken from the unnatural slumber"),
            ("stunned", "You are stunned", "You are no longer stunned")]
FLAG_KIND = {0x0001: "blind", 0x0004: "poisoned", 0x0008: "diseased", 0x0010: "paralyzed"}


def find_messages(root, profile="stock"):
    prof = (profile or "stock").split("+")[0]
    if prof in ("all", ""): prof = "stock"
    try: subs = {d.lower(): os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))}
    except OSError: return ""
    for base in ([subs[prof]] if prof in subs else []) + [root]:
        try:
            for f in os.listdir(base):
                if f.lower() == "messages.md": return os.path.join(base, f)
        except OSError: pass
    return ""


def _kind(name, flags, onset):
    txt = onset.lower()
    for k, rx in KINDS:
        if re.search(rx, txt): return k
    return None


def parse(data):
    """-> list of (kind, onset_text, wearoff_text)"""
    out = []; cur = None
    for l in data.replace("\r", "").split("\n"):
        m = ENTRY_RE.match(l)
        if m:
            if cur: out.append(cur)
            cur = [m.group(1), int(m.group(2), 16), [m.group(4)] if m.group(4).strip() else []]
        elif cur is not None and l.strip(): cur[2].append(l.strip())
    if cur: out.append(cur)
    res = []
    for name, fl, lines in out:
        if len(lines) < 2 or any("{" in x for x in lines[:2]): continue
        if not (fl & 0x0037) and not re.search(r"poison|blind|afraid|paralyz|frozen|stunned|asleep", " ".join(lines[:2]), re.I): continue
        on, off = lines[0].strip(), lines[1].strip()
        if not on.startswith(("You ", "Your ", "Poison")): continue          # only what the player sees about themselves
        k = _kind(name, fl, on)
        if k: res.append((k, on, off))
    return res


class Status:
    def __init__(s, path=""):
        s.on = {}; s.off = {}; s.active = {}; s.source = "built-in list"
        pairs = []
        if path:
            try:
                pairs = parse(open(path, "rb").read().decode("latin1")); s.source = os.path.basename(path)
            except Exception: pairs = []
        for k, on, off in (pairs or []) + FALLBACK:
            s.on.setdefault(on.rstrip(".!").lower(), k); s.off.setdefault(off.rstrip(".!").lower(), set()).add(k)

    def feed(s, ln, t):
        """Returns (kind, True/False) when this line starts/ends an effect, else None."""
        key = ln.strip().rstrip(".!").lower()
        if not key: return None
        k = s.on.get(key)
        if k:
            new = k not in s.active; s.active[k] = t
            return (k, True) if new else None
        ks = s.off.get(key)
        if ks:
            gone = [x for x in ks if x in s.active]
            for x in gone: s.active.pop(x, None)
            return (gone[0], False) if gone else None
        return None

    def has(s, *kinds): return any(k in s.active for k in kinds)
    def clear(s): s.active.clear()
