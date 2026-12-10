"""apex_atlas: the ASCII reference maps (maps_ref/*.json, made by apex_ref) as a navigation layer.
 * Atlas        - every ASCII map as a graph of nodes ('A', map, row, col) with 8-direction exits and the legend's special-room labels.
 * AsciiLocator - tracks which map room(s) you stand in from exits + the moves you make (no names needed: the ASCII maps have none).
 * bridge()     - lays every .mp script (whose room ids carry the exits) onto the ASCII maps; rooms placed uniquely become 'bridges' between
                  the two worlds, so the ASCII topology can fill in what the scripts do not connect and settle same-named rooms."""
import json, os, glob, collections, re

DIRS8 = ("n", "s", "e", "w", "ne", "nw", "se", "sw")
OPP = {"n": "s", "s": "n", "e": "w", "w": "e", "ne": "sw", "sw": "ne", "nw": "se", "se": "nw"}
ID_BITS = {"n": 0, "s": 2, "e": 4, "w": 6, "ne": 8, "nw": 10, "se": 12, "sw": 14}
SKIP = ("readme", "overview")


def id_exits(rid):
    """The 8 plain directions a MegaMUD room id says are open (or doored): the low 20 bits, two per direction."""
    try: v = int(rid[-5:], 16)
    except Exception: return None
    return frozenset(d for d, b in ID_BITS.items() if (v >> b) & 3)


class Atlas:
    def __init__(s, folder=None):
        s.maps = {}; s.edges = {}; s.label = {}; s.needs = {}; s.exits = {}; s.by_sig = collections.defaultdict(set)
        if folder: s.load_folder(folder)
    def load_folder(s, folder):
        for fn in sorted(glob.glob(os.path.join(folder, "*.json"))):
            nm = os.path.splitext(os.path.basename(fn))[0]
            if any(k in nm.lower() for k in SKIP): continue
            try:
                with open(fn, encoding="utf-8") as fh: s.add(nm, json.load(fh))
            except Exception: pass
    def add(s, name, data):
        if not data.get("rooms") or not data.get("edges"): return
        sym = {(r, c): v for r, c, v in data["rooms"]}; leg = data.get("legend", {})
        s.maps[name] = {"rooms": len(sym), "needs": data.get("needs", {})}
        for (r, c), v in sym.items():
            n = ("A", name, r, c); s.edges[n] = {}
            if v in leg and leg[v]: s.label[n] = leg[v][0] if isinstance(leg[v], list) else leg[v]
        for r, c, d, r2, c2 in data["edges"]:
            a, b = ("A", name, r, c), ("A", name, r2, c2)
            if a in s.edges and b in s.edges and d in OPP: s.edges[a][d] = b; s.edges[b][OPP[d]] = a
        for n, ex in s.edges.items():
            e = frozenset(ex); s.exits[n] = e; s.by_sig[e].add(n)
    def __bool__(s): return bool(s.edges)

    def fits(s, n, vis, strict=True):
        e = s.exits.get(n, frozenset())
        return e == vis if strict else (e <= vis and len(vis - e) <= 1)

    # ---- laying a walk on the maps
    def align(s, seq, moves, strict=True):
        """seq = [exit set per room], moves = [move from room i to i+1] (plain directions). -> [unique node or None per room]."""
        n = len(seq)
        if n < 2: return [None] * n
        F = [None] * n
        cur = set(s.by_sig.get(seq[0], ())) if strict else {x for x in s.edges if s.fits(x, seq[0], False)}
        F[0] = cur
        for i in range(1, n):
            nxt = set()
            for p in cur:
                q = s.edges[p].get(moves[i - 1])
                if q is not None and s.fits(q, seq[i], strict): nxt.add(q)
            F[i] = cur = nxt
            if not cur: return [None] * n
        B = [None] * n; B[-1] = F[-1]
        for i in range(n - 2, -1, -1):
            B[i] = {p for p in F[i] if s.edges[p].get(moves[i]) in B[i + 1]}
        return [next(iter(b)) if len(b) == 1 else None for b in B]


class AsciiLocator:
    """Where on the ASCII maps can I be? Exits + the move just made; no names. A hint for the real locator, never an authority."""
    def __init__(s, atlas): s.at = atlas; s.cands = set(); s.steps = 0
    def update(s, vis, move):
        at = s.at
        if not at: return set()
        vis = frozenset(vis) & frozenset(DIRS8)
        if s.cands and move in OPP:
            nxt = set()
            for p in s.cands:
                q = at.edges.get(p, {}).get(move)
                if q is not None and at.fits(q, vis, False): nxt.add(q)
            if nxt: s.cands = nxt; s.steps += 1; return nxt
        s.cands = set(at.by_sig.get(vis, ())); s.steps = 0
        return s.cands if len(s.cands) <= 3 else set()           # a fresh start that fits hundreds of rooms says nothing yet (but keeps narrowing with each move)
    def sure(s): return len(s.cands) == 1 and s.steps >= 3
    def reset(s): s.cands = set(); s.steps = 0


def build_bridge(lib, net, atlas, min_run=5):
    """.mp room -> ASCII room, from every script stretch of plain moves that lays on one place only. -> (bridge, rbridge)"""
    votes = collections.defaultdict(collections.Counter)
    for pf in getattr(lib, "all_paths", None) or list(lib.paths.values()):
        steps = pf.steps; seg = []
        def flush(last):
            if len(seg) + 1 < min_run: return
            ex = [id_exits(r) for r, _ in seg] + [id_exits(last)]
            if any(e is None for e in ex): return
            res = atlas.align(ex, [m for _, m in seg], True)
            for (r, _m), p in zip(seg + [(last, None)], res):
                if p: votes[net.canon(r, pf.region)][p] += 1
        for i, (rid, _fl, act) in enumerate(steps):
            a = (act or "").strip().lower(); nxt = steps[i + 1][0] if i + 1 < len(steps) else pf.end
            if a in DIRS8 and nxt: seg.append((rid, a))
            else:
                if seg and nxt: flush(rid)
                seg = []
        if seg: flush(pf.end)
    bridge = {}; rb = collections.defaultdict(set)
    for n, c in votes.items():
        (p, v), = c.most_common(1)
        if v >= 1 and v * 10 >= 8 * sum(c.values()): bridge[n] = p; rb[p].add(n)
    return bridge, dict(rb)
