"""apex_mapedit: change what the client has learned, and test scripts against the map.

ROOMS    the rooms learned by walking (Roam, following, your own steps): rename, delete, merge two into one (the duplicate that a changed room description
         made), mark / un-mark 'ambiguous', add / change / delete the exits that lead out of a room. Every change can be undone (20 steps).
ROUTES   the routes you recorded: edit the commands, rename, copy, join several into one, delete, set the room the route starts in (so it can walk there first).
SCRIPTS  the MegaMUD scripts are never changed. step_report() checks every step of one against the merged map (script files + learned rooms): ok, room not on the map,
         no such exit, exit leads somewhere else. 'Copy to my routes' makes an editable route from a script.
Pure logic (no windows) so it can be tested; the Edit page and the map window call it.
"""
import time, copy, json, os, re
import apex_nav as AN

UNDO_MAX = 20
MOVES = set(AN.DIRS) if hasattr(AN, "DIRS") else {"n", "s", "e", "w", "ne", "nw", "se", "sw", "u", "d"}


class MapEdit:
    def __init__(s, eng): s.e = eng; s.undo_stack = []; s.version = 0

    @property
    def lm(s): return s.e.lm

    # ------------------------------------------------------------ plumbing
    def _snap(s):
        lm = s.lm
        s.undo_stack.append({"lm": copy.deepcopy(lm.to_json()), "special": copy.deepcopy(getattr(s.e, "special", {})), "routes": copy.deepcopy(s.e.routes), "starts": copy.deepcopy(getattr(s.e, "route_start", {}))})
        del s.undo_stack[:-UNDO_MAX]

    def _touch(s, rename_node=None):
        lm = s.lm; lm.ver += 1; lm.dirty = True; s.version += 1
        try: s.e.special_ver += 1; s.e.special_dirty = True
        except Exception: pass
        if rename_node is not None:
            try:
                net = s.e.net; n = net.sig_node(rename_node[0]); net.names[n] = rename_node[1]
            except Exception: pass
        try: s.e.save_learned()
        except Exception: pass

    def undo(s):
        if not s.undo_stack: return False
        d = s.undo_stack.pop(); lm = s.lm; new = AN.LearnedMap.from_json(d["lm"])
        lm.titles, lm.edges, lm.bad, lm.teleports, lm.node_titles, lm.banned, lm.seen = new.titles, new.edges, new.bad, new.teleports, new.node_titles, new.banned, new.seen
        s.e.special = d["special"]; s.e.routes.clear(); s.e.routes.update(d["routes"])
        try: s.e.route_start.clear(); s.e.route_start.update(d["starts"])
        except Exception: pass
        try: s.e.net._lver = None
        except Exception: pass
        s._touch(); s.e.save(); return True

    # ------------------------------------------------------------ rooms
    def exits_text(s, sig): return sig.split("|", 1)[1] if "|" in sig else ""

    def rooms(s, query=""):
        """-> [(sig, title, exits, out_count, in_count, ambiguous)] sorted by title."""
        lm = s.lm; q = (query or "").strip().lower(); incoming = {}
        for a, ex in lm.edges.items():
            for m, b in ex.items(): incoming[b] = incoming.get(b, 0) + 1
        sigs = set(lm.titles) | set(lm.edges) | set(incoming)
        out = []
        for sg in sigs:
            title = lm.titles.get(sg, sg.split("|")[0])
            if q and q not in title.lower() and q not in sg.lower(): continue
            out.append((sg, title, s.exits_text(sg), len(lm.edges.get(sg, {})), incoming.get(sg, 0), sg in lm.bad))
        out.sort(key=lambda r: (r[1].lower(), r[2])); return out

    def orphans(s, days=14):
        """Learned rooms nothing leads to or from, that no special move or teleport mentions, and that have not been seen for `days` days (rooms with no
        date, from older versions, count as old). They only slow lookups down. -> [sig]"""
        lm = s.lm; refs = set()
        for a, ex in lm.edges.items():
            if ex: refs.add(a); refs.update(ex.values())
        for a, d in (getattr(s.e, "special", None) or {}).items():
            refs.add(a); refs.update(d.values())
        def flat(x):
            if isinstance(x, dict): [flat(k) or flat(v) for k, v in x.items()]
            elif isinstance(x, (list, tuple, set)): [flat(v) for v in x]
            else: refs.add(str(x))
        flat(lm.teleports)
        today = int(time.time() // 86400); out = []
        for sg in set(lm.titles) | set(lm.edges):
            if sg in refs or sg in lm.bad: continue
            seen = lm.seen.get(sg)
            if seen is not None and today - seen < days: continue
            out.append(sg)
        return sorted(out)

    def prune_orphans(s, days=14):
        """Remove the orphans. Undoable. -> how many."""
        o = s.orphans(days)
        if not o: return 0
        s._snap()
        for sg in o:
            s.lm.titles.pop(sg, None); s.lm.edges.pop(sg, None); s.lm.seen.pop(sg, None)
        s._touch(); return len(o)

    def title_of(s, sig): return s.lm.titles.get(sig, sig.split("|")[0])

    def duplicates(s):
        """Rooms with the same name (different exit lists): the usual candidates for a merge. -> [[sig, sig, ...], ...]"""
        g = {}
        for sg in set(s.lm.titles) | set(s.lm.edges):
            g.setdefault(sg.split("|")[0], []).append(sg)
        return [sorted(v) for v in g.values() if len(v) > 1]

    def rename(s, sig, title):
        title = (title or "").strip()
        if not title or sig not in s.lm.titles and sig not in s.lm.edges: return False
        s._snap(); s.lm.titles[sig] = title; s._touch(rename_node=(sig, title)); return True

    def delete_room(s, sig):
        lm = s.lm
        if sig not in lm.titles and sig not in lm.edges: return 0
        s._snap(); n = len(lm.edges.get(sig, {})); lm.titles.pop(sig, None); lm.edges.pop(sig, None); lm.bad.discard(sig)
        for a in list(lm.edges):
            for m in [m for m, b in lm.edges[a].items() if b == sig]: del lm.edges[a][m]; n += 1
        for sp in (getattr(s.e, "special", {}),):
            sp.pop(sig, None)
            for a in list(sp):
                for c in [c for c, b in sp[a].items() if b == sig]: del sp[a][c]
        s._touch(); return n

    def merge(s, drop, keep):
        """Make room `drop` the same room as `keep`. -> (moved links, conflicts) or None."""
        lm = s.lm
        if drop == keep or (drop not in lm.titles and drop not in lm.edges) or (keep not in lm.titles and keep not in lm.edges): return None
        s._snap(); moved = 0; conflicts = []
        for m, b in list(lm.edges.get(drop, {}).items()):
            b = keep if b == drop else b
            if b == keep: continue
            cur = lm.edges[keep].get(m)
            if cur is None: lm.edges[keep][m] = b; moved += 1
            elif cur != b: conflicts.append((m, s.title_of(cur), s.title_of(b)))
        lm.edges.pop(drop, None)
        for a in list(lm.edges):
            for m, b in list(lm.edges[a].items()):
                if b == drop:
                    if a == keep: del lm.edges[a][m]
                    else: lm.edges[a][m] = keep; moved += 1
        lm.titles.pop(drop, None); lm.bad.discard(drop)
        sp = getattr(s.e, "special", {})
        if drop in sp:
            for c, b in sp.pop(drop).items(): sp.setdefault(keep, {}).setdefault(c, b)
        for a in list(sp):
            for c, b in list(sp[a].items()):
                if b == drop: sp[a][c] = keep
        for k, v in list(lm.teleports.items()):
            if v == drop: lm.teleports[k] = keep
        lm.banned = [[("%s" % keep if x[0] == drop else x[0]), x[1]] for x in lm.banned]
        s._touch(); return moved, conflicts

    def toggle_bad(s, sig):
        s._snap(); lm = s.lm
        if sig in lm.bad: lm.bad.discard(sig)
        else: lm.bad.add(sig)
        s._touch(); return sig in lm.bad

    def edges_of(s, sig):
        """-> (out [(move, dest sig, dest title)], in [(src sig, src title, move)])."""
        lm = s.lm
        out = sorted((m, b, s.title_of(b)) for m, b in lm.edges.get(sig, {}).items())
        inc = sorted((a, s.title_of(a), m) for a, ex in lm.edges.items() for m, b in ex.items() if b == sig)
        return out, inc

    def set_edge(s, sig, move, dest, back=True):
        move = (move or "").strip().lower()
        if move not in MOVES or dest not in s.lm.titles and dest not in s.lm.edges or sig not in s.lm.titles and sig not in s.lm.edges: return False
        s._snap(); s.lm.edges[sig][move] = dest
        if back and move in AN.OPP and AN.OPP[move] not in s.lm.edges[dest]: s.lm.edges[dest][AN.OPP[move]] = sig
        s._touch(); return True

    def del_edge(s, sig, move):
        if move not in s.lm.edges.get(sig, {}): return False
        s._snap(); del s.lm.edges[sig][move]; s._touch(); return True

    # ------------------------------------------------------------ routes
    def routes(s): return sorted(s.e.routes)
    def route_text(s, name): return "\n".join(s.e.routes.get(name, []))
    def route_start(s, name):
        st = getattr(s.e, "route_start", {}).get(name)
        return (st or {}).get("title", "")

    def set_route(s, name, text):
        name = (name or "").strip()
        cmds = [c.strip() for c in re.split(r"[\n;]", text or "") if c.strip()]
        if not name or not cmds: return False
        s._snap(); s.e.routes[name] = cmds; s.e.save(); s.version += 1; return True

    def rename_route(s, old, new):
        new = (new or "").strip()
        if old not in s.e.routes or not new or new in s.e.routes: return False
        s._snap(); s.e.routes[new] = s.e.routes.pop(old)
        rs = getattr(s.e, "route_start", {})
        if old in rs: rs[new] = rs.pop(old)
        s.e.save(); s.version += 1; return True

    def copy_route(s, old, new):
        if old not in s.e.routes or not new or new in s.e.routes: return False
        s._snap(); s.e.routes[new] = list(s.e.routes[old]); rs = getattr(s.e, "route_start", {})
        if old in rs: rs[new] = dict(rs[old])
        s.e.save(); s.version += 1; return True

    def merge_routes(s, names, new):
        names = [n for n in names if n in s.e.routes]
        if len(names) < 2 or not new or new in s.e.routes: return False
        s._snap(); cmds = []
        for n in names: cmds += s.e.routes[n]
        s.e.routes[new] = cmds; rs = getattr(s.e, "route_start", {})
        if names[0] in rs: rs[new] = dict(rs[names[0]])
        s.e.save(); s.version += 1; return True

    def delete_route(s, name):
        if name not in s.e.routes: return False
        s._snap(); s.e.routes.pop(name); getattr(s.e, "route_start", {}).pop(name, None); s.e.save(); s.version += 1; return True

    def set_route_start_here(s, name):
        e = s.e
        if name not in e.routes or not e.nav(): return False
        n = e._here_node()
        if n is None: return False
        s._snap(); e.route_start[name] = {"node": AN.node_key(n), "title": e.title or e.net.name(n)}; e.save(); s.version += 1; return True

    def script_to_route(s, pf, name=""):
        name = (name or pf.label).strip()
        if not name or name in s.e.routes: return False
        s._snap(); s.e.routes[name] = [a for (_r, _f, a) in pf.steps if a and a.strip()]
        try:
            n = s.e.net.canon(pf.steps[0][0], pf.region)
            if s.e.net.known(n): s.e.route_start[name] = {"node": AN.node_key(n), "title": s.e._room_title_of(pf.steps[0][0])}
        except Exception: pass
        s.e.save(); s.version += 1; return True

    # ------------------------------------------------------------ script check, step by step
    def step_report(s, pf):
        """-> [{'i', 'rid', 'room', 'action', 'status', 'msg', 'node'}]  status: ok | info | warn | error"""
        e = s.e; net = e.net; rows = []; steps = pf.steps
        for i, (rid, _f, act) in enumerate(steps):
            act = (act or "").strip(); room = e._room_title_of(rid) or str(rid)
            row = {"i": i + 1, "rid": rid, "room": room, "action": act, "status": "ok", "msg": "", "node": None}
            rows.append(row)
            try:
                u = net.canon(rid, pf.region); row["node"] = u
            except Exception: u = None
            m = AN.STEP_RE.match(act) if hasattr(AN, "STEP_RE") else None
            mv = ((m.group(1) if m else act).lower()) if act else ""
            mv = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d"}.get(mv, mv)
            if u is None or not net.known(u):
                row["status"] = "warn"; row["msg"] = "this room is not on the map"; continue
            if mv not in MOVES: row["status"] = "info"; row["msg"] = "action step" if act else "no action"; continue
            nxt = steps[(i + 1) % len(steps)][0] if (i + 1 < len(steps) or pf.is_loop) else pf.end
            if not nxt: continue
            v = net.canon(nxt, pf.region)
            ends = {w for (w, _c, cmds, lab) in net.out(u) if lab == mv or (cmds and cmds[-1] == mv)}
            if not ends: row["status"] = "error"; row["msg"] = "no '%s' exit known from here" % mv
            elif v not in ends and u != v:
                row["status"] = "error"; row["msg"] = "'%s' leads to %s on the map, the script says %s" % (mv, ", ".join(sorted({net.name(x) for x in ends})[:2]), e._room_title_of(nxt) or nxt)
        return rows

    def summary(s, pf, rows=None):
        rows = rows if rows is not None else s.step_report(pf)
        c = {"ok": 0, "info": 0, "warn": 0, "error": 0}
        for r in rows: c[r["status"]] += 1
        return c
