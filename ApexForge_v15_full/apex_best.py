"""apex_best: where to script, per character level.

NOTHING in the stock map data says which monsters live in which room, so this does not guess from names. It uses what was actually WITNESSED:
  * apex_intel.json  (per character, kept by the client while you play, follow a leader, roam or run scripts): for every room the visits, the seconds spent,
    the kills and the exp - and, since v15, the exp earned there at each CHARACTER LEVEL.
  * the script files: each script's rooms (by name) and, where the file's own header gives one ('Black Caves Level 2-8'), its level range.
Every script is scored by the exp it really paid per hour in its rooms, at (or near) the character's level. Evidence is always shown, never hidden:
    run at level  the script was actually run (timed) within +-2 levels: the strongest evidence
    at level      room history overlaps the script, kills seen within +-2 levels of the one asked for
    any level     kills seen, but at other levels (still useful, less exact)
    hint only     no kills on record: only the script's own 'Level a-b' header says it might suit
Characters on the same server can pool their records (pool=True): a level-12 cleric's data helps the level-12 paladin.
Pure Python, no tkinter in the logic."""
import json, os, re
import apex_nav as N

LV_RE = re.compile(r"\blevels?\s*(\d+)\s*[-–]\s*(\d+)", re.I)
BAND = 2                 # +- levels counted as 'your level'
DWELL = 10.0             # seconds per room visit when no timing was recorded (only used to turn exp per visit into an estimated exp per hour)


def level_hint(pf):
    for h in (pf.start_hdr, pf.end_hdr):
        if h:
            m = LV_RE.search(" ".join(h))
            if m: return int(m.group(1)), int(m.group(2))
    return None


def load_records(paths):
    """Merge several apex_intel.json files -> {normalised title: [room records]}."""
    bt = {}
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh: d = json.load(fh)
        except Exception: continue
        for r in (d.get("rooms") or {}).values():
            if isinstance(r, dict) and r.get("t") and not N.is_junk_title(r["t"]): bt.setdefault(N.norm(r["t"]), []).append(r)
    return bt


def load_runs(paths):
    """Merge the per-script run records of several characters -> {script label: {level: [kills, exp, seconds]}}."""
    out = {}
    for p in paths:
        try:
            with open(p, encoding="utf-8") as fh: d = json.load(fh)
        except Exception: continue
        for lab, rec in (d.get("runs") or {}).items():
            for lv, a in ((rec or {}).get("L") or {}).items():
                try: lvn = int(lv); cur = out.setdefault(lab, {}).setdefault(lvn, [0, 0, 0]); cur[0] += a[0]; cur[1] += a[1]; cur[2] += a[2]
                except (ValueError, TypeError, IndexError): continue
    return out


def pooled_paths(eng, pool=True):
    """This character's intel file, plus (pool) every other character's on the same server."""
    own = getattr(getattr(eng, "intel", None), "path", "") or ""
    out = [own] if own else []
    if not pool or not own: return out
    shared = os.path.dirname(os.path.abspath(getattr(eng, "default_root", "") or "."))
    try:
        with open(os.path.join(shared, "apex_characters.json"), encoding="utf-8") as fh: chars = json.load(fh).get("characters", [])
        me = os.path.normcase(os.path.dirname(os.path.abspath(own)))
        mine = next((c for c in chars if os.path.normcase(os.path.abspath(os.path.join(shared, c.get("folder", "")))) == me), None)
        for c in chars:
            if mine is not None and c.get("server") != mine.get("server"): continue
            p = os.path.join(shared, c.get("folder", ""), "apex_intel.json")
            if os.path.isfile(p) and os.path.normcase(os.path.abspath(p)) != os.path.normcase(os.path.abspath(own)): out.append(p)
    except Exception: pass
    if os.path.isfile(os.path.join(shared, "apex_intel.json")) and os.path.normcase(os.path.join(shared, "apex_intel.json")) not in [os.path.normcase(x) for x in out]: out.append(os.path.join(shared, "apex_intel.json"))
    return out


def room_names(lib, pf):
    seen, out = set(), []
    for rid, _fl, _act in pf.steps:
        r = lib.rooms.get(rid); nm = (r.name if r else "") or ""
        k = N.norm(nm)
        if k and k not in seen: seen.add(k); out.append(nm)
    return out


def score_script(lib, pf, bt, level, runs=None):
    names = room_names(lib, pf); hint = level_hint(pf)
    total = len({rid for rid, _f, _a in pf.steps}) or 1                         # every distinct room of the script, named or not: a script is only as 'known' as the share of its rooms we have seen
    v = k = x = sec = lk = lx = lsec = 0; known = 0; hot = []
    for nm in names:
        rs = bt.get(N.norm(nm))
        if not rs: continue
        known += 1; rk = rx = 0
        for r in rs:
            v += r.get("v", 0); k += r.get("k", 0); x += r.get("x", 0); sec += r.get("sec", 0)
            for lv, (kk, xx) in (r.get("L") or {}).items():
                try: lvn = int(lv)
                except ValueError: continue
                if abs(lvn - level) <= BAND: lk += kk; lx += xx; rk += kk; rx += xx
        if rk: hot.append((rx / max(1, rk), nm, rk))
    cover = min(1.0, known / float(total))
    rr = (runs or {}).get(pf.label) or (runs or {}).get(pf.label.upper()) or {}
    rk = rx = rs_ = ak = ax = as_ = 0
    for lvn, (kk, xx, ss) in rr.items():
        ak += kk; ax += xx; as_ += ss
        if abs(lvn - level) <= BAND: rk += kk; rx += xx; rs_ += ss
    if rk >= 5 and rs_ >= 120 or ak >= 5 and as_ >= 120:                      # measured by actually RUNNING this script: the strongest evidence
        at = rk >= 5 and rs_ >= 120
        kills, exp, sec_ = (rk, rx, rs_) if at else (ak, ax, as_)
        eph = exp / float(sec_) * 3600.0; pts = eph * min(1.0, kills / 20.0) * (1.1 if hint and hint[0] - 1 <= level <= hint[1] + 1 else 1.0) * (1.0 if at else 0.6)
        return {"pf": pf, "label": pf.label, "region": pf.region or "", "hint": hint, "fits": (hint[0] - 1 <= level <= hint[1] + 1) if hint else None, "rooms": total, "known": known, "cover": cover,
                "kills": kills, "exp": exp, "epk": exp // kills, "eph": eph, "timed": sec_ >= 300, "basis": "run at level" if at else "run, other level", "pts": pts, "hot": sorted(hot, reverse=True)[:3]}
    if lk >= 3: basis, kills, exp = "at level", lk, lx
    elif k >= 3: basis, kills, exp = "any level", k, x
    else: basis, kills, exp = ("hint only" if hint else "no data"), k, x
    eph = None
    if basis != "hint only" and basis != "no data":
        if sec >= 300: eph = exp / float(sec) * 3600.0                                 # real timing
        elif v: eph = exp / float(v) * (3600.0 / DWELL) * (1.0 if basis == "any level" else 1.0)     # estimated: exp per room visit x visits per hour
    conf = min(1.0, kills / 20.0) * (0.15 + 0.85 * cover)
    pts = (eph or 0.0) * conf * 0.5                                            # room history only (the script itself was never timed): worth half
    fits = None
    if hint: fits = hint[0] - 1 <= level <= hint[1] + 1
    if basis == "any level" and hint and fits is False: pts *= 0.6
    if fits: pts *= 1.1
    return {"pf": pf, "label": pf.label, "region": pf.region or "", "hint": hint, "fits": fits, "rooms": total, "known": known, "cover": cover,
            "kills": kills, "exp": exp, "epk": (exp // kills) if kills else 0, "eph": eph, "timed": sec >= 300, "basis": basis, "pts": pts, "hot": sorted(hot, reverse=True)[:3]}


def rank(eng, level=None, pool=True, top=15):
    """-> (proven, try_next) lists for this level. proven = scripts with kills on record, best first; try_next = no kills on record but the file's level header covers the level."""
    lib = eng.lib; level = int(level or (eng.char or {}).get("level") or 1)
    pp = pooled_paths(eng, pool); bt = load_records(pp); runs = load_runs(pp); proven, trynext = [], []
    for pf in lib.paths.values() if isinstance(lib.paths, dict) else lib.paths:
        if not getattr(pf, "steps", None): continue
        r = score_script(lib, pf, bt, level, runs)
        if r["basis"] in ("run at level", "run, other level", "at level", "any level") and r["pts"] > 0: proven.append(r)
        elif r["basis"] == "hint only" and r["fits"]: trynext.append(r)
    proven.sort(key=lambda r: -r["pts"])
    trynext.sort(key=lambda r: (abs(((r["hint"][0] + r["hint"][1]) / 2.0) - level), -r["rooms"]))
    return proven[:top], trynext[:top]


def best_rooms(eng, level=None, pool=True, top=10, min_kills=3):
    """The single rooms that paid best at this level (min_kills witnessed): the peak spots themselves."""
    level = int(level or (eng.char or {}).get("level") or 1); out = []
    for rs in load_records(pooled_paths(eng, pool)).values():
        lk = lx = k = x = sec = 0
        for r in rs:
            k += r.get("k", 0); x += r.get("x", 0); sec += r.get("sec", 0)
            for lv, (kk, xx) in (r.get("L") or {}).items():
                try: ok = abs(int(lv) - level) <= BAND
                except ValueError: ok = False
                if ok: lk += kk; lx += xx
        kk, xx = (lk, lx) if lk >= min_kills else (k, x)
        if kk >= min_kills: out.append({"room": rs[0]["t"], "kills": kk, "epk": xx // kk, "at_level": lk >= min_kills, "mons": sorted(rs[0].get("m", {}), key=lambda m: -rs[0]["m"][m])[:3]})
    out.sort(key=lambda r: (-r["at_level"], -r["epk"] * min(1.0, r["kills"] / 10.0)))
    return out[:top]


def level_table(eng, levels, pool=True):
    """{level: best proven script} for several levels: 'what to run at each level'."""
    pp = pooled_paths(eng, pool); bt = load_records(pp); runs = load_runs(pp); lib = eng.lib; rows = {}
    pfs = [pf for pf in (lib.paths.values() if isinstance(lib.paths, dict) else lib.paths) if getattr(pf, "steps", None)]
    for L in levels:
        best = None
        for pf in pfs:
            r = score_script(lib, pf, bt, L, runs)
            if r["basis"] in ("run at level", "at level") and r["pts"] > 0 and (best is None or r["pts"] > best["pts"]): best = r
        if best: rows[L] = best
    return rows


def fmt(r):
    h = ("L%d-%d" % r["hint"]) if r["hint"] else "-"
    e = ("%s exp/hr%s" % ("{:,.0f}".format(r["eph"]), "" if r["timed"] else " (short sample)" if r["basis"].startswith("run") else " (est)")) if r["eph"] else "no rate yet"
    return "%s  [%s]  %s | %s exp/kill, %d kills (%s) | %d/%d rooms known | hint %s" % (r["label"], r["region"], e, "{:,}".format(r["epk"]), r["kills"], r["basis"], r["known"], r["rooms"], h)


def report(eng, level=None, pool=True):
    level = int(level or (eng.char or {}).get("level") or 1)
    proven, tryn = rank(eng, level, pool, top=8); rooms = best_rooms(eng, level, pool, top=6)
    out = ["BEST SPOTS FOR LEVEL %d  (from what was witnessed, %s)" % (level, "this server's characters pooled" if pool else "this character only"),
           "  'run at level' = measured by running that script at about this level (exp per hunting hour); 'at level'/'any level' = only the room history overlaps it (weaker)."]
    if proven:
        out.append("Scripts that paid best:")
        out += ["  %d. %s" % (i + 1, fmt(r)) for i, r in enumerate(proven)]
        if proven[0]["hot"]: out.append("     peak rooms in #1: " + "; ".join("%s (%d exp/kill, %d kills)" % (n, a, k) for a, n, k in proven[0]["hot"]))
    else: out.append("No script has enough kills on record yet. Run scripts (or follow a party) for a while and this fills in; the data is kept per character.")
    if rooms:
        out.append("Peak rooms (witnessed kills):")
        out += ["  - %s: %s exp/kill over %d kills%s%s" % (r["room"], "{:,}".format(r["epk"]), r["kills"], "" if r["at_level"] else "  (other levels)", ("  [" + ", ".join(r["mons"]) + "]") if r["mons"] else "") for r in rooms]
    if tryn:
        out.append("Worth trying (no kills on record; the script's own header says it suits level %d):" % level)
        out += ["  - %s [%s] hint L%d-%d, %d rooms" % (r["label"], r["region"], r["hint"][0], r["hint"][1], r["rooms"]) for r in tryn[:6]]
    return out
