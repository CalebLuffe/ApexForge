"""apex_edit_ui: the Code editor window, the Map & route editor window, and the two small panel pages (Code, Edit) that open them."""
import re, time
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

BG, SEC, CELL, FG, DIM = "#2b2b2b", "#363636", "#1c1c1c", "#f0f0f0", "#a8a8a8"
GREEN, AMBER, RED, BLUE, OFF = "#2e9e4f", "#d99a00", "#c0392b", "#2f7fd0", "#444444"
MONO = ("Consolas", 11)
STATUS_COL = {"ok": "#7CFC00", "info": "#a8a8a8", "warn": AMBER, "error": "#ff6b5b"}

EXAMPLES = {
 "rest until healed": '''// rest until HP is back above a limit, then carry on
def rest_to(limit)
  while $hp_pct < $limit
    if not $resting
      send "rest"
    end
    wait 5
  end
end
call rest_to(90)
say "rested"''',
 "buff then wait": '''// cast a buff, wait for the reply, repeat when it wears off
while 1
  send "bles"
  waitfor "wear off" timeout 600
  say "bless ran out"
end''',
 "town loop": '''// bank, shop, back to the hunting script   (#run town_loop)
#goto bank
waitwalk
deposit all
#goto shop
waitwalk
sell all
#hunt Rhudaur
say "back to hunting"''',
 "react to low health": '''// #run low_hp   from a trigger on  "You are hurt"   (see the Triggers page)
if $hp_pct < 35 then
  alert "low health: $hp of $hpmax"
  sound "alarm"
  #off attack
  send "rest"
  waitfor "You feel rested" timeout 60
  #on attack
end''',
 "count kills": '''// remembered between sessions with @
set @kills_seen = @kills_seen + 1
say "kills counted so far: @kills_seen"'''}

KW = r"\b(?:set|if|elif|else|end|while|repeat|for|in|to|def|call|return|break|continue|exit|wait|waitfor|waitwalk|timeout|send|say|alert|sound|print|then|do|and|or|not|contains)\b"


def _style(win):
    st = ttk.Style(win)
    try: st.theme_use("clam")
    except tk.TclError: pass
    st.configure("Treeview", background=CELL, fieldbackground=CELL, foreground=FG, rowheight=20, borderwidth=0)
    st.map("Treeview", background=[("selected", BLUE)])
    st.configure("Treeview.Heading", background=SEC, foreground=FG)
    st.configure("TNotebook", background=BG, borderwidth=0); st.configure("TNotebook.Tab", background=SEC, foreground=FG, padding=(10, 4))
    st.map("TNotebook.Tab", background=[("selected", BLUE)])


def _btn(parent, text, cmd, color=None):
    return tk.Button(parent, text=text, command=cmd, bg=color or OFF, fg="white", relief="flat", bd=0, padx=8, pady=3, font=("Segoe UI", 9), activebackground="#555", activeforeground="white")


def _entry(parent, var, width=16):
    return tk.Entry(parent, textvariable=var, width=width, bg=CELL, fg="white", insertbackground="white", relief="flat")


def _listbox(parent, height=12, width=30):
    lb = tk.Listbox(parent, height=height, width=width, bg=CELL, fg=FG, font=("Consolas", 10), relief="flat", activestyle="none", selectbackground=BLUE, exportselection=False)
    return lb


def _toplevel(app, title, geom, key):
    old = getattr(app, key, None)
    if old is not None:
        try:
            if old.winfo_exists(): old.lift(); old.focus_force(); return None
        except Exception: pass
    w = tk.Toplevel(app); w.title(title); w.geometry(geom); w.configure(bg=BG); _style(w); setattr(app, key, w)
    return w


# ============================================================================================ code editor
class CodeEditor:
    def __init__(s, app, eng):
        s.app, s.eng, s.K = app, eng, eng.code
        s.win = _toplevel(app, "ApexForge - Code", "1100x720", "_code_win")
        if s.win is None: return
        w = s.win; s.cur = None; s.dirty = False; s._job = None
        left = tk.Frame(w, bg=BG); left.pack(side="left", fill="y", padx=6, pady=6)
        tk.Label(left, text="Scripts", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        s.lb = _listbox(left, 22, 26); s.lb.pack(fill="y", expand=True, pady=4); s.lb.bind("<<ListboxSelect>>", lambda e: s.pick())
        for txt, fn, col in (("New", s.new, GREEN), ("Rename", s.rename, None), ("Delete", s.delete, RED)): _btn(left, txt, fn, col).pack(fill="x", pady=1)
        s.ex = tk.Menubutton(left, text="Examples ▾", bg=OFF, fg="white", relief="flat", font=("Segoe UI", 9), activebackground="#555", activeforeground="white")
        m = tk.Menu(s.ex, tearoff=0, bg=SEC, fg=FG); s.ex.configure(menu=m)
        for k in EXAMPLES: m.add_command(label=k, command=lambda k=k: s.example(k))
        s.ex.pack(fill="x", pady=(8, 1))
        right = tk.Frame(w, bg=BG); right.pack(side="left", fill="both", expand=True, padx=(0, 6), pady=6)
        bar = tk.Frame(right, bg=BG); bar.pack(fill="x")
        s.name_lbl = tk.Label(bar, text="(no script)", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")); s.name_lbl.pack(side="left")
        _btn(bar, "Stop all", s.stop, RED).pack(side="right", padx=2); _btn(bar, "Run", s.run, GREEN).pack(side="right", padx=2)
        s.args = tk.StringVar(); _entry(bar, s.args, 18).pack(side="right", padx=2); tk.Label(bar, text="words:", bg=BG, fg=DIM).pack(side="right")
        _btn(bar, "Save  Ctrl+S", s.save, BLUE).pack(side="right", padx=8); _btn(bar, "Check", s.check).pack(side="right", padx=2)
        ed = tk.Frame(right, bg=CELL); ed.pack(fill="both", expand=True, pady=4)
        s.nums = tk.Text(ed, width=4, bg="#232323", fg="#777", font=MONO, relief="flat", state="disabled", takefocus=0, cursor="arrow"); s.nums.pack(side="left", fill="y")
        s.t = tk.Text(ed, bg=CELL, fg=FG, insertbackground="white", font=MONO, relief="flat", undo=True, wrap="none", tabs=("2c",)); sb = tk.Scrollbar(ed, command=s._yview)
        s.t.configure(yscrollcommand=lambda a, b: (sb.set(a, b), s.nums.yview_moveto(a))); sb.pack(side="right", fill="y"); s.t.pack(side="left", fill="both", expand=True)
        for tag, col in (("kw", "#6cb6ff"), ("str", "#a5d6a7"), ("var", "#ffcc80"), ("com", "#777777"), ("hash", "#ce93d8")): s.t.tag_configure(tag, foreground=col)
        s.t.tag_configure("err", background="#5c1f1f"); s.t.tag_raise("sel")
        s.t.bind("<KeyRelease>", lambda e: s.changed()); w.bind("<Control-s>", lambda e: (s.save(), "break")[1]); s.t.bind("<Control-Return>", lambda e: (s.run(), "break")[1])
        s.status = tk.Label(right, text="", bg=BG, fg=DIM, anchor="w", font=("Segoe UI", 9)); s.status.pack(fill="x")
        low = tk.Frame(right, bg=BG); low.pack(fill="x")
        lf = tk.LabelFrame(low, text=" Output ", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")); lf.pack(side="left", fill="both", expand=True)
        s.out = tk.Text(lf, height=8, bg=CELL, fg=FG, font=("Consolas", 9), relief="flat", state="disabled"); s.out.pack(fill="both", expand=True, padx=4, pady=4)
        vf = tk.LabelFrame(low, text=" Variables / running ", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")); vf.pack(side="left", fill="both", padx=(6, 0))
        s.vars = tk.Text(vf, height=8, width=34, bg=CELL, fg=FG, font=("Consolas", 9), relief="flat", state="disabled"); s.vars.pack(fill="both", expand=True, padx=4, pady=4)
        s.fill(); s.help_text(); s._ver = None; w.protocol("WM_DELETE_WINDOW", s.close); s.beat()
        if s.K.scripts: s.select_name(sorted(s.K.scripts)[0])

    def _yview(s, *a): s.t.yview(*a); s.nums.yview(*a)
    def help_text(s):
        s.status.config(text="Triggers and aliases run a script with  #run name words ;  typed:  /code name words .  Ctrl+Enter runs, Ctrl+S saves.  Lines that are not keywords are game commands.")
    def fill(s):
        s.lb.delete(0, "end")
        for n in sorted(s.K.scripts): s.lb.insert("end", ("✖ " if n in s.K.errors else "  ") + n)
        s.names = sorted(s.K.scripts)
    def pick(self):
        i = self.lb.curselection()
        if i and i[0] < len(self.names): self.select_name(self.names[i[0]])
    def select_name(s, name):
        if s.dirty and s.cur and not messagebox.askyesno("Unsaved changes", "Throw away your changes to '%s'?" % s.cur, parent=s.win):
            s.lb.selection_clear(0, "end")
            if s.cur in s.names: s.lb.selection_set(s.names.index(s.cur))
            return
        s.cur = name; s.t.delete("1.0", "end"); s.t.insert("1.0", s.K.scripts.get(name, "")); s.t.edit_reset(); s.dirty = False
        s.name_lbl.config(text=name); s.lb.selection_clear(0, "end")
        if name in s.names: s.lb.selection_set(s.names.index(name))
        s.paint(); s.check(quiet=True)
    def new(s):
        n = simpledialog.askstring("New script", "Name (letters, digits, _):", parent=s.win)
        if not n: return
        n = re.sub(r"[^A-Za-z0-9_]", "_", n.strip())
        if n in s.K.scripts: s.select_name(n); return
        s.K.set_script(n, "// %s\n" % n); s.fill(); s.select_name(n)
    def example(s, key):
        n = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_"); i = 2; base = n
        while n in s.K.scripts: n = "%s_%d" % (base, i); i += 1
        s.K.set_script(n, EXAMPLES[key]); s.fill(); s.select_name(n)
    def rename(s):
        if not s.cur: return
        n = simpledialog.askstring("Rename", "New name:", initialvalue=s.cur, parent=s.win)
        if not n or n == s.cur or n in s.K.scripts: return
        n = re.sub(r"[^A-Za-z0-9_]", "_", n.strip()); text = s.K.scripts[s.cur]; s.K.delete_script(s.cur); s.K.set_script(n, text); s.fill(); s.cur = None; s.dirty = False; s.select_name(n)
    def delete(s):
        if s.cur and messagebox.askyesno("Delete", "Delete script '%s'?" % s.cur, parent=s.win):
            s.K.delete_script(s.cur); s.cur = None; s.dirty = False; s.t.delete("1.0", "end"); s.fill(); s.name_lbl.config(text="(no script)")
    def save(s):
        if not s.cur: return
        s.K.set_script(s.cur, s.t.get("1.0", "end-1c")); s.dirty = False; s.name_lbl.config(text=s.cur); s.fill(); s.lb.selection_set(s.names.index(s.cur)) if s.cur in s.names else None; s.check()
    def changed(s):
        s.dirty = True; s.name_lbl.config(text=(s.cur or "") + " *"); s.lines()
        if s._job: s.win.after_cancel(s._job)
        s._job = s.win.after(500, lambda: (s.paint(), s.check(quiet=True)))
    def lines(s):
        n = int(s.t.index("end-1c").split(".")[0]); s.nums.config(state="normal"); s.nums.delete("1.0", "end"); s.nums.insert("1.0", "\n".join(str(i) for i in range(1, n + 1))); s.nums.config(state="disabled"); s.nums.yview_moveto(s.t.yview()[0])
    def paint(s):
        t = s.t
        for tag in ("kw", "str", "var", "com", "hash"): t.tag_remove(tag, "1.0", "end")
        text = t.get("1.0", "end-1c")
        for m in re.finditer(r"^[ \t]*//.*$", text, re.M): t.tag_add("com", "1.0+%dc" % m.start(), "1.0+%dc" % m.end())
        for m in re.finditer(r"^[ \t]*#.*$", text, re.M): t.tag_add("hash", "1.0+%dc" % m.start(), "1.0+%dc" % m.end())
        for m in re.finditer(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", text): t.tag_add("str", "1.0+%dc" % m.start(), "1.0+%dc" % m.end())
        for m in re.finditer(r"[$@][A-Za-z_]\w*|\$\{[^}]*\}", text): t.tag_add("var", "1.0+%dc" % m.start(), "1.0+%dc" % m.end())
        for m in re.finditer(KW, text, re.I):
            ls = text.rfind("\n", 0, m.start()) + 1; first = text[ls:m.start()].strip() == ""
            if first or m.group(0).lower() in ("then", "do", "in", "to", "timeout", "and", "or", "not", "contains"): t.tag_add("kw", "1.0+%dc" % m.start(), "1.0+%dc" % m.end())
        s.lines()
    def check(s, quiet=False):
        import apex_code
        s.t.tag_remove("err", "1.0", "end"); errs = apex_code.check(s.t.get("1.0", "end-1c"))
        if errs:
            m = re.match(r"line (\d+)", errs[0])
            if m: s.t.tag_add("err", "%s.0" % m.group(1), "%s.end" % m.group(1)); s.t.see("%s.0" % m.group(1)) if not quiet else None
            s.status.config(text="✖ " + errs[0], fg="#ff6b5b")
        else: s.status.config(text="✔ no syntax errors" if not quiet else s.status.cget("text") if s.status.cget("fg") == DIM else "✔ no syntax errors", fg=GREEN)
        return not errs
    def run(s):
        if not s.cur: return
        if s.dirty: s.save()
        if s.check(): s.K.run(s.cur, s.args.get(), force=False)
    def stop(s): s.K.stop(None)
    def beat(s):
        try:
            if not s.win.winfo_exists(): return
        except Exception: return
        K = s.K
        if s._ver != K.version:
            s._ver = K.version; s.out.config(state="normal"); s.out.delete("1.0", "end")
            s.out.insert("end", "\n".join("%s  [%s] %s" % (time.strftime("%H:%M:%S", time.localtime(a)), b, c) for a, b, c in list(K.log)[-60:])); s.out.see("end"); s.out.config(state="disabled")
        v = ["running: " + (", ".join(K.running()) or "nothing"), ""]
        v += ["$%s = %s" % (k, _show(x)) for k, x in sorted(K.vars.items())[:30]] + [""] + ["@%s = %s" % (k, _show(x)) for k, x in sorted(K.pvars.items())[:30]]
        s.vars.config(state="normal"); s.vars.delete("1.0", "end"); s.vars.insert("end", "\n".join(v)); s.vars.config(state="disabled")
        s.win.after(700, s.beat)
    def close(s):
        if s.dirty and s.cur and messagebox.askyesno("Unsaved changes", "Save '%s' before closing?" % s.cur, parent=s.win): s.save()
        if s._job:
            try: s.win.after_cancel(s._job)
            except Exception: pass
        s.app._code_win = None; s.win.destroy()


def _show(v):
    import apex_code; return apex_code.show(v)


# ============================================================================================ map & route editor
class MapEditor:
    def __init__(s, app, eng):
        s.app, s.eng, s.M = app, eng, eng.mapedit
        s.win = _toplevel(app, "ApexForge - Maps, rooms and routes", "1200x760", "_edit_win")
        if s.win is None: return
        nb = ttk.Notebook(s.win); nb.pack(fill="both", expand=True, padx=6, pady=6); s.nb = nb
        s.rooms_tab = tk.Frame(nb, bg=BG); s.routes_tab = tk.Frame(nb, bg=BG); s.scripts_tab = tk.Frame(nb, bg=BG)
        nb.add(s.rooms_tab, text="Learned rooms"); nb.add(s.routes_tab, text="My routes"); nb.add(s.scripts_tab, text="Scripts vs the map")
        s.build_rooms(); s.build_routes(); s.build_scripts(); s.win.protocol("WM_DELETE_WINDOW", s.close)
        bar = tk.Frame(s.win, bg=BG); bar.pack(fill="x", padx=6, pady=(0, 6))
        s.note = tk.Label(bar, text="", bg=BG, fg=DIM, anchor="w", font=("Segoe UI", 9)); s.note.pack(side="left", fill="x", expand=True)
        _btn(bar, "Undo last change", s.undo, OFF).pack(side="right")

    def say(s, text, ok=True):
        if hasattr(s, "note"): s.note.config(text=text, fg=GREEN if ok else "#ff6b5b")
    def undo(s):
        if s.M.undo(): s.refresh_all(); s.say("Undone.")
        else: s.say("Nothing to undo.", False)
    def refresh_all(s): s.fill_rooms(); s.fill_routes(); s.fill_scripts()
    def close(s):
        if getattr(s, "_sjob", None):
            try: s.win.after_cancel(s._sjob)
            except Exception: pass
        s.app._edit_win = None; s.win.destroy()

    # ---- rooms
    def build_rooms(s):
        f = s.rooms_tab; left = tk.Frame(f, bg=BG); left.pack(side="left", fill="both", padx=6, pady=6)
        top = tk.Frame(left, bg=BG); top.pack(fill="x"); s.rq = tk.StringVar(); e = _entry(top, s.rq, 22); e.pack(side="left"); e.bind("<KeyRelease>", lambda ev: s.fill_rooms())
        s.dup = tk.BooleanVar(value=False); tk.Checkbutton(top, text="only same-name rooms (merge candidates)", variable=s.dup, command=s.fill_rooms, bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG).pack(side="left", padx=8)
        s.rlb = ttk.Treeview(left, columns=("title", "exits", "out", "in", "flag"), show="headings", height=24, selectmode="extended")
        for c, w_, t in (("title", 230, "Room"), ("exits", 110, "Exits seen"), ("out", 40, "Out"), ("in", 40, "In"), ("flag", 70, "")): s.rlb.heading(c, text=t); s.rlb.column(c, width=w_, anchor="w")
        s.rlb.pack(fill="both", expand=True, pady=4); s.rlb.bind("<<TreeviewSelect>>", lambda ev: s.pick_room())
        right = tk.Frame(f, bg=BG); right.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        s.rtitle = tk.Label(right, text="(select a room)", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w"); s.rtitle.pack(fill="x")
        row = tk.Frame(right, bg=BG); row.pack(fill="x", pady=4)
        for txt, fn, col in (("Rename...", s.rename_room, None), ("Merge into...", s.merge_room, BLUE), ("Mark ambiguous / clear", s.flag_room, None), ("Delete room", s.delete_room, RED), ("Tidy orphans", s.tidy, None)): _btn(row, txt, fn, col).pack(side="left", padx=2)
        tk.Label(right, text="Exits that lead OUT of this room", bg=BG, fg=DIM, anchor="w").pack(fill="x")
        s.elb = ttk.Treeview(right, columns=("move", "to"), show="headings", height=8); s.elb.heading("move", text="Exit"); s.elb.heading("to", text="Leads to"); s.elb.column("move", width=60); s.elb.column("to", width=360); s.elb.pack(fill="x", pady=2)
        row = tk.Frame(right, bg=BG); row.pack(fill="x", pady=2)
        _btn(row, "Add / change exit...", s.add_edge, GREEN).pack(side="left", padx=2); _btn(row, "Delete exit", s.del_edge, RED).pack(side="left", padx=2)
        tk.Label(right, text="Rooms whose exits lead INTO this room", bg=BG, fg=DIM, anchor="w").pack(fill="x", pady=(8, 0))
        s.ilb = ttk.Treeview(right, columns=("from", "move"), show="headings", height=7); s.ilb.heading("from", text="From room"); s.ilb.heading("move", text="Exit"); s.ilb.column("from", width=360); s.ilb.column("move", width=60); s.ilb.pack(fill="x", pady=2)
        tk.Label(right, text="Rooms are made by walking (Roam, following, you). Rename fixes how a room is shown; Merge joins the same room that was seen twice\n(for example after its description changed); Mark ambiguous tells routing not to trust it.", bg=BG, fg=DIM, justify="left", anchor="w", wraplength=520).pack(fill="x", pady=8)
        s.fill_rooms()
    def sel_rooms(s): return list(s.rlb.selection())
    def fill_rooms(s):
        M = s.M; keep = s.sel_rooms(); s.rlb.delete(*s.rlb.get_children())
        dups = {x for g in M.duplicates() for x in g} if s.dup.get() else None
        for sg, title, ex, o, i, bad in M.rooms(s.rq.get()):
            if dups is not None and sg not in dups: continue
            s.rlb.insert("", "end", iid=sg, values=(title, ex, o, i, "ambiguous" if bad else ""))
        for k in keep:
            if s.rlb.exists(k): s.rlb.selection_add(k)
        s.say("%d learned room(s), %d name(s) seen more than once." % (len(M.rooms()), len(M.duplicates())))
    def pick_room(s):
        sel = s.sel_rooms(); s.elb.delete(*s.elb.get_children()); s.ilb.delete(*s.ilb.get_children())
        if len(sel) != 1: s.rtitle.config(text="(%d rooms selected)" % len(sel) if sel else "(select a room)"); return
        sg = sel[0]; s.rtitle.config(text="%s    [%s]" % (s.M.title_of(sg), s.M.exits_text(sg) or "no exits recorded"))
        o, i = s.M.edges_of(sg)
        for m, b, t in o: s.elb.insert("", "end", iid="o:" + m, values=(m, t + "   [" + s.M.exits_text(b) + "]"))
        for a, t, m in i: s.ilb.insert("", "end", values=(t + "   [" + s.M.exits_text(a) + "]", m))
    def one(s):
        sel = s.sel_rooms()
        if len(sel) != 1: s.say("Select one room first.", False); return None
        return sel[0]
    def rename_room(s):
        sg = s.one()
        if not sg: return
        n = simpledialog.askstring("Rename room", "Show this room as:", initialvalue=s.M.title_of(sg), parent=s.win)
        if n and s.M.rename(sg, n): s.fill_rooms(); s.rlb.selection_set(sg); s.pick_room(); s.say("Renamed.")
    def merge_room(s):
        sel = s.sel_rooms()
        if len(sel) == 2: drop, keep = sel
        elif len(sel) == 1:
            others = [r for r in s.M.rooms(s.M.title_of(sel[0])) if r[0] != sel[0]]
            if not others: s.say("Select the two rooms to merge (Ctrl+click), or one that has a same-name twin.", False); return
            drop, keep = sel[0], others[0][0]
        else: s.say("Select two rooms with the same name (Ctrl+click).", False); return
        if not messagebox.askyesno("Merge rooms", "Make\n   %s  [%s]\nthe same room as\n   %s  [%s]\n(the first one disappears, its exits move to the second)?" % (s.M.title_of(drop), s.M.exits_text(drop), s.M.title_of(keep), s.M.exits_text(keep)), parent=s.win): return
        r = s.M.merge(drop, keep)
        if r is None: s.say("Could not merge those.", False); return
        s.fill_rooms(); s.say("Merged: %d link(s) moved%s." % (r[0], ("; %d conflict(s) kept as they were: %s" % (len(r[1]), ", ".join("%s: %s vs %s" % c for c in r[1][:3]))) if r[1] else ""))
    def flag_room(s):
        sg = s.one()
        if sg: s.say("Marked ambiguous." if s.M.toggle_bad(sg) else "Ambiguous mark cleared."); s.fill_rooms(); s.rlb.selection_set(sg)
    def delete_room(s):
        sel = s.sel_rooms()
        if sel and messagebox.askyesno("Delete", "Delete %d room(s) and every exit that leads to them?" % len(sel), parent=s.win):
            n = sum(s.M.delete_room(x) for x in sel); s.fill_rooms(); s.pick_room(); s.say("Deleted (%d link(s) removed). Undo is available." % n)
    def tidy(s):
        n = len(s.M.orphans())
        if not n: s.say("Nothing to tidy: every learned room is linked, or was seen in the last 14 days."); return
        if messagebox.askyesno("Tidy orphans", "%d learned room(s) have no exits to or from them and were not seen in the last 14 days. They only slow things down.\n\nRemove them? (Undo is available.)" % n, parent=s.win):
            k = s.M.prune_orphans(); s.fill_rooms(); s.say("Removed %d orphan room(s). Undo brings them back." % k)
    def add_edge(s):
        sg = s.one()
        if not sg: return
        mv = simpledialog.askstring("Exit", "Exit direction (n s e w ne nw se sw u d):", parent=s.win)
        if not mv: return
        q = simpledialog.askstring("Leads to", "Part of the destination room's name:", parent=s.win)
        if not q: return
        c = [r for r in s.M.rooms(q) if r[0] != sg or True]
        if not c: s.say("No learned room matches '%s'." % q, False); return
        dest = c[0][0]
        if len(c) > 1:
            pick = simpledialog.askinteger("Which room?", "\n".join("%d  %s [%s]" % (i + 1, r[1], r[2]) for i, r in enumerate(c[:12])) + "\n\nNumber:", parent=s.win, minvalue=1, maxvalue=min(12, len(c)))
            if not pick: return
            dest = c[pick - 1][0]
        if s.M.set_edge(sg, mv, dest): s.pick_room(); s.say("Exit saved (the way back was added if it was missing).")
        else: s.say("Not a valid exit direction.", False)
    def del_edge(s):
        sg = s.one(); sel = s.elb.selection()
        if sg and sel and s.M.del_edge(sg, sel[0][2:]): s.pick_room(); s.say("Exit deleted.")

    # ---- routes
    def build_routes(s):
        f = s.routes_tab; left = tk.Frame(f, bg=BG); left.pack(side="left", fill="y", padx=6, pady=6)
        s.rtl = _listbox(left, 24, 28); s.rtl.pack(fill="y", expand=True); s.rtl.configure(selectmode="extended"); s.rtl.bind("<<ListboxSelect>>", lambda e: s.pick_route())
        for txt, fn, col in (("New", s.new_route, GREEN), ("Rename", s.rename_route, None), ("Copy", s.copy_route, None), ("Join selected", s.join_routes, BLUE), ("Delete", s.del_route, RED)): _btn(left, txt, fn, col).pack(fill="x", pady=1)
        right = tk.Frame(f, bg=BG); right.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        s.rname = tk.Label(right, text="(select a route)", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w"); s.rname.pack(fill="x")
        s.rstart = tk.Label(right, text="", bg=BG, fg=DIM, anchor="w"); s.rstart.pack(fill="x")
        s.rtext = tk.Text(right, height=22, bg=CELL, fg=FG, insertbackground="white", font=MONO, relief="flat", undo=True); s.rtext.pack(fill="both", expand=True, pady=4)
        row = tk.Frame(right, bg=BG); row.pack(fill="x")
        _btn(row, "Save changes", s.save_route, BLUE).pack(side="left", padx=2); _btn(row, "Start = the room I'm in now", s.start_here).pack(side="left", padx=2)
        _btn(row, "Walk it now", lambda: s.run_route(False)).pack(side="left", padx=2); _btn(row, "Loop it", lambda: s.run_route(True)).pack(side="left", padx=2)
        tk.Label(right, text="One command per line (or separated by ;). A route recorded or saved with a start room walks there first, from wherever you are.", bg=BG, fg=DIM, anchor="w", wraplength=640, justify="left").pack(fill="x", pady=4)
        s.fill_routes()
    def fill_routes(s):
        s.rtl.delete(0, "end"); s.rnames = s.M.routes()
        for n in s.rnames: s.rtl.insert("end", "%s  (%d)%s" % (n, len(s.eng.routes[n]), "  ⚑" if s.M.route_start(n) else ""))
    def cur_route(s):
        i = s.rtl.curselection(); return s.rnames[i[0]] if len(i) == 1 and i[0] < len(s.rnames) else None
    def pick_route(s):
        n = s.cur_route()
        if not n: return
        s.rname.config(text=n); s.rstart.config(text=("starts in: " + s.M.route_start(n)) if s.M.route_start(n) else "no start room recorded: it runs from wherever you stand")
        s.rtext.delete("1.0", "end"); s.rtext.insert("1.0", s.M.route_text(n))
    def new_route(s):
        n = simpledialog.askstring("New route", "Route name:", parent=s.win)
        if n and n.strip() not in s.eng.routes and s.M.set_route(n.strip(), "look"): s.fill_routes(); s.say("Route created; edit its commands and save.")
    def save_route(s):
        n = s.cur_route()
        if n and s.M.set_route(n, s.rtext.get("1.0", "end-1c")): s.fill_routes(); s.rtl.selection_set(s.rnames.index(n)); s.say("Saved '%s'." % n)
        elif n: s.say("A route needs at least one command.", False)
    def rename_route(s):
        n = s.cur_route()
        if not n: return
        new = simpledialog.askstring("Rename route", "New name:", initialvalue=n, parent=s.win)
        if new and s.M.rename_route(n, new.strip()): s.fill_routes(); s.say("Renamed.")
        elif new: s.say("That name is taken.", False)
    def copy_route(s):
        n = s.cur_route()
        if not n: return
        new = simpledialog.askstring("Copy route", "Name for the copy:", initialvalue=n + "_copy", parent=s.win)
        if new and s.M.copy_route(n, new.strip()): s.fill_routes(); s.say("Copied.")
    def join_routes(s):
        sel = [s.rnames[i] for i in s.rtl.curselection()]
        if len(sel) < 2: s.say("Select two or more routes (Ctrl+click) in the order to join.", False); return
        new = simpledialog.askstring("Join routes", "Name for the joined route (%s):" % " + ".join(sel), parent=s.win)
        if new and s.M.merge_routes(sel, new.strip()): s.fill_routes(); s.say("Joined into '%s'." % new)
    def del_route(s):
        n = s.cur_route()
        if n and messagebox.askyesno("Delete", "Delete route '%s'?" % n, parent=s.win): s.M.delete_route(n); s.fill_routes(); s.rtext.delete("1.0", "end"); s.say("Deleted (Undo is available).")
    def start_here(s):
        n = s.cur_route()
        if n and s.M.set_route_start_here(n): s.pick_route(); s.fill_routes(); s.say("The route now starts in: %s" % s.M.route_start(n))
        else: s.say("The client doesn't know which room you're in yet.", False)
    def run_route(s, loop):
        n = s.cur_route()
        if n: s.eng.run_route(n, None, loop=loop); s.say("Started '%s'." % n)

    # ---- scripts vs map
    def build_scripts(s):
        f = s.scripts_tab; left = tk.Frame(f, bg=BG); left.pack(side="left", fill="both", padx=6, pady=6)
        top = tk.Frame(left, bg=BG); top.pack(fill="x"); s.sq = tk.StringVar(); e = _entry(top, s.sq, 22); e.pack(side="left"); e.bind("<KeyRelease>", lambda ev: s.fill_scripts())
        s.bad_only = tk.BooleanVar(value=False); tk.Checkbutton(top, text="only scripts with problems", variable=s.bad_only, command=s.fill_scripts, bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG).pack(side="left", padx=8)
        s.slb = ttk.Treeview(left, columns=("name", "err", "warn"), show="headings", height=24); s.slb.heading("name", text="Script"); s.slb.heading("err", text="Errors"); s.slb.heading("warn", text="Unknown rooms")
        s.slb.column("name", width=300); s.slb.column("err", width=60); s.slb.column("warn", width=100); s.slb.pack(fill="both", expand=True, pady=4); s.slb.bind("<<TreeviewSelect>>", lambda e: s.pick_script())
        right = tk.Frame(f, bg=BG); right.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        s.sname = tk.Label(right, text="(select a script)", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w"); s.sname.pack(fill="x")
        s.stl = ttk.Treeview(right, columns=("i", "room", "act", "msg"), show="headings", height=20)
        for c, w_, t in (("i", 40, "#"), ("room", 220, "Room"), ("act", 120, "Action"), ("msg", 330, "Problem")): s.stl.heading(c, text=t); s.stl.column(c, width=w_)
        for k, col in STATUS_COL.items(): s.stl.tag_configure(k, foreground=col)
        s.stl.pack(fill="both", expand=True, pady=4)
        row = tk.Frame(right, bg=BG); row.pack(fill="x")
        _btn(row, "Copy to my routes (editable)", s.to_route, BLUE).pack(side="left", padx=2); _btn(row, "Show on the map", s.on_map, GREEN).pack(side="left", padx=2)
        tk.Label(right, text="Scripts from MegaMUD are never changed. 'Copy to my routes' makes an editable route from one. Red = the map says that step cannot work; amber = the room is not on the map yet\n(walk there once, or use Roam / follow, and it fills in).", bg=BG, fg=DIM, anchor="w", wraplength=640, justify="left").pack(fill="x", pady=4)
        s.srows = {}; s.fill_scripts()
    def fill_scripts(s):
        """List the scripts at once, then check them against the map a slice at a time, so a library of thousands never freezes the window."""
        if getattr(s, "_sjob", None):
            try: s.win.after_cancel(s._sjob)
            except Exception: pass
            s._sjob = None
        s.slb.delete(*s.slb.get_children()); q = s.sq.get().strip().lower()
        if not s.eng.nav(): s.say("The map isn't loaded.", False); return
        todo = [pf for pf in sorted(s.eng.lib.paths.values(), key=lambda p: p.label.lower()) if not q or q in pf.label.lower()][:600]
        only = s.bad_only.get(); s._sdone = 0
        def step():
            s._sjob = None
            try:
                if not s.win.winfo_exists(): return
            except Exception: return
            t0 = time.time()
            while todo and time.time() - t0 < 0.03:                    # ~30 ms of work, then let the window breathe
                pf = todo.pop(0); c = s.M.summary(pf); s._sdone += 1
                if only and not c["error"]: continue
                s.slb.insert("", "end", iid=getattr(pf, "fname", None) or pf.label, values=(pf.label, c["error"] or "", c["warn"] or ""))
            if todo: s.say("Checking scripts against the map... %d done, %d to go." % (s._sdone, len(todo))); s._sjob = s.win.after(10, step)
            else: s.say("Checked %d script(s)." % s._sdone)
        step()
    def cur_pf(s):
        sel = s.slb.selection()
        if not sel: return None
        for pf in s.eng.lib.paths.values():
            if (getattr(pf, "fname", None) or pf.label) == sel[0]: return pf
    def pick_script(s):
        pf = s.cur_pf(); s.stl.delete(*s.stl.get_children())
        if not pf: return
        rows = s.M.step_report(pf); c = s.M.summary(pf, rows); s.sname.config(text="%s    %d ok, %d errors, %d unknown rooms" % (pf.label, c["ok"], c["error"], c["warn"]))
        for r in rows: s.stl.insert("", "end", values=(r["i"], r["room"], r["action"], r["msg"]), tags=(r["status"],))
    def to_route(s):
        pf = s.cur_pf()
        if pf and s.M.script_to_route(pf): s.fill_routes(); s.say("Copied to My routes as '%s'." % pf.label)
        elif pf: s.say("A route called '%s' already exists." % pf.label, False)
    def on_map(s):
        pf = s.cur_pf()
        if pf:
            import apex_map
            w = apex_map.open_map(s.eng, s.app)
            try: w.show_script(pf)
            except Exception as ex: s.say("map: %s" % ex, False)


# ============================================================================================ panel pages
def build_code(dock, fr):
    import apex_dock as D
    K = dock.eng.code
    if K is None: tk.Label(fr, text="The scripting module is not loaded.", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    tk.Label(fr, text="Scripts: variables, if / while / repeat / for, functions, wait / waitfor.\nRun them from triggers and aliases with  #run name words .", bg=D.BG, fg=D.DIM, font=D.FONTS, justify="left", wraplength=330).pack(anchor="w", padx=8, pady=6)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=6)
    _btn(row, "Open the Code editor", lambda: CodeEditor(dock.app, dock.eng), D.BLUE).pack(side="left", padx=2); _btn(row, "Stop all scripts", lambda: K.stop(None), D.RED).pack(side="left", padx=2)
    dock._cd_sum = tk.Label(fr, text="", bg=D.BG, fg=D.FG, font=D.FONTS, justify="left", anchor="w", wraplength=330); dock._cd_sum.pack(fill="x", padx=8, pady=6)
    dock._cd_log = tk.Text(fr, height=16, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", state="disabled"); dock._cd_log.pack(fill="both", expand=True, padx=6, pady=4); dock._cd_ver = None
    tk.Label(fr, text="Typed:  /code name words   /set $x = 5   /eval expr   /vars   /stopcode", bg=D.BG, fg=D.DIM, font=D.FONTS).pack(anchor="w", padx=8)


def refresh_code(dock):
    K = dock.eng.code
    if K is None or not hasattr(dock, "_cd_sum"): return
    bad = ", ".join("%s (%s)" % (n, e) for n, e in list(K.errors.items())[:3])
    dock._cd_sum.config(text="%d script(s)   running: %s%s" % (len(K.scripts), ", ".join(K.running()) or "nothing", ("\nErrors: " + bad) if bad else ""))
    if dock._cd_ver != K.version:
        dock._cd_ver = K.version; t = dock._cd_log; t.config(state="normal"); t.delete("1.0", "end")
        t.insert("end", "\n".join("%s [%s] %s" % (time.strftime("%H:%M:%S", time.localtime(a)), b, c) for a, b, c in list(K.log)[-40:])); t.see("end"); t.config(state="disabled")


def build_edit(dock, fr):
    import apex_dock as D
    M = dock.eng.mapedit
    if M is None: tk.Label(fr, text="The map editor is not loaded.", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    tk.Label(fr, text="Edit what the client has learned: rename, merge and delete rooms, change exits, edit and join your routes, and test every MegaMUD script against the map.", bg=D.BG, fg=D.DIM, font=D.FONTS, justify="left", wraplength=330).pack(anchor="w", padx=8, pady=6)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=6)
    _btn(row, "Open the map & route editor", lambda: MapEditor(dock.app, dock.eng), D.BLUE).pack(side="left", padx=2)
    _btn(row, "Open the map view", lambda: __import__("apex_map").open_map(dock.eng, dock.app)).pack(side="left", padx=2)
    dock._ed_sum = tk.Label(fr, text="", bg=D.BG, fg=D.FG, font=D.FONTS, justify="left", anchor="w", wraplength=330); dock._ed_sum.pack(fill="x", padx=8, pady=8)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=6)
    _btn(row, "Check all scripts now", lambda: _check_all(dock)).pack(side="left", padx=2)
    dock._ed_txt = tk.Text(fr, height=18, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", state="disabled"); dock._ed_txt.pack(fill="both", expand=True, padx=6, pady=6)


def _check_all(dock):
    """Check every script against the map in slices (a big library used to freeze the window)."""
    e = dock.eng; M = e.mapedit
    if not e.nav(): return
    todo = sorted(e.lib.paths.values(), key=lambda p: p.label.lower()); lines = []; st = {"bad": 0, "n": 0}; t = dock._ed_txt
    def show(done):
        t.config(state="normal"); t.delete("1.0", "end")
        head = ("Checking... %d of %d" % (st["n"], st["n"] + len(todo))) if not done else ""
        body = ("%d script(s) have steps the map says cannot work:\n\n" % st["bad"] + "\n".join(lines[:200])) if st["bad"] else ("Every checked step of every script matches the map." if done else "")
        t.insert("end", (head + "\n\n" if head else "") + body); t.config(state="disabled")
    def step():
        try:
            if not t.winfo_exists(): return
        except Exception: return
        t0 = time.time()
        while todo and time.time() - t0 < 0.03:
            pf = todo.pop(0); st["n"] += 1; c = M.summary(pf)
            if c["error"]: st["bad"] += 1; lines.append("%-34s %d error(s), %d unknown room(s)" % (pf.label[:34], c["error"], c["warn"]))
        show(not todo)
        if todo: t.after(10, step)
    step()


def refresh_edit(dock):
    e = dock.eng; M = e.mapedit
    if M is None or not hasattr(dock, "_ed_sum"): return
    dock._ed_sum.config(text="%d learned room(s), %d same-name pair(s) to look at, %d route(s), %d script(s) loaded.   Undo steps: %d" % (len(M.rooms()), len(M.duplicates()), len(e.routes), len(e.lib.paths) if e.nav() else 0, len(M.undo_stack)))


# ============================================================================================ equipment (apex_needs)
class RuleEditor:
    """Add or change one equipment rule."""
    FIELDS = (("id", "Short id", "boat"), ("label", "Shown as", "a boat"), ("any", "Items that satisfy it (comma list)", "wooden skiff, log raft"),
              ("step", "Needed when a step matches (regex, optional)", r"\b(skiff|boat)\b"), ("room", "Needed in rooms named (regex, optional)", r"\b(river|lake)\b"), ("buy", "Where to get it (note)", ""))
    def __init__(s, app, eng, rule=None, done=None):
        s.eng, s.done = eng, done; w = tk.Toplevel(app); s.win = w; w.title("Equipment rule"); w.configure(bg=BG); w.geometry("560x420"); s.vars = {}
        rule = rule or {"severity": "warn"}
        for i, (k, lab, ex) in enumerate(s.FIELDS):
            tk.Label(w, text=lab, bg=BG, fg=FG, anchor="w").grid(row=i, column=0, sticky="w", padx=8, pady=(8, 0)); v = tk.StringVar(value=", ".join(rule.get("any", [])) if k == "any" else rule.get(k, ""))
            e = tk.Entry(w, textvariable=v, bg=CELL, fg="white", insertbackground="white", relief="flat", width=60); e.grid(row=i, column=1, sticky="ew", padx=8, pady=(8, 0)); s.vars[k] = v
            if k == "id" and rule.get("id"): e.config(state="disabled")
        s.sev = tk.StringVar(value=rule.get("severity", "warn")); r = len(s.FIELDS)
        tk.Label(w, text="If missing", bg=BG, fg=FG).grid(row=r, column=0, sticky="w", padx=8, pady=8)
        f = tk.Frame(w, bg=BG); f.grid(row=r, column=1, sticky="w")
        for val, txt in (("block", "block: never go / refuse to start"), ("warn", "warn: say so (roaming keeps away)")): tk.Radiobutton(f, text=txt, value=val, variable=s.sev, bg=BG, fg=FG, selectcolor=CELL, activebackground=BG, activeforeground=FG).pack(anchor="w")
        s.msg = tk.Label(w, text="", bg=BG, fg="#ff6b5b", wraplength=520, justify="left"); s.msg.grid(row=r + 1, column=0, columnspan=2, sticky="w", padx=8)
        b = tk.Frame(w, bg=BG); b.grid(row=r + 2, column=0, columnspan=2, pady=10); _btn(b, "Save", s.save, BLUE).pack(side="left", padx=4); _btn(b, "Cancel", w.destroy).pack(side="left", padx=4)
        w.columnconfigure(1, weight=1)
    def save(s):
        d = {k: s.vars[k].get().strip() for k in s.vars}; d["any"] = [x.strip() for x in d["any"].split(",") if x.strip()]; d["severity"] = s.sev.get(); d["label"] = d["label"] or d["id"]
        old = s.eng.needs.rule(d["id"]); d["source"] = (old or {}).get("source", "user")
        err = s.eng.needs.set_rule(d)
        if err: s.msg.config(text=err); return
        s.win.destroy()
        if s.done: s.done()


def build_needs(dock, fr):
    import apex_dock as D
    N = dock.eng.needs
    if N is None: tk.Label(fr, text="The equipment module is not loaded.", bg=D.BG, fg=D.RED).pack(padx=8, pady=12); return
    tk.Label(fr, text="Keeps scripts, loops, go-anywhere trips and roaming away from places the character is not equipped for (boats, rope and grapple, light, passes...). "
             "Needs come from the path files, from the rules below, and from what the game tells you.", bg=D.BG, fg=D.DIM, font=D.FONTS, justify="left", wraplength=330).pack(anchor="w", padx=8, pady=6)
    row = tk.Frame(fr, bg=D.BG); row.pack(fill="x", padx=6)
    dock._nd_on = tk.IntVar(value=1 if dock.eng.needs_guard else 0)
    def flip(): dock.eng.needs_guard = bool(dock._nd_on.get()); dock.eng.needs_ignore_until = 0.0; dock.eng.save()
    tk.Checkbutton(row, text="Check equipment", variable=dock._nd_on, command=flip, bg=D.BG, fg=D.FG, selectcolor=D.CELL, activebackground=D.BG, activeforeground=D.FG).pack(side="left")
    _btn(row, "Read my pack now", lambda: N.refresh_inventory(), D.BLUE).pack(side="right", padx=2)
    dock._nd_pack = tk.Label(fr, text="", bg=D.BG, fg=D.FG, font=D.FONTS, justify="left", anchor="w", wraplength=330); dock._nd_pack.pack(fill="x", padx=8, pady=4)
    tk.Label(fr, text="Rules", bg=D.BG, fg=D.FG, font=D.FONTB).pack(anchor="w", padx=8)
    dock._nd_lb = tk.Listbox(fr, height=8, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False); dock._nd_lb.pack(fill="x", padx=6, pady=2)
    b = tk.Frame(fr, bg=D.BG); b.pack(fill="x", padx=6, pady=2)
    def sel():
        i = dock._nd_lb.curselection(); rules = [r for r in N.rules if not r.get("learned")]
        return rules[i[0]] if i and i[0] < len(rules) else None
    def edit(new=False):
        r = None if new else sel()
        if not new and r is None: return
        RuleEditor(dock.app, dock.eng, dict(r) if r else None, lambda: refresh_needs(dock))
    def toggle():
        r = sel()
        if r: r = dict(r); r["severity"] = "warn" if r["severity"] == "block" else "block"; N.set_rule(r); refresh_needs(dock)
    def remove():
        r = sel()
        if r and messagebox.askyesno("Delete rule", "Delete the rule '%s'?" % r["id"], parent=dock.app): N.delete_rule(r["id"]); refresh_needs(dock)
    for txt, fn, col in (("Edit...", lambda: edit(False), None), ("New...", lambda: edit(True), D.GREEN), ("Block / warn", toggle, None), ("Delete", remove, D.RED)): _btn(b, txt, fn, col).pack(side="left", padx=2)
    tk.Label(fr, text="Learned from the game (room, move, item)", bg=D.BG, fg=D.FG, font=D.FONTB).pack(anchor="w", padx=8, pady=(8, 0))
    dock._nd_ll = tk.Listbox(fr, height=4, bg=D.CELL, fg=D.FG, font=("Consolas", 9), relief="flat", activestyle="none", selectbackground=D.BLUE, exportselection=False); dock._nd_ll.pack(fill="x", padx=6, pady=2)
    def forget():
        i = dock._nd_ll.curselection()
        if i: N.forget_learned(i[0]); refresh_needs(dock)
    _btn(fr, "Forget selected", forget).pack(anchor="w", padx=6)
    tk.Label(fr, text="Selected script", bg=D.BG, fg=D.FG, font=D.FONTB).pack(anchor="w", padx=8, pady=(8, 0))
    dock._nd_sc = tk.Label(fr, text="", bg=D.BG, fg=D.FG, font=D.FONTS, justify="left", anchor="w", wraplength=330); dock._nd_sc.pack(fill="x", padx=8, pady=2)
    tk.Label(fr, text="Typed:  /needs   /needs <script>   /needs refresh   /needs ignore (10 min)   /needs off", bg=D.BG, fg=D.DIM, font=D.FONTS, wraplength=330, justify="left").pack(anchor="w", padx=8, pady=6)
    dock._nd_sig = None


def refresh_needs(dock):
    e = dock.eng; N = e.needs
    if N is None or not hasattr(dock, "_nd_pack"): return
    have, known = N.inventory(); age = N.inv_age()
    sc = e.selected; scx = "\n".join(N.report_path(sc)) if sc is not None else "(pick one on the Script page)"
    sig = (known, have, N.version, len(N.learned), scx, e.needs_guard, round(age or 0) // 30)
    if sig == dock._nd_sig: return
    dock._nd_sig = sig
    dock._nd_pack.config(text=("Carrying: %s   (read %d s ago)" % (", ".join(sorted(have)) or "nothing", age)) if known else "Your pack has not been read yet. It is read for you when you switch things on; or press the button.")
    keep = dock._nd_lb.curselection(); dock._nd_lb.delete(0, "end")
    for r in [r for r in N.rules if not r.get("learned")]:
        miss = known and not N.have_any(r["any"], have)
        dock._nd_lb.insert("end", "%-6s %-5s %s%s" % (r["id"][:6], r["severity"], ", ".join(r["any"][:3]), "   MISSING" if miss else ""))
    dock._nd_ll.delete(0, "end")
    for x in N.learned: dock._nd_ll.insert("end", "%s | %s | %s" % (x["title"][:22], x["cmd"], x.get("item", "?")))
    dock._nd_sc.config(text=scx)
    dock._nd_on.set(1 if e.needs_guard else 0)
