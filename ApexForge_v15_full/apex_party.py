"""apex_party: party roster, healing and buffing for teammates (BirdEnuf MajorMUD).

Real text this is built from (seen in the user's logs):
  party / par ->
      You are following Eeter.                     (only when someone else leads; the leader sees no such line)
      The following people are in your travel party:
        Eeter hearthnbubble            (Paladin)    [M:100%] [H:100%]   - Midrank
        Mofo Healumz                   (Cleric)     [M: 76%] [H:100%]   - Frontrank
  mihe eeter  -> You cast minor healing on Eeter, healing 10 damage!
  mahe eeter  -> You cast major healing on Eeter for 19 healing!
  bles eeter  -> You cast bless on Eeter!          failure: You attempt to cast bless at Eeter, but fail.
  rain        -> You cast healing rain on your party, healing 11 damage!

Safety rules:
  - only names that are in the party list the game just gave us are ever targeted;
  - the list must be fresh (re-read every `party_poll` seconds); a stale list means no party actions at all;
  - your own emergency heal always comes first (it runs before this module in Engine.tick).
Nothing here runs unless auto_party is ON.
"""
import apex_heals as AH
import re

HEADER_RE = re.compile(r"^The following people are in your travel party:")
ROW_RE = re.compile(r"^\s+(\S.*?)\s+\(([^)]+)\)\s+\[M:\s*(-?\d+)%\]\s+\[H:\s*(-?\d+)%\]\s*([A-Za-z]*)\s*-\s+(\w+)")   # a flag letter may sit before the dash: "[H: 13%] R - Frontrank" (R = resting)
TELE_RE = re.compile(r"^(\w+) telepaths: (@\w+)")
FOLLOW_RE = re.compile(r"^You are following (.+?)\.$")
NAME_RE = re.compile(r"^Name:\s+(.+?)\s{2,}")
CAST_FAIL_RE = re.compile(r"^You attempt to cast (.+?) (?:at|on) (\w+), but fail")
CAST_OK_RE = re.compile(r"^You cast (.+?) (?:on|at) (\w+)(?:,| for|!)")
NOT_IN_PARTY_RE = re.compile(r"^You are not (?:in|part of) a (?:travel )?party|^You have no party", re.I)
INVITED_RE = re.compile(r"^(\w+) has invited you to follow")
HEAVY_RE = re.compile(r"^You are too heavy to move")
NO_LONGER_RE = re.compile(r"^You are no longer following (\w+)")
SAYS_RE = re.compile(r'^(\w+) says "(@\w+)(?:\s[^"]*)?"\s*$')
RAIN_OK_RE = re.compile(r"^You cast (.+?) on your party")
LEFT_RE = re.compile(r"^(\w+) just left to the (\w+)")
TOLL_RE = re.compile(r"^You do not have enough to cover the toll", re.I)
DIR_ABBR = {"north": "n", "south": "s", "east": "e", "west": "w", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw", "up": "u", "down": "d"}
HELD_DEFAULT = r"^You (?:are|have been) (?:held|paralyzed|paralysed|frozen|immobili[sz]ed)\b|^You (?:cannot|can't|are unable to) move\b(?! while)"
HELD_END_DEFAULT = r"^You (?:can|are able to) move again|^You are no longer (?:held|paralyzed|paralysed|frozen|immobili[sz]ed)|^The (?:hold|paralysis) .*(?:wears off|fades)"
BEHIND_GIVE_UP = 25.0
COIN_RE = re.compile(r"(\d[\d,]*)\s+(platinum|gold|silver|copper|runic)\b", re.I)
PICK_RE = re.compile(r"^You picked up (\d[\d,]*) (platinum|gold|silver|copper|runic)", re.I)
GAVE_RE = re.compile(r"^(\w+) gave you (\d[\d,]*) (platinum|gold|silver|copper|runic)", re.I)
GAVE_OK_RE = re.compile(r"^You gave (\w+) (\d[\d,]*) (platinum|gold|silver|copper|runic)", re.I)
STALE_SECS = 45.0
REPLY_SECS = 5.0                        # a spell must be answered (worked or fizzled) within this long, else it counts as "no answer"
SKIP_SECS = 30.0                        # a member that did not answer twice is left alone this long


class Party:
    def __init__(s, eng):
        s.eng = eng
        s.members = {}          # first name (lower) -> dict(full, cls, mana, hp, rank)
        s.me = ""               # my full name, from `st`
        s.follow_seen = False
        s.new_t = 0.0
        s.wait_by = ""; s.wait_t = -1e9      # a member asked the leader to stop (@wait) and has not said @ok yet
        s.panic_t = -1e9
        s.i_waited = False                   # I asked the leader to stop
        s.friends = {}                       # first name (lower) -> full name: people I have partied with (saved), offered for re-invite
        s.here = {}                          # first name (lower) -> name as shown, from this room's 'Also here:' line
        s.also_pending = False
        s.aid_at = {}
        s.heal_req = {}                      # name -> when they telepathed @heal
        s.invited_at = {}                    # name -> when I last sent an invite
        s.leader = ""           # first name of the leader; "" = I lead (or no party)
        s.new = None            # rows being collected
        s.read_at = -1e9        # when the list was last complete
        s.last_poll = -1e9
        s.buff_at = {}          # (spell, name) -> time cast
        s.last_cast = None      # (spell, name, t)
        s.log_t = -1e9
        s.coins = {}; s.coins_t = -1e9; s.carry_open = False       # coins from the last 'i' (silver, copper ...)
        s.pick_t = -1e9; s.gift_t = None; s.sh = None; s.share_cool = 0.0; s.hv = None; s.hv_cool = 0.0; s.heavy_t = -1e9
        s.last_leader = None; s.rejoin = None; s.left_pending = None; s.followed_t = -1e9; s.behind = None; s.held = False; s.held_t = -1e9; s.held_say = False; s.toll_note = -1e9; s.behind_n = 0
        s.hold_until = 0.0                    # while now < this, do not say @ok (the bank deposit is still running)
        s.pending = None                     # (name or "" for a party spell, time sent): a spell waiting for the game's answer
        s.strikes = {}                       # name -> spells in a row that got no answer
        s.skip_until = {}                    # name -> time until which that member is not targeted
        s.dups = set()                       # first names shared by two party members: never targeted (the game would pick one)
        s.dup_told = set()
        s.here_t = -1e9                      # when a room's people list was last seen

    # ---- text from the game
    def feed(s, ln, t):
        if ln.startswith("Also here:"):
            s.here = {}
            for nm in re.split(r",\s*", ln[len("Also here:"):].strip().rstrip(".")):
                nm = nm.strip()
                if nm and nm[0].isupper(): s.here[nm.split()[0].lower()] = nm
            s.also_pending = True; s.here_t = t
        elif ln.startswith("Obvious exits:"):
            if not s.also_pending: s.here = {}
            s.also_pending = False; s.here_t = t
        m = LEFT_RE.match(ln)
        if m:
            s.here.pop(m.group(1).lower(), None)
            if s.leader and m.group(1).lower() == s.leader.split()[0].lower(): s.left_pending = (DIR_ABBR.get(m.group(2).lower(), ""), t)       # the leader walked out: did we follow?
        if ln.strip().startswith("-- Following your Party leader"):
            s.left_pending = None; s.followed_t = t
            if s.behind and s.behind.get("why") != "toll": s._caught_up(t, "following again")
        if s.eng.auto_party and s.leader:
            e = s.eng
            if TOLL_RE.match(ln) and not s.behind:                                                 # the leader paid the toll and walked through; we cannot: stay put and say so
                s.behind = {"dir": e.last_move or "", "t": t, "steps": 0, "why": "toll", "say": True}; s.toll_note = t
                e.alert("Toll gate: you cannot pay it and the leader went through. Telling the leader to wait; get some coins (withdraw) and I will try again.")
            hp_, ep_ = e.party_held_pattern or HELD_DEFAULT, e.party_held_end or HELD_END_DEFAULT
            try:
                if not s.held and re.search(hp_, ln, re.I): s.held = True; s.held_t = t; s.held_say = True
                elif s.held and re.search(ep_, ln, re.I): s.held = False; s.held_say = True
            except re.error: pass
        m = NAME_RE.match(ln)
        if m: s.me = m.group(1).strip()
        if s.new is not None:
            m = ROW_RE.match(ln)
            if m:
                full = m.group(1).strip()
                if full.split()[0].lower() in s.new: s.dups.add(full.split()[0].lower())
                s.new[full.split()[0].lower()] = {"full": full, "cls": m.group(2), "mana": int(m.group(3)), "hp": int(m.group(4)), "flag": m.group(5), "rank": m.group(6)}
                return
            s._finish(t)                       # first line that is not a member row ends the list
        if HEADER_RE.match(ln):
            if not s.follow_seen: s.leader = ""                              # no 'You are following' line before this list: I lead
            s.follow_seen = False; s.new = {}; s.new_t = t; s.dups = set(); return
        if ln.startswith("You are carrying") or s.carry_open:
            if ln.startswith("You are carrying"): s.coins = {}; s.coins_t = t
            for n_, kind in COIN_RE.findall(ln): s.coins[kind.lower()] = int(n_.replace(",", ""))
            s.carry_open = not ln.startswith(("You have the following keys", "Wealth:")) and not ln.rstrip().endswith(".")
        m = PICK_RE.match(ln)
        if m: s.pick_t = t
        m = GAVE_RE.match(ln)
        if m:
            s.gift_t = t; s.eng.say("%s gave you %s %s." % (m.group(1), m.group(2), m.group(3).lower()))
        m = INVITED_RE.match(ln)
        if m: s.join_from(m.group(1), t); return
        m = TELE_RE.match(ln)
        if m and m.group(2).lower() == "@join" and m.group(1).lower() != s.me_first(): s.join_from(m.group(1), t); return
        if m and m.group(2).lower() == "@invite" and m.group(1).lower() != s.me_first(): s.invite_request(m.group(1), t); return              # another ApexForge (or a hand-typed telepath) asking to be taken back
        m2 = re.match(r'^(\w+) (?:says|whispers)(?: to you)?[:,]? "?@invite"?\s*$', ln)
        if m2 and m2.group(1).lower() != s.me_first(): s.invite_request(m2.group(1), t); return
        if HEAVY_RE.match(ln) and t - getattr(s, "heavy_t", -1e9) > 30.0 and s.eng.auto_party:
            s.heavy_t = t; s.eng.alert("You are too heavy to move: you will fall out of the party. Drop or sell weight (the bank/sell trip needs a script walking).")
            try: s.eng.chime()
            except Exception: pass
        m = NO_LONGER_RE.match(ln)
        if m and s.eng.auto_party:
            s._lost_party(t, m.group(1).lower())
            s.leader = ""; s.members = {}; s.read_at = -1e9; s.behind = None; s.eng.alert("Fell out of the party (no longer following %s). Ask them to invite you again." % m.group(1).title())
            try: s.eng.chime()
            except Exception: pass
        m = TELE_RE.match(ln)
        if m and m.group(1).lower() in s.members and m.group(1).lower() != s.me_first():
            if m.group(2).lower() == "@heal":                                      # MegaMUD's "request healing": a member below their own threshold asks for a heal
                s.heal_req[m.group(1).lower()] = t; s.last_poll = -1e9             # re-read the list right away to see how bad it is
                s.eng.say("%s asked for healing (@heal)." % m.group(1).title())
            elif m.group(2).lower() == "@held" and not s.leader and not s.eng.party_ignore_wait:       # a hold spell struck them: don't walk off and leave them behind
                s.wait_by, s.wait_t = m.group(1).lower(), t
                s.eng.say("%s is held (@held): script paused until @ok or %g min." % (m.group(1).title(), s.eng.party_wait_max))
            return
        m = SAYS_RE.match(ln)
        if m and m.group(1).lower() in s.members and m.group(1).lower() != s.me_first():
            who, word = m.group(1).lower(), m.group(2).lower()
            e = s.eng
            if word == "@wait" and not s.leader and not e.party_ignore_wait:          # only the leader obeys
                s.wait_by, s.wait_t = who, t; e.say("%s said @wait: holding the script until @ok." % who.title())
            elif word == "@ok" and s.wait_by:
                e.say("%s said @ok: moving on." % who.title()); s.wait_by = ""
            elif word == "@panic" and not s.leader and not e.party_ignore_panic:
                s.panic_t = t; s.wait_by = who
                s.wait_t = t
                e.alert("%s said @panic: script held. Check the room." % who.title())
                try: e.chime()
                except Exception: pass
            return
        m = FOLLOW_RE.match(ln)
        if m:
            s.leader = m.group(1).split()[0].lower(); s.follow_seen = True; s.last_leader = (s.leader, t)
            if s.rejoin: s.eng.say("Back in the party (following %s)." % s.leader.title()); s.rejoin = None
            return
        if NOT_IN_PARTY_RE.match(ln):
            s._lost_party(t, s.leader or (s.last_leader[0] if s.last_leader and t - s.last_leader[1] < 600.0 else ""))
            s.members = {}; s.leader = ""; s.read_at = t; return
        m = CAST_OK_RE.match(ln)
        if m and s.pending and m.group(2).lower() == s.pending[0]:
            s.strikes.pop(s.pending[0], None); s.pending = None
        elif RAIN_OK_RE.match(ln) and s.pending and s.pending[0] == "":
            s.pending = None
        m = CAST_FAIL_RE.match(ln)
        if m and s.pending and m.group(2).lower() == s.pending[0]: s.pending = None       # a fizzle is an answer; just try again
        if m and s.last_cast and m.group(2).lower() == s.last_cast[1]:
            s.buff_at.pop((s.last_cast[0], s.last_cast[1]), None)          # the spell failed: it can be tried again at once
            s.last_poll = -1e9

    def _finish(s, t):
        rows, s.new = s.new, None
        if not rows: return
        s.members = rows; s.read_at = t
        me = s.me_first(); added = False
        for k, v in rows.items():
            if k != me and k not in s.friends: s.friends[k] = v["full"]; added = True
        if added: s.eng.settings_dirty = True

    # ---- helpers
    def fresh(s, t): return bool(s.members) and (t - s.read_at) < STALE_SECS

    def me_first(s):
        if s.me: return s.me.split()[0].lower()
        return ""

    def others(s):
        me = s.me_first()
        return {k: v for k, v in s.members.items() if k != me}

    def targets(s, t):
        """Members that may be cast on right now: not me, not a shared first name, not one that just ignored two spells."""
        for nm in sorted(s.dups):
            if nm not in s.dup_told:
                s.dup_told.add(nm); s.eng.alert("Two party members are both called %s: healing and buffs skip them (the game would pick the wrong one)." % nm.title())
        return {k: v for k, v in s.others().items() if k not in s.dups and s.skip_until.get(k, 0) <= t}

    def in_room(s, k):
        """True when the last room print lists this member (or no room has printed yet, so nothing is known)."""
        return s.here_t < 0 or k in s.here

    def check_pending(s, t):
        """Watchdog: a spell the game never answered counts as a strike; two strikes put that member aside for a while."""
        pd = s.pending
        if not pd or t - pd[1] < REPLY_SECS: return
        s.pending = None
        nm = pd[0]
        if not nm: return
        s.strikes[nm] = s.strikes.get(nm, 0) + 1
        if s.strikes[nm] >= 2:
            s.strikes[nm] = 0; s.skip_until[nm] = t + SKIP_SECS
            s.eng.alert("No answer to my spell on %s twice: skipping %s for %d s (not in the room, or out of mana?)." % (nm.title(), nm.title(), SKIP_SECS))

    def active(s, t):
        """In a party with at least one other person, and the list is fresh."""
        return s.fresh(t) and len(s.others()) >= 1 and bool(s.me_first())

    def missing(s, t):
        """Friends I can see in this room who are not in my party right now: [(first name, full name)]. Never anyone who is not a remembered party member."""
        if s.fresh(t) is False and s.members: return []
        return [(k, s.friends[k]) for k in sorted(s.here) if k in s.friends and k not in s.members and k != s.me_first()]

    def invite(s, name, t):
        e = s.eng
        e.send("invite " + name); e.last_send = t; s.invited_at[name] = t; s.last_poll = t - max(5, e.party_poll) + 3.0
        e.say("Invited %s back to the party." % name.title())

    def invite_request(s, name, t):
        """Someone I have partied with asks to be (re)invited. The leader, or anyone not in a party, takes them back."""
        e = s.eng; k = name.lower()
        if not (e.auto_party and e.party_auto_invite) or s.leader: return
        if k not in s.friends: e.say("%s asked to be invited, but they are not a remembered party member: ignoring." % name.title()); return
        if t - s.invited_at.get(k, -1e9) < 10.0: return
        s.invite(k, t); e.say("%s asked to be taken back (@invite)." % name.title())

    def join_from(s, name, t):
        """Someone invited me (invite text or MegaMUD's @join telepath): join them, but only people I have partied with or listed by hand."""
        e = s.eng; k = name.lower()
        forced = bool(s.rejoin and s.rejoin["leader"] == k)               # I asked this person to take me back
        if not (e.auto_party and (e.party_auto_join or forced)) or k == s.me_first(): return
        ok = forced or k in s.friends or k in [x.strip().lower() for x in (e.party_join_from or "").split(",") if x.strip()]
        if not ok:
            if t - s.invited_at.get("?" + k, -1e9) > 60.0: s.invited_at["?" + k] = t; e.say("%s invited you, but you have not partied with them: not joining (add the name under 'Also join these names')." % name.title())
            return
        if t - s.invited_at.get("j" + k, -1e9) < 8.0: return
        s.invited_at["j" + k] = t; e.send("join " + k); e.last_send = t; s.last_poll = t - max(5, e.party_poll) + 3.0
        e.say("%s invited you: joining (join %s)." % (name.title(), k))

    def forget(s, name):
        s.friends.pop(name.lower(), None); s.eng.settings_dirty = True

    def rows(s, t):
        """For the panel: [(name, class, hp%, mana%, rank, tag)]"""
        out = []
        for k, v in s.members.items():
            tag = ("me" if k == s.me_first() else "") + (" leader" if k == s.leader else "") + (" resting" if v.get("flag") == "R" else "")
            out.append((v["full"], v["cls"], v["hp"], v["mana"], v["rank"], tag.strip()))
        return out

    def spell(s, setting, nm):
        """Short code for a spell: the typed setting, else found by its name in `spells`."""
        if setting: return setting.strip().split()[0]
        return next((x[2] for x in s.eng.spells if x[3].lower().strip() == nm), "")

    def cost(s, code):
        return next((x[1] for x in s.eng.spells if x[2].lower() == (code or "").lower()), 0)

    # ---- called from Engine.tick
    def poll(s, t):
        e = s.eng
        idle = (not e.waiting) or (t - e.last_send > max(4.0, e.timeout))          # a stuck 'waiting' flag must never silence the party list
        if t - s.last_poll >= max(5, 5 if s.i_waited else e.party_poll) and idle and t - e.last_send >= 0.5:
            s.last_poll = t; e.send("par"); e.last_send = t; return True
        return False

    # ---- falling out of the party: get back in without anyone having to notice
    REJOIN_GAP = 15.0                   # seconds between attempts
    REJOIN_ROUNDS = 3

    def _lost_party(s, t, leader):
        """Called when the game says I am no longer following / not in a party. Only for a leader I was following a moment ago."""
        e = s.eng
        if not (e.auto_party and e.party_rejoin) or not leader or s.rejoin: return
        if any(c.split()[:1] and c.split()[0] in ("leave", "disband", "unfollow", "abandon") and t - ct < 60.0 for c, ct in list(getattr(e, "recent_cmds", ()))): return       # I left on purpose
        s.rejoin = {"leader": leader.split()[0].lower(), "t": t, "step": 0, "last": t - s.REJOIN_GAP + 3.0, "round": 0}
        e.say("Out of the party: I will ask %s to take me back." % leader.title())

    def _rejoin_cmds(s, who, rnd):
        chan = (s.eng.party_rejoin_chan or "auto").lower()
        tele, whis, say = "telepath %s @invite" % who, "whisper %s @invite" % who, "@invite"
        if chan == "telepath": return [tele]
        if chan == "whisper": return [whis]
        if chan == "say": return [say]
        return (["join %s" % who] if rnd == 0 else []) + [tele, whis, say]     # auto: an old invite may still be open, then the telepath MegaMUD listens to, then whisper, then plain say

    def rejoin_tick(s, t, fight, threat):
        e = s.eng; r = s.rejoin
        if not r: return False
        if not (e.auto_party and e.party_rejoin): s.rejoin = None; return False
        if s.members and s.me_first() in s.members and len(s.members) >= 2: s.rejoin = None; e.say("Back in the party."); return False       # a fresh list shows me in a party again
        if fight or threat or e.fighting() or t - r["last"] < s.REJOIN_GAP or e.last_prompt <= e.last_send: return False
        cmds = s._rejoin_cmds(r["leader"], r["round"])
        if r["step"] >= len(cmds):
            r["round"] += 1; r["step"] = 0; r["last"] = t + 60.0                                 # a minute's pause, then another round
            if r["round"] >= s.REJOIN_ROUNDS:
                e.alert("Could not get back into the party: ask %s to invite you (or type: join %s)." % (r["leader"].title(), r["leader"])); s.rejoin = None
            return False
        c = cmds[r["step"]]; r["step"] += 1; r["last"] = t
        e.send(c); e.last_send = t; s.last_poll = t - max(5, e.party_poll) + 4.0                  # re-read the party list soon to see if it worked
        e.say("Asking to rejoin: %s" % c); return True

    def _caught_up(s, t, why):
        e = s.eng
        if s.behind and (s.i_waited or s.behind.get("said")):
            e.send("@ok"); e.last_send = t; e.say("Told the leader @ok (%s)." % why)
        s.behind = None; s.i_waited = False

    def behind_tick(s, t, fight, threat):
        """Member side: the leader walked on and we could not follow (fighting, resting, a toll, held). Tell the leader to wait (@wait / @held),
        walk the way the leader went as soon as we are free, and say @ok when the leader is in the room again."""
        e = s.eng
        if not e.party_left_behind or not s.leader or not e.auto_party:
            s.behind = None; s.left_pending = None; return False
        lead = s.leader.split()[0].lower()
        if s.held_say:                                                                             # held by a spell: MegaMUD's @held / @ok
            s.held_say = False
            if s.held: e.send("@held"); e.last_send = t; e.say("I am held: told the leader @held."); return True
            e.send("@ok"); e.last_send = t; e.say("No longer held: told the leader @ok."); return True
        lp = s.left_pending
        if lp and not s.behind and t - lp[1] > 2.0:
            s.left_pending = None
            if t - s.followed_t > 3.0:                                                              # no '-- Following your Party leader --' came after he left
                s.behind = {"dir": lp[0], "t": t, "steps": 0, "why": "left behind", "said": False}
        b = s.behind
        if not b: return False
        if b["why"] == "toll":
            if lead in s.here and t - s.here_t < 30.0: s._caught_up(t, "through the gate"); return True
            if t - b["t"] > 20.0 and b["dir"] and not (fight or threat) and e.last_prompt > e.last_send:      # try the gate again every 20 s (coins may have arrived)
                b["t"] = t; e.send(b["dir"]); e.last_send = t; return True
        if not b.get("said") and not s.i_waited:
            b["said"] = True; s.i_waited = True; e.send("@wait"); e.last_send = t
            e.say("Left behind (%s): told the leader @wait." % b["why"]); return True
        if b["why"] == "left behind":
            if lead in s.here and t - s.here_t < 30.0: s._caught_up(t, "back with the leader"); return True
            if fight or threat or e.fighting(): return False                                         # finish the fight first
            if b["dir"] and b["steps"] < 3 and t - b["t"] >= 1.5 and e.last_prompt > e.last_send:
                b["steps"] += 1; b["t"] = t; d = b["dir"]; b["dir"] = ""                          # only the first step is known; after that the room list tells us
                e.send(d); e.last_send = t; e.say("Catching up with the leader: %s." % d); return True
            if t - b["t"] > BEHIND_GIVE_UP and not b.get("gave_up"):
                b["gave_up"] = True; e.alert("Could not catch up with %s (they went on). Still telling them to wait; walk to them, then type @ok." % s.leader)
        return False

    def my_mana(s):
        v = s.members.get(s.me_first())
        return v["mana"] if v else 100
    def signal(s, t, frac):
        """Member side: say @wait when my HP or mana is too low, rest, and say @ok once both are back (the reason is never sent: HP or mana is assumed)."""
        e = s.eng
        if not e.party_say_wait or not s.leader or not s.active(t): s.i_waited = False; return False
        if t < s.hold_until or s.behind: return False                       # being left behind has its own @wait / @ok
        mp = s.my_mana()
        low = frac < e.rest_below or mp < e.party_mana_wait
        ok = frac >= e.resume_at and mp >= e.party_mana_ok
        if not s.i_waited and low:
            s.i_waited = True; e.send("@wait"); e.last_send = t
            e.say("Told the leader @wait (HP %d%%, mana %d%%)." % (frac, mp)); return True
        if s.i_waited and ok:
            s.i_waited = False; e.send("@ok"); e.last_send = t
            e.say("Told the leader @ok (HP %d%%, mana %d%%)." % (frac, mp)); return True
        if s.i_waited and not ok and mp < e.party_mana_ok and frac >= e.rest_below and not e.is_resting and not getattr(e, "game_resting", False) and t - e.last_rest > 15.0 and not (e.fighting() or e.monsters):
            e.send(e.rest_cmd); e.last_rest = t; e.last_send = t; e.say("Resting for mana (%d%%)." % mp); return True
        return False

    def tick(s, t, mana, fight, threat, frac=100.0):
        """Returns True when it sent something (the caller then ends this tick)."""
        e = s.eng
        if s.new is not None and (e.last_prompt > s.new_t or t - s.new_t > 1.5): s._finish(t)       # the prompt line itself is not passed to feed(): close the list here
        if s.poll(t): return True
        if not e.spells and t - e.spells_asked > 60.0 and t - e.last_send >= 0.5:                       # one shared timer: the engine used to ask again a moment later
            s.spells_asked = e.spells_asked = t; e.send("spells"); e.last_send = t; e.say("Reading your spell list (needed for party healing)."); return True
        if not s.me and t - getattr(s, "st_asked", -1e9) > 60.0 and t - e.last_send >= 0.5:
            s.st_asked = t; e.send("st"); e.last_send = t; e.say("Reading your name (needed for party healing)."); return True
        if e.party_auto_invite and not (fight or threat):
            for k, full in s.missing(t):
                if t - s.invited_at.get(k, -1e9) > 60.0: s.invite(k, t); return True
        if s.rejoin_tick(t, fight, threat): return True
        if s.behind_tick(t, fight, threat): return True
        if not s.active(t): return False
        if s.signal(t, frac): return True
        s.check_pending(t)
        if t - e.last_heal <= e.cast_gap: return False                       # one spell per round
        others = s.targets(t)
        book = e.book(); thr = AH.party_threshold(book, e.spells)               # the heal table (Healing page) decides which spell goes on whom
        keep = e.party_mana_keep
        down = sorted((v["hp"], k) for k, v in others.items() if v["hp"] <= 0)
        if down and t - s.aid_at.get(down[0][1], -1e9) > 4.0:               # below zero HP: `aid <name>` keeps them from dying, healing follows
            nm = down[0][1]; s.aid_at[nm] = t
            e.send("aid " + nm); e.last_send = t; s.last_poll = t - max(5, e.party_poll) + 2.0
            e.say("Aid %s (HP %d%%)." % (nm.title(), down[0][0])); return True
        asked = lambda k, v: t - s.heal_req.get(k, -1e9) < 30.0 and v["hp"] < 95
        hurt = sorted(((v["hp"], k) for k, v in others.items() if v["hp"] < thr or asked(k, v)), key=lambda x: (not s.in_room(x[1]), x[0]))
        if hurt and thr:
            hp, name = hurt[0]
            cmd = AH.group_pick(book, e.spells, [h for h, k in hurt if s.in_room(k)], mana, keep)
            if not cmd:
                c = AH.single_pick(book, e.spells, hp, mana, keep, requested=asked(name, others[name]))
                cmd = "%s %s" % (c, name) if c else ""
            if cmd:
                e.send(cmd); e.last_heal = t; s.last_poll = t - max(5, e.party_poll) + 2.0      # re-read the list soon to see the result
                s.last_cast = (cmd.split()[0], name if " " in cmd else "", t); s.pending = (name if " " in cmd else "", t)
                e.say("Party heal (%s at %d%%): %s" % (others[name]["full"].split()[0], hp, cmd)); return True
        if fight or threat or e.healing: return False
        if s.share_tick(t): return True
        # buffs for teammates, quiet moments only
        for spec, mins in s.buff_list():
            code = spec
            if mana < s.cost(code) + keep: continue
            for k in sorted(others):
                if not s.in_room(k): continue                                  # buffs only for people standing here
                if t - s.buff_at.get((code, k), -1e9) > mins * 60:
                    e.send("%s %s" % (code, k)); e.last_heal = t; s.buff_at[(code, k)] = t; s.last_cast = (code, k, t); s.pending = (k, t)
                    e.say("Party buff: %s %s" % (code, k)); return True
        return False

    def share_tick(s, t):
        """Leader only, opt-in: after picking up coins, split them evenly with the members standing here (MegaMUD's 'auto-share cash').
        Real text: `give 425 silver to Eeter` -> 'You gave Eeter 425 silver'; the receiver sees 'Eeter gave you 351 silver nobles'."""
        e = s.eng
        if s.gift_t is not None and t - s.gift_t > 2.0 and t - e.last_send >= 0.5:           # someone gave me coins: re-read my wealth and weight
            s.gift_t = None; e.send("i"); e.last_send = t; return True
        if s.leader and getattr(e, "party_heavy_give", False): return s.heavy_give(t)
        if not getattr(e, "party_share", False) or s.leader: s.sh = None; return False
        here = [k for k in s.others() if k in s.here and k not in s.dups]
        if s.sh is None:
            if not here or t < s.share_cool or s.pick_t < 0 or t - s.pick_t > 30.0 or t - e.last_send < 0.5: return False
            if (e.wealth_now or 0) < max(1, getattr(e, "party_share_min", 5000)): return False
            s.sh = {"phase": "inv", "t": t, "q": []}; e.send("i"); e.last_send = t; s.pick_t = -1e9; return True
        sh = s.sh
        if sh["phase"] == "inv":
            if s.coins_t < sh["t"]:
                if t - sh["t"] > 6.0: s.sh = None; s.share_cool = t + 60.0
                return False
            people = len(here) + 1; sh["q"] = []
            for kind in ("platinum", "gold", "silver", "copper"):
                each = s.coins.get(kind, 0) // people
                if each >= (1 if kind != "copper" else 10):
                    for k in here: sh["q"].append("give %d %s to %s" % (each, kind, k))
            if not sh["q"]: s.sh = None; s.share_cool = t + 60.0; return False
            sh["phase"] = "give"; e.send("@share"); e.last_send = t; e.say("Sharing coins with %s (%d-way split)." % (", ".join(k.title() for k in here), people)); return True
        if sh["phase"] == "give":
            if t - e.last_send < 1.2: return False
            if sh["q"]:
                cmd = sh["q"].pop(0); e.send(cmd); e.last_send = t; e.say("Share: %s" % cmd); return True
            s.sh = None; s.share_cool = t + 90.0; e.send("i"); e.last_send = t; return True
        return False

    def heavy_give(s, t):
        """Follower, opt-in: too heavy to keep up -> give the coins to the leader (who can @share them back). Needs the leader in the room."""
        e = s.eng; enc = (e.char or {}).get("enc"); heavy = (t - s.heavy_t < 90.0) or (enc and enc[3] >= getattr(e, "max_enc_pct", 100))
        ld = s.leader
        if s.hv is None:
            if not heavy or ld not in s.here or t < s.hv_cool or t - e.last_send < 0.5: return False
            s.hv = {"t": t, "q": []}; e.send("i"); e.last_send = t; return True
        hv = s.hv
        if not hv["q"] and s.coins_t >= hv["t"] and not hv.get("built"):
            hv["built"] = True
            for kind in ("platinum", "gold", "silver", "copper"):
                if s.coins.get(kind, 0) > 0: hv["q"].append("give %d %s to %s" % (s.coins[kind], kind, ld))
            if not hv["q"]: s.hv = None; s.hv_cool = t + 120.0; return False
            e.alert("Too heavy to keep up: giving my coins to %s (they can @share them back)." % ld.title())
        if not hv.get("built"):
            if t - hv["t"] > 6.0: s.hv = None; s.hv_cool = t + 60.0
            return False
        if t - e.last_send < 1.2: return False
        if hv["q"]: cmd = hv["q"].pop(0); e.send(cmd); e.last_send = t; e.say("Heavy: %s" % cmd); return True
        s.hv = None; s.hv_cool = t + 120.0; s.heavy_t = -1e9; e.send("i"); e.last_send = t; return True

    def buff_list(s):
        out = []
        spec = (s.eng.party_buffs or "").strip()
        if not spec:                                                          # blank = bless (as detected from your spell list), re-cast every buff_every seconds
            code = next((x[2] for x in s.eng.spells if x[3].lower().strip() == "bless"), "")
            spec = ("%s:%g" % (code, max(1.0, s.eng.buff_every / 60.0))) if code else ""
        for part in spec.split(","):
            part = part.strip()
            if not part: continue
            code, _, mins = part.partition(":")
            try: out.append((code.strip().lower(), float(mins) if mins.strip() else 5.0))
            except ValueError: pass
        return out

    def status(s, t):
        """One line for the panel: why party healing is (not) doing anything right now."""
        e = s.eng
        if not e.auto_party: return "Party support is OFF (turn it on at the top of this page)."
        if not s.me: return "Waiting for your name: type st once."
        if not e.spells: return "Waiting for your spell list: type spells once."
        if not s.members: return "No party list yet (reading it every %d s). Are you in a party?" % e.party_poll
        if not s.fresh(t): return "Party list is old (%d s). Is the game answering par?" % (t - s.read_at)
        if not s.others(): return "You are alone in the party list. Nobody to heal."
        role = ("following %s" % s.leader.title()) if s.leader else "leading"
        book = e.book(); thr = AH.party_threshold(book, e.spells)
        low = [(v["hp"], k) for k, v in s.others().items() if v["hp"] < thr]
        if not thr: return "No heal spell is ticked for the party. Healing page: tick 'Party' on the spells to use for teammates."
        skipped = [k.title() for k, u in s.skip_until.items() if u > t]
        if skipped: return "OK, %s. Pausing spells on %s (no answer to my last two casts)." % (role, ", ".join(skipped))
        if low: return "OK, %s. Healing %s (%d%%)." % (role, low[0][1].title(), low[0][0])
        return "OK, %s. Everyone is above %d%% HP; buffs go out in quiet moments." % (role, thr)

    def hold(s, t):
        """Leader only: wait for a member who is badly hurt before walking on."""
        e = s.eng
        if s.leader: return False
        if s.wait_by:
            if t - s.wait_t < max(0.5, e.party_wait_max) * 60: return True
            e.say("No @ok from %s after %g min: moving on." % (s.wait_by.title(), e.party_wait_max)); s.wait_by = ""
        if not e.party_wait_below or not s.active(t): return False
        low = [v for v in s.others().values() if v["hp"] < e.party_wait_below]
        if low and t - s.log_t > 30.0:
            s.log_t = t; e.say("Waiting: %s is at %d%% HP." % (low[0]["full"].split()[0], low[0]["hp"]))
        return bool(low)
