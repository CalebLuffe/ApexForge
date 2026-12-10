"""apex_heals: the heal spell table. Which heal spells you have, which you use on yourself, which on party members, and at what HP.

One row per spell:
    code         short name from your `spells` list (mihe, mahe, rain ...)
    self_use     cast it on yourself          self_below   ... when your HP % is below this
    party_use    cast it on teammates         party_below  ... when a teammate's HP % is below this
    group        a party-wide spell (healing rain): no target, used when group_min teammates are hurt

Choosing: among the spells that are allowed for the situation, the one with the LOWEST 'below' number is the most specific
(major heal at 20 beats minor heal at 50 once someone is under 20); equal numbers pick the stronger spell. If you can't afford it,
the next one is tried. Pure Python, no tkinter.
"""

KEYS = ("code", "self_use", "self_below", "party_use", "party_below", "group", "group_min")


def clean(row):
    """A row from the settings file -> a safe row, or None."""
    try:
        code = str(row.get("code", "")).strip().split(" ")[0].lower()
        if not code: return None
        def pct(k, d): return max(1, min(100, int(float(row.get(k, d)))))
        return {"code": code, "self_use": bool(row.get("self_use", True)), "self_below": pct("self_below", 100),
                "party_use": bool(row.get("party_use", False)), "party_below": pct("party_below", 50),
                "group": bool(row.get("group", False)), "group_min": max(1, min(6, int(float(row.get("group_min", 2)))))}
    except (TypeError, ValueError, AttributeError): return None


def clean_book(rows):
    out, seen = [], set()
    for r in rows or []:
        c = clean(r) if isinstance(r, dict) else None
        if c and c["code"] not in seen: out.append(c); seen.add(c["code"])
    return out


def is_heal_name(name):
    n = (name or "").lower()
    return "heal" in n and "cure" not in n


def is_group_name(name):
    n = (name or "").lower()
    return any(w in n for w in ("rain", "mass", "group", "party", "circle"))


def default_book(spells, e):
    """Build the first table from your spell list and the old single-spell settings (so nothing changes until you edit it)."""
    rows = []
    for _lv, cost, code, name in sorted(spells, key=lambda x: x[1]):
        if not is_heal_name(name): continue
        n = name.lower()
        if is_group_name(n):
            rows.append({"code": code, "self_use": False, "self_below": 100, "party_use": bool(getattr(e, "party_rain_min", 0)),
                         "party_below": int(getattr(e, "party_minor_at", 50)), "group": True, "group_min": max(1, int(getattr(e, "party_rain_min", 0) or 2))})
        else:
            below = int(getattr(e, "party_major_at", 20)) if "major" in n else int(getattr(e, "party_minor_at", 50))
            rows.append({"code": code, "self_use": True, "self_below": 100, "party_use": True, "party_below": below, "group": False, "group_min": 2})
    return clean_book(rows)


def _info(spells):
    return {x[2].lower(): x for x in spells}


def self_options(book, spells, frac):
    """Spells allowed on yourself at this HP %, best first."""
    known = _info(spells)
    el = [b for b in book if b["self_use"] and b["code"] in known and frac < b["self_below"]]
    return sorted(el, key=lambda b: (b["self_below"], -known[b["code"]][1]))


def self_pick(book, spells, mana, frac, keep=0):
    known = _info(spells)
    for b in self_options(book, spells, frac):
        if mana >= known[b["code"]][1] + keep: return b["code"]
    return ""


def self_worst_cost(book, spells):
    """Mana for the heal you would want at death's door: what other spells must leave behind."""
    o = self_options(book, spells, 0)
    return _info(spells)[o[0]["code"]][1] if o else 0


def party_threshold(book, spells=None):
    known = _info(spells) if spells is not None else None
    t = [b["party_below"] for b in book if b["party_use"] and (known is None or b["code"] in known)]
    return max(t) if t else 0


def single_pick(book, spells, hp, mana, keep=0, requested=False):
    """Heal spell for ONE teammate at hp %. requested = they asked for a heal: even above every threshold, the cheapest allowed spell is used."""
    known = _info(spells)
    el = [b for b in book if b["party_use"] and not b["group"] and b["code"] in known and hp < b["party_below"]]
    el.sort(key=lambda b: (b["party_below"], -known[b["code"]][1]))
    if not el and requested:
        el = sorted((b for b in book if b["party_use"] and not b["group"] and b["code"] in known), key=lambda b: known[b["code"]][1])
    for b in el:
        if mana >= known[b["code"]][1] + keep: return b["code"]
    return ""


def group_pick(book, spells, hps, mana, keep=0):
    """A party-wide spell, if enough teammates (hps = HP % of the hurt ones standing here) are below its threshold."""
    known = _info(spells); best = ("", 0)
    for b in book:
        if not (b["party_use"] and b["group"] and b["code"] in known): continue
        n = sum(1 for h in hps if h < b["party_below"])
        if n >= b["group_min"] and mana >= known[b["code"]][1] + keep and n > best[1]: best = (b["code"], n)
    return best[0]


def explain(book, spells, frac, member_hp, mana):
    """One line for the panel's 'what would it cast' tester."""
    me = self_pick(book, spells, mana, frac)
    mem = single_pick(book, spells, member_hp, mana)
    return "At %d%% HP and %d mana you cast: %s.   A teammate at %d%% gets: %s." % (frac, mana, me or "nothing", member_hp, mem or "nothing")
