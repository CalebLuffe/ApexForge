"""apex_outfit: suggests the best gear per slot for a class, level and strength, from MegaMUD's Items.md (via apex_itemdb).
Read-only and independent: it never sends anything to the game. Class rules are from the class table in the project docs.
Not known yet (so NOT filtered): race limits, alignment, armour strength requirements."""
import os, re
import apex_itemdb as D

# class -> (weapons, highest armour type allowed, class id).  weapons: all | blunt | 1h | limited.  Armour numbers: Plate 9, Scale 8, Chainmail 7, Leather 6, Ninja 2, Robe 1.
CLASS_RULES = {
    "Warrior": ("all", 9), "Witchunter": ("all", 8), "Paladin": ("all", 9), "Cleric": ("blunt", 9), "Priest": ("blunt", 1),
    "Missionary": ("1h", 6), "Ninja": ("all", 2), "Thief": ("1h", 6), "Bard": ("1h", 6), "Gypsy": ("1h", 6), "Warlock": ("1h", 7),
    "Mage": ("limited", 1), "Druid": ("blunt", 6), "Ranger": ("all", 6), "Mystic": ("limited", 1)}
CLASS_ID = {v: k for k, v in D.CLASSES.items()}
ARMOUR_SLOTS = [(2, "Head", 1), (15, "Ears / face", 1), (8, "Neck", 1), (7, "Back", 1), (11, "Torso", 1), (6, "Arms", 1), (3, "Hands", 1),
                (14, "Wrist", 1), (10, "Waist", 1), (9, "Legs", 1), (5, "Feet", 1), (12, "Shield", 1), (4, "Finger", 2)]
GOALS = ("Max damage", "Damage per second", "Average damage")


def find_items_md(root, profile="stock"):
    """Path of Items.md for the profile folder under root (Default). Folder and file names are matched without case."""
    cands = []
    prof = (profile or "stock").split("+")[0]
    if prof in ("all", ""): prof = "stock"
    try:
        subs = {d.lower(): os.path.join(root, d) for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))}
    except OSError: return ""
    for base in ([subs[prof]] if prof in subs else []) + [root]:
        try:
            for f in os.listdir(base):
                if f.lower() == "items.md": cands.append(os.path.join(base, f))
        except OSError: pass
    return cands[0] if cands else ""


def weapon_ok(it, rule):
    w = it.get("weapon")
    if not w or rule == "limited": return False
    t = w["wtype"]
    return rule == "all" or (rule == "blunt" and "Blunt" in t) or (rule == "1h" and t.startswith("1-Handed"))


def _wscore(it, goal):
    w = it["weapon"]; avg = (w["dmg_min"] + w["dmg_max"]) / 2.0
    if goal == "Max damage": return (w["dmg_max"], avg)
    if goal == "Average damage": return (avg, w["dmg_max"])
    return (avg * 1000.0 / max(w["speed_raw"], 300), w["dmg_max"])


def describe(it):
    """One short line for a result."""
    w = it.get("weapon")
    bits = ["%s" % it["name"]]
    if w: bits.append("%d-%d dmg, speed %d, %s" % (w["dmg_min"], w["dmg_max"], w["speed"], w["wtype"]))
    else: bits.append("AC %g / DR %g" % (it["ac"], it["dr"]))
    bits.append("L%d" % it["level"] if it["level"] else "any level")
    bits.append("%d wt" % it["weight"])
    if it["price"]: bits.append("%s gold" % format(it["price"] // 100, ","))
    bits.append(("sold: " + it["shop"]) if it["shop"] else "drop / quest")
    return "  ".join(bits[:1]) + "   [" + ", ".join(bits[1:]) + "]"


def clean_shops(db):
    """The shop text in Items.md can be left-over junk for drop-only items. A shop only counts for an item kind (weapon / armour) when at least
    3 items of that kind carry the same shop text, which is what real weapon and armour shops look like. Others are blanked (shown as drop / quest)."""
    cnt = {}
    for it in db.values():
        if it["shop"]: cnt[(it["shop"], "weapon" in it)] = cnt.get((it["shop"], "weapon" in it), 0) + 1
    for it in db.values():
        if it["shop"] and "Song Store" in it["shop"]: it["shop"] = ""            # sells instruments and songs, never weapons or armour
        if it["shop"] and cnt[(it["shop"], "weapon" in it)] < 3: it["shop"] = ""
    return db


def _split(items, n, extra=2):
    """Best buyable first, then the best drop-only / quest items (they may be far better but have to be found)."""
    buy = [i for i in items if i["shop"]]; drop = [i for i in items if not i["shop"]]
    return buy[:n] + drop[:extra]


def recommend(db, cls, level, strength=0, goal="Max damage", n=3):
    """[(slot label, [items best first])]. level 0 = no limit; strength 0 = ignore strength limits on weapons."""
    rule, amax = CLASS_RULES.get(cls, ("all", 9)); cid = CLASS_ID.get(cls, 0)
    lv = level if level > 0 else 99
    ok = lambda it: D.usable(it, cid) and it["level"] <= lv and "No magic" not in it["name"]
    out = []
    ws = [it for it in db.values() if ok(it) and weapon_ok(it, rule) and (not strength or it["weapon"]["req_str"] <= strength)]
    ws.sort(key=lambda it: _wscore(it, goal), reverse=True)
    out.append(("Weapon", _split(ws, n)) if rule != "limited" else ("Weapon", []))
    for slot, label, per in ARMOUR_SLOTS:
        c = [it for it in db.values() if it["slot"] == slot and "weapon" not in it and ok(it) and 0 < it["ac"] < 100
             and (it["armour_type"] == 0 or it["armour_type"] <= amax)]
        c.sort(key=lambda it: (it["ac"], it["dr"], -it["weight"]), reverse=True)
        out.append((label, _split(c, max(n, 2 * per))))
    return out


def report(db, cls, level, strength=0, goal="Max damage", n=3):
    rule = CLASS_RULES.get(cls, ("all", 9))[0]
    lines = ["Best gear for %s, level %s%s. Goal: %s." % (cls, level or "any", (", strength %d" % strength) if strength else "", goal if rule != "limited" else "AC")]
    if rule == "limited": lines.append("(%s has a limited weapon list that isn't decoded yet: weapons are not suggested.)" % cls)
    for label, items in recommend(db, cls, level, strength, goal, n):
        if label == "Weapon" and rule == "limited": continue
        lines.append(""); lines.append(label.upper() + "   (buyable first, then drops)")
        lines += ["  " + describe(it) for it in items] or ["  nothing found"]
    lines += ["", "Notes: data is MegaMUD's Items.md for your profile. 'sold:' is the shop text stored in that file; for drop-only or quest items it can be stale, so if a shop does not have it, treat it as a drop.",
              "A missing level means the file has no level limit for it; other sources (e.g. MudCentral for 1.11n) can list one. Not checked: race limits, alignment, armour strength requirements."]
    return "\n".join(lines)
