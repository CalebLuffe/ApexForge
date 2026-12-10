"""apex_safety: keep the character out of rooms it cannot survive.

Two sources, both from what THIS client has actually seen (no guessing about rooms it has never visited):
  1. deaths   - every time the character dies, the room is marked with the character's level; it stays dangerous until you are 3+ levels stronger than when you died there.
  2. monsters - Intel remembers which monsters were seen in each room; a room holding a monster (monsters.txt) with more than `danger_hp_mult` x your max hit points is dangerous.
Dangerous rooms are taken out of every route the client plans on its own (walking to a script's start, the way back at the end of a lap, bank / shop trips, Go-to).
A script whose own recorded path crosses a dangerous room is not started unless you type /unsafe on.   /danger lists the rooms and why."""
import re, time

DEATH_RES = [re.compile(p, re.I) for p in (r"^\W*you have died\b", r"^\W*you (?:have been|were) (?:slain|killed)\b", r"^\W*you are dead\b", r"\byou are now a ghost\b",
                                           r"\b(?:has|have) (?:slain|killed) you\b", r"^\W*you die\b")]
RECHECK = 30.0


class Safety:
    def __init__(s, eng):
        s.e = eng; s.risky_t = -1e9; s.risky_map = {}; s.last_death = -1e9; s.unsafe_until = 0.0; s.deaths = 0

    # ---- settings
    def on(s): return bool(getattr(s.e, "avoid_deadly", True))
    def mult(s):
        try: return max(1.0, float(getattr(s.e, "danger_hp_mult", 8)))
        except (TypeError, ValueError): return 8.0
    def level(s):
        try: return int(s.e.char.get("level", 0) or 0)
        except Exception: return 0
    def max_hp(s):
        try: return int(s.e.vitals()[1])
        except Exception: return 0

    # ---- deaths
    def feed(s, ln, t):
        if t - s.last_death < 20.0 or not any(rx.search(ln) for rx in DEATH_RES): return
        s.last_death = t; s.deaths += 1; e = s.e; i = e.intel
        if i is not None and i.cur is not None:
            r = i.rec(i.cur); d = r.setdefault("d", {}); k = str(s.level()); d[k] = d.get(k, 0) + 1
            try: r["dm"] = sorted(set(list(r.get("dm", [])) + [a for a in e.attackers][:4]))[:8]
            except Exception: pass
            i.dirty = True; s.risky_t = -1e9
            e.say("DIED in '%s' at level %s. That room is now avoided until you are 3+ levels stronger%s." % (r.get("t") or "this room", k, (" (killed by " + ", ".join(r["dm"]) + ")") if r.get("dm") else ""))
        else: e.say("You died. (Room unknown, so nothing was marked.)")

    # ---- what is dangerous right now
    def risky(s, force=False):
        """-> {room title (lower): reason}"""
        e = s.e; t = e.now()
        if not force and t - s.risky_t < RECHECK: return s.risky_map
        out = {}; i = e.intel; lvl = s.level(); hp = s.max_hp(); mult = s.mult()
        if i is not None:
            for r in list(i.rooms.values()):
                title = (r.get("t") or "").strip().lower()
                if not title: continue
                why = None
                for L, n in (r.get("d") or {}).items():
                    try:
                        if int(L) + 3 > lvl and n: why = "you died here (level %s)" % L; break
                    except ValueError: pass
                if not why and hp:
                    for name, c in (r.get("m") or {}).items():
                        key, rows = e.find_mon(name); m = e.worst(rows)
                        if m and not m.peaceful and m.exp > 5 and m.hps > mult * hp: why = "%s (%d hp) is over %gx your %d max hp" % (name, m.hps, mult, hp); break
                if why and title not in out: out[title] = why
        s.risky_map = out; s.risky_t = t
        return out

    def nodes(s):
        """Map nodes to keep routes out of. Only titles that name at most 3 rooms (a common name like 'Road' would ban half the map); never the room we stand in."""
        e = s.e
        if not e.nav() or not s.on() or t_unsafe(s): return set()
        bad = set(); here = None
        try: here = e._here_node()
        except Exception: pass
        for title in s.risky():
            ns = [n for n in e.net.find_named(title, limit=0) if (e.net.name(n) or "").strip().lower() == title]
            if 0 < len(ns) <= 3: bad |= set(ns)
        bad.discard(here)
        return bad

    def apply(s):
        """Called before routes are planned: push the dangerous rooms into the network so every search avoids them."""
        e = s.e
        if not e.nav(): return 0
        b = s.nodes(); old = getattr(e.net, "danger_nodes", set())
        if b != old: e.net.danger_nodes = b; e.net.touch()
        return len(b)

    def check_script(s, pf):
        """-> list of (title, reason) for rooms on this script's own path that are dangerous."""
        e = s.e
        if not s.on() or t_unsafe(s) or pf is None: return []
        risky = s.risky(); out = []; seen = set()
        for (rid, _f, _a) in getattr(pf, "steps", []):
            r = e.lib.rooms.get(rid)
            nm = (getattr(r, "name", "") or "").strip().lower() if r is not None else ""
            if nm in risky and nm not in seen: seen.add(nm); out.append((nm, risky[nm]))
        return out

    def report(s):
        r = s.risky(True); lines = ["Safety: %s | %d dangerous room(s) | deaths this session: %d | max hp %s, danger rule %gx hp" % ("ON" if s.on() else "OFF", len(r), s.deaths, s.max_hp() or "?", s.mult())]
        for k, v in sorted(r.items())[:25]: lines.append("  %s: %s" % (k, v))
        if len(r) > 25: lines.append("  ... %d more" % (len(r) - 25))
        return lines


def t_unsafe(s): return s.e.now() < s.unsafe_until
