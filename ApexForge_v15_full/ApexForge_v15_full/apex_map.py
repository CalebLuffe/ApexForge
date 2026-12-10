"""apex_map: a pop-out map window that follows you room to room (read-only; it only asks the client to travel when you press Go).
Layout comes from the exits in the .mp walks and the rooms you have walked yourself: each plain compass step moves one cell.
Rooms the data places on top of each other are skipped (the layout is a drawing aid, not the game's real coordinates)."""
import collections, re
DELTA = {"n": (0, -1), "s": (0, 1), "e": (1, 0), "w": (-1, 0), "ne": (1, -1), "nw": (-1, -1), "se": (1, 1), "sw": (-1, 1)}


def pretty(net, n):
    """Room name for display; rooms with no catalogue name show as 'Unnamed room (region)'."""
    nm = net.name(n) or ""
    m = re.match(r"^[0-9A-Fa-f]{8}(?:@(.+))?$", nm)
    return ("Unnamed room (%s)" % m.group(1)) if m and m.group(1) else ("Unnamed room" if m else nm)


def layout(net, center, radius=7, limit=320):
    """-> (pos {node:(x,y)}, links set(frozenset({a,b})), vert {node:set('u','d')}) around `center`, breadth first."""
    pos = {center: (0, 0)}; occ = {(0, 0): center}; depth = {center: 0}; links = set(); vert = collections.defaultdict(set)
    q = collections.deque([center])
    while q:
        u = q.popleft(); x, y = pos[u]
        for (v, _c, _cmds, label) in net.out(u):
            if label in ("u", "d"): vert[u].add(label); continue
            d = DELTA.get(label)
            if not d or v == u: continue
            cell = (x + d[0], y + d[1])
            if v in pos:
                if pos[v] == cell: links.add(frozenset((u, v)))
                continue
            if cell in occ or depth[u] >= radius or len(pos) >= limit: continue
            pos[v] = cell; occ[cell] = v; depth[v] = depth[u] + 1; links.add(frozenset((u, v))); q.append(v)
    return pos, links, vert


def ascii_view(net, center, radius=4):
    """Text drawing for tests / debugging."""
    pos, links, _v = layout(net, center, radius)
    xs = [p[0] for p in pos.values()]; ys = [p[1] for p in pos.values()]
    grid = {}
    for n, (x, y) in pos.items(): grid[(x, y)] = "X" if n == center else "o"
    return "\n".join("".join(grid.get((x, y), " ") for x in range(min(xs), max(xs) + 1)) for y in range(min(ys), max(ys) + 1))


class MapWindow:
    CELL = 70
    def __init__(s, eng, master):
        import tkinter as tk
        s.tk = tk; s.eng = eng; s.zoom = 1.0; s.view = None; s.sel = None; s.pan = [0, 0]; s.shown = None; s.pts = {}; s._drag = None; s.dead = False
        s.win = tk.Toplevel(master); s.win.title("ApexForge map"); s.win.geometry("760x560"); s.win.configure(bg="#2b2b2b")
        s.win.protocol("WM_DELETE_WINDOW", s.close)
        top = tk.Frame(s.win, bg="#2b2b2b"); top.pack(fill="x", padx=6, pady=4)
        s.where = tk.Label(top, text="", bg="#2b2b2b", fg="#f0f0f0", font=("Segoe UI", 10, "bold"), anchor="w"); s.where.pack(side="left", fill="x", expand=True)
        s.follow = tk.IntVar(value=1)
        tk.Checkbutton(top, text="Follow me", variable=s.follow, bg="#2b2b2b", fg="#f0f0f0", selectcolor="#1c1c1c", activebackground="#2b2b2b", command=s.recenter).pack(side="right")
        for txt, f in (("+", 1.25), ("-", 0.8)):
            tk.Button(top, text=txt, width=3, command=lambda f=f: s._zoom(f), bg="#444444", fg="white", relief="flat").pack(side="right", padx=2)
        mid = tk.Frame(s.win, bg="#2b2b2b"); mid.pack(fill="both", expand=True, padx=6)
        s.cv = tk.Canvas(mid, bg="#1c1c1c", highlightthickness=0); s.cv.pack(side="left", fill="both", expand=True)
        side = tk.Frame(mid, bg="#2b2b2b", width=190); side.pack(side="right", fill="y", padx=(6, 0))
        s.sel_lbl = tk.Label(side, text="Click a room", bg="#2b2b2b", fg="#a8a8a8", wraplength=180, justify="left", anchor="w"); s.sel_lbl.pack(fill="x", pady=2)
        tk.Button(side, text="Go there", command=s.go, bg="#2e9e4f", fg="white", relief="flat").pack(fill="x", pady=2)
        tk.Button(side, text="Stop walking", command=s.stop, bg="#c0392b", fg="white", relief="flat").pack(fill="x", pady=2)
        row = tk.Frame(side, bg="#2b2b2b"); row.pack(fill="x", pady=2)
        tk.Button(row, text="Bank", command=lambda: s.quick(s.eng.bank_name), bg="#2f7fd0", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        tk.Button(row, text="Shop", command=lambda: s.quick(s.eng.sell_shop), bg="#2f7fd0", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        s.q = tk.StringVar(); ent = tk.Entry(side, textvariable=s.q, bg="#1c1c1c", fg="white", insertbackground="white", relief="flat"); ent.pack(fill="x", pady=(8, 2))
        tk.Button(side, text="Find room", command=s.find, bg="#444444", fg="white", relief="flat").pack(fill="x")
        s.lb = tk.Listbox(side, height=10, bg="#1c1c1c", fg="#f0f0f0", selectbackground="#2f7fd0", relief="flat", exportselection=False); s.lb.pack(fill="both", expand=True, pady=4)
        s.found = []
        s.ov = None; s.ov_rows = []; s.ov_pf = None; s.ov_nodes = {}; s.build = False; s.build_nodes = []
        s.ov_lbl = tk.Label(side, text="Script overlay: none", bg="#2b2b2b", fg="#a8a8a8", wraplength=180, justify="left", anchor="w"); s.ov_lbl.pack(fill="x", pady=(6, 0))
        orow = tk.Frame(side, bg="#2b2b2b"); orow.pack(fill="x")
        tk.Button(orow, text="Pick script", command=s.pick_script, bg="#444444", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        tk.Button(orow, text="Clear", command=s.clear_overlay, bg="#444444", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        brow = tk.Frame(side, bg="#2b2b2b"); brow.pack(fill="x", pady=(6, 0))
        s.build_btn = tk.Button(brow, text="Make a loop", command=s.toggle_build, bg="#8e44ad", fg="white", relief="flat"); s.build_btn.pack(side="left", expand=True, fill="x", padx=1)
        tk.Button(brow, text="Undo", command=s.build_undo, bg="#444444", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        tk.Button(brow, text="Save", command=s.build_save, bg="#2e9e4f", fg="white", relief="flat").pack(side="left", expand=True, fill="x", padx=1)
        s.build_close = tk.IntVar(value=1)
        tk.Checkbutton(side, text="Come back to the first room", variable=s.build_close, bg="#2b2b2b", fg="#f0f0f0", selectcolor="#1c1c1c", activebackground="#2b2b2b", font=("Segoe UI", 8)).pack(anchor="w")
        s.build_lbl = tk.Label(side, text="Make a loop: press the button, click rooms in the order you want, then Save.", bg="#2b2b2b", fg="#a8a8a8", wraplength=180, justify="left", anchor="w", font=("Segoe UI", 8)); s.build_lbl.pack(fill="x")
        s.elb = tk.Listbox(side, height=6, bg="#1c1c1c", fg="#f0f0f0", selectbackground="#2f7fd0", relief="flat", exportselection=False, font=("Segoe UI", 8)); s.elb.pack(fill="both", expand=True, pady=4)
        s.elb.bind("<<ListboxSelect>>", s.pick_problem)
        tk.Label(side, text="blue = you   gold B = bank   green S = shop   orange $ = loot site", bg="#2b2b2b", fg="#a8a8a8", wraplength=180, justify="left", font=("Segoe UI", 8)).pack(fill="x")
        tk.Label(side, text="script overlay: purple line = its path, red box = a step the map says cannot work, amber = room not on the map", bg="#2b2b2b", fg="#a8a8a8", wraplength=180, justify="left", font=("Segoe UI", 8)).pack(fill="x")
        try:
            ent.bind("<Return>", lambda _e: s.find()); s.lb.bind("<<ListboxSelect>>", s.pick)
            s.cv.bind("<Button-1>", s.down); s.cv.bind("<B1-Motion>", s.drag); s.cv.bind("<ButtonRelease-1>", s.up); s.cv.bind("<Configure>", lambda _e: s.redraw())
            s.cv.bind("<Double-Button-1>", lambda _e: s.go())
        except Exception: pass
        s.tick()

    # ---- state
    def nav(s): return bool(s.eng.nav())
    def here(s):
        st = s.eng.loc.state() if s.eng.loc else {"kind": "unknown", "name": ""}
        return st
    def close(s):
        s.dead = True
        try: s.win.destroy()
        except Exception: pass
    def tick(s):
        if s.dead: return
        try:
            st = s.here()
            if st["kind"] == "here":
                s.where.config(text="You are in: %s" % st["name"])
                if s.follow.get() and (s.view != st["node"]): s.view = st["node"]; s.pan = [0, 0]; s.redraw()
                s.here_node = st["node"]
            elif st["kind"] == "ambiguous": s.where.config(text="%s - %d rooms fit; moving will narrow it down." % (st["name"], st["count"]))
            else: s.where.config(text=("%s - not on any map yet." % st["name"]) if st["name"] else "Where am I? Walk or look once.")
        except Exception as ex: s.where.config(text="map: %s" % ex)
        try: s.win.after(500, s.tick)
        except Exception: pass

    # ---- drawing
    def redraw(s):
        cv = s.cv; cv.delete("all"); s.pts = {}
        if not s.nav() or s.view is None:
            cv.create_text(20, 20, anchor="nw", fill="#a8a8a8", text="Waiting for your position...\n(the map follows you once the client knows which room you are in)" if s.nav() else "The map isn't loaded (no Rooms.md / .mp files)."); return
        net = s.eng.net if hasattr(s.eng, "net") else s.eng._net
        pos, links, vert = layout(net, s.view)
        w = max(cv.winfo_width(), 300); h = max(cv.winfo_height(), 300); cell = s.CELL * s.zoom
        ox, oy = w / 2 + s.pan[0], h / 2 + s.pan[1]
        sx = lambda n: ox + pos[n][0] * cell; sy = lambda n: oy + pos[n][1] * cell
        for l in links:
            a, b = tuple(l)
            cv.create_line(sx(a), sy(a), sx(b), sy(b), fill="#666666", width=2)
        if s.ov_pf is not None:
            seq = [r["node"] for r in s.ov_rows if r.get("node") is not None]
            for a, b in zip(seq, seq[1:]):
                if a in pos and b in pos and a != b: cv.create_line(sx(a), sy(a), sx(b), sy(b), fill="#b36bff", width=4)
        if s.build_nodes:
            seqp = [n for n in s.build_nodes if n in pos]
            for a, b in zip(seqp, seqp[1:]): cv.create_line(sx(a), sy(a), sx(b), sy(b), fill="#ff9d2e", width=3, dash=(6, 4))
        banks = set(net.find_named(s.eng.bank_name)) if s.eng.bank_name else set()
        shops = set(net.find_named(s.eng.sell_shop)) if s.eng.sell_shop else set()
        sites = {__import__("apex_nav").norm(k) for k in getattr(s.eng, "sites", {})}
        me = getattr(s, "here_node", None); r = 11 * min(1.6, max(0.7, s.zoom))
        for n in pos:
            x, y = sx(n), sy(n); s.pts[n] = (x, y)
            col = "#2f7fd0" if n == me else "#c8c8c8"
            if n in banks: col = "#d99a00"
            elif n in shops: col = "#2e9e4f"
            cv.create_rectangle(x - r, y - r, x + r, y + r, fill=col, outline="#ffffff" if n == s.sel else "#333333", width=3 if n == s.sel else 1)
            bad = s.ov_nodes.get(n)
            if bad: cv.create_rectangle(x - r - 4, y - r - 4, x + r + 4, y + r + 4, outline={"error": "#ff3b30", "warn": "#ffb000"}[bad], width=3)
            if n in banks: cv.create_text(x, y, text="B", fill="black", font=("Segoe UI", 9, "bold"))
            elif n in shops: cv.create_text(x, y, text="S", fill="black", font=("Segoe UI", 9, "bold"))
            if __import__("apex_nav").norm(net.name(n)) in sites: cv.create_text(x + r, y - r, text="$", fill="#ff9d2e", font=("Segoe UI", 9, "bold"))
            if n in s.build_nodes:
                cv.create_oval(x - r, y - r, x + r, y + r, fill="#ff9d2e", outline="white", width=2)
                cv.create_text(x, y, text=",".join(str(i + 1) for i, b in enumerate(s.build_nodes) if b == n)[:5], fill="black", font=("Segoe UI", 9, "bold"))
            if vert.get(n): cv.create_text(x, y + r + 6, text="".join(sorted(vert[n])).upper(), fill="#a8a8a8", font=("Segoe UI", 7))
            if n == me or n == s.sel or s.zoom >= 1.3:
                cv.create_text(x, y - r - 8, text=pretty(net, n)[:24], fill="#f0f0f0", font=("Segoe UI", 8))

    def recenter(s):
        if s.follow.get():
            st = s.here()
            if st["kind"] == "here": s.view = st["node"]; s.pan = [0, 0]
        s.redraw()
    def _zoom(s, f): s.zoom = max(0.4, min(3.0, s.zoom * f)); s.redraw()

    # ---- mouse
    def down(s, e): s._drag = (e.x, e.y, s.pan[0], s.pan[1], False)
    def drag(s, e):
        if not s._drag: return
        x0, y0, px, py, _m = s._drag
        if abs(e.x - x0) + abs(e.y - y0) > 4: s._drag = (x0, y0, px, py, True); s.pan = [px + e.x - x0, py + e.y - y0]; s.redraw()
    def up(s, e):
        d = s._drag; s._drag = None
        if not d or d[4]: return
        best = None
        for n, (x, y) in s.pts.items():
            dist = (x - e.x) ** 2 + (y - e.y) ** 2
            if dist < 22 ** 2 and (best is None or dist < best[0]): best = (dist, n)
        if best: s.select(best[1])
    def select(s, node):
        s.sel = node
        if s.build: s.build_nodes.append(node); s._build_note()
        try:
            net = s.eng.net if hasattr(s.eng, "net") else s.eng._net
            s.sel_lbl.config(text="Selected: %s" % pretty(net, node))
        except Exception: pass
        s.redraw()

    # ---- script overlay
    def show_script(s, pf):
        M = s.eng.mapedit; rows = M.step_report(pf); s.ov_pf = pf; s.ov_rows = rows; s.ov_nodes = {}
        for r in rows:
            if r["node"] is not None and r["status"] in ("error", "warn"):
                if s.ov_nodes.get(r["node"]) != "error": s.ov_nodes[r["node"]] = r["status"]
        s.elb.delete(0, "end"); s.probs = [r for r in rows if r["status"] in ("error", "warn")]
        for r in s.probs: s.elb.insert("end", "%s %d %s: %s" % ("X" if r["status"] == "error" else "?", r["i"], r["room"][:18], r["msg"][:40]))
        c = M.summary(pf, rows); s.ov_lbl.config(text="%s\n%d ok, %d errors, %d unknown" % (pf.label, c["ok"], c["error"], c["warn"]))
        first = next((r["node"] for r in rows if r["node"] is not None), None)
        if first is not None and not s.probs: s.follow.set(0); s.view = first; s.pan = [0, 0]
        elif s.probs and s.probs[0]["node"] is not None: s.follow.set(0); s.view = s.probs[0]["node"]; s.pan = [0, 0]
        s.redraw()
    def clear_overlay(s):
        s.ov_pf = None; s.ov_rows = []; s.ov_nodes = {}; s.probs = []; s.elb.delete(0, "end"); s.ov_lbl.config(text="Script overlay: none"); s.redraw()
    def pick_script(s):
        tk = s.tk; paths = sorted(s.eng.lib.paths.values(), key=lambda p: p.label.lower()) if s.eng.lib else []
        win = tk.Toplevel(s.win); win.title("Show a script on the map"); win.configure(bg="#2b2b2b"); win.geometry("340x420")
        q = tk.StringVar(); e = tk.Entry(win, textvariable=q, bg="#1c1c1c", fg="white", insertbackground="white", relief="flat"); e.pack(fill="x", padx=6, pady=6)
        lb = tk.Listbox(win, bg="#1c1c1c", fg="#f0f0f0", selectbackground="#2f7fd0", relief="flat", exportselection=False); lb.pack(fill="both", expand=True, padx=6)
        shown = []
        def fill(*_):
            lb.delete(0, "end"); shown.clear()
            for p in paths:
                if q.get().lower() in p.label.lower(): shown.append(p); lb.insert("end", p.label)
                if len(shown) >= 400: break
        def ok(*_):
            i = lb.curselection()
            if i: s.show_script(shown[i[0]]); win.destroy()
        q.trace_add("write", fill); lb.bind("<Double-Button-1>", ok); e.bind("<Return>", lambda _e: (lb.selection_set(0), ok())); fill()
        tk.Button(win, text="Show", command=ok, bg="#2e9e4f", fg="white", relief="flat").pack(pady=6)
    def pick_problem(s, _e=None):
        try: i = s.elb.curselection()[0]
        except Exception: return
        r = s.probs[i] if i < len(getattr(s, "probs", [])) else None
        if r and r["node"] is not None: s.follow.set(0); s.view = r["node"]; s.pan = [0, 0]; s.select(r["node"])

    # ---- show a list of rooms as a path (a saved loop of your own)
    def show_nodes(s, seq, label):
        class _L: pass
        o = _L(); o.label = label; s.ov_pf = o; s.ov_rows = [{"node": n, "status": "ok"} for n in seq]; s.ov_nodes = {}; s.probs = []
        s.elb.delete(0, "end"); s.ov_lbl.config(text="%s\n%d rooms" % (label, len(seq)))
        if seq: s.follow.set(0); s.view = seq[0]; s.pan = [0, 0]
        s.redraw()

    # ---- make a loop by clicking rooms
    def toggle_build(s):
        s.build = not s.build
        if s.build: s.build_nodes = []; s.build_btn.config(text="Stop picking", bg="#c0392b"); s.follow.set(0)
        else: s.build_btn.config(text="Make a loop", bg="#8e44ad")
        s._build_note(); s.redraw()
    def _build_note(s):
        if s.build: s.build_lbl.config(text="Picking rooms: %d so far. Click the next room in the order you want to walk them; Undo removes the last; Save makes the loop." % len(s.build_nodes))
        else: s.build_lbl.config(text="Make a loop: press the button, click rooms in the order you want, then Save.")
        s.redraw()
    def build_undo(s):
        if s.build_nodes: s.build_nodes.pop(); s._build_note()
    def build_save(s):
        import apex_where
        from tkinter import simpledialog
        if len(s.build_nodes) < 2: s.build_lbl.config(text="Pick at least two rooms first (press Make a loop, then click rooms)."); return
        name = simpledialog.askstring("Save loop", "Name for this loop:", parent=s.win, initialvalue="my loop %d" % (len(s.eng.routes) + 1))
        if name is None: return
        ok, msg = apex_where.Where(s.eng).build_loop(list(s.build_nodes), name, close=bool(s.build_close.get()))
        s.build_lbl.config(text=msg)
        if ok:
            nm = name.strip() or "my loop %d" % len(s.eng.routes)
            s.build = False; s.build_nodes = []; s.build_btn.config(text="Make a loop", bg="#8e44ad")
            s.show_nodes(apex_where.Where(s.eng).mine_nodes(nm), "My loop: " + nm)

    # ---- actions
    def go(s):
        if s.sel is None: s.sel_lbl.config(text="Click a room first."); return
        net = s.eng._net; s.eng.go_to({s.sel}, pretty(net, s.sel))
        s.sel_lbl.config(text="Going to: %s\n(press Stop walking to cancel)" % pretty(net, s.sel))
    def stop(s):
        try: s.eng.stop(); s.eng.goal = None; s.eng.say("Map: stopped.")
        except Exception: pass
    def quick(s, name):
        if not s.nav(): return
        nodes = set(s.eng._net.find_named(name)); s.eng.go_to(nodes, name) if nodes else s.sel_lbl.config(text="No room called '%s' on the map." % name)
    def find(s):
        if not s.nav(): return
        s.found = s.eng._net.find_named(s.q.get(), 30); s.lb.delete(0, "end")
        for n in s.found: s.lb.insert("end", pretty(s.eng._net, n))
        if not s.found: s.lb.insert("end", "nothing found")
    def pick(s, _e=None):
        try: i = s.lb.curselection()[0]
        except Exception: return
        if i < len(s.found):
            n = s.found[i]; s.follow.set(0); s.view = n; s.pan = [0, 0]; s.sel = n; s.select(n)


def open_map(eng, master):
    """One window at a time."""
    w = getattr(eng, "_map_win", None)
    if w is not None and not w.dead:
        try: w.win.lift(); return w
        except Exception: pass
    eng._map_win = MapWindow(eng, master); return eng._map_win
