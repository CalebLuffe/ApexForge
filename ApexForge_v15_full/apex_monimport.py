"""apex_monimport: bring monsters from a CSV / TSV / text file into Default\\monsters.txt (the table the attack rules read).

Accepted files
  - a monsters.txt export  (tab separated:  Name  Exp  Hps  AC  MR  Regen  Magical  Spell Immunity, a Notes line under a monster)
  - a CSV or TSV with a header row. Columns are found by name, in any order:
        name | exp / xp / experience | hp / hps / hits | ac / armour class | mr / magic res | regen | magical | immunity / spell immunity | notes | drops
  - a headerless  name,exp,hps[,ac,mr,regen,magical,immunity]  list

Merging: a monster already in the table is updated with whatever the file has (blank cells never erase anything); a new one is added.
If a name has several versions in the table, the file's row updates the version with the same Exp and Hps, otherwise it is added as another version.
A row with no Exp can only update a monster the table already has (a new monster with no Exp is skipped: Exp 5 or less is treated as a town NPC and never attacked), unless you pass default_exp.
The old table is saved next to it as monsters.txt.bak_<date> first.
"""
import csv, io, os, re, shutil, time

HEADER = "Name\tExp\tHps\tAC\tMR\tRegen\tMagical\tSpell Immunity\nNotes\n"
FIELDS = ("exp", "hps", "ac", "mr", "regen", "magical", "immun")
ALIASES = {
    "name": ("name", "monster", "monster name", "mob", "creature"),
    "exp": ("exp", "xp", "experience", "exp value"),
    "hps": ("hps", "hp", "hits", "hit points", "hitpoints", "health"),
    "ac": ("ac", "armour class", "armor class", "armour", "armor"),
    "mr": ("mr", "magic res", "magic resist", "magic resistance", "magicres", "mres"),
    "regen": ("regen", "regeneration"),
    "magical": ("magical", "magic", "magic only"),
    "immun": ("immun", "immunity", "spell immunity", "spell_immunity", "spell immun"),
    "notes": ("notes", "note", "special", "comments"),
    "drops": ("drops", "drop", "loot"),
}


def note_parts(text):
    """'Resist Fire +50%, Drops a 1%, b 2%' -> ['Resist Fire +50%', 'Drops a 1%, b 2%']  (everything after 'Drops' is one list)."""
    parts = [p.strip() for p in (text or "").split(", ") if p.strip()]; out = []
    for i, p in enumerate(parts):
        if p.startswith("Drops "): out.append(", ".join(parts[i:])); break
        out.append(p)
    return out


def _num(x):
    x = (x or "").strip().replace(",", "")
    return int(x) if re.fullmatch(r"-?\d+", x) else None


def _split(text):
    """Pick the delimiter (tab, then comma, then semicolon) and return a list of rows."""
    sample = "\n".join(text.splitlines()[:20])
    for d in ("\t", ",", ";"):
        if d in sample: return list(csv.reader(io.StringIO(text), delimiter=d))
    return [[x] for x in text.splitlines()]


def parse(text, default_exp=None):
    """text -> (rows, report). A row is {name, exp, hps, ac, mr, regen, magical, immun (strings; '' = not given), notes: [..]}."""
    rep = dict(rows=0, skipped_no_exp=0, skipped_bad=0, examples=[])
    out, cur = [], None
    rows = [r for r in _split(text) if any(c.strip() for c in r)]
    if not rows: return out, rep
    head = [c.strip().lower() for c in rows[0]]
    col = {}; headerless = False
    if "name" in head or any(h in ALIASES["name"] for h in head):
        for key, names in ALIASES.items():
            for i, h in enumerate(head):
                if h in names and key not in col: col[key] = i
        body = rows[1:]
    else:
        body = rows; headerless = True; col = {k: i for i, k in enumerate(("name",) + FIELDS)}
    if "name" not in col: return out, dict(rep, error="No Name column found. The first row must name the columns (Name, Exp, Hps ...).")
    for r in body:
        def g(k):
            i = col.get(k); return r[i].strip() if i is not None and i < len(r) else ""
        first = (r[0] if r else "").strip()
        if first in ("Name", "ame") or first == "Notes" and len(r) == 1:
            if first == "Notes": continue
            cur = None; continue
        nm = g("name")
        if not nm: continue
        if _num(g("exp")) is None and not g("hps") and cur is not None and len(r) <= 2:        # a Notes line under the previous monster (monsters.txt layout)
            cur["notes"] += note_parts(", ".join(c for c in r if c.strip())); continue
        if _num(g("exp")) is None and _num(g("hps")) is None and "exp" in col and len(r) <= 2 and cur is not None:
            cur["notes"] += note_parts(nm); continue
        if headerless and not (len(r) >= 3 and _num(g("exp")) is not None and _num(g("hps")) is not None and _num(nm) is None):
            if cur is not None and len(r) <= 2: cur["notes"] += note_parts(", ".join(c for c in r if c.strip())); continue
            rep["skipped_bad"] += 1; continue
        row = {"name": nm, "notes": [], "src": r}
        for k in FIELDS: row[k] = g(k)
        if g("notes"): row["notes"] += note_parts(g("notes"))
        if g("drops"): row["notes"].append("Drops " + g("drops"))
        if _num(row["exp"]) is None and default_exp is not None and (row["hps"] or "").strip(): row["exp"] = str(default_exp)
        if "hps" in col and _num(row["hps"]) is None and row["hps"]: rep["skipped_bad"] += 1; cur = None; continue
        out.append(row); cur = row; rep["rows"] += 1
    return out, rep


def read_table(path):
    """The monsters.txt in its own row layout -> list of rows (same dicts as parse)."""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh: text = fh.read()
    except OSError: return []
    return parse(text, default_exp=None)[0]


def fmt(row):
    vals = [row["name"]] + [str(row.get(k, "") if row.get(k, "") not in (None,) else "") for k in FIELDS]
    s = "\t".join(vals) + "\n"
    plain = [n for n in row["notes"] if not n.startswith("Drops ")]
    if plain: s += ", ".join(plain) + "\n"
    for n in row["notes"]:
        if n.startswith("Drops "): s += n + "\n"
    return s


def _same(a, b):
    return all(str(a.get(k, "")).strip() == str(b.get(k, "")).strip() for k in FIELDS) and sorted(a["notes"]) == sorted(b["notes"])


def merge(table, new):
    """Merge parsed rows into the existing rows (both lists of dicts). Returns (added, updated, skipped names that have no Exp and are not in the table)."""
    added = updated = 0; skipped = []
    index, claimed = {}, set()
    for r in table: index.setdefault(r["name"].lower(), []).append(r)
    for n in new:
        same = index.get(n["name"].lower(), [])
        free = [r for r in same if id(r) not in claimed]
        target = next((r for r in free if _same(r, n)), None)                          # an identical row: nothing to do
        if target is not None: claimed.add(id(target)); continue
        target = next((r for r in free if _num(r["exp"]) == _num(n["exp"]) and _num(r["hps"]) == _num(n["hps"])), None)
        if target is None and _num(n["exp"]) is None:                                    # no Exp in the file: only update, never add
            target = free[0] if len(same) == 1 and free else next((r for r in free if _num(r["hps"]) == _num(n["hps"])), None)
            if target is None: skipped.append(n["name"]); continue
        if target is None and len(same) == 1 and free: target = free[0]                  # the table's only version of it: update that one
        if target is None:
            r = {"name": n["name"], "notes": list(n["notes"])}; r.update({k: n[k] for k in FIELDS}); table.append(r)
            index.setdefault(n["name"].lower(), []).append(r); claimed.add(id(r)); added += 1
            continue
        claimed.add(id(target)); changed = False
        for k in FIELDS:
            v = (n[k] or "").strip()
            if v and v != str(target.get(k, "")).strip(): target[k] = v; changed = True
        for note in n["notes"]:
            if note not in target["notes"]: target["notes"].append(note); changed = True
        updated += 1 if changed else 0
    return added, updated, skipped


def import_file(src, dest, default_exp=None, backup=True):
    """Import src into the table at dest. Returns a report dict (key 'error' on failure); never raises for bad input."""
    try:
        with open(src, encoding="utf-8-sig", errors="replace") as fh: text = fh.read()
    except OSError as ex: return {"error": "Could not read %s: %s" % (src, ex)}
    new, rep = parse(text, default_exp)
    if rep.get("error"): return rep
    if not new: return dict(rep, error="Nothing to import.")
    table = read_table(dest) if os.path.isfile(dest) else []
    before = len(table)
    added, updated, skipped = merge(table, new)
    rep["skipped_no_exp"] = len(skipped); rep["examples"] = skipped[:3]
    if not added and not updated:
        return dict(rep, added=0, updated=0, total=len(table), before=before, error=("Nothing new: %d row(s) have no Exp and are not in your table (e.g. %s). Add an Exp column, or import with a default Exp." % (len(skipped), ", ".join(skipped[:3]))) if skipped else "Nothing new: your table already has all of this.")
    if backup and os.path.isfile(dest):
        rep["backup"] = dest + ".bak_" + time.strftime("%Y%m%d_%H%M%S"); shutil.copy2(dest, rep["backup"])
    tmp = dest + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(HEADER)
        for r in table: fh.write(fmt(r))
    os.replace(tmp, dest)
    rep.update(added=added, updated=updated, total=len(table), before=before)
    return rep


def summary(rep):
    if rep.get("error"): return rep["error"]
    s = "Imported %d row(s): %d new, %d updated. The table now has %d." % (rep["rows"], rep["added"], rep["updated"], rep["total"])
    if rep.get("skipped_no_exp"): s += " Skipped %d with no Exp (e.g. %s)." % (rep["skipped_no_exp"], ", ".join(rep["examples"]))
    if rep.get("skipped_bad"): s += " Skipped %d with a bad Hps value." % rep["skipped_bad"]
    if rep.get("backup"): s += " Old table saved as %s." % os.path.basename(rep["backup"])
    return s
