"""apex_abilities: which character can pick locks / hide / sneak, and the optional auto-hide and auto-sneak.

WHAT DECIDES IT (in order):
  1. The game's own 'st' screen: it prints 'Class: Thief  Level: 5  Stealth: 31' and 'Picklocks: 12' (a number, 0 = none).  A number above zero is proof.
  2. Otherwise the class / race tables below (MajorMUD class table, breakintochat.com/wiki/MajorMUD):
        Picklocks  : Missionary, Ninja, Thief, Bard, Gypsy (class)  +  Gnome (race)
        Hide/Sneak : Missionary, Ninja, Thief, Bard, Gypsy, Ranger, Mystic (class)  +  Halfling, Elf, Dark-Elf, Goblin, Nekojin (race 'RaceStealth')
     The official help says HIDE and SNEAK are plain commands ('If your class permits it'), and 'picklock <direction>' opens a lock ('If you have the skill').
Everything the game says back is matched loosely; lines we could not classify are written to the trace so the wording can be fixed from a real log."""
import re

PICK_CLASS = {"missionary", "ninja", "thief", "bard", "gypsy"}
PICK_RACE = {"gnome"}
STEALTH_CLASS = {"missionary", "ninja", "thief", "bard", "gypsy", "ranger", "mystic"}
STEALTH_RACE = {"halfling", "elf", "dark-elf", "darkelf", "goblin", "nekojin"}

HIDE_OK = re.compile(r"^You (?:are now |have )?(?:hidden|hide\b(?! \w+ \w+)|slip|melt|fade|duck)|^You are (?:now )?hidden|\bshadows\b", re.I)
SNEAK_OK = re.compile(r"^You (?:are now |begin |start |will now )?(?:to )?sneak|^You are (?:now )?sneaking", re.I)
FAIL = re.compile(r"\bfail|can't|cannot|unable|not (?:allowed|permitted|able)|aren't able|don't know how|do not know how|too (?:bright|crowded)|someone is watching|can see you", re.I)
ENDED = re.compile(r"no longer (?:hidden|sneaking|hiding)|you (?:stop|cease|quit) (?:hiding|sneaking)|come out of (?:hiding|the shadows)|you are (?:revealed|spotted|no longer)|step out of the shadows|stop sneaking", re.I)


class Abilities:
    def __init__(s, eng):
        s.e = eng; s.race = ""; s.cls = ""; s.stealth = None; s.pick = None
        s.hidden = False; s.sneaking = False; s.pend = None; s.tries = {}; s.read_t = -1e9; s.asked = False; s.unknown = []

    # ---- reading the 'st' screen
    def feed(s, ln, t):
        m = re.match(r"^Race:\s+([\w-]+)", ln)
        if m: s.race = m.group(1).lower(); s.read_t = t
        m = re.match(r"^Class:\s+(\w+)\s+Level:\s+\d+(?:\s+Stealth:\s+(\d+))?", ln)
        if m:
            s.cls = m.group(1).lower(); s.read_t = t
            if m.group(2) is not None: s.stealth = int(m.group(2))
        m = re.search(r"\bPicklocks:\s+(\d+)", ln)
        if m: s.pick = int(m.group(1))
        s._react(ln, t)

    def ensure_read(s):
        if s.pick is None and not s.asked: s.asked = True; s.e.send("st")
    def known(s): return bool(s.cls or s.race)
    def can_pick(s):
        if s.pick is not None: return s.pick > 0                  # the game's own number is final: no rating = bash instead
        return s.cls in PICK_CLASS or s.race in PICK_RACE      # 'st' not read yet: the table
    def can_stealth(s):
        if s.stealth is not None and s.stealth > 0: return True
        return s.cls in STEALTH_CLASS or s.race in STEALTH_RACE
    def describe(s):
        if not s.known(): return "unknown yet (type st once)"
        who = "%s %s" % (s.race.title() or "?", s.cls.title() or "?")
        return "%s: lockpicking %s, hide/sneak %s" % (who, "yes" if s.can_pick() else "no", "yes" if s.can_stealth() else "no")

    # ---- the game's replies to hide / sneak
    def _react(s, ln, t):
        p = s.pend
        if ENDED.search(ln):
            was = s.sneaking
            s.hidden = False; s.sneaking = False
            if p and p[0] == "sneak" and was is False and False: pass
            return
        if p is None: return
        kind = p[0]
        if kind == "hide" and HIDE_OK.search(ln): s.hidden = True; s.pend = None
        elif kind == "sneak" and SNEAK_OK.search(ln): s.sneaking = True; s.pend = None
        elif FAIL.search(ln) and not ln.startswith(("You attempt to cast", "You swing", "You miss")):
            s.tries[kind] = s.tries.get(kind, 0) + 1; s.pend = ("fail", t, kind)
        elif ln.startswith("You ") and len(s.unknown) < 12: s.unknown.append("%s -> %s" % (kind, ln[:100]))

    def moved(s): s.hidden = False                                   # walking out of a room ends a hide (sneaking carries on)
    def combat_started(s): s.hidden = False; s.sneaking = False

    # ---- called by the walker before it sends a move
    def before_step(s, step, t):
        """True = I sent hide / sneak (or am waiting for its answer): do not move yet."""
        e = s.e
        if not (getattr(e, "auto_hide", False) or getattr(e, "auto_sneak", False)): return False
        if e.fighting() or e.need_look: return False
        if not s.known():
            if not s.asked: s.asked = True; e.send("st")
            return False
        if not s.can_stealth():
            if not getattr(s, "told", False): s.told = True; e.say("Auto-hide / auto-sneak is on but this character cannot do either (%s)." % s.describe())
            return False
        import apex_doors
        if not apex_doors.dir_of(step): return False                                         # only before a real move
        p = s.pend
        if p is not None:
            if p[0] == "fail": s.pend = None; s.tries[("room", e.room_seq)] = s.tries.get(("room", e.room_seq), 0) + 1; return False
            if t - p[1] < 4.0: return True
            if p[0] == "hide": s.hidden = True                                              # no answer we recognise: assume it worked once, and show what it said
            else: s.sneaking = True
            s.pend = None
            if s.unknown and hasattr(e, "trace_log"): e.trace_log("STEALTH unrecognised replies: %s" % " | ".join(s.unknown[-4:]))
        if s.tries.get(("room", e.room_seq), 0) >= 2: return False
        if getattr(e, "auto_hide", False) and not s.hidden: return s._send("hide", t)
        if getattr(e, "auto_sneak", False) and not s.sneaking: return s._send("sneak", t)
        return False

    def _send(s, kind, t):
        s.pend = (kind, t); s.e.send(kind); return True
