"""apex_monsters: reads the tab-separated monster table (Name Exp Hps AC MR Regen Magical Spell-Immunity + Notes line).
Pure Python, no tkinter, no network. Put the export at Default/monsters.txt."""
import os, re

class Mon:
    __slots__ = ("name", "exp", "hps", "ac", "mr", "regen", "magical", "immun", "notes", "drops")
    def __init__(s, name, exp, hps, ac, mr, regen, magical, immun):
        s.name, s.exp, s.hps, s.ac, s.mr, s.regen, s.magical, s.immun = name, exp, hps, ac, mr, regen, magical, immun
        s.notes = []; s.drops = []
    @property
    def peaceful(s):
        """NPC-style rows: token XP and absurd magic/spell immunity (shopkeepers, trainers, quest givers)."""
        return (s.exp <= 5 and (s.immun >= 999 or s.mr < 0)) or s.hps >= 9999
    @property
    def antimagic(s): return any("AntiMagic" in n for n in s.notes)

def _num(x):
    x = (x or "").strip().replace(",", "")
    return int(x) if re.fullmatch(r"-?\d+", x) else 0

def load(path):
    """Returns {lowercase name: [Mon, ...]} (several rows can share a name - different monsters/versions)."""
    out = {}; cur = None
    try: f = open(path, encoding="utf-8", errors="replace")
    except OSError: return out
    with f:
        for raw in f:
            raw = raw.rstrip("\r\n")
            if not raw.strip(): continue
            p = raw.split("\t")
            if p[0] in ("Name", "ame") and len(p) > 2: cur = None; continue
            if raw.strip() == "Notes": continue
            if len(p) >= 3 and re.fullmatch(r"-?[\d,]+", p[1].strip() or "x"):
                p += [""] * (8 - len(p))
                cur = Mon(p[0].strip(), _num(p[1]), _num(p[2]), p[3].strip(), _num(p[4]), _num(p[5]), _num(p[6]), _num(p[7]))
                out.setdefault(cur.name.lower(), []).append(cur)
            elif cur is not None:
                for part in raw.split(", "):
                    part = part.strip()
                    if part.startswith("Drops "): cur.drops += [d.strip() for d in part[6:].split(", ")]
                    elif part: cur.notes.append(part)
                if raw.startswith("Drops "):                      # a Drops line is one comma list
                    cur.notes = [n for n in cur.notes if n not in cur.drops]
    return out

def lookup(db, name):
    """'angry kobold thief' -> tries the full name, then drops leading adjectives ('kobold thief', 'thief').
    Returns the first row (the lowest-XP version is NOT assumed; callers may inspect db[name] for all)."""
    w = (name or "").lower().split()
    for i in range(len(w)):
        rows = db.get(" ".join(w[i:]))
        if rows: return rows
    return None
