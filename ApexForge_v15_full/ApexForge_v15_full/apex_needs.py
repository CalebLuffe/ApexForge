"""apex_needs: what the character must be carrying to go somewhere, and keeping it out of places it is not equipped for.

Where the knowledge comes from, strongest first:
  1. the path files themselves: MegaMUD records the items a path needs (its 'items' field), and that is used as written;
  2. rules you can edit (apex_requirements.json): 'if a step says climb you need a rope and grapple', 'a river room needs a boat', ...
     The built-in ones come from the item names and shops on public MajorMUD shop lists; WHICH rooms need WHICH item is not published
     anywhere I could read, so the room-based ones only warn (and make roaming keep away) until you change them to 'block';
  3. what the game itself tells you: when it says you need something, the room and move are remembered as blocked until you have it.

What the character carries is read from the game's own inventory list (Errands.carried / worn). Until it has been read once nothing is blocked
on its account (the client reads it for you)."""
import json, os, re, time
try: import apex_io
except Exception: apex_io = None

FILE = "apex_requirements.json"

SEED = [
    {"id": "smoky", "label": "the smoky black talisman", "any": ["smoky black talisman"], "severity": "block", "step": r"smoky black talisman", "room": "",
     "buy": "Silvermere pledging-room door: the community map says the smoky black talisman is required.", "source": "seed"},
    {"id": "ticket", "label": "a room ticket", "any": ["room ticket", "ticket"], "severity": "block", "step": r"\b(room ticket|ticket)\b", "room": "",
     "buy": "Silvermere inn: a room ticket is required to go up (from the community map legend).", "source": "seed"},
    {"id": "talisman", "label": "the amber talisman", "any": ["amber talisman"], "severity": "block", "step": r"\b(hold|hold up|raise)\b.*\bamber talisman\b", "room": "",
     "buy": "Dragon's Teeth Hills secret door: hold up the amber talisman to open it (from the community map legend).", "source": "seed"},
    {"id": "boat", "label": "a boat", "any": ["wooden skiff", "silverbark canoe", "log raft", "skiff", "canoe", "raft"], "severity": "block",
     "step": r"\b(skiff|boat|canoe|raft|ferry|paddle|row)\b", "room": "",
     "buy": "Wooden Skiff: Pier boatman (Silvermere) 50 gold, Floating Platform (Lagoon Reef) 30. Log Raft: Pier boatman 15. Silverbark Canoe: Pier boatman 1000.", "source": "seed"},
    {"id": "water", "label": "a boat (river or lake room)", "any": ["wooden skiff", "silverbark canoe", "log raft", "skiff", "canoe", "raft"], "severity": "warn",
     "step": "", "room": r"\b(river|lake|lagoon|channel|rapids)\b",
     "buy": "Wooden Skiff: Pier boatman (Silvermere) 50 gold. A room name alone does not prove a boat is needed: change this rule to 'block' if it is.", "source": "seed"},
    {"id": "climb", "label": "rope and grapple or a climbing harness", "any": ["rope and grapple", "climbing harness", "grapple"], "severity": "block",
     "step": r"\b(climb|grapple|rappel|scale)\b", "room": "",
     "buy": "Rope and grapple: Hap's general store (Arlysia) 5 gold, Gnome or Dwarven general store 10, Giovanni's (Silvermere) 10. Climbing Harness: Gnome village or Khazarad general store 500.", "source": "seed"},
    {"id": "light", "label": "a light (lantern or lamp)", "any": ["lantern", "brass lamp", "moon-lamp", "torch"], "severity": "block",
     "step": "", "room": "", "buy": "Lantern: Hap's general store (Arlysia) 2 gold, Newhaven general store 2. Brass Lamp: Nekojin village store 4.", "source": "seed"},
    {"id": "mine", "label": "a mine pass", "any": ["mine pass"], "severity": "block", "step": "", "room": "",
     "buy": "Mine Pass: Miner's Guild (Khazarad) 200 gold.", "source": "seed"},
    {"id": "lock", "label": "a key or lockpicks", "any": ["skeleton key", "lockpicks", "key"], "severity": "warn", "step": r"\b(unlock|pick)\b", "room": "",
     "buy": "Lockpicks: Rhudaur thieves' guild 75 gold. Skeleton Key: Rhudaur thieves' guild 300.", "source": "seed"},
    {"id": "ladder", "label": "a ladder", "any": ["wooden ladder", "ladder"], "severity": "warn", "step": r"\bladder\b", "room": "",
     "buy": "Wooden Ladder: Giovanni's general store (Silvermere) 30 gold.", "source": "seed"},
]
REFUSALS = [r"you (?:will )?need (?:a |an |the |some )?(.+?) (?:to|in order to|before)\b", r"you (?:must|have to) (?:have|carry|be carrying) (?:a |an |the |some )?(.+?)(?: to|\.|$)"]
SPLIT = re.compile(r"[,;|/]")


def norm(x): return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9' -]", " ", (x or "").lower())).strip()


def tokens(text):
    """'rope and grapple, 2x skiff' -> ['rope and grapple', 'skiff']"""
    out = []
    for t in SPLIT.split(text or ""):
        t = norm(re.sub(r"^\s*\d+\s*x?\s*", "", re.sub(r"\([^)]*\)", "", t)))
        if t and t not in ("none", "nothing", "n a", "na", "0"): out.append(t)
    return out


class Needs:
    def __init__(s, eng, path=""):
        s.e = eng; s.path = path; s.rules = []; s.learned = []; s.refusals = list(REFUSALS); s.version = 0; s.cache = {}; s.warned = {}
        s.load()

    # ---------------------------------------------------------------- rules
    def load(s):
        data = None
        if s.path:
            if apex_io is not None: data, _src = apex_io.read_json(s.path)
            else:
                try:
                    with open(s.path, encoding="utf-8") as fh: data = json.load(fh)
                except Exception: data = None
        if isinstance(data, dict) and isinstance(data.get("rules"), list):
            s.rules = [r for r in data["rules"] if isinstance(r, dict) and r.get("id")]
            have = {r["id"] for r in s.rules}
            for r in SEED:                                                # rules added in a newer version appear without touching yours
                if r["id"] not in have and r["id"] not in (data.get("removed") or []): s.rules.append(dict(r))
            s.learned = [x for x in data.get("learned", []) if isinstance(x, dict) and x.get("title") and x.get("cmd")]
            s.refusals = [x for x in data.get("refusals", REFUSALS) if isinstance(x, str)] or list(REFUSALS)
            s.removed = list(data.get("removed") or [])
        else:
            s.rules = [dict(r) for r in SEED]; s.removed = []
        s._compile()
    def save(s):
        if not s.path: return
        d = {"_note": "Edit freely. severity: block (never go) | warn (say so; roaming keeps away). step / room are regular expressions; any = items that satisfy it.",
             "rules": s.rules, "learned": s.learned, "refusals": s.refusals, "removed": s.removed}
        try:
            if apex_io is not None: apex_io.write_json(s.path, d, indent=1)
            else:
                with open(s.path, "w", encoding="utf-8") as fh: json.dump(d, fh, indent=1)
        except Exception as ex: s.e.say("could not save requirements: %s" % ex)
    def _compile(s):
        s.cache = {}; s.version += 1; s.rx = {}
        for r in s.rules:
            for k in ("step", "room"):
                try: s.rx[(r["id"], k)] = re.compile(r.get(k), re.I) if r.get(k) else None
                except re.error: s.rx[(r["id"], k)] = None
    def rule(s, rid): return next((r for r in s.rules if r["id"] == rid), None)
    def set_rule(s, rule):
        """Add or replace a rule (by id). Returns None, or the problem."""
        if not rule.get("id") or not re.match(r"^[\w.-]+$", rule["id"]): return "the rule needs a short id (letters, digits, - _ .)"
        if rule.get("severity") not in ("block", "warn"): return "severity must be block or warn"
        for k in ("step", "room"):
            try: re.compile(rule.get(k) or "")
            except re.error as ex: return "bad pattern in %s: %s" % (k, ex)
        rule["any"] = [norm(x) for x in rule.get("any", []) if norm(x)]
        if not rule["any"] and not rule.get("learned"): return "list at least one item that satisfies it"
        rule.setdefault("source", "user"); rule.setdefault("buy", "")
        for i, r in enumerate(s.rules):
            if r["id"] == rule["id"]: s.rules[i] = rule; break
        else: s.rules.append(rule)
        if rule["id"] in s.removed: s.removed.remove(rule["id"])
        s._compile(); s.save(); return None
    def delete_rule(s, rid):
        if not s.rule(rid): return False
        s.rules = [r for r in s.rules if r["id"] != rid]
        if rid in {r["id"] for r in SEED}: s.removed.append(rid)
        s._compile(); s.save(); return True

    # ---------------------------------------------------------------- what is carried
    def inventory(s):
        """-> (names carried or worn, known?)"""
        er = getattr(s.e, "errands", None)
        if er is None or er.inv_t < 0: return frozenset(), False
        return frozenset(norm(x) for x in list(er.carried) + list(er.worn) + list(getattr(er, "keys", []))), True
    def inv_age(s):
        er = getattr(s.e, "errands", None)
        return None if er is None or er.inv_t < 0 else s.e.now() - er.inv_t
    def refresh_inventory(s):
        er = getattr(s.e, "errands", None)
        if er is not None: er.want_inv = True; return True
        return False
    def have_any(s, any_of, have=None):
        have = s.inventory()[0] if have is None else have
        for a in any_of:
            if not a: continue
            rx = re.compile(r"(?<![a-z0-9])" + re.escape(a) + r"(?![a-z0-9])")
            if any(h == a or rx.search(h) for h in have if h): return True
        return False

    # ---------------------------------------------------------------- what a thing needs
    def _rule_for_token(s, tok):
        for r in s.rules:
            if tok in r["any"]: return r                                   # exact: 'black serpent key' must not count as the generic 'key' rule
        return None
    def for_path(s, pf):
        """Needs of a MegaMUD path: the items its own file lists, plus anything its steps say. -> [need]"""
        key = ("p", id(pf), s.version)
        if key in s.cache: return s.cache[key]
        out = {}
        for tok in tokens(getattr(pf, "items", "")):
            r = s._rule_for_token(tok)
            n = {"id": r["id"] if r else "item:" + tok, "label": (r["label"] if r else tok), "any": list(r["any"]) if r else [tok], "severity": "block",
                 "why": "the path file lists it as needed", "buy": r.get("buy", "") if r else ""}
            if tok not in n["any"] and not r: n["any"] = [tok]
            out.setdefault(n["id"], n)
        for (_rid, _f, act) in getattr(pf, "steps", ()):
            for n in s.for_step(act): out.setdefault(n["id"], n)
        res = list(out.values()); s.cache[key] = res; return res
    def for_step(s, action):
        a = action or ""
        out = []
        for r in s.rules:
            if r.get("learned"): continue
            rx = s.rx.get((r["id"], "step"))
            if rx is not None and a and rx.search(a):
                out.append({"id": r["id"], "label": r["label"], "any": r["any"], "severity": r["severity"], "why": "the step '%s'" % a.strip()[:40], "buy": r.get("buy", "")})
        return out
    def for_room(s, title):
        out = []
        for r in s.rules:
            if r.get("learned"): continue
            rx = s.rx.get((r["id"], "room"))
            if rx is not None and title and rx.search(title):
                out.append({"id": r["id"], "label": r["label"], "any": r["any"], "severity": r["severity"], "why": "the room '%s'" % title.strip()[:40], "buy": r.get("buy", "")})
        return out
    def missing(s, needs, severity=None):
        have, known = s.inventory()
        if not known: return []
        return [n for n in needs if (severity is None or n["severity"] == severity) and not s.have_any(n["any"], have)]
    def explain(s, needs):
        """-> readable lines for the needs that are not met, with where to buy."""
        lines = []
        for n in needs:
            lines.append("%s needs %s%s%s" % (n["why"], n["label"], " [%s]" % n["severity"] if n["severity"] != "block" else "", (" - " + n["buy"]) if n.get("buy") else ""))
        return lines

    # ---------------------------------------------------------------- what the planner needs
    def gate_state(s):
        """-> (key, unmet) for the route planner: unmet = {'tokens': frozenset of item tokens not carried, 'steps': [compiled regexes of unmet block rules],
        'titles': {(room title, move)} learned refusals still unmet}. None while the inventory has never been read (then nothing is gated)."""
        have, known = s.inventory()
        if not known: return None
        steps = []; unmet_ids = set()
        for r in s.rules:
            if r.get("learned") or r["severity"] != "block": continue
            if not s.have_any(r["any"], have): unmet_ids.add(r["id"]); rx = s.rx.get((r["id"], "step")); steps.append(rx) if rx is not None else None
        try:
            from apex_nav import norm as tnorm                              # the planner's own way of comparing room titles
        except Exception: tnorm = norm
        titles = {(tnorm(x["title"]), x["cmd"]) for x in s.learned if not s.have_any([norm(x.get("item", ""))] if x.get("item") else [], have)}
        st = {"have": have, "unmet_ids": frozenset(unmet_ids), "steps": steps, "titles": titles, "key": (have, s.version, len(s.learned))}
        st["tok_unmet"] = lambda tok: s.token_unmet(tok, st)
        return st
    def token_unmet(s, tok, st):
        """for an item named in a path file: True if it is not carried (and no rule synonym is)"""
        r = s._rule_for_token(tok); any_of = r["any"] if r else [tok]
        return not s.have_any(any_of, st["have"])

    # ---------------------------------------------------------------- what the game says
    def learn_from_line(s, line, room_title, last_cmd):
        """The game said you need something: remember that this move from this room is blocked until you carry it."""
        for pat in s.refusals:
            try: m = re.search(pat, line, re.I)
            except re.error: continue
            if m and room_title and last_cmd:
                item = norm(m.group(1)) if m.groups() else ""
                if not item or len(item) > 40: continue
                rec = {"title": room_title, "cmd": last_cmd.strip().lower(), "item": item, "seen": time.strftime("%Y-%m-%d")}
                if not any(x["title"] == rec["title"] and x["cmd"] == rec["cmd"] for x in s.learned): s.learned.append(rec); s.version += 1; s.cache = {}; s.save()
                return rec
        return None
    def forget_learned(s, i):
        if 0 <= i < len(s.learned): s.learned.pop(i); s.version += 1; s.cache = {}; s.save(); return True
        return False

    # ---------------------------------------------------------------- reports
    def report_path(s, pf):
        needs = s.for_path(pf); have, known = s.inventory()
        if not needs: return ["%s: needs nothing special." % pf.label]
        out = ["%s needs:" % pf.label]
        for n in needs:
            ok = s.have_any(n["any"], have) if known else None
            out.append("  %s  %s (%s)%s" % ({True: "OK     ", False: "MISSING", None: "unknown"}[ok], n["label"], n["why"], (" - " + n["buy"]) if ok is False and n.get("buy") else ""))
        if not known: out.append("  (your pack has not been read yet: type  /needs refresh )")
        return out
