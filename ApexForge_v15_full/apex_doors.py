"""apex_doors: when the script (or the party leader) is walking and a door is in the way, open it; if it is locked, pick it; if that fails, bash it.

Triggers: the room's exits list a 'closed door <dir>' on the way we are about to go, or a move is refused with a closed / locked door message.
Ladder:  open <dir>  ->  (locked)  pick <dir>  x N  ->  bash <dir>  x M (only while HP is healthy)  ->  give up, tell the player, stop the script.
Followers never do this: the leader opens the way and they walk after.  After the door gives way the step that was blocked is tried again.
All the strings the game uses are matched loosely, and every command has a timeout, so a game that words things differently still works (it just uses the ladder)."""
import re

DIRS = {"n": "north", "s": "south", "e": "east", "w": "west", "u": "up", "d": "down", "ne": "northeast", "nw": "northwest", "se": "southeast", "sw": "southwest"}
FULLDIR = set(DIRS.values())
CLOSED_EXIT = re.compile(r"closed (?:door|gate)\s+(\w+)", re.I)
BLOCK_RE = re.compile(r"(?:\b(?:door|gate)\b.*\b(?:closed|locked|shut)\b|\b(?:closed|locked|shut)\b.*\b(?:door|gate)\b|you must open|need to open|is in the way)", re.I)
LOCKED_RE = re.compile(r"\blocked\b|\bit is locked\b|won't open|will not open|\bsecured\b", re.I)
OK_RE = re.compile(r"now open|you open|opened the|you unlock|unlocked the|picked the lock|pick(?:ed)? (?:it|the lock) successfully|successfully|bash(?:ed)?\b.*\bopen|crash(?:es|ed)? open|bursts? open|splinters?|smash(?:es|ed)? (?:the|it) open|flies? open|swings? open", re.I)
FAIL_RE = re.compile(r"\bfail|unable to|not budge|doesn't budge|too (?:strong|sturdy|well)|no luck|you can't|you cannot|nothing happens|holds firm|resists", re.I)
NOTOOL_RE = re.compile(r"(?:you don't|you do not) (?:have|know)|no lockpick|need a (?:key|lockpick)|you aren't skilled|do not know how", re.I)


def dir_of(step):
    """'n' / 'north' / 'go north' -> 'north'; anything else -> ''."""
    a = (step or "").strip().lower()
    if a.startswith("go "): a = a[3:].strip()
    a = DIRS.get(a, a)
    return a if a in FULLDIR else ""


class Doors:
    def __init__(s, eng):
        s.e = eng; s.job = None; s.cleared = None; s.cool = {}; s.opened = 0; s.picked = 0; s.bashed = 0

    # --- decide whether a door is about to block us
    def closed_dirs(s):
        return {DIRS.get(m.group(1).lower(), m.group(1).lower()) for m in CLOSED_EXIT.finditer(s.e.exits or "")}

    def following(s):
        p = getattr(s.e, "party", None)
        return bool(p is not None and getattr(s.e, "auto_party", False) and getattr(p, "leader", ""))

    def before_step(s, step, t):
        """Called by the walker before it sends `step`. True = a door job was started: do not send the step now."""
        e = s.e
        if not getattr(e, "auto_doors", True) or s.job or s.following(): return False
        d = dir_of(step)
        if d and s.cleared == (e.room_seq, d): return False                              # we opened it in this room already (the game does not print the exits again)
        if d and d in s.closed_dirs(): s.start(d, step, t, "locked" if False else "closed"); return True
        return False

    def start(s, d, step, t, why):
        e = s.e
        ab = getattr(e, "abil", None)
        if ab is not None: ab.ensure_read()                                               # no Picklocks rating on 'st' (or not read yet): find out before choosing pick or bash
        s.job = {"dir": d, "step": step, "stage": "open", "tries": 0, "t": t - 99.0, "sent": False, "seq": e.room_seq, "locked": False}
        try: how = e.lm.door_how(e.title, d) if getattr(e, "lm", None) is not None else ""
        except Exception: how = ""
        if how in ("pick", "bash"): s.job["locked"] = True; s.job["stage"] = how if (s.can_pick() if how == "pick" else getattr(e, "door_bash", True)) else "open"
        e.waiting = False; e.say("Door %s: %s." % (d, {"pick": "known locked door, picking it", "bash": "known stuck door, bashing it"}.get(how, "opening it")))

    def on_blocked(s, ln, t):
        """A move was refused because of a door. Remember which way we were going and put the step back."""
        e = s.e
        if s.job or s.following() or not getattr(e, "auto_doors", True) or not e.auto_move: return False
        d = dir_of(getattr(e, "last_move", "") or "")
        if not d: return False
        if t - s.cool.get(d + e.title, -1e9) < 20.0: return False
        step = getattr(e, "last_step", None) or d
        s.start(d, step, t, "refused")
        if LOCKED_RE.search(ln): s.job["stage"] = "pick"; s.job["locked"] = True
        return True

    # --- text from the game while a job runs
    def feed(s, ln, t):
        j = s.job
        if not j or not j["sent"]: return
        if NOTOOL_RE.search(ln): j["notool"] = True; j["result"] = "fail"; return
        if OK_RE.search(ln) and "door" in ln.lower() or OK_RE.search(ln) and j["stage"] in ("pick", "bash"): j["result"] = "ok"; return
        if FAIL_RE.search(ln): j["result"] = "fail"; return
        if LOCKED_RE.search(ln) and j["stage"] == "open": j["locked"] = True; j["result"] = "locked"; return

    def can_pick(s):
        e = s.e
        if not getattr(e, "door_pick", True): return False
        ab = getattr(e, "abil", None)
        return True if ab is None or not ab.known() else ab.can_pick()          # unknown class: try once; the game's answer ends it
    def hold(s): return s.job is not None

    def _finish(s, t, ok):
        j = s.job; e = s.e; s.job = None; s.cool[j["dir"] + e.title] = t
        if ok:
            how = "bash" if j["stage"] == "bash" or j.get("bashed") else ("pick" if j.get("picked") else "open")
            try:
                if getattr(e, "lm", None) is not None: e.lm.note_door(e.title, j["dir"], how)
            except Exception: pass
            e.queue.insert(0, j["step"]); e.waiting = False; s.cleared = (e.room_seq, j["dir"])
            e.say("Door %s is open: carrying on." % j["dir"])
        else:
            e.alert("Could not get through the %s door (tried to open, pick and bash). Script stopped; open it by hand or choose another route." % j["dir"]); e.stop("A door would not open.")

    def tick(s, t, fight, att):
        """True when this tick was used."""
        e = s.e; j = s.job
        if j is None: return False
        if e.room_seq != j["seq"] and j["sent"]: s.job = None; return False             # we moved (someone opened it / we were carried): nothing left to do
        if fight or att: return False                                                    # the fight comes first; the door waits
        if j["sent"]:
            res = j.get("result")
            if res is None and t - j["t"] < 4.0: return True
            j["sent"] = False
            if res == "ok" and j["stage"] == "pick": s.picked += 1; j["picked"] = True; j["stage"] = "open"; j["tries"] = 0; j["locked"] = False; j.pop("result", None); return True     # picked: the door is unlocked but may still be shut
            if res == "ok" and j["stage"] == "bash": s.bashed += 1; j["bashed"] = True; j["stage"] = "open"; j["tries"] = 0; j["locked"] = False; j.pop("result", None); return True     # bashed: now open <dir> to swing it fully open
            if res == "ok": s.opened += 1; s._finish(t, True); return True
            if res == "locked" and not j.get("bashed"): j["stage"] = "pick" if s.can_pick() else "bash"; j["tries"] = 0
            elif j["stage"] == "open" and (j.get("bashed") or (j.get("picked") and res != "locked")):
                j["tries"] += 1                                                       # the lock / door is already beaten: a failed or odd 'open' reply twice means it is open enough
                if j["tries"] >= 2: s._finish(t, True); return True
            elif j["stage"] == "open": j["tries"] += 1; j["stage"] = "pick" if (j.get("locked") and s.can_pick()) else ("bash" if j.get("locked") else "open")
            elif j["stage"] == "pick":
                j["tries"] += 1
                if j.get("notool") or j["tries"] >= int(getattr(e, "door_pick_tries", 5)): j["stage"] = "bash" if getattr(e, "door_bash", True) else "fail"; j["tries"] = 0; j.pop("notool", None)
            elif j["stage"] == "bash":
                j["tries"] += 1
                if j["tries"] >= int(getattr(e, "door_bash_tries", 8)): j["stage"] = "fail"
            if j["stage"] == "open" and j["tries"] >= 3: j["stage"] = "pick" if s.can_pick() else "bash"; j["tries"] = 0
            j.pop("result", None)
            if j["stage"] == "fail": s._finish(t, False); return True
        if not (e.last_prompt > e.last_send and t - e.last_send >= e.g_send): return True
        hp, mx, _m = e.vitals()
        if j["stage"] == "bash" and mx and 100.0 * hp / mx < int(getattr(e, "door_bash_hp", 50)):
            if t - j.get("wait_say", -1e9) > 30.0: j["wait_say"] = t; e.say("Resting before bashing the door (HP is low).")
            return True
        cmd = {"open": "open %s", "pick": "picklock %s", "bash": "bash %s"}[j["stage"]] % j["dir"]
        j["sent"] = True; j["t"] = t; e.send(cmd); return True
