"""apex_roam: hunt by wandering. From the room where you switch it on (the anchor) the character walks about on its own, never more than
`roam_radius` rooms away, always choosing the exit that leads to the least-visited room (rooms where monsters were found or killed get a
bonus in 'hunt' style). The normal fight / heal / loot logic runs whenever it meets something; roaming only moves when nothing else is going on.

It keeps its own picture of the area (which exit led to which room) from the moves it makes, so it also works in rooms the map files do not know.
When HP or mana runs low it rests (in a rest room if you named one) and then carries on. If it is carried outside the area (a teleport, a flee)
it walks back to the anchor using the map, or stops and says so.
"""
import random
import apex_nav as N

DIRS = ("n", "s", "e", "w", "ne", "nw", "se", "sw", "u", "d")
FAIL_SECS = 4.0            # no new room this long after a step: the exit did not work (door, lock, blocked)
BAD_SECS = 240.0           # ... and that exit is left alone for this long
REST_GAP = 10.0
OPP = {"n": "s", "s": "n", "e": "w", "w": "e", "ne": "sw", "sw": "ne", "nw": "se", "se": "nw", "u": "d", "d": "u"}


def room_key(title, exits):
    return N.sig_of(title, exits)


class Roam:
    def __init__(s, eng, rnd=None):
        s.e = eng; s.rnd = rnd or random.Random()
        s.on = False; s.keep = False; s.status = "off"
        s.reset_area()

    def reset_area(s):
        s.anchor = None; s.anchor_title = ""; s.adj = {}; s.titles = {}; s.visits = {}; s.kills = {}; s.mons = {}; s.bad = {}
        s.cur = None; s.prev = None; s.seq = -1; s.pending = None; s.moves = 0; s.arrived_t = 0.0; s.dist = {}; s.dist_ver = -1; s.ver = 0
        s.rec = False; s.rest_room_fail = False; s.back_out = None; s.wait_until = 0.0; s.said = set(); s.last_rest = -1e9; s.outside_since = None

    # ------------------------------------------------------------ switching
    def start(s):
        e = s.e
        if not e.title: e.say("Roam: I don't know the room yet. Press Look (or take a step), then start roaming."); return False
        s.reset_area()
        s.anchor = room_key(e.title, e.exits); s.anchor_title = e.title; s.cur = s.anchor; s.seq = e.room_seq
        s.titles[s.anchor] = e.title; s.visits[s.anchor] = 1; s.arrived_t = e.now()
        s.on = True; s.keep = False; s.status = "starting"
        e.say("Roam ON: wandering within %d rooms of '%s'%s." % (int(e.roam_radius), e.title, "" if e.auto_attack else "  (ATTACK is off: it will walk past monsters)"))
        return True

    def stop(s, msg=""):
        was = s.on; s.on = False; s.keep = False; s.pending = None; s.status = "off"
        if was and msg: s.e.say(msg)

    def on_stop(s, msg):
        """The engine's stop(): everything stops roaming, except the end of a trip that roaming started itself."""
        if not s.on: return
        if s.keep and str(msg).endswith("finished."): return
        s.stop()

    def set_anchor_here(s):
        e = s.e
        if not e.title: return False
        k = room_key(e.title, e.exits); s.anchor = k; s.anchor_title = e.title; s.titles.setdefault(k, e.title); s.ver += 1; s.status = "anchor moved"
        e.say("Roam anchor is now '%s'." % e.title); return True

    def note_kill(s):
        if s.cur is not None: s.kills[s.cur] = s.kills.get(s.cur, 0) + 1

    # ------------------------------------------------------------ the area
    def distances(s):
        if s.dist_ver == s.ver and s.anchor in s.dist: return s.dist
        d = {s.anchor: 0}; q = [s.anchor]
        while q:
            u = q.pop(0)
            for v in s.adj.get(u, {}).values():
                if v not in d: d[v] = d[u] + 1; q.append(v)
        s.dist = d; s.dist_ver = s.ver; return d

    def avoid_words(s):
        return [w.strip().lower() for w in (s.e.roam_avoid or "").split(",") if w.strip()]

    def _avoided(s, title):
        t = (title or "").lower()
        if any(w in t for w in s.avoid_words()): return True
        e = s.e                                                           # a room that needs equipment the character lacks (a boat for a river ...)
        try:
            if e.needs_active() and e.needs_roam_strict:
                N = e.needs; if_known = N.inventory()[1]
                if if_known and N.missing(N.for_room(title)): return True
        except Exception: pass
        return False

    def info(s):
        d = s.distances() if s.anchor else {}
        best = sorted(s.kills.items(), key=lambda kv: -kv[1])[:3]
        return {"anchor": s.anchor_title, "rooms": len(s.titles), "moves": s.moves, "radius": int(s.e.roam_radius), "status": s.status,
                "far": max(d.values()) if d else 0, "best": [(s.titles.get(k, "?"), n) for k, n in best]}

    # ------------------------------------------------------------ the heartbeat
    def tick(s, t, fight, att, mana):
        e = s.e
        if not s.on: return False
        if e.errands is not None and e.errands.job is not None: s.status = "errand running"; return False
        if e.auto_move and e.queue: s.status = "walking a trip" if s.keep else "a script is walking"; return False
        if s.keep and not (e.auto_move and e.queue): s.keep = False
        if fight or (att and e.auto_attack): s.status = "fighting"; return False
        if e.need_look or e.holding(t) or e.cmdq: return False
        if t - e.last_manual < e.manual_hold: s.status = "you are typing"; return False
        if e.auto_party and e.party is not None:
            try:
                if e.party.active(t) and not e.party.leader: s.status = "in a party (following)"; return False
            except Exception: pass
        quiet = e.last_prompt > e.last_send and t - e.last_text >= e.g_quiet and t - e.last_send >= e.g_step
        if not quiet or not e.title: return False
        if t < s.wait_until: return False
        # a new room has printed
        if e.room_seq != s.seq:
            s.seq = e.room_seq; k = room_key(e.title, e.exits); s.arrived_t = t
            s.titles.setdefault(k, e.title); s.visits[k] = s.visits.get(k, 0) + 1
            if e.monsters: s.mons[k] = s.mons.get(k, 0) + 1
            if s.pending:
                frm, d, _t = s.pending
                if s.adj.setdefault(frm, {}).get(d) != k: s.adj[frm][d] = k; s.ver += 1
                if k != frm and OPP.get(d) and OPP[d] not in s.adj.setdefault(k, {}): s.adj[k][OPP[d]] = frm; s.ver += 1      # the way back is assumed (corrected the first time it is really walked)
                s.moves += 1
            if k != s.cur: s.prev = s.cur
            s.cur = k; s.back_out = None
            if s.pending and s._avoided(e.title):                                   # stepped into a room on the avoid list (its name was unknown until now): back out and never come again
                s.bad[(s.pending[0], s.pending[1])] = 1e18; s.back_out = OPP.get(s.pending[1]); e.say("Roam: '%s' is on the avoid list: backing out." % e.title)
            s.pending = None
        elif s.pending and t - s.pending[2] > FAIL_SECS:
            s.bad[(s.pending[0], s.pending[1])] = t + BAD_SECS; s.pending = None; s.status = "an exit did not work"
        if s.pending: return False
        # rest when low
        hp = e.frac(); mp = e.mana_pct(mana)
        if not s.rec and (hp < e.roam_return_hp or mp < e.roam_mana_below): s.rec = True; s.rest_room_fail = False; e.say("Roam: resting (HP %d%%, mana %d%%)." % (hp, mp))
        if s.rec:
            if hp >= max(e.resume_at, 1) and mp >= e.roam_mana_resume: s.rec = False; e.say("Roam: rested (HP %d%%, mana %d%%): carrying on." % (hp, mp))
            else: return s._rest(t, hp, mp)
        if s.dist_ver != s.ver: s.distances()
        d = s.distances().get(s.cur)
        if d is None or d > int(e.roam_radius):                       # carried outside the area (teleport, flee, a trip): go back to the anchor
            return s._return(t)
        s.outside_since = None
        if e.roam_dwell and t - s.arrived_t < e.roam_dwell: s.status = "waiting a moment"; return False
        return s._step(t, d)

    # ------------------------------------------------------------ resting
    def _rest(s, t, hp, mp):
        e = s.e; room = (e.roam_rest_room or "").strip()
        if room and not s.rest_room_fail and N.norm(e.title) != N.norm(room):
            nodes = set(e.net.find_named(room)) if e.nav() else set()
            if not nodes: e.say("Roam: no room called '%s' on the map: resting where I am instead." % room); s.rest_room_fail = True
            else:
                s.keep = True
                if e.go_to(nodes, room): s.status = "going to %s to rest" % room; return True
                s.keep = False; s.rest_room_fail = True
        s.status = "resting (HP %d%%, mana %d%%)" % (hp, mp)
        if t - s.last_rest >= REST_GAP and e.rest_cmd and not e.resting:
            s.last_rest = t; e.last_rest = t; e.send(e.rest_cmd); return True
        return False

    def _return(s, t):
        e = s.e; s.status = "outside the area: going back"
        if s.outside_since is None: s.outside_since = t
        nodes = set(e.net.find_named(s.anchor_title)) if e.nav() else set()
        if nodes:
            s.keep = True
            if e.go_to(nodes, s.anchor_title, recovered=False): return True
            s.keep = False
        if t - s.outside_since > 20.0:
            s.stop("Roam stopped: I am outside the area and the map has no way back to '%s'." % s.anchor_title); return False
        s.wait_until = t + 5.0; return False

    # ------------------------------------------------------------ choosing the next exit
    def _step(s, t, here_dist):
        e = s.e; op, _cl = N.parse_exits(e.exits)
        radius = int(e.roam_radius); hunt = (e.roam_style or "hunt").lower() == "hunt"
        if s.back_out and s.back_out in op:
            d = s.back_out; s.back_out = None; return s._go(t, d, "backing out")
        scored = []
        for d in op:
            if d not in DIRS: continue
            if s.bad.get((s.cur, d), 0) > t: continue
            tgt = s.adj.get(s.cur, {}).get(d)
            if tgt is not None:
                dd = s.dist.get(tgt)
                if dd is not None and dd > radius: continue
                if s._avoided(s.titles.get(tgt)): continue
                score = float(s.visits.get(tgt, 0))
                if tgt == s.prev: score += 0.9
                if hunt: score -= min(5, s.kills.get(tgt, 0)) * 0.4 + min(3, s.mons.get(tgt, 0)) * 0.25
                if hunt and getattr(e, "intel", None) is not None: score -= min(1.0, e.intel.worth(tgt) / 500.0)            # rooms that paid in earlier sessions
            else:
                if here_dist >= radius: continue                               # a new room would be one step too far
                score = -1.0                                                   # never been there: first choice
            scored.append((score + s.rnd.random() * 0.35, d))
        if not scored:
            back = [(s.dist.get(v, 99), d) for d, v in s.adj.get(s.cur, {}).items() if s.bad.get((s.cur, d), 0) <= t and d in op]
            if back and here_dist > 0: d = min(back)[1]; return s._go(t, d, "heading back")
            if "nowhere" not in s.said: e.say("Roam: no exit I can use here (closed doors, edge of the area, or avoided rooms)."); s.said.add("nowhere")
            s.status = "stuck: no usable exit"; s.wait_until = t + 15.0; return False
        s.said.discard("nowhere")
        return s._go(t, min(scored)[1], "roaming")

    def _go(s, t, d, why):
        e = s.e; s.status = why
        s.pending = (s.cur, d, t)
        e.send(d); return True
