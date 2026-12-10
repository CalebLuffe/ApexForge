"""apex_intel: what the client learns about each ROOM while you play (walking a script, following a party leader, or roaming).
The learned map (apex_learned.json) already remembers which exit leads where. This adds the rest, kept per room in apex_intel.json:
  visits, what monsters were seen there, kills and exp earned there, exits that were refused (locked door, no exit),
  and the room's job (bank, shop, temple, inn, guild) guessed from its name.
It feeds three things: Roam (it goes back to rooms that paid before, even from earlier sessions), the Map-learning page, and a script check
that says where a script must start, what it must carry, which steps need an action (open a door, search) and where it has hunting history."""
import json, os, re, time
import apex_nav as N

BLOCK_RE = re.compile(r"^(?:There is no exit in that direction|The (?:\w+ )*(?:door|gate|portcullis) (?:is|seems) (?:locked|closed|stuck|barred)|Your way is blocked|You can't go that way|The \w+ blocks your way|You (?:are|cannot|can't) (?:not able to )?(?:move|go|pass) )", re.I)
JOBS = (("bank", r"\bbank|vault|moneychanger"), ("shop", r"\bshop|store|emporium|armou?ry|smith|market|general|supplies|weapons?|trader"), ("temple", r"temple|church|shrine|chapel|healer"),
        ("inn", r"\binn\b|tavern|pub\b|hostel|lodge|rest\b"), ("guild", r"guild|academy|trainer|training"), ("stable", r"stable|livery"))


def jobs_of(title):
    t = (title or "").lower()
    return [j for j, rx in JOBS if re.search(rx, t)]


class Intel:
    def __init__(s, eng, path):
        s.e = eng; s.path = path; s.rooms = {}; s.dirty = False; s.saved_t = 0.0; s.cur = None; s.cur_t = 0.0; s.runs = {}; s.load()

    # ------------------------------------------------------------ store
    def rec(s, sig, title=""):
        r = s.rooms.get(sig)
        if r is None: r = s.rooms[sig] = {"t": title, "v": 0, "m": {}, "k": 0, "x": 0, "blk": {}, "jobs": jobs_of(title), "last": 0.0}
        elif title and not r.get("t"): r["t"] = title
        return r

    def load(s):
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            s.rooms = {k: v for k, v in (d.get("rooms") or {}).items() if isinstance(v, dict) and not N.is_junk_title(v.get("t", ""))}
            s.runs = {k: v for k, v in (d.get("runs") or {}).items() if isinstance(v, dict)}
        except Exception: s.rooms = {}

    def save(s, final=False):
        if not s.dirty and not final: return
        tmp = s.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"rooms": s.rooms, "runs": s.runs}, fh, separators=(",", ":"))
            os.replace(tmp, s.path); s.dirty = False; s.saved_t = time.time()
        except Exception as ex:
            try: s.e.say("Could not save %s: %s" % (os.path.basename(s.path), ex))
            except Exception: pass

    def autosave(s, t):
        if s.dirty and t - s.saved_t > 60.0: s.save()

    # ------------------------------------------------------------ feeding (called by the engine)
    def arrive(s, sig, title, monsters, move):
        if N.is_junk_title(title): return
        try: now = s.e.now()
        except Exception: now = time.time()
        prev = s.rooms.get(s.cur) if s.cur else None
        if prev is not None and s.cur_t: prev["sec"] = prev.get("sec", 0) + int(min(max(now - s.cur_t, 0.0), 90.0))      # time spent in the room we are leaving (a long idle gap counts as 90 s at most)
        r = s.rec(sig, title); r["v"] += 1; r["last"] = now; s.cur = sig; s.cur_t = now
        for m in monsters: r["m"][m.lower()] = r["m"].get(m.lower(), 0) + 1
        s.dirty = True

    def run_rec(s, label, level):
        return s.runs.setdefault(label, {}).setdefault("L", {}).setdefault(str(int(level or 0)), [0, 0, 0])      # [kills, exp, seconds] while THAT script ran, at THAT character level

    def run_time(s, label, level, dt):
        """Hunting time on a script (called a few times a second while it runs; the walk to the start is not counted)."""
        if label and level and 0 < dt < 30: s.run_rec(label, level)[2] += dt; s.dirty = True

    def run_kill(s, label, level, exp):
        if label and level: r = s.run_rec(label, level); r[0] += 1; r[1] += int(exp); s.dirty = True

    def kill(s, exp, level=0):
        if s.cur is None: return
        r = s.rec(s.cur); r["k"] += 1; r["x"] += int(exp); s.dirty = True
        if level:                                                              # exp earned here AT THIS CHARACTER LEVEL: what the best-spots ranking is built from
            L = r.setdefault("L", {}).setdefault(str(int(level)), [0, 0]); L[0] += 1; L[1] += int(exp)

    def blocked(s, move, text=""):
        if s.cur is None or not move: return
        r = s.rec(s.cur); b = r["blk"]; b[move] = b.get(move, 0) + 1; s.dirty = True

    def on_line(s, ln):
        """Called with each game line while a step is pending: notes refused exits."""
        if BLOCK_RE.match(ln or ""):
            mv = getattr(s.e, "last_move", None)
            if mv: s.blocked(mv, ln)

    # ------------------------------------------------------------ using it
    def worth(s, sig):
        """How well this room paid off before: exp per visit, 0 when unknown."""
        r = s.rooms.get(sig)
        if not r or not r["v"]: return 0.0
        return r["x"] / float(r["v"])

    def hot(s, n=8):
        rows = [(r["x"] / max(1, r["v"]), r) for r in s.rooms.values() if r["k"]]
        rows.sort(key=lambda a: -a[0])
        return [(r["t"], r["k"], r["x"], int(per)) for per, r in rows[:n]]

    def counts(s):
        jobs = {}
        for r in s.rooms.values():
            for j in r.get("jobs", []): jobs[j] = jobs.get(j, 0) + 1
        return {"rooms": len(s.rooms), "visits": sum(r["v"] for r in s.rooms.values()), "kills": sum(r["k"] for r in s.rooms.values()),
                "blocked": sum(1 for r in s.rooms.values() if r["blk"]), "jobs": jobs}

    def by_title(s):
        d = {}
        for r in s.rooms.values():
            d.setdefault(N.norm(r["t"]), []).append(r)
        return d

    def find_job(s, job):
        return sorted({r["t"] for r in s.rooms.values() if job in r.get("jobs", [])})

    # ------------------------------------------------------------ script check
    def check(s, pf):
        """-> list of plain-English lines about what the script needs and what is known about its rooms."""
        e = s.e; lib = e.lib; out = []
        def title(rid):
            r = lib.rooms.get(rid); return (r.name if r else None) or rid
        out.append("SCRIPT: %s" % pf.label)
        out.append("Start in:   %s%s" % (title(pf.start), "   (a loop: it ends where it starts)" if pf.is_loop else "   (one-way: it ends in %s)" % title(pf.end)))
        if pf.items: out.append("Carry:      %s" % pf.items)
        here = N.norm(e.title or "")
        if e.title:
            if here == N.norm(title(pf.start)): out.append("You are at the start room now.")
            else:
                w = None
                try: w = lib.route(e.anchor, pf.start) if e.anchor else None
                except Exception: w = None
                out.append("You are in '%s'. %s" % (e.title, ("The start is %d step(s) away by the known route." % len(w)) if w else "No known route from here to the start: walk to it yourself first."))
        steps = pf.steps; acts = []; rooms = []
        seen = set()
        for i, (rid, fl, act) in enumerate(steps):
            a = act.strip()
            if rid not in seen: seen.add(rid); rooms.append(rid)
            if a.split()[:1] and a.split()[0].lower() in N.PRE_VERBS: acts.append("step %d in %s: %s" % (i + 1, title(rid), a))
        out.append("Steps: %d, in %d different rooms." % (len(steps), len(rooms)))
        if acts:
            out.append("Needs an action (it must be able to do these):"); out += ["   - " + x for x in acts[:12]]
            if len(acts) > 12: out.append("   ... and %d more" % (len(acts) - 12))
        bt = s.by_title(); known = hunt = 0; troubled = []; hot = []
        for rid in rooms:
            rs = bt.get(N.norm(title(rid)))
            if not rs: continue
            known += 1; k = sum(r["k"] for r in rs); x = sum(r["x"] for r in rs)
            if k: hunt += 1; hot.append((x // max(1, k), title(rid), k))
            for r in rs:
                if r["blk"]: troubled.append("%s (%s)" % (title(rid), ", ".join("%s x%d" % kv for kv in r["blk"].items())))
        out.append("Learned so far: %d of %d rooms have been visited, %d have fights on record." % (known, len(rooms), hunt))
        if hot: out.append("Best here: " + "; ".join("%s (%d exp per kill, %d kills)" % (n, a, k) for a, n, k in sorted(hot, reverse=True)[:4]))
        if troubled: out.append("Exits that were refused before (check doors/keys): " + "; ".join(sorted(set(troubled))[:6]))
        if known < len(rooms) * 0.5: out.append("Tip: less than half the rooms are known. Walk it once (or roam/follow) and the picture fills in.")
        return out
