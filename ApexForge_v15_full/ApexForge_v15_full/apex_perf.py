"""apex_perf: a built-in performance monitor. /perf shows where the time goes and how big things have grown; /perf reset starts over.
Anything slower than 250 ms is noted once a minute in the game window and always in apex_perf.log (next to your settings)."""
import ctypes, gc, os, sys, time, collections, threading, traceback

SLOW = 0.25


def memory_mb():
    try:
        if sys.platform.startswith("win"):
            class PMC(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong), ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]
            pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
            h = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb)
            return pmc.WorkingSetSize / 1048576.0
        with open("/proc/self/statm") as f: return int(f.read().split()[1]) * 4096 / 1048576.0
    except Exception:
        try:
            import resource; return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        except Exception: return 0.0


class Perf:
    def __init__(s, eng, path=""):
        s.cur = None; s.stall_t = 0.0; s.e = eng; s.path = path; s.t0 = time.time(); s.stat = {}; s.said = {}; s.mem0 = memory_mb(); s.mem_hist = collections.deque(maxlen=60); s.mem_t = 0.0; s.wrapped = set()

    def record(s, name, dt):
        a = s.stat.get(name)
        if a is None: a = s.stat[name] = [0, 0.0, 0.0, 0.0]
        a[0] += 1; a[1] += dt; a[3] = dt
        if dt > a[2]: a[2] = dt
        if dt >= SLOW:
            now = time.time()
            try:
                if s.path:
                    try:
                        import apex_io; apex_io.rotate(s.path, 1024 * 1024)
                    except Exception: pass
                    with open(s.path, "a", encoding="utf-8") as f: f.write("%s  %-28s %5.0f ms\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), name, dt * 1000))
            except Exception: pass
            if now - s.said.get(name, 0) > 60:
                s.said[name] = now
                try: s.e.say("Slow: %s took %.0f ms (type /perf)." % (name, dt * 1000), "perf")
                except Exception: pass

    def wrap(s, obj, attr, name=None):
        """Time obj.attr(...) from now on (once)."""
        name = name or attr; key = (id(obj), attr)
        if key in s.wrapped: return
        f = getattr(obj, attr, None)
        if f is None or not callable(f): return
        rec = s.record; P = s
        def timed(*a, **k):
            t = time.perf_counter(); outer = P.cur is None
            if outer: P.cur = (name, t, threading.get_ident())
            try: return f(*a, **k)
            finally:
                if outer: P.cur = None
                rec(name, time.perf_counter() - t)
        try: setattr(obj, attr, timed); s.wrapped.add(key)
        except Exception: pass

    def sample(s, app=None):
        now = time.time()
        if now - s.mem_t >= 30:
            s.mem_t = now; m = memory_mb(); s.mem_hist.append(m); s.watch(m, app)

    def watch(s, m, app=None):
        """Memory watchdog: warn early, and trim what can be trimmed before the machine runs short. Limits: settings mem_warn_mb / mem_trim_mb."""
        e = s.e; warn = float(getattr(e, "mem_warn_mb", 600) or 0); trim = float(getattr(e, "mem_trim_mb", 900) or 0); now = time.time()
        if trim and m >= trim and now - s.__dict__.get("_trim_t", 0) > 120:
            s._trim_t = now; freed = s.trim(app); m2 = memory_mb()
            e.say("Memory was %.0f MB: trimmed history and caches (now %.0f MB). If it keeps climbing, type /perf and send me the result." % (m, m2))
        elif warn and m >= warn and now - s.__dict__.get("_warn_t", 0) > 900:
            s._warn_t = now; e.say("Memory is %.0f MB (normal is well under 300). Type /perf to see what is growing." % m)
        if len(s.mem_hist) >= 20 and now - s.__dict__.get("_grow_t", 0) > 1800:       # 10 minutes of samples
            h = list(s.mem_hist); rise = h[-1] - h[-20]
            if rise > 150: s._grow_t = now; e.say("Memory grew %.0f MB in the last 10 minutes. Type /perf." % rise)
        try:
            n = len(e.lm.titles) if e.lm is not None else 0
            if n > 15000 and now - s.__dict__.get("_rooms_t", 0) > 86400:
                s._rooms_t = now; e.say("%d learned rooms: many are probably duplicates. Open the map editor (Edit page) -> Learned rooms -> 'Tidy' to clear the orphans and look at same-name rooms." % n)
        except Exception: pass

    def trim(s, app=None):
        """Give memory back: shorter scrollback, forget caches and logs that only exist to look at. Never touches your settings, maps or scripts."""
        e = s.e; done = []
        try:
            if app is not None and app.emu.max_lines > 2000: app.emu.max_lines = 2000; done.append("screen history")
        except Exception: pass
        for obj, attr in ((getattr(e, "net", None), "_cache"), (getattr(e, "net", None), "_snap"), (getattr(e, "net", None), "_idx")):
            try:
                if obj is not None and getattr(obj, attr, None): setattr(obj, attr, {} if attr == "_cache" else None); done.append(attr)
            except Exception: pass
        try: e.code.log.clear(); done.append("script log")
        except Exception: pass
        try: e.events.clear(); done.append("message history")
        except Exception: pass
        try: s.stat.clear()
        except Exception: pass
        gc.collect(); return done

    def report(s, app=None):
        s.sample(app); e = s.e; up = time.time() - s.t0; L = []
        m = memory_mb(); L.append("Memory %.0f MB (at start %.0f MB). Last samples, every 30 s: %s" % (m, s.mem0, " ".join("%.0f" % x for x in list(s.mem_hist)[-10:])))
        trend = ""
        if len(s.mem_hist) >= 6:
            a, b = list(s.mem_hist)[0], list(s.mem_hist)[-1]; span = (len(s.mem_hist) - 1) * 30 / 60.0
            trend = "growing %.1f MB per minute over the last %.0f min" % ((b - a) / span, span) if b - a > 5 else "steady"
            L.append("Memory trend: " + trend)
        try: L.append("Pending timers in Tk: %d   Python objects: %d" % (len(app.tk.call("after", "info")) if app is not None else -1, len(gc.get_objects())))
        except Exception: pass
        try:
            lines = int(app.text.index("end-1c").split(".")[0]) if app is not None else 0
            L.append("Screen: %d text lines in the window, %d in the emulator, %d tags" % (lines, len(app.emu.lines), len(app.text.tag_names())))
        except Exception: pass
        try:
            lm = e.lm; L.append("Learned: %d rooms, %d with exits; %s" % (len(lm.titles), len(lm.edges), "map: %d nodes" % (len(e.net.edges) + len(e.net.ledges)) if e.nav() else "no map"))
        except Exception: pass
        try: L.append("Scripts: %d defined, %d running; triggers %d" % (len(e.code.scripts), len(e.code.running()), len(e.triggers.data.get("rules", []) if isinstance(getattr(e.triggers, "data", None), dict) else [])))
        except Exception: pass
        rows = sorted(s.stat.items(), key=lambda kv: -kv[1][1])
        L.append("%-26s %8s %9s %8s %8s" % ("where", "calls", "total s", "avg ms", "worst ms"))
        for n, (c, tot, mx, last) in rows[:14]: L.append("%-26s %8d %9.2f %8.1f %8.0f" % (n, c, tot, tot * 1000 / max(c, 1), mx * 1000))
        L.append("Up %.0f min. Anything over %d ms is also written to apex_perf.log." % (up / 60, SLOW * 1000))
        return L

    def reset(s): s.stat = {}; s.t0 = time.time(); s.mem0 = memory_mb(); s.mem_hist.clear()


def _watch(P):
    """While a timed call runs longer than 0.3 s, note where the main thread is: a slow call then says what it was doing, not only how long it took."""
    me = threading.get_ident()
    while True:
        time.sleep(0.1)
        c = P.cur
        if c is None or time.perf_counter() - c[1] < 0.3 or P.stall_t == c[1]: continue
        P.stall_t = c[1]
        try:
            fr = sys._current_frames().get(c[2])
            if fr is None: continue
            st = traceback.extract_stack(fr)[-9:]
            where = " <- ".join("%s:%d %s" % (os.path.basename(x.filename), x.lineno, x.name) for x in reversed(st))
            if P.path:
                with open(P.path, "a", encoding="utf-8") as f: f.write("%s  %-28s still running after 300 ms. In: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), c[0], where))
        except Exception: pass


def install(eng, app, base):
    P = Perf(eng, os.path.join(base, "apex_perf.log")); eng.perf = P
    try: threading.Thread(target=_watch, args=(P,), daemon=True, name="apex-stall-watch").start()
    except Exception: pass
    for obj, names in ((eng, ("tick", "go_to")), (app, ("poll", "refresh_view", "fit_font")), (eng.net if eng.nav() else None, ("route", "route_many", "seed_by_exits", "candidates_for_title", "sync", "find_named")),
                       (eng.code, ("tick", "feed")), (eng.triggers, ("tick", "feed")), (getattr(eng, "dock", None), ("refresh",)), (eng.loc, ("update",)), (eng.mapedit, ("step_report",))):
        if obj is None: continue
        for n in names:
            P.wrap(obj, n, "%s.%s" % (type(obj).__name__, n))
    return P
