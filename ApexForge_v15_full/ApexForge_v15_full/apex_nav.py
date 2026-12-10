"""apex_nav: the 'find my way' layer for ApexForge. Pure Python (no tkinter, no sockets, no network).

  Net          one merged room network built from every pack's Rooms.md + .mp files. Packs number the same room
               differently, but the trailing '-map room' numbers in the room names are the game's own, so rooms
               are merged on those. Doors / keys / 'go crack' style steps stay part of the route.
  Locator      'where am I?': matches the room title (and visible exits, and the move you just made) against the
               network and keeps the set of rooms that still fit.
  LearnedMap   rooms you actually walk are recorded (title + exits + which exit led where) so the map grows.
Everything here is conservative: an exit seen only in one direction is assumed to work both ways only at a
higher route cost, and learned rooms whose exits contradict themselves are dropped from routing."""
import re, json, heapq, collections, threading, concurrent.futures, time
import apex_paths as AP
try: import apex_needs as _NEEDS
except Exception: _NEEDS = None
try: import apex_deobf as _DEOBF
except Exception: _DEOBF = None

OPP = AP.OPP
DIRS = set(OPP)
DIRFULL = {"north": "n", "south": "s", "east": "e", "west": "w", "up": "u", "down": "d",
           "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw"}
MAPNUM = re.compile(r"-(\d+)\s+(\d+)$")
STEP_RE = re.compile(r"^(\w+)\[(.*)\]$")
# in-room actions that belong to the move that follows them (open a door, pick a lock, say a password ...)
PRE_VERBS = ("open", "unlock", "bash", "pick", "use", "push", "pull", "search", "sea", "knock", "say", "turn", "lift", "move", "lock", "give")


def norm(x):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"-?\d+\s+\d+$", "", x or "").lower())

def to_dir(w):
    if _DEOBF is not None and w and not w.islower(): w = _DEOBF.fix_word(w.strip())      # a scrambled word ('nUorth') before it is lower-cased
    w = (w or "").strip().lower()
    return DIRFULL.get(w, w if w in DIRS else None)

def parse_exits(text):
    """'north, east, closed gate west' -> (open_dirs, closed_dirs)"""
    op, cl = set(), set()
    for part in (text or "").replace(".", "").split(","):
        w = part.strip().split()
        if not w: continue
        w = [x.lower() if x.lower() in ("closed", "locked") else x for x in w]
        d = to_dir(w[-1])
        if not d: continue
        (cl if "closed" in w[:-1] else op).add(d)
    return op, cl

def sig_of(title, exits_text):
    op, cl = parse_exits(exits_text)
    return norm(title) + "|" + ",".join(sorted(op | cl))

def edge_cmds(action):
    """One .mp action -> the game commands that perform it (last one is the move), or None if it is not a move."""
    a = (action or "").strip()
    if not a: return None
    m = STEP_RE.match(a)
    if m:
        d, cmd = m.group(1).lower(), m.group(2).strip()
        return ([cmd] if cmd else []) + [d]
    if a.startswith("@party"):
        rest = a[6:].strip()
        return [rest] if rest else None
    if a.startswith("@"): return None
    return [a.lower() if a.lower() in DIRS else a]


def node_key(c):
    return "|".join(str(x) for x in c)

def key_node(k):
    p = k.split("|", 2)
    if p[0] == "M" and len(p) == 3:
        a, b = p[1], p[2].split("|")[0]
        try: return ("M", int(a), int(b))
        except ValueError: return None
    if p[0] == "R": return ("R", k.split("|", 1)[1])
    if p[0] == "L": return ("L", k.split("|", 1)[1])
    return None


JUNK_RE = re.compile(r"^(?:hp\d+ma\d+|loadingexternal|\[hp=)", re.I)
def is_junk_title(t):
    """prompt text or a menu line that was once mistaken for a room name"""
    t = (t or "").strip()
    if t[:1].islower(): return True                       # a room name starts with a capital; 'train stats' is a command echoed back
    if t.startswith(("You ", "Your ")) or t.endswith(("!", "?")) or (t.endswith(".") and not re.search(r"\b(St|Ave|Rd|Dr|Mt|Ft|Blvd|Ln)\.$", t)): return True          # a sentence is a game message ('You hear movement to the north.'), never a room name
    return bool(JUNK_RE.match(norm(t) if not t.startswith("[") else t.lower()) or t.startswith("[HP=") or t.lower().startswith("loading external"))

# MegaMUD's room id is 8 hex digits: the first 3 = a hash of the room's TITLE as the game shows it (sum of ascii x position, low 12 bits),
# the last 5 = the exits, two bits per direction (1 = open, 2 = door).  So a room can be recognised from the game text alone, named or not.
ID_BITS = {"n": 0, "s": 2, "e": 4, "w": 6, "ne": 8, "nw": 10, "se": 12, "sw": 14, "u": 16, "d": 18}


def title_hash(title):
    return sum(ord(c) * (i + 1) for i, c in enumerate(title.strip())) & 0xFFF


def room_ids(title, exits_text):
    """Possible MegaMUD ids for a room display (closed doors may be coded 2 or 1)."""
    op, cl = parse_exits(exits_text)
    base = 0
    for d in op:
        if d in ID_BITS: base |= 1 << ID_BITS[d]
    out = set()
    for dv in (2, 1, 3):
        m = base
        for d in cl:
            if d in ID_BITS: m |= dv << ID_BITS[d]
        out.add("%03X%05X" % (title_hash(title), m))
    return out


LM_VERSION = 3          # bump when learning rules change: older learned maps may hold wrong rooms and are dropped on load (teleport landings are kept)


class LearnedMap:
    """Rooms seen while you walked. Node = normalised title + sorted exits; edge = (node, exit) -> node."""
    def __init__(s):
        s.titles = {}; s.edges = collections.defaultdict(dict); s.bad = set(); s.teleports = {}; s.banned = []   # banned: [node key, command] steps the game refused
        s.node_titles = {}                                # node key -> [display title, normalised title]  (names learned for unnamed rooms)
        s.doors = {}; s.ver = 0; s.dirty = False; s.seen = {}; s.adds = []              # adds: every new edge in order, so the network can fold in just those (see Net.sync)
    def observe(s, a, move, b, title_b):
        if is_junk_title(title_b): return
        s.titles.setdefault(b, title_b); s.seen[b] = int(time.time() // 86400)       # the day each room was last seen (so rooms never met again can be tidied away)
        if not a or move not in DIRS: return
        cur = s.edges[a].get(move)
        if cur is None: s.edges[a][move] = b; s.ver += 1; s.dirty = True; s.adds.append((a, move, b))
        elif cur != b:                                    # same node, same exit, two different places: ambiguous room, stop trusting it
            if a not in s.bad: s.bad.add(a); s.ver += 1; s.dirty = True
    def note_door(s, title, d, how):
        """A door that stopped a walk here, and what finally got us through it ('open' / 'pick' / 'bash'). Kept so the next visit starts with what worked."""
        k = "%s|%s" % (norm(title), d); r = s.doors.setdefault(k, {"how": how, "n": 0}); r["how"] = how; r["n"] += 1; s.ver += 1; s.dirty = True
    def door_how(s, title, d):
        r = s.doors.get("%s|%s" % (norm(title), d)); return r["how"] if r else ""
    def to_json(s):
        return {"doors": s.doors, "titles": s.titles, "edges": s.edges, "bad": sorted(s.bad), "teleports": s.teleports, "node_titles": s.node_titles, "banned": s.banned, "seen": s.seen, "v": LM_VERSION}
    @staticmethod
    def from_json(d):
        lm = LearnedMap()
        if d.get("v") != LM_VERSION:
            lm.teleports = dict(d.get("teleports", {})); lm.dirty = True; return lm
        try:
            lm.seen = {k: int(v) for k, v in (d.get("seen") or {}).items() if isinstance(v, (int, float))}; lm.titles = dict(d.get("titles", {})); lm.bad = set(d.get("bad", [])); lm.teleports = dict(d.get("teleports", {}))
            lm.node_titles = {k: list(v) for k, v in d.get("node_titles", {}).items()}
            lm.doors = {k: dict(v) for k, v in (d.get("doors") or {}).items() if isinstance(v, dict) and v.get("how") in ("open", "pick", "bash")}
            lm.banned = [list(x) for x in d.get("banned", []) if isinstance(x, (list, tuple)) and len(x) == 2]
            for a, ex in d.get("edges", {}).items(): lm.edges[a] = dict(ex)
            junk = {k for k in list(lm.titles) if is_junk_title(lm.titles[k]) or JUNK_RE.match(k.split("|")[0])}        # clean out rooms learned from prompt text / menus
            junk |= {k for k, v in lm.node_titles.items() if is_junk_title(v[0])}
            for k in junk: lm.titles.pop(k, None); lm.edges.pop(k, None); lm.node_titles.pop(k, None)
            lm.bad -= junk
            for a in list(lm.edges): lm.edges[a] = {m: b for m, b in lm.edges[a].items() if b not in junk}
        except Exception: pass
        return lm


_REV_LOCK = threading.Lock(); _POOL = []

def _pool():
    if not _POOL: _POOL.append(concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="apexroute"))
    return _POOL[0]

def _plan_work(snap, src, cands, dsts):
    r = snap.route(src, dsts) if src is not None else None
    many = snap.route_many(cands, dsts) if (r is None and cands) else {}
    return r, many


class Snap:
    """A frozen view of the network for route searches: the static map (never changes), a copy of the learned links, and copies of the 'refused' lists.
    Nothing here touches live state, so a search can run on the worker thread."""
    def __init__(s, net, gate=None):
        s.gate_key = gate["key"] if gate else None; s._memo = {}; s.step_rx = list(gate["steps"]) if gate else []; s.item_pairs = set(); s.item_block = set()
        if gate and net.edge_items:                                  # edges that need an item the character does not carry
            for key, toks in net.edge_items.items():
                if any(gate["tok_unmet"](tk) for tk in toks): s.item_block.add(key); s.item_pairs.add((key[0], key[1]))
        s.edges = net.edges; s.rev_s = net._st.get("rev"); s._rev_fn = net.static_rev; s.l = {k: tuple(v) for k, v in net.ledges.items()}; s.rev_l = None
        s.banned = frozenset(net.banned); s.banned_nodes = frozenset(set(net.banned_nodes) | set(getattr(net, 'danger_nodes', ()))); s.banned_titles = frozenset(net.banned_titles | (gate["titles"] if gate else set()))
        s.gated = bool(s.item_pairs or s.step_rx)
        s.names = net.names; s.paths_first = net.paths_first
    def out(s, u): return tuple(s.edges.get(u, ())) + s.l.get(u, ())
    def inn_l(s):
        if s.rev_l is None:
            rl = collections.defaultdict(list)
            for u, lst in s.l.items():
                for e in lst: rl[e[0]].append((u,) + tuple(e[1:]))
            s.rev_l = dict(rl)
        return s.rev_l
    def inn(s, x):
        if s.rev_l is None:
            rl = collections.defaultdict(list)
            for u, lst in s.l.items():
                for e in lst: rl[e[0]].append((u,) + tuple(e[1:]))
            s.rev_l = dict(rl)
        a = s.rev().get(x); b = s.rev_l.get(x)
        return (a or ()) if not b else (tuple(a or ()) + tuple(b))
    def tname(s, node):
        n = s.names.get(node)
        if not n and node and node[0] == "L": n = str(node[1]).split("|")[0]
        return norm(n or "")
    def blocked(s, u, v, cmds):
        if (u, cmds[0]) in s.banned or v in s.banned_nodes or (bool(s.banned_titles) and (s.tname(u), cmds[0]) in s.banned_titles): return True
        if s.gated:
            if s.item_pairs and (u, v) in s.item_pairs and (u, v, tuple(cmds)) in s.item_block: return True
            if s.step_rx:
                m = s._memo.get(id(cmds))
                if m is None: m = s._memo[id(cmds)] = any(rx.search(c) for rx in s.step_rx for c in cmds)
                if m: return True
        return False
    def rev(s):
        """The reverse network. Waits for it if it is still being built, so only call this off the window's thread."""
        if s.rev_s is None: s.rev_s = s._rev_fn()
        return s.rev_s
    def route(s, src, dsts):
        dsts = set(dsts)
        if src in dsts: return [], 0.0, src
        search = s._bidir if s.rev_s is not None else s._fwd          # until the reverse index exists (a moment after start-up) the plain search does the job
        if s.paths_first:
            r = search(src, dsts, True)
            if r is not None: return r
        return search(src, dsts, False)
    def _fwd(s, src, dsts, only_paths):
        dist = {src: 0.0}; prev = {}; h = [(0.0, 0, src)]; n = 0; edges = s.edges; lout = s.l; plain = not (s.banned or s.banned_nodes or s.banned_titles or s.gated); blocked = s.blocked
        while h:
            d, _n, u = heapq.heappop(h)
            if d > dist.get(u, 1e18): continue
            if u in dsts:
                cmds = []; v = u
                while v in prev: p_, c = prev[v]; cmds = list(c) + cmds; v = p_
                return cmds, d, u
            for lst in (edges.get(u, ()), lout.get(u, ())):
                for (v, c, cmds, label) in lst:
                    if only_paths and label != "path": continue
                    if not plain and blocked(u, v, cmds): continue
                    nd = d + c
                    if nd < dist.get(v, 1e18): dist[v] = nd; prev[v] = (u, cmds); n += 1; heapq.heappush(h, (nd, n, v))
        return None
    def _bidir(s, src, dsts, only_paths):
        """Search from the start and from the goals at once and stop where they meet. A goal nothing leads to is found out at once (the backward side
        runs dry) instead of after exploring the whole map from the start."""
        INF = 1e18; df = {src: 0.0}; db = {d: 0.0 for d in dsts}; pf = {}; pb = {}
        hf = [(0.0, 0, src)]; hb = [(0.0, i, d) for i, d in enumerate(dsts)]; heapq.heapify(hb); n = len(hb) + 1; mu = INF; meet = None
        edges = s.edges; lout = s.l; rs = s.rev_s; ll = s.inn_l()
        plain = not (s.banned or s.banned_nodes or s.banned_titles or s.gated); pop = heapq.heappop; push = heapq.heappush; blocked = s.blocked
        while hf and hb:
            if hf[0][0] + hb[0][0] >= mu: break
            if len(hf) <= len(hb):
                d, _n, u = pop(hf)
                if d > df.get(u, INF): continue
                for lst in (edges.get(u, ()), lout.get(u, ())):
                    for (v, c, cmds, label) in lst:
                        if only_paths and label != "path": continue
                        if not plain and blocked(u, v, cmds): continue
                        nd = d + c
                        if nd < df.get(v, INF):
                            df[v] = nd; pf[v] = (u, cmds); n += 1; push(hf, (nd, n, v))
                            if v in db and nd + db[v] < mu: mu = nd + db[v]; meet = v
            else:
                d, _n, x = pop(hb)
                if d > db.get(x, INF): continue
                for lst in (rs.get(x, ()), ll.get(x, ())):
                    for (u, c, cmds, label) in lst:
                        if only_paths and label != "path": continue
                        if not plain and blocked(u, x, cmds): continue
                        nd = d + c
                        if nd < db.get(u, INF):
                            db[u] = nd; pb[u] = (x, cmds); n += 1; push(hb, (nd, n, u))
                            if u in df and df[u] + nd < mu: mu = df[u] + nd; meet = u
        if meet is None: return None
        seq = []; v = meet
        while v != src: u, c = pf[v]; seq = list(c) + seq; v = u
        v = meet
        while v in pb: x, c = pb[v]; seq += list(c); v = x
        return seq, mu, v
    def route_many(s, srcs, dsts):
        dsts = set(dsts); srcs = set(srcs); res = {}
        for x in srcs & dsts: res[x] = ([], 0.0, x)
        for only_paths in ((True, False) if s.paths_first else (False,)):
            todo = srcs - set(res)
            if not todo: break
            dist = {}; nxt = {}; h = []; n = 0
            for d_ in dsts: dist[d_] = 0.0; h.append((0.0, n, d_)); n += 1
            heapq.heapify(h)
            while h and todo:
                d, _n, x = heapq.heappop(h)
                if d > dist.get(x, 1e18): continue
                if x in todo:
                    cmds = []; v = x
                    while v in nxt: v2, c = nxt[v]; cmds += c; v = v2
                    res[x] = (cmds, d, v); todo.discard(x)
                for (u, c, cmds, label) in s.inn(x):
                    if only_paths and label != "path": continue
                    if s.blocked(u, x, cmds): continue
                    nd = d + c
                    if nd < dist.get(u, 1e18): dist[u] = nd; nxt[u] = (x, cmds); n += 1; heapq.heappush(h, (nd, n, u))
        return res


class Net:
    """The merged network. Nodes are ('M', map, room) for rooms with game numbers, else ('R', packroomid), else ('L', learned-sig)."""
    def __init__(s, lib, lm=None):
        s.lib, s.lm = lib, lm
        s.multi = {}; s.rid2c = {}; s.names = {}; s.by_name = collections.defaultdict(set)
        s.last_nodes = []; s.banned = set(); s.banned_nodes = set(); s.banned_titles = set()
        s.atlas = None; s.atlas_loc = None; s.bridge = {}; s.rbridge = {}
        for k, c in (getattr(lm, 'banned', None) or []):
            n = key_node(k)
            if n: s.banned.add((n, c))
        s.edges = collections.defaultdict(list)           # from the .mp files
        s.ledges = collections.defaultdict(list)          # from your own walking
        s.title_nodes = collections.defaultdict(set)      # normalised title -> nodes whose title was learned by walking
        s._lver = None; s._cache = {}; s._idx = None; s._adds = None; s._aidx = 0; s._snap = None; s.gate_fn = None; s.edge_items = {}
        st = getattr(lib, "_net_static", None)
        if st is not None:                                # built before (another tab, or the disk cache): share it, it is never changed
            s.multi, s.rid2c, s.by_name, s.edges = st["multi"], st["rid2c"], st["by_name"], st["edges"]; s.names = dict(st["names"]); s._st = st; s.edge_items = st.get("edge_items", {})
        else:
            s._build(); s.edges = dict(s.edges)           # a plain dict from here on: reading a missing room can no longer add it
            s._st = {"multi": s.multi, "rid2c": s.rid2c, "by_name": s.by_name, "edges": s.edges, "names": dict(s.names), "rev": None, "edge_items": getattr(s, "edge_items", {})}
            try: lib._net_static = s._st
            except Exception: pass
            try: AP.save_cache(lib)
            except Exception: pass
        s.sync()
        if s._st.get("rev") is None: threading.Thread(target=s.static_rev, name="apexrev", daemon=True).start()       # built off the window's thread; routes use the plain search until it is ready
    # Room ids are NOT unique across the world (the same id is used by same-looking rooms in Silvermere and Shadowmere...).
    # A rid used in the middle of paths of several regions gets one node PER region ("ID@Region"); otherwise one node.
    COLLECT = (None, "", "Trainers")                      # regions that are just collections of walks through other places
    def _resolve(s, rid, region):
        if rid not in s.multi: return ("R", rid)
        regs = s.multi[rid]
        if region in regs: return ("R", "%s@%s" % (rid, region))
        return ("R", "%s@%s" % (rid, sorted(regs)[0]))        # endpoint-only use from another region: first (stable) variant
    def canon(s, rid, region=None):
        return s._resolve(rid, region)
    def canon_all(s, rid):
        return {("R", "%s@%s" % (rid, g)) for g in s.multi[rid]} if rid in s.multi else {("R", rid)}
    def _build(s):
        lib = s.lib
        allp = getattr(lib, 'all_paths', None) or list(lib.paths.values())
        inter = collections.defaultdict(set)                     # rid -> regions where it is an interior step of a path
        for pf in allp:
            if pf.region in s.COLLECT: continue
            for (rid, _f, _a) in pf.steps[1:]:
                if rid != pf.end and rid != pf.start: inter[rid].add(pf.region)       # endpoints may belong to a neighbouring region
        s.multi = {rid: regs for rid, regs in inter.items() if len(regs) > 1}
        for r in lib.rooms.values():
            for c in s.canon_all(r.rid):
                s.rid2c[r.rid] = c; s.names.setdefault(c, AP.clean_name(r.name)); s.by_name[norm(r.name)].add(c)
        best = {}; itok = {}                                     # itok: edge key -> item words EVERY path that gives that edge lists as needed (an edge some other path gets for free is not gated)
        known = collections.defaultdict(set)
        for pf in allp:
            ptok = tuple(_NEEDS.tokens(getattr(pf, "items", ""))) if _NEEDS is not None else ()
            st = pf.steps; pre = []; reg = pf.region; seq = []; clean = True
            for i, (rid, _fl, act) in enumerate(st):
                nxt = st[i + 1][0] if i + 1 < len(st) else pf.end
                a = (act or "").strip()
                if not nxt or nxt == rid:
                    if a.lower().startswith(PRE_VERBS): pre.append(a)
                    else:                                         # a move that lands on an id we already stand on: part of the walk, not a map edge
                        cm = edge_cmds(a)
                        if cm: seq += [x for p_ in pre for x in (edge_cmds(p_) or [])] + cm; pre = []
                        elif a: clean = False
                    continue
                cmds = edge_cmds(a)
                if not cmds: pre = []; clean = False; continue
                full = [x for p in pre for x in (edge_cmds(p) or [])] + cmds
                plain = a.lower() in DIRS and not pre
                u, v = s.canon(rid, reg), s.canon(nxt, reg)
                pre = []; seq += full
                if u == v: continue
                cost = 2.0 if plain else 3.0 + 0.5 * (len(full) - 1)       # per-step edges are suspect (ids repeat inside paths): whole recorded walks are preferred
                k = (u, v, a.lower() if plain else tuple(full))
                itok[k] = tuple(x for x in itok[k] if x in ptok) if k in itok else ptok
                if k not in best or cost < best[k][0]: best[k] = (cost, full, a.lower() if plain else a)
                if plain: known[u].add(a.lower())
            if clean and seq and pf.start and pf.end and pf.start != pf.end:           # the recorded walk as ONE edge, run verbatim
                u, v = s.canon(pf.start, reg), s.canon(pf.end, reg)
                if u != v:
                    k = (u, v, "path:" + pf.fname.lower()); c = 0.9 * len(seq) * (1.8 if reg in ("Sewers",) else 1.0)       # sewers are a shortcut, but dangerous: only when clearly shorter
                    itok[k] = ptok
                    if k not in best or c < best[k][0]: best[k] = (c, seq, "path")
        s.edge_items = {}
        for (u, v, _l), (cost, full, label) in best.items():
            s.edges[u].append((v, cost, full, label))
            tk = itok.get((u, v, _l), ())
            if tk: s.edge_items[(u, v, tuple(full))] = tk
            if label in DIRS and OPP[label] not in known[v]:        # exits are usually two-way: allow walking back, at a higher cost
                s.edges[v].append((u, 3.0, [OPP[label]], OPP[label])); known[v].add(OPP[label])
                if tk: s.edge_items[(v, u, (OPP[label],))] = tk
    def attach_atlas(s, atlas):
        """ASCII reference maps: a hint for the locator. The room-to-room bridge is built off the window's thread (a few seconds)."""
        if not atlas: return
        import apex_atlas as AA
        s.atlas = atlas; s.atlas_loc = AA.AsciiLocator(atlas)
        def work():
            try: br, rb = AA.build_bridge(s.lib, s, atlas); s.bridge, s.rbridge = br, rb
            except Exception: pass
        threading.Thread(target=work, name="apexbridge", daemon=True).start()
    def atlas_label(s, node):
        try:
            a = s.bridge.get(node); return s.atlas.label.get(a) if a is not None else None
        except Exception: return None
    def sig_node(s, sig):
        t = sig.split("|")[0]
        c = s.by_name.get(t)
        return next(iter(c)) if c and len(c) == 1 else ("L", sig)
    def touch(s):
        """The learned links changed outside sync(): forget answers and the lookup index computed from the old ones."""
        s._cache = {}; s._idx = None; s._snap = None
    def _fold(s, a, d, b):
        lm = s.lm
        if a in lm.bad or b in lm.bad: return
        u, v = s.sig_node(a), s.sig_node(b)
        if u != v:
            s.ledges[u].append((v, 1.2, [d], d)); s.ledges[v].append((u, 1.8, [OPP[d]], OPP[d]))
        s.names.setdefault(u, lm.titles.get(a, a)); s.names.setdefault(v, lm.titles.get(b, b))
    def sync(s):
        """Fold the learned map into the network (cheap; only when it changed). New edges alone are folded in one by one (a long walk through
        unmapped rooms used to rebuild everything at every step); anything else (a merge, a delete, an undo, a rename) rebuilds."""
        lm = s.lm
        if lm is None or lm.ver == s._lver: return
        adds = getattr(lm, "adds", None)
        if adds is not None and s._lver is not None and s._adds is adds and 0 <= lm.ver - s._lver == len(adds) - s._aidx:
            todo = adds[s._aidx:]; s._aidx = len(adds); s._lver = lm.ver; s.touch()
            for a, d, b in todo: s._fold(a, d, b)
            return
        s._lver = lm.ver; s._adds = adds; s._aidx = len(adds) if adds is not None else 0; s.touch()
        s._rebuilds = getattr(s, '_rebuilds', 0) + 1
        s.ledges = collections.defaultdict(list); s.title_nodes = collections.defaultdict(set)
        for k, (disp, nt) in lm.node_titles.items():
            n = key_node(k)
            if n: s.title_nodes[nt].add(n); s.names.setdefault(n, disp)
        for a, ex in lm.edges.items():
            for d, b in ex.items(): s._fold(a, d, b)
    def nodes_for_hash(s, title, exits_text):
        """Rooms whose MegaMUD id equals the id computed from the game's own title and exits."""
        if not title: return set()
        res = set()
        for rid in room_ids(title, exits_text):
            for c in s.canon_all(rid):
                if c in s.names or c in s.edges or c in s.ledges: res.add(c)
        return res
    def seed_by_exits(s, vis):
        """Every known room whose mapped plain exits are all among the exits the game shows (used when the room's NAME matches nothing:
        the exits are then the only clue, and each move narrows the list). Rooms whose mapped exits equal the shown exits come first."""
        s.sync()
        if s._idx is None:                                            # built once per map change: exit set -> rooms (the scan over every room used to run at every step while lost)
            idx = collections.defaultdict(set)
            for u in set(s.edges) | set(s.ledges):
                dirs = frozenset(lab for (_v, cst, _cm, lab) in s.out(u) if lab in DIRS and cst <= 2.0)
                if dirs: idx[dirs].add(u)
            s._idx = idx
        vis = frozenset(vis); exact = set(s._idx.get(vis, ())); loose = set()
        if not exact:
            for dirs, nodes in s._idx.items():
                if dirs <= vis: loose |= nodes
        return exact or loose
    def known(s, node):
        s.sync(); return node in s.edges or node in s.ledges
    def out_nodes(s):
        s.sync(); return set(s.edges) | set(s.ledges)
    def out(s, u):
        return tuple(s.edges.get(u, ())) + tuple(s.ledges.get(u, ()))
    def candidates_for_title(s, title):
        s.sync()
        t = norm(title); c = set(s.by_name.get(t, ())) | s.title_nodes.get(t, set())
        if s.lm:
            for sg in s.lm.titles:
                if sg.split("|")[0] == t and sg not in s.lm.bad: c.add(s.sig_node(sg))
        if not c and len(t) >= 5:                                    # catalog names differ from the game's: allow tail matches, but only a few
            for nm, nodes in s.by_name.items():
                if (len(nm) >= 10 and t.endswith(nm) and t != nm) or (len(t) >= 5 and nm.endswith(t) and nm != t): c |= nodes
            if len(c) > 8: c = set()
        return c
    def learn_title(s, node, title):
        """Remember that `node` is the room the game calls `title` (only called when we are sure which node it is)."""
        lm = s.lm
        if lm is None or is_junk_title(title): return
        k, nt = node_key(node), norm(title)
        cur = lm.node_titles.get(k)
        if cur is None: lm.node_titles[k] = [title, nt]; lm.ver += 1; lm.dirty = True
        elif cur[1] != nt:                                           # contradiction: this node was wrong somewhere. forget it.
            del lm.node_titles[k]; lm.ver += 1; lm.dirty = True
    paths_first = True
    def static_rev(s):
        """Reverse of the static network (who leads INTO a room), built once and shared by every tab."""
        st = s._st
        if st.get("rev") is None:
            with _REV_LOCK:
                if st.get("rev") is None:
                    rev = collections.defaultdict(list)
                    for u, lst in s.edges.items():
                        for e in lst: rev[e[0]].append((u,) + tuple(e[1:]))
                    st["rev"] = dict(rev)
        return st["rev"]
    def snapshot(s):
        """A frozen copy of everything a route search reads, so a search can run on another thread while the game keeps changing the map."""
        s.sync(); g = s.gate_now()
        if s._snap is None or s._snap.gate_key != (g["key"] if g else None): s._snap = Snap(s, g)
        elif s._snap.rev_s is None and s._st.get("rev") is not None: s._snap.rev_s = s._st["rev"]       # the reverse index finished building since
        return s._snap
    def gate_now(s):
        """What the character lacks right now (see apex_needs.Needs.gate_state), or None while that is unknown. Never raises."""
        try: return s.gate_fn() if s.gate_fn is not None else None
        except Exception: return None
    def route(s, src, dsts):
        """Cheapest command list from node src to ANY node in dsts (a node or a set). Returns (cmds, cost, dst) or None.
           Chains of whole recorded walks ('path' edges, the way MegaMUD itself travels) are tried first: single steps stitched
           together from different files can cross rooms that only share an id, or use exits that were only guessed."""
        dsts = {dsts} if isinstance(dsts, tuple) else set(dsts)
        g = s.gate_now()
        key = (src, frozenset(dsts), s.paths_first, len(s.banned), len(s.banned_nodes), len(getattr(s, 'danger_nodes', ())), hash(frozenset(getattr(s, 'danger_nodes', ()))), len(s.banned_titles), g["key"] if g else None)       # the same question again (a re-plan, a second press of Go) costs nothing
        s.sync(); hit = s._cache.get(key)
        if hit is not None: return hit
        r = s.snapshot().route(src, dsts)
        if len(s._cache) > 64: s._cache.clear()
        s._cache[key] = r
        return r
    def route_many(s, srcs, dsts):
        """Cheapest route from EACH of several rooms to any of dsts, in one backward search. -> {src: (cmds, cost, dst)} for those that have a route."""
        return s.snapshot().route_many(srcs, dsts)
    def plan_async(s, src, cands, dsts):
        """Start the search for a trip on the worker thread. -> a Future whose result is (route from src or None, {candidate: route})."""
        snap = s.snapshot(); dsts = {dsts} if isinstance(dsts, tuple) else set(dsts); cands = set(cands or ())
        return _pool().submit(_plan_work, snap, src, cands, dsts)
    def _route(s, src, dsts, only_paths):
        """The plain one-directional search: kept as the reference the faster one is tested against."""
        dsts = {dsts} if isinstance(dsts, tuple) else set(dsts)
        if src in dsts: return [], 0.0, src
        dist = {src: 0.0}; prev = {}; h = [(0.0, 0, src)]; n = 0
        while h:
            d, _n, u = heapq.heappop(h)
            if d > dist.get(u, 1e18): continue
            if u in dsts:
                cmds = []; v = u
                while v in prev: p, c = prev[v]; cmds = c + cmds; v = p
                return cmds, d, u
            for (v, c, cmds, _label) in s.out(u):
                if only_paths and _label != "path": continue
                if (u, cmds[0]) in s.banned or v in s.banned_nodes or (s.banned_titles and (s.tname(u), cmds[0]) in s.banned_titles): continue
                nd = d + c
                if nd < dist.get(v, 1e18): dist[v] = nd; prev[v] = (u, cmds); n += 1; heapq.heappush(h, (nd, n, v))
        return None
    def ban(s, node, cmd):
        """The game refused `cmd` from `node` (no such exit): never plan that step again (remembered between sessions)."""
        s.banned.add((node, cmd))
        if s.lm is not None and [node_key(node), cmd] not in s.lm.banned: s.lm.banned.append([node_key(node), cmd]); s.lm.dirty = True
    def ban_node(s, node): s.banned_nodes.add(node)
    def tname(s, node):
        """normalised room title of a node (named room, or the title inside a learned 'L' node)"""
        n = s.names.get(node)
        if not n and node and node[0] == "L": n = str(node[1]).split("|")[0]
        return norm(n or "")
    def ban_title(s, title, cmd):
        """the game refused `cmd` in a room called `title`: never plan that step from ANY room with that name"""
        t = norm(title)
        if t: s.banned_titles.add((t, cmd))
    def name(s, node):
        return s.names.get(node) or (node[1] if node and node[0] == "R" else str(node))
    def find_named(s, text, limit=20):
        """Rooms whose name contains the text (case-insensitive, punctuation ignored)."""
        q = norm(text); out = []
        if not q: return out
        for t, nodes in s.by_name.items():
            if q in t: out += list(nodes)
        return out[:limit] if limit else out


class Locator:
    """Which room(s) can I be in? Feed it every room display (title + exits) and the move you made to get there."""
    def __init__(s, net):
        s.net = net; s.cands = set(); s.title = ""; s.sig = None; s.seeded = 0
    def reset(s):
        s.cands = set(); s.seeded = 0
    def update(s, title, exits_text, move=None, hint=None):
        net = s.net; net.sync()
        op, cl = parse_exits(exits_text); vis = op | cl
        s.title = title; s.sig = sig_of(title, exits_text)
        pool = net.candidates_for_title(title)
        hashed = net.nodes_for_hash(title, exits_text)
        if hashed: pool = hashed
        exact = bool(hashed) or bool(net.by_name.get(norm(title)) or net.title_nodes.get(norm(title)))
        nt = norm(title)
        if not exact and pool and all(len(net.tname(c)) >= 10 and nt.endswith(net.tname(c)) for c in pool): exact = True       # the game adds an area in front ('Temple, Halls of the Dead' = map room 'Halls of the Dead')
        def ok(c):
            known = {lab for (_v, cst, _cm, lab) in net.out(c) if lab in DIRS and cst <= 1.2}
            return known <= vis
        prev = s.cands; prev_sure = getattr(s, "sure", False)
        step = set()
        if prev and move:
            for p in prev:
                for (v, _c, cmds, lab) in net.out(p):
                    if lab == move or (cmds and cmds[-1] == move): step.add(v)
        if pool and not exact and not (step and pool & step):
            cand = set()                                              # the name only loosely resembles a map room ('Dark Alley' vs 'Ancient Ruin Dark Alley') and no known step leads there: don't guess
        elif pool:
            cand = {c for c in pool if ok(c)} or set(pool)
            if step and cand & step: cand &= step
            elif prev and not move and cand & prev: cand &= prev
        else:
            cand = {c for c in step if ok(c)} or ({c for c in step} if 0 < len(step) <= 6 else set())     # nothing by that name: follow the move we just made (the map may lack some exits of the room)
            if s.seeded and prev and move:                            # fingerprint mode: keep only rooms whose mapped exits fit what the game shows now
                cand = {c for c in cand if {lab for (_v, cst, _cm, lab) in net.out(c) if lab in DIRS and cst <= 2.0} <= vis} or cand
                s.seeded += 1
            elif len(cand) > 12 or not cand:
                cand = net.seed_by_exits(vis) if vis else set()       # lost: every room with these exits is a suspect; the next moves narrow it
                s.seeded = 1 if cand else 0
            if s.seeded and s.seeded < 5 and len(cand) == 1: s.cands = cand; return {"kind": "ambiguous", "count": 1, "name": title}   # one match after a few steps is not proof: the map may lack an exit
        if hint and len(cand) > 1:                                    # a running script knows which room this step leads to: if that room is one of the suspects, it is the one
            h = cand & hint
            if h: cand = h; s.seeded = 0
        try:                                                         # the ASCII maps' opinion (exits + moves): only breaks ties, never overrides a sure answer
            al = net.atlas_loc
            if al is not None:
                ah = al.update(vis, move)
                if ah and net.bridge and len(cand) != 1:
                    sel = {c for c in cand if net.bridge.get(c) in ah} if cand else {n for a_ in ah for n in net.rbridge.get(a_, ())}
                    if len(sel) == 1: cand = sel
                if len(cand) == 1 and net.bridge:                    # a room the scripts know and the ASCII map has: anchor the ASCII tracker here, it then follows you through rooms the scripts never visited
                    a0 = net.bridge.get(next(iter(cand)))
                    if a0 is not None: al.cands = {a0}; al.steps = 3
        except Exception: pass
        s.cands = cand
        s.sure = len(cand) == 1 and not s.seeded and (exact or prev_sure or bool(hint and cand <= hint))
        if s.sure and net.lm is not None:                    # sure about the room -> remember what the game calls it
            only = next(iter(cand))
            if only not in pool and not (net.names.get(only) and norm(net.names[only]) == norm(title)): net.learn_title(only, title)
        return s.state()
    def state(s):
        n = len(s.cands)
        if n == 1:
            c = next(iter(s.cands)); return {"kind": "here", "node": c, "name": s.net.name(c)}
        if n > 1: return {"kind": "ambiguous", "count": n, "name": s.title}
        return {"kind": "unknown", "name": s.title}
    def describe(s):
        st = s.state()
        if st["kind"] == "here":
            lab = s.net.atlas_label(st["node"]) if getattr(s.net, "atlas", None) else None
            return "%s  [known%s]" % (st["name"], (" - " + lab) if lab else "")
        if st["kind"] == "ambiguous": return "%s  [%d rooms fit - moving will narrow it]" % (st["name"], st["count"])
        return ("%s  [not on any map yet]" % st["name"]) if st["name"] else "unknown"
