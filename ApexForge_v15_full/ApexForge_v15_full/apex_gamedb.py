"""Spells.md and Monsters.md (MegaMUD MDB2 files), read-only.
Same record layout as Items.md: header, u16 id, 30-byte name, then fields.
VERIFIED only by plausibility so far (names, shorts, ids). Every other field is marked 'guess' until you compare a few against MegaMUD's own editor.
Run:  python apex_gamedb.py <Default folder or file>  ->  writes spells.csv and monsters.csv next to it for comparing."""
import os, re, struct, sys, csv

HDR = re.compile(rb"([\x00-\xff]{2})(\d{1,5})\x00\x00\x00\x00\x00\x80([\x00-\xff]{2})")


def _records(d):
    out = []
    for m in HDR.finditer(d):
        idn = int(m.group(2))
        if struct.unpack("<H", m.group(3))[0] != idn: continue          # real record: the u16 after the header repeats the id
        out.append((m.end(), idn))
    res = []
    for i, (p, idn) in enumerate(out):
        e = out[i + 1][0] - 12 if i + 1 < len(out) else len(d)
        res.append((p, idn, d[p:e]))
    return res


def _name(b, o=0, n=30): return b[o:o + n].split(b"\0")[0].decode("latin1")
def _u8(b, o): return b[o] if o < len(b) else 0
def _u16(b, o): return struct.unpack_from("<H", b, o)[0] if o + 2 <= len(b) else 0
def _i16(b, o): return struct.unpack_from("<h", b, o)[0] if o + 2 <= len(b) else 0


def load_spells(path):
    """-> {id: dict(id, name, short, level, mana, magery, raw)}   level/mana/magery are guesses (see header)."""
    d = open(path, "rb").read(); res = {}
    for p, idn, b in _records(d):
        if len(b) < 100: continue
        res[idn] = dict(id=idn, name=_name(b), short=_name(b, 30, 8), level=_u8(b, 82), mana=_u8(b, 84), magery=_u8(b, 96),
                        raw={o: b[o] for o in range(30, min(len(b), 160)) if b[o]})
    return res


def load_monsters(path):
    """-> {id: dict(id, name, level, hp, raw)}   level/hp are guesses (see header)."""
    d = open(path, "rb").read(); res = {}
    for p, idn, b in _records(d):
        if len(b) < 100: continue
        res[idn] = dict(id=idn, name=_name(b), level=_u8(b, 51), hp=_u16(b, 55), raw={o: b[o] for o in range(30, min(len(b), 210)) if b[o]})
    return res


def _find(root, fname):
    if os.path.isfile(root): return root
    for dp, _dn, fs in os.walk(root):
        for f in fs:
            if f.lower() == fname: return os.path.join(dp, f)
    return ""


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    base = root if os.path.isdir(root) else os.path.dirname(root)
    sp = _find(root, "spells.md"); mo = _find(root, "monsters.md")
    if sp:
        S = load_spells(sp)
        with open(os.path.join(base, "spells.csv"), "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["id", "name", "short", "level_guess", "mana_guess", "magery_guess"])
            for k in sorted(S): w.writerow([k, S[k]["name"], S[k]["short"], S[k]["level"], S[k]["mana"], S[k]["magery"]])
        print("spells.csv:", len(S), "spells")
    if mo:
        M = load_monsters(mo)
        with open(os.path.join(base, "monsters.csv"), "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(["id", "name", "level_guess", "hp_guess"])
            for k in sorted(M): w.writerow([k, M[k]["name"], M[k]["level"], M[k]["hp"]])
        print("monsters.csv:", len(M), "monsters")
