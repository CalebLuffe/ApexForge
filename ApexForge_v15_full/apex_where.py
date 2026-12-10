"""apex_where: 'where do you want to go?' as data (no tkinter).
Destinations = quick places (bank, shop, waypoints), hunting areas (a region's loops), named places on the maps, and your own loops.
Everything is routed over the merged network by the engine, from wherever the character stands."""
import re
import apex_nav as AN

HEXNAME = re.compile(r"^[0-9A-Fa-f]{8}(?:@.*)?$")
SKIP_REGIONS = (None, "", "Trainers")


def _region_of(eng, node):
    """Region a network node belongs to (from the room catalogue), or None."""
    try:
        if node is None or node[0] != "R": return None
        rid = str(node[1])
        if "@" in rid: return rid.split("@", 1)[1]
        r = eng.lib.rooms.get(rid)
        return r.region if r else None
    except Exception: return None


class Where:
    def __init__(s, eng): s.eng = eng; s._areas = None; s._places = None

    # ---- catalogue
    def areas(s):
        """{region: [PathFile loops]} for every hunting loop."""
        if s._areas is None:
            d = {}
            for pf in s.eng.lib.paths.values():
                if pf.start is not None and pf.is_loop and pf.region not in SKIP_REGIONS: d.setdefault(pf.region, []).append(pf)
            for v in d.values(): v.sort(key=lambda p: p.label.lower())
            s._areas = d
        return s._areas
    def places(s):
        """[(display name, [nodes])] for rooms with a catalogue name (shops, temples, guilds, banks, gates...)."""
        if s._places is None:
            net = s.eng.net; by = {}
            for n, nm in net.names.items():
                if not nm or HEXNAME.match(nm): continue
                nm = AN.AP.clean_name(nm) if hasattr(AN, "AP") else nm
                if len(nm) < 3: continue
                by.setdefault(nm, []).append(n)
            s._places = sorted(by.items(), key=lambda kv: kv[0].lower())
        return s._places
    def quick(s):
        e = s.eng; out = []
        if e.bank_name: out.append(("Bank", e.bank_name))
        if e.sell_shop: out.append(("Shop", e.sell_shop))
        for k in sorted(e.waypoints): out.append(("Waypoint: " + k, k))
        return out
    def mine(s): return sorted(s.eng.routes)

    def search(s, q):
        """[(kind, label, sub, key)] matching the text, best groups first."""
        q = (q or "").strip().lower(); out = []
        for lab, key in s.quick():
            if q in lab.lower() or q in key.lower(): out.append(("quick", lab, key, key))
        for reg, loops in sorted(s.areas().items(), key=lambda kv: kv[0].lower()):
            if q in reg.lower() or any(q in p.label.lower() for p in loops): out.append(("area", reg, "%d loop%s" % (len(loops), "" if len(loops) == 1 else "s"), reg))
        if q:
            n = 0
            for reg, loops in sorted(s.areas().items(), key=lambda kv: kv[0].lower()):
                for p in loops:
                    st = s.loop_info(p)["start"]
                    if q in p.label.lower() or q in st.lower():
                        out.append(("loop", "%s  (%s)" % (st or p.label, reg), "%s, %d steps" % (p.label, len(p.steps)), p.fname)); n += 1
                    if n >= 40: break
                if n >= 40: break
        for nm in s.mine():
            if q in nm.lower(): out.append(("mine", nm, "my loop", nm))
        if q:
            n = 0
            for nm, nodes in s.places():
                if q in nm.lower(): out.append(("place", nm, "%d room%s" % (len(nodes), "" if len(nodes) == 1 else "s"), nm)); n += 1
                if n >= 60: break
        return out

    # ---- a loop's facts
    def loop_info(s, pf):
        e = s.eng; start = ""
        if pf.start_hdr and len(pf.start_hdr) > 2: start = AN.AP.clean_name(pf.start_hdr[2])
        miss = []
        try:
            if e.needs is not None and e.needs_active(): miss = [m["label"] for m in e.needs.missing(e.needs.for_path(pf), "block")]
        except Exception: miss = []
        return {"pf": pf, "label": pf.label, "start": start, "steps": len(pf.steps), "missing": miss}
    def loops_in(s, region): return [s.loop_info(p) for p in s.areas().get(region, [])]
    def here_region(s):
        try:
            n = s.eng._here_node()
            if n is None and s.eng.loc and s.eng.loc.cands: n = next(iter(s.eng.loc.cands))
            return _region_of(s.eng, n)
        except Exception: return None
    def loops_here(s):
        r = s.here_region(); return (r, s.loops_in(r)) if r in s.areas() else (r, [])

    # ---- actions
    def go_place(s, name):
        e = s.eng
        label, nodes = e.find_places(name)
        if not nodes: nodes = set(e.net.find_named(name)); label = name
        return e.go_to(nodes, label)
    def run_loop(s, pf, repeat=True):
        return s.eng.start(pf, loop=repeat)                  # from anywhere: engine routes to the start first
    def go_start(s, pf):
        e = s.eng; return e.go_to({e.net.canon(pf.start, pf.region)}, s.loop_info(pf)["start"] or "the start")

    # ---- my own loops from map clicks
    def build_loop(s, nodes, name, close=True):
        """Join the clicked rooms in order (and back to the first when `close`) with the cheapest known routes. -> (ok, message)"""
        e = s.eng; nodes = [n for i, n in enumerate(nodes) if i == 0 or n != nodes[i - 1]]
        if len(nodes) < 2: return False, "Click at least two rooms."
        seq = nodes + ([nodes[0]] if close and nodes[-1] != nodes[0] else [])
        cmds = []; snap = e.net.snapshot()
        for a, b in zip(seq, seq[1:]):
            r = snap.route(a, {b})
            if r is None: return False, "No known way from '%s' to '%s'." % (e.net.name(a), e.net.name(b))
            cmds += list(r[0])
        if not cmds: return False, "Those rooms are the same place."
        name = (name or "").strip() or "my loop %d" % (len(e.routes) + 1)
        e.routes[name] = cmds; e.route_start[name] = {"node": AN.node_key(nodes[0]), "title": e.net.name(nodes[0])}; e.save()
        return True, "Saved '%s': %d commands through %d rooms%s." % (name, len(cmds), len(nodes), ", back to the start" if close else "")
    def run_mine(s, name, repeat=True): return s.eng.run_route(name, loop=repeat)
    def mine_nodes(s, name):
        """The rooms a saved loop passes (for drawing it on the map), by following its commands from its start room."""
        e = s.eng; st = e.route_start.get(name) or {}; n = AN.key_node(st.get("node", "")); seq = [n] if n is not None else []
        for c in e.routes.get(name, []):
            nxt = None
            for (v, _c, cmds, lab) in e.net.out(seq[-1]) if seq else ():
                if cmds and list(cmds)[-1] == c and len(cmds) == 1: nxt = v; break
            if nxt is None: break
            seq.append(nxt)
        return seq
