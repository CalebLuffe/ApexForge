"""apex_where_ui: the 'Where to?' panel page. Type where you want to go; pick a place or a hunting area; pick a loop; press one button."""
import tkinter as tk
from tkinter import messagebox
import apex_where as W

TAG = {"quick": "Quick", "area": "Area", "place": "Place", "loop": "Loop", "mine": "Mine"}


def build_where(dock, fr):
    import apex_dock as D
    eng = dock.eng
    if eng.net is None: tk.Label(fr, text="The map isn't loaded (no Rooms.md / .mp files).", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    wh = dock._wh = W.Where(eng); dock._wh_rows = []; dock._wh_loops = []
    tk.Label(fr, text="Where to? Type a place (bank, temple, gnoll...), pick a loop or an area. It finds the way from wherever you stand.", bg=D.BG, fg=D.DIM, font=D.FONTS, justify="left", wraplength=330).pack(anchor="w", padx=8)
    dock._wh_q = tk.StringVar()
    e = tk.Entry(fr, textvariable=dock._wh_q, bg=D.CELL, fg="white", insertbackground="white", relief="flat", font=D.FONT); e.pack(fill="x", padx=8, pady=4, ipady=3)
    dock._wh_near = tk.Label(fr, text="", bg=D.BG, fg=D.AMBER, font=D.FONTS, justify="left", anchor="w", wraplength=330, cursor="hand2"); dock._wh_near.pack(fill="x", padx=8)
    box = tk.Frame(fr, bg=D.BG); box.pack(fill="x", padx=8, pady=2)
    dock._wh_lb = tk.Listbox(box, height=6, bg=D.CELL, fg=D.FG, font=D.FONT, relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
    sb = tk.Scrollbar(box, command=dock._wh_lb.yview); dock._wh_lb.config(yscrollcommand=sb.set); dock._wh_lb.pack(side="left", fill="x", expand=True); sb.pack(side="right", fill="y")
    dock._wh_info = tk.Label(fr, text="", bg=D.SEC, fg=D.FG, font=D.FONTS, justify="left", anchor="nw", wraplength=330); dock._wh_info.pack(fill="x", padx=8, pady=3, ipady=2)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=8)
    dock._wh_go = tk.Button(row, text="Go there", command=lambda: _go(dock), bg=D.GREEN, fg="white", relief="flat", bd=0, font=D.FONTB, pady=4); dock._wh_go.pack(side="left", fill="x", expand=True, padx=1)
    tk.Button(row, text="Stop", command=lambda: (eng.stop("Stopped."), _status(dock)), bg=D.RED, fg="white", relief="flat", bd=0, font=D.FONTB, pady=4, padx=10).pack(side="left", padx=1)
    tk.Label(fr, text="Loops (double-click to run)", bg=D.BG, fg=D.FG, font=D.FONTB).pack(anchor="w", padx=8, pady=(4, 0))
    box2 = tk.Frame(fr, bg=D.BG); box2.pack(fill="x", padx=8, pady=2)
    dock._wh_ll = tk.Listbox(box2, height=5, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False)
    sb2 = tk.Scrollbar(box2, command=dock._wh_ll.yview); dock._wh_ll.config(yscrollcommand=sb2.set); dock._wh_ll.pack(side="left", fill="x", expand=True); sb2.pack(side="right", fill="y")
    r2 = tk.Frame(fr, bg=D.BG); r2.pack(fill="x", padx=8, pady=2)
    tk.Button(r2, text="▶ Run loop", command=lambda: _run(dock), bg=D.GREEN, fg="white", relief="flat", bd=0, font=D.FONTB, pady=4).pack(side="left", fill="x", expand=True, padx=1)
    tk.Button(r2, text="Show on map", command=lambda: _map(dock), bg=D.BLUE, fg="white", relief="flat", bd=0, font=D.FONTS, pady=4).pack(side="left", fill="x", expand=True, padx=1)
    tk.Button(r2, text="Go to start", command=lambda: _start_only(dock), bg=D.OFF, fg="white", relief="flat", bd=0, font=D.FONTS, pady=4).pack(side="left", fill="x", expand=True, padx=1)
    r3 = tk.Frame(fr, bg=D.BG); r3.pack(fill="x", padx=8, pady=2)
    dock._wh_rep = tk.IntVar(value=1)
    tk.Checkbutton(r3, text="Repeat the loop", variable=dock._wh_rep, bg=D.BG, fg=D.FG, selectcolor=D.CELL, activebackground=D.BG, activeforeground=D.FG, font=D.FONTS).pack(side="left")
    tk.Button(r3, text="Make my own loop (map)", command=lambda: _make(dock), bg="#8e44ad", fg="white", relief="flat", bd=0, font=D.FONTS, padx=6, pady=3).pack(side="right")
    tk.Button(r3, text="Delete mine", command=lambda: _delete(dock), bg=D.OFF, fg="white", relief="flat", bd=0, font=D.FONTS, padx=6, pady=3).pack(side="right", padx=3)
    dock._wh_stat = tk.Label(fr, text="", bg=D.BG, fg=D.DIM, font=D.FONTS, justify="left", anchor="w", wraplength=330); dock._wh_stat.pack(fill="x", padx=8, pady=4)
    dock._wh_q.trace_add("write", lambda *_a: _fill(dock))
    dock._wh_lb.bind("<<ListboxSelect>>", lambda _e: _pick(dock))
    dock._wh_lb.bind("<Double-Button-1>", lambda _e: _go(dock))
    dock._wh_ll.bind("<Double-Button-1>", lambda _e: _run(dock))
    dock._wh_near.bind("<Button-1>", lambda _e: _show_near(dock))
    _fill(dock)


def _status(dock):
    try:
        ev = list(dock.eng.events)
        if ev: dock._wh_stat.config(text=ev[-1][1][:220])
    except Exception: pass


def _fill(dock):
    wh = dock._wh; dock._wh_rows = wh.search(dock._wh_q.get()); dock._wh_lb.delete(0, "end")
    for kind, label, sub, _k in dock._wh_rows: dock._wh_lb.insert("end", "%-5s %s%s" % (TAG[kind], label, ("   - " + sub) if sub else ""))
    dock._wh_info.config(text="%d match%s. Pick one." % (len(dock._wh_rows), "" if len(dock._wh_rows) == 1 else "es") if dock._wh_rows else "Nothing matches. Try another word.")
    _loops(dock, None, [])


def _loops(dock, region, infos, mine=None):
    dock._wh_loops = []; lb = dock._wh_ll; lb.delete(0, "end")
    for i in infos:
        dock._wh_loops.append(("mp", i["pf"]))
        lb.insert("end", "%-26s %3d st%s" % ((i["start"] or i["label"])[:26], i["steps"], ("  NEEDS " + ", ".join(i["missing"])[:30]) if i["missing"] else ""))
        if i["missing"]: lb.itemconfig("end", fg="#ff6b5b")
    if mine:
        dock._wh_loops.append(("mine", mine)); lb.insert("end", "%-26s %3d cmd  (my loop)" % (mine[:26], len(dock.eng.routes.get(mine, []))))
    if dock._wh_loops: lb.selection_set(0)


def _sel(dock):
    i = dock._wh_lb.curselection(); return dock._wh_rows[i[0]] if i and i[0] < len(dock._wh_rows) else None


def _pick(dock):
    r = _sel(dock)
    if not r: return
    kind, label, sub, key = r; wh = dock._wh; e = dock.eng
    if kind == "area":
        infos = wh.loops_in(key); _loops(dock, key, infos); dock._wh_go.config(text="Go to the area"); dock._wh_info.config(text="%s: %d loops. Pick one below and press Run loop." % (key, len(infos)))
    elif kind == "loop":
        pf = e.lib.paths.get(key) or next((p for p in e.lib.paths.values() if p.fname == key), None)
        _loops(dock, None, [wh.loop_info(pf)] if pf else []); dock._wh_go.config(text="Go to its start"); dock._wh_info.config(text=sub)
    elif kind == "mine":
        _loops(dock, None, [], mine=key); dock._wh_go.config(text="Go to its start"); dock._wh_info.config(text="Your own loop.")
    else:
        dock._wh_go.config(text="Go there"); _, nodes = e.find_places(key); nodes = nodes or set(e.net.find_named(key))
        reg = None
        for n in nodes:
            reg = W._region_of(e, n)
            if reg: break
        infos = wh.loops_in(reg) if reg in wh.areas() else []
        _loops(dock, reg, infos); dock._wh_info.config(text="%s%s" % (label, ("  -  loops around here: %s (%d)" % (reg, len(infos))) if infos else ""))


def _go(dock):
    r = _sel(dock); wh = dock._wh; e = dock.eng
    if not dock.app.sock: e.say("Connect first."); _status(dock); return
    if not r:
        lp = _loop(dock)
        if lp and lp[0] == "mp": wh.go_start(lp[1])
        _status(dock); return
    kind, label, sub, key = r
    if kind in ("quick", "place"): wh.go_place(key)
    elif kind == "area":
        infos = wh.loops_in(key)
        if infos: wh.go_start(infos[0]["pf"])
    elif kind == "loop":
        lp = _loop(dock)
        if lp: wh.go_start(lp[1])
    elif kind == "mine":
        e.run_route(key, loop=False)
    dock.refresh_now(); _status(dock)


def _loop(dock):
    i = dock._wh_ll.curselection()
    if i and i[0] < len(dock._wh_loops): return dock._wh_loops[i[0]]
    return dock._wh_loops[0] if len(dock._wh_loops) == 1 else None


def _run(dock):
    if not dock.app.sock: dock.eng.say("Connect first."); _status(dock); return
    lp = _loop(dock)
    if not lp: dock._wh_stat.config(text="Pick a loop in the list first."); return
    rep = bool(dock._wh_rep.get())
    if lp[0] == "mp": dock._wh.run_loop(lp[1], rep)
    else: dock._wh.run_mine(lp[1], rep)
    dock.refresh_now(); _status(dock)


def _start_only(dock):
    lp = _loop(dock)
    if lp and lp[0] == "mp": dock._wh.go_start(lp[1])
    elif lp: dock.eng.run_route(lp[1], loop=False)
    _status(dock)


def _map(dock):
    import apex_map
    lp = _loop(dock); w = apex_map.open_map(dock.eng, dock.winfo_toplevel())
    if not lp: return
    if lp[0] == "mp": w.show_script(lp[1])
    else: w.show_nodes(dock._wh.mine_nodes(lp[1]), "My loop: " + lp[1])


def _make(dock):
    import apex_map
    w = apex_map.open_map(dock.eng, dock.winfo_toplevel())
    if not w.build: w.toggle_build()
    dock._wh_stat.config(text="In the map window: click rooms in the order you want, then Save.")


def _delete(dock):
    lp = _loop(dock)
    if lp and lp[0] == "mine" and messagebox.askyesno("Delete loop", "Delete '%s'?" % lp[1], parent=dock.app): dock.eng.delete_route(lp[1]); _fill(dock)


def _show_near(dock):
    reg, infos = dock._wh.loops_here()
    if reg and infos: dock._wh_q.set(""); _loops(dock, reg, infos); dock._wh_info.config(text="Loops around here (%s). Pick one and press Run loop." % reg)


def refresh_where(dock):
    if not hasattr(dock, "_wh"): return
    reg, infos = dock._wh.loops_here()
    dock._wh_near.config(text=("You are in %s - %d loops here (click to list them)." % (reg, len(infos))) if infos else "")
    _status(dock)
