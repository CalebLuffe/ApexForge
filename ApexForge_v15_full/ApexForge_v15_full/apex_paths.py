"""apex_paths: standalone MegaMUD .mp loader, region catalog and route finder.
Pure Python, no network, no tkinter, no dependency on ApexForge.py."""
import os, re, heapq, collections, pickle, threading
OPP = {'n':'s','s':'n','e':'w','w':'e','u':'d','d':'u','ne':'sw','sw':'ne','nw':'se','se':'nw'}

def _read(p):
    return open(p, encoding='cp1252', errors='replace').read().replace('\r', '').split('\n')

class Room:
    __slots__ = ('rid','code','region','name','map','num')
    def __init__(s, rid, code, region, name, m=None, n=None):
        s.rid, s.code, s.region, s.name, s.map, s.num = rid, code, region, name, m, n

class PathFile:
    def __init__(s, fname):
        s.fname = fname; s.author = ''; s.start_hdr = s.end_hdr = None
        s.start = s.end = None; s.steps = []          # steps: (room_id, flags, action)
        s.region = None; s.items = ''                 # items the path says you must carry (meta field 6)
    @property
    def is_loop(s): return s.start is not None and s.start == s.end
    @property
    def label(s):
        return os.path.splitext(s.fname)[0]

def parse_mp(path):
    pf = PathFile(os.path.basename(path)); heads = []
    for i, l in enumerate(_read(path)):
        l = l.strip()
        if not l: continue
        if l.startswith('['):
            if i == 0 and l.count(':') < 2 and l.count(']') >= 2: pf.author = l; continue
            heads.append(l.strip('[]').split(':', 2)); continue
        p = l.split(':')
        if len(p) >= 6: pf.start, pf.end = p[0], p[1]; pf.items = p[5].strip()
        elif len(p) >= 3: pf.steps.append((p[0], p[1], ':'.join(p[2:]).strip()))
    if heads:
        pf.start_hdr = heads[0]; pf.end_hdr = heads[-1] if len(heads) > 1 else None
        if len(heads[0]) >= 2: pf.region = heads[0][1]
    return pf

class PathLibrary:
    """Loads Rooms.md and every .mp in a folder. Builds region catalog + movement graph."""
    def __getstate__(s):
        d = dict(s.__dict__); st = d.get("_net_static")
        if st is not None: d["_net_static"] = {k: v for k, v in list(st.items()) if k != "rev"}        # the reverse index is rebuilt in a moment; no need to store it
        d.pop("_saving", None); return d
    def __init__(s, *folders):
        s.rooms = {}; s.paths = {}; s.all_paths = []; s.graph = collections.defaultdict(dict)  # graph[rid][dir]=rid
        for folder in folders: s._load(folder)
    def _load(s, folder):
        rm = next((os.path.join(folder, f) for f in os.listdir(folder) if f.lower() == 'rooms.md'), '')
        if rm:
            for l in _read(rm):
                p = l.split(':')
                if len(p) >= 7:
                    s.rooms[p[0]] = Room(p[0], p[5], p[6], ':'.join(p[7:]) if len(p) > 7 else p[6])
        for f in sorted(os.listdir(folder)):
            if f.lower().endswith('.mp'):
                pf = parse_mp(os.path.join(folder, f)); s.paths.setdefault(f.lower(), pf); s.all_paths.append(pf); s._add_edges(pf)
    def _add_edges(s, pf):
        st = pf.steps
        for i, (rid, fl, act) in enumerate(st):
            a = act.strip().lower()
            if a not in OPP: continue
            nxt = st[i+1][0] if i + 1 < len(st) else pf.end
            if nxt and nxt != rid: s.graph[rid].setdefault(a, nxt)
    def region_of_room(s, rid):
        r = s.rooms.get(rid); return r.region if r else None
    def regions(s):
        """region -> sorted list of PathFile (by header region, falling back to start room's region)."""
        out = collections.defaultdict(list)
        for pf in s.paths.values():
            out[pf.region or s.region_of_room(pf.start) or '(unknown)'].append(pf)
        return {k: sorted(v, key=lambda x: x.fname.lower()) for k, v in sorted(out.items())}
    def route(s, src, dst):
        """Shortest list of direction commands from room id src to dst (BFS), or None."""
        if src == dst: return []
        prev = {src: None}; q = collections.deque([src])
        while q:
            u = q.popleft()
            for d, v in s.graph.get(u, {}).items():
                if v not in prev:
                    prev[v] = (u, d)
                    if v == dst:
                        out = []
                        while prev[v]: u2, d2 = prev[v]; out.append(d2); v = u2
                        return out[::-1]
                    q.append(v)
        return None
    def plan(s, current, pf):
        """Commands to get from `current` room id to the start of pf, then pf's own steps."""
        walk = s.route(current, pf.start)
        return None if walk is None else (walk, pf)


def clean_name(n):
    return re.sub(r"-?\d+\s+\d+$", "", n or "").strip()

def describe(lib, pf):
    """Plain-language facts about a path for the UI."""
    def nm(rid):
        r = lib.rooms.get(rid)
        return clean_name(r.name) if r else (rid or "?")
    plain = doors = party = 0
    for _rid, _fl, a in pf.steps:
        a = a.strip()
        if a.startswith("@"): party += 1
        elif "[" in a or a.lower() not in OPP: doors += 1
        else: plain += 1
    return {"start": nm(pf.start), "end": nm(pf.end), "loop": pf.is_loop, "steps": len(pf.steps),
            "moves": plain, "specials": doors, "party": party, "items": pf.items, "region": pf.region or ""}

PROFILES = ("all", "stock", "stock+winterhawk", "stock+mudrev", "paramud")

def load_default(root, profile="all"):
    """Load a world profile from `root`. Sub-folders are matched by name (stock / winterhawk / mudrev / paramud, any case).
    all = everything found (default, as before); stock; stock+winterhawk; stock+mudrev; paramud = that folder alone.
    Later folders win where room ids collide. Missing folder -> empty library."""
    if not os.path.isdir(root): return PathLibrary()
    subs = {d.lower(): os.path.join(root, d) for d in sorted(os.listdir(root)) if os.path.isdir(os.path.join(root, d))}
    def pick(*names): return [subs[n] for n in names if n in subs]
    profile = (profile or "all").lower()
    if profile == "stock": folders = [root] + pick("stock")
    elif profile == "stock+winterhawk": folders = [root] + pick("stock", "winterhawk")
    elif profile == "stock+mudrev": folders = [root] + pick("stock", "mudrev")
    elif profile == "paramud": folders = pick("paramud")
    else: folders = [root] + list(subs.values())
    if not folders: folders = [root] + list(subs.values())                  # profile folder missing: fall back rather than load nothing
    cache = os.path.join(root, CACHE_NAME)
    try: sig = _signature(folders)
    except Exception: sig = None
    lib = _load_cache(cache, sig) if sig is not None else None
    if lib is None:
        lib = PathLibrary(*folders)
        if sig is not None: lib._sig = sig
    lib._cache_path = cache if sig is not None else None
    return lib


# ---- disk cache: parsing every .mp file and building the network takes seconds on the full map; a pickled copy loads in a fraction of that.
# It is checked against the name, size and time of every map file and of the code that builds it, so any change rebuilds it.
CACHE_NAME = "apex_maps.cache"; CACHE_VER = 1

def _signature(folders):
    items = []
    for f in folders:
        for name in sorted(os.listdir(f)):
            low = name.lower()
            if low == "rooms.md" or low.endswith(".mp"):
                st = os.stat(os.path.join(f, name)); items.append((os.path.abspath(f), name, st.st_mtime_ns, st.st_size))
    here = os.path.dirname(os.path.abspath(__file__)); code = []
    for n in ("apex_paths.py", "apex_nav.py"):
        try: st = os.stat(os.path.join(here, n)); code.append((n, st.st_mtime_ns, st.st_size))
        except OSError: code.append((n, 0, 0))
    return (CACHE_VER, tuple(items), tuple(code))

def _load_cache(path, sig):
    try:
        with open(path, "rb") as fh: lib = pickle.load(fh)
        if isinstance(lib, PathLibrary) and getattr(lib, "_sig", None) == sig: return lib
    except Exception: pass
    return None

def save_cache(lib):
    """Write the cache in the background (once the network is built, so it holds that too). Never raises; never leaves a half-written file."""
    path = getattr(lib, "_cache_path", None)
    if not path or getattr(lib, "_saving", False) or getattr(lib, "_cache_done", False) or getattr(lib, "_sig", None) is None: return
    lib._saving = True
    def work():
        try:
            data = pickle.dumps(lib, protocol=4); tmp = "%s.tmp%d" % (path, os.getpid())
            with open(tmp, "wb") as fh: fh.write(data)
            os.replace(tmp, path); lib._cache_done = True
        except Exception: pass
        finally: lib._saving = False
    threading.Thread(target=work, name="apexcache", daemon=True).start()
