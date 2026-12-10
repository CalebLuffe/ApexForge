"""apex_tabs: several game sessions in one window, each with its own connection, screen, panel and automation, plus split scrollback.

TABS       Each tab is a complete session (its own telnet connection, terminal, Dock panel and engine). Settings, triggers, servers, stats, learned maps,
           players and sounds of tab 1 live where they always did; every extra tab keeps its own set in sessions/<name>/ (seeded from tab 1 when it is made).
           Background tabs keep playing. A tab turns amber when new text arrived and red when an alert fired there. Ctrl+T new tab, Ctrl+W close,
           Ctrl+Tab / Ctrl+Shift+Tab or Alt+1..9 to switch, double-click a tab to rename it, middle-click to close it.
SCROLLBACK Scroll the wheel up (or PageUp, or drag the scroll bar) and the window splits: the lower pane stays on the live game, the upper pane shows the
           history and scrolls on its own. Enter, End, Esc, the x button, or scrolling back to the bottom closes it.
Nothing in ApexForge.py is changed: the session class is made from its methods at start-up.
"""
import json, os, queue, re, shutil, sys, time
import tkinter as tk
from tkinter import font as tkfont, messagebox, simpledialog
import ApexForge as AF

BG = "#1c1c1c"; TAB_ON = "#3a6ea5"; TAB_OFF = "#333333"; TAB_NEW = "#8a6d1a"; TAB_ALERT = "#a33"; FG = "#f0f0f0"
SEED_SKIP = ("apex_stats.json", "apex_tabs.json")


def slug(s): return re.sub(r"[^A-Za-z0-9_-]+", "_", (s or "session").strip()).strip("_")[:30] or "session"


# --------------------------------------------------------------------------------------------- the session
_COPY = {k: v for k, v in AF.ApexForge.__dict__.items() if callable(v) and not (k.startswith("__") and k.endswith("__"))}
_Base = type("_Base", (tk.Frame,), _COPY)


class Session(_Base):
    def __init__(self, host, name="", data_dir="", cfg_path=None):
        tk.Frame.__init__(self, host.container, bg=AF.TERM_BG)
        self.host = host; self.label = name; self.data_dir = data_dir; self._closed = False; self.menubar = None; self.rx = 0; self.seen_rx = 0; self.flag = ""; self.eng = None
        self.cfg_path = cfg_path; self.split_open = False; self._afters = []
        self.cfg = self.load_config()
        self.sock = None; self.parser = None; self.connected_to = None; self.events = queue.Queue()
        self.emu = AF.Emulator(); self.emu.reply = self.send_bytes
        self.tag_cache = {}; self.overlay_line = None; self.buf = ""; self.password_mode = False; self.history, self.hist_pos = [], 0
        self.reset_session(); self._fit_job = None
        self.font = tkfont.Font(family=self.cfg["font_family"], size=self.cfg["font_size"])
        self.probe = tkfont.Font(family=self.cfg["font_family"], size=20)
        self.fit_var = tk.BooleanVar(value=self.cfg["fit"]); self.enc_var = tk.StringVar(value=self.cfg["encoding"]); self.stats_var = tk.BooleanVar(value=True)
        self.build_menu(); self.build_status(); self.build_toolbar(); self.build_body(); self.update_titles()
        self.after(30, self.poll); self.after(1000, self.tick); self.after(150, self.fit_font)
        self.local("Welcome to ApexForge. Use File > Connect (Ctrl+N) to begin.", AF.A_CYAN); self.refresh_view()

    # ---- things the Tk root used to be
    def configure(self, cnf=None, **kw):
        if "menu" in kw:
            self.menubar = kw.pop("menu"); self.host.menu_changed(self)
        if cnf or kw: return tk.Frame.configure(self, cnf, **kw)
    config = configure
    def cget(self, key):
        if key == "menu": return str(self.menubar) if self.menubar is not None else ""
        return tk.Frame.cget(self, key)
    def title(self, text=None):
        if text is not None: self.window_title = text; self.host.title_changed(self)
        return getattr(self, "window_title", "")
    def after(self, ms, func=None, *args):
        if self._closed: return None
        if func is None: return tk.Frame.after(self, ms)
        i = tk.Frame.after(self, ms, func, *args); self._afters.append(i); del self._afters[:-300]
        return i
    def shutdown(self):
        """Stop every pending callback of this session (its poll, tick and the engine's heartbeat) before the widgets go."""
        self._closed = True
        for i in list(self._afters):
            try: tk.Frame.after_cancel(self, i)
            except Exception: pass
        self._afters = []
    def bind(self, sequence=None, func=None, add=None):
        if sequence and func: self.host.session_bind(self, sequence, func, add)
    def bind_all(self, sequence=None, func=None, add=None):
        if sequence and func: self.host.session_bind(self, sequence, func, add)
    def unbind_all(self, sequence): self.host.session_unbind(self, sequence)
    def load_config(self):
        cfg = {"font_family": "Consolas", "font_size": 14, "recent": [], "name": "Adventurer", "cls": "Unknown", "fg": AF.TERM_FG, "encoding": "cp437", "fit": True}
        try: cfg.update(json.loads(open(self.cfg_path or str(AF.CONFIG_FILE), encoding="utf-8").read()))
        except Exception: pass
        return cfg
    def save_config(self):
        try:
            os.makedirs(os.path.dirname(self.cfg_path), exist_ok=True) if self.cfg_path else None
            with open(self.cfg_path or str(AF.CONFIG_FILE), "w", encoding="utf-8") as fh: json.dump(self.cfg, fh, indent=2)
        except OSError: pass

    # ---- names, activity
    def tab_name(self): return self.label or self.cfg.get("name") or "Session"
    def update_titles(self):
        _Base.update_titles(self)
        try: self.host.title_changed(self)
        except Exception: pass
    def poll(self):
        if self._closed: return
        _Base.poll(self)
    def tick(self):
        if self._closed: return
        _Base.tick(self)
    def fit_font(self):
        if self._closed: return
        _Base.fit_font(self)
    def track(self, plain):
        if plain.strip(): self.rx += 1
        _Base.track(self, plain)
    def on_close(self): self.host.close_tab(self)

    # ---- body with a split-able terminal
    def build_body(self):
        body = tk.Frame(self, bg=AF.TERM_BG); body.pack(fill="both", expand=True)
        self.stats_panel = AF.StatsPanel(body, self); self.stats_panel.pack(side="right", fill="y")
        self.term_area = tk.Frame(body, bg=AF.TERM_BG); self.term_area.pack(side="left", fill="both", expand=True)
        holder = tk.Frame(self.term_area, bg=AF.TERM_BG); holder.place(relx=0.5, rely=0, anchor="n", relheight=1)
        self.pane = tk.PanedWindow(holder, orient="vertical", bg="#3a6ea5", sashwidth=5, sashrelief="flat", bd=0, opaqueresize=True)
        self.pane.pack(fill="both", expand=True)
        self.live_f = tk.Frame(self.pane, bg=AF.TERM_BG); self.pane.add(self.live_f, stretch="always", minsize=80)
        self.text = tk.Text(self.live_f, width=AF.COLS, bg=AF.TERM_BG, fg=self.cfg["fg"], font=self.font, wrap="none", state="disabled", borderwidth=0, padx=4, pady=2, insertwidth=0,
                            spacing1=0, spacing2=0, spacing3=0, selectbackground="#3a6ea5", selectforeground="#ffffff", highlightthickness=0, cursor="arrow")
        self.live_sb = tk.Scrollbar(self.live_f, command=self.live_scroll); self.text.configure(yscrollcommand=self.live_sb.set)
        self.live_sb.pack(side="right", fill="y"); self.text.pack(side="left", fill="both")
        self.text.tag_configure("typed", foreground="#ffffff", background=AF.TERM_BG)
        self.text.bind("<Key>", self.on_key); self.text.bind("<Button-1>", lambda e: self.text.focus_set(), add="+")
        self.term_area.bind("<Configure>", self.schedule_fit)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"): self.text.bind(seq, self.live_wheel)
        self.text.bind("<Prior>", lambda e: self.open_split(-1, "pages") or "break"); self.text.bind("<Next>", lambda e: "break")
        self.text.bind("<Escape>", lambda e: self.close_split() if self.split_open else self.on_key(e)); self.text.bind("<Control-End>", lambda e: self.close_split() or "break")
        self.text.bind("<End>", lambda e: self.close_split() if self.split_open else "break")
        self.hist_f = tk.Frame(self.pane, bg=AF.TERM_BG); self.hist = None
        self.live_f.bind("<Configure>", lambda e: self.after_idle(self._stick))

    def _make_hist(self):
        bar = tk.Frame(self.hist_f, bg="#26384f"); bar.pack(side="top", fill="x")
        tk.Label(bar, text="Scrollback   (Enter / End / Esc or scroll to the bottom closes this)", bg="#26384f", fg="#cfd8e3", font=("Segoe UI", 8)).pack(side="left", padx=6)
        tk.Button(bar, text="×", command=self.close_split, bg="#26384f", fg="white", relief="flat", bd=0, padx=6, activebackground="#a33").pack(side="right")
        inner = tk.Frame(self.hist_f, bg=AF.TERM_BG); inner.pack(fill="both", expand=True)
        w = tk.Text(inner); name = str(w); w.tk.call("destroy", name)
        self.text.tk.call(self.text._w, "peer", "create", name, "-width", AF.COLS, "-bg", AF.TERM_BG, "-fg", self.cfg["fg"], "-font", str(self.font), "-wrap", "none", "-borderwidth", 0,
                          "-padx", 4, "-pady", 2, "-insertwidth", 0, "-highlightthickness", 0, "-cursor", "arrow", "-selectbackground", "#3a6ea5", "-selectforeground", "#ffffff")
        self.hist = w; sb = tk.Scrollbar(inner, command=w.yview); w.configure(yscrollcommand=sb.set); sb.pack(side="right", fill="y"); w.pack(side="left", fill="both")
        w.configure(state="disabled")
        w.bind("<Button-1>", lambda e: self.after_idle(self.text.focus_set), add="+")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>", "<Prior>", "<Next>"): w.bind(seq, lambda e: self.after(30, self._maybe_close), add="+")
        sb.bind("<ButtonRelease-1>", lambda e: self.after(30, self._maybe_close))

    def open_split(self, direction=-1, unit="units", amount=3):
        if self._closed: return
        if not self.split_open:
            if self.hist is None: self._make_hist()
            self.pane.add(self.hist_f, before=self.live_f, minsize=80, stretch="always"); self.split_open = True
            self.update_idletasks(); total = max(300, self.pane.winfo_height())
            try: self.pane.sash_place(0, 0, int(total * 0.62))
            except tk.TclError: pass
            self.update(); self.hist.update_idletasks(); self.hist.see("end"); self.hist.yview_moveto(1.0)
        self.hist.yview_scroll(direction * (1 if unit == "pages" else amount), unit)
        return "break"

    def close_split(self):
        if self.split_open:
            try: self.pane.forget(self.hist_f)
            except tk.TclError: pass
            self.split_open = False
        self.text.see("end"); self.text.focus_set()
        return "break"

    def _stick(self):
        try: self.text.see("end")                                  # the live pane always shows the bottom, whatever size the split gave it
        except tk.TclError: pass

    def _maybe_close(self):
        if self.split_open and self.hist is not None and self.hist.yview()[1] >= 0.9995: self.close_split()

    def live_wheel(self, e):
        up = (getattr(e, "num", 0) == 4) or (getattr(e, "delta", 0) > 0)
        if up: self.open_split(-1, "units", 3)
        return "break"

    def live_scroll(self, *args):
        if not args: return
        self.open_split(-1, "units", 0)
        try: self.hist.yview(*args)
        except tk.TclError: pass

    def submit(self):
        if self.split_open: self.close_split()
        _Base.submit(self)

    def copy_sel(self):
        for w in (self.hist, self.text):
            if w is None: continue
            try:
                s = w.get("sel.first", "sel.last")
                self.clipboard_clear(); self.clipboard_append(s); return
            except tk.TclError: continue

    def select_all_scroll(self): pass


# --------------------------------------------------------------------------------------------- the window
class TabHost(tk.Tk):
    def __init__(self, here, root_dir):
        super().__init__()
        self.here = here; self.root_dir = root_dir; self.state_path = os.path.join(here, "apex_tabs.json")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{min(1400, int(sw * 0.75))}x{int(sh * 0.8)}+40+40"); self.configure(bg=AF.TERM_BG)
        self.sessions = []; self.cur = None; self.tabs = {}; self.binds = {}; self._tkbinds = set()
        self.bar = tk.Frame(self, bg=BG); self.bar.pack(side="top", fill="x")
        self.tabrow = tk.Frame(self.bar, bg=BG); self.tabrow.pack(side="left", fill="x")
        self.plus = tk.Button(self.bar, text="+", command=self.new_tab_dialog, bg="#2e9e4f", fg="white", relief="flat", bd=0, padx=8, font=("Segoe UI", 10, "bold")); self.plus.pack(side="left", padx=4, pady=2)
        self.container = tk.Frame(self, bg=AF.TERM_BG); self.container.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        for seq, fn in (("<Control-t>", self.new_tab_dialog), ("<Control-w>", lambda: self.close_tab(self.cur)), ("<Control-Tab>", lambda: self.step(1)),
                        ("<Control-Shift-Tab>", lambda: self.step(-1)), ("<Control-ISO_Left_Tab>", lambda: self.step(-1))):
            self.bind_all(seq, lambda e, f=fn: (f(), "break")[1])
        for i in range(1, 10): self.bind_all("<Alt-Key-%d>" % i, lambda e, i=i: (self.pick(i - 1), "break")[1])
        for seq, fn in (("<Control-n>", lambda s: s.connect_dialog()), ("<Control-d>", lambda s: s.disconnect()), ("<Control-plus>", lambda s: s.change_font(1)),
                        ("<Control-equal>", lambda s: s.change_font(1)), ("<Control-minus>", lambda s: s.change_font(-1))):
            self.bind_all(seq, lambda e, f=fn: self.cur and f(self.cur))
        try: self.tk.eval('proc bgerror {m} {if {[string match "invalid command name*" $m]} return; puts stderr $m}')      # a closed tab's last timers fire into nothing: say nothing
        except Exception: pass
        self.after(500, self.pulse)

    # ---- bindings that used to be app-wide: only the visible tab answers
    def session_bind(self, sess, seq, fn, add=None):
        d = self.binds.setdefault(seq, {})
        d[sess] = (d.get(sess, []) + [fn]) if add else [fn]
        if seq not in self._tkbinds:
            self._tkbinds.add(seq)
            def dispatch(e, seq=seq):
                out = None
                for f in list(self.binds.get(seq, {}).get(self.cur, [])):
                    try:
                        r = f(e)
                        if r == "break": out = "break"
                    except Exception: pass
                return out
            tk.Tk.bind_all(self, seq, dispatch, add="+")
    def session_unbind(self, sess, seq): self.binds.get(seq, {}).pop(sess, None)

    # ---- tabs
    def seed(self, ddir, src):
        os.makedirs(ddir, exist_ok=True)
        for f in os.listdir(src):
            if (f.startswith("apex_") and f.endswith(".json") and f not in SEED_SKIP) or f == "monsters.txt":
                try: shutil.copy2(os.path.join(src, f), os.path.join(ddir, f))
                except Exception: pass

    def add_session(self, name="", ddir="", copy=True, select=True):
        import apex_auto
        main = not self.sessions
        if not main and not ddir: ddir = os.path.join(self.here, "sessions", slug(name or "tab%d" % (len(self.sessions) + 1)))
        if ddir and copy and not os.path.isfile(os.path.join(ddir, "apex_settings.json")): self.seed(ddir, self.here)
        cfg_path = None if main else os.path.join(ddir, "client.json")
        s = Session(self, name, ddir if not main else "", cfg_path)
        if not main and not os.path.isfile(cfg_path):
            try: shutil.copy2(str(AF.CONFIG_FILE), cfg_path)
            except Exception: pass
            s.cfg = s.load_config(); s.cfg["recent"] = []
            if name: s.cfg["name"] = name
            s.update_titles()
        self.sessions.append(s)
        try: s.eng = apex_auto.attach(s, self.root_dir, data_dir=(ddir or None) if not main else None)
        except Exception as ex: s.local("Automation add-on not loaded: %s" % ex, AF.A_RED)
        if s.eng is not None:
            prev = s.eng.alert_hook
            def hook(msg, s=s, prev=prev):
                try: prev(msg)
                except Exception: pass
                if s is not self.cur: s.flag = "alert"
            s.eng.alert_hook = hook
        try:
            mb = s.menubar
            tabs_menu = tk.Menu(mb, tearoff=0)
            tabs_menu.add_command(label="New tab...        Ctrl+T", command=self.new_tab_dialog); tabs_menu.add_command(label="Close tab          Ctrl+W", command=lambda s=s: self.close_tab(s))
            tabs_menu.add_command(label="Rename tab...", command=lambda s=s: self.rename(s)); tabs_menu.add_separator()
            tabs_menu.add_command(label="Next tab           Ctrl+Tab", command=lambda: self.step(1)); tabs_menu.add_command(label="Previous tab", command=lambda: self.step(-1)); tabs_menu.add_separator()
            tabs_menu.add_command(label="Split scrollback   PageUp / wheel up", command=lambda s=s: s.open_split()); tabs_menu.add_command(label="Close scrollback split   End", command=lambda s=s: s.close_split())
            try: mb.insert_cascade(mb.index("Help"), label="Tabs", menu=tabs_menu, underline=0)
            except Exception: mb.add_cascade(label="Tabs", menu=tabs_menu)
        except Exception: pass
        self.render_tabs()
        if select: self.select(s)
        return s

    def select(self, s):
        if s is None or s._closed: return
        if self.cur is not None and self.cur is not s: self.cur.pack_forget()
        self.cur = s; s.pack(fill="both", expand=True, in_=self.container); s.seen_rx = s.rx; s.flag = ""
        if s.menubar is not None: tk.Tk.configure(self, menu=s.menubar)
        self.title_changed(s); self.render_tabs(); s.after(50, lambda: (s.fit_font(), s.text.focus_set()))

    def pick(self, i):
        if 0 <= i < len(self.sessions): self.select(self.sessions[i])
    def step(self, d):
        if self.sessions and self.cur in self.sessions: self.select(self.sessions[(self.sessions.index(self.cur) + d) % len(self.sessions)])

    def menu_changed(self, s):
        if s is self.cur and s.menubar is not None: tk.Tk.configure(self, menu=s.menubar)
    def title_changed(self, s):
        if s is self.cur: self.title(getattr(s, "window_title", "") or "ApexForge")
        self.render_tabs()

    def new_tab_dialog(self):
        name = simpledialog.askstring("New tab", "Name for the new session (e.g. a character name):", parent=self)
        if not name: return
        copy = messagebox.askyesno("New tab", "Start it with a copy of tab 1's settings (servers, logins, triggers, maps, players)?\n\nNo = start clean.", parent=self)
        self.add_session(name.strip(), copy=copy)

    def rename(self, s):
        n = simpledialog.askstring("Rename tab", "Tab name:", initialvalue=s.tab_name(), parent=self)
        if n: s.label = n.strip(); self.render_tabs(); self.save_state()

    def close_tab(self, s):
        if s is None or s._closed: return
        if s.sock and not messagebox.askyesno("Close tab", "'%s' is connected. Close it and disconnect?" % s.tab_name(), parent=self): return
        if len(self.sessions) == 1: self.on_close(); return
        self.finish(s); i = self.sessions.index(s); self.sessions.remove(s)
        was = s is self.cur
        s.pack_forget(); s.shutdown()
        try: s.destroy()
        except Exception: pass
        if was: self.cur = None; self.select(self.sessions[min(i, len(self.sessions) - 1)])
        self.render_tabs(); self.save_state()

    @staticmethod
    def finish(s):
        try: s.disconnect(quiet=True)
        except Exception: pass
        e = s.eng
        if e is not None:
            for m, fn in ((e, "save"), (e.stats, "save"), (e.intel, "save"), (e.pdir, "save"), (e.sounds, "save"), (e.extras, "close")):
                if m is None: continue
                try:
                    f = getattr(m, fn); f(final=True) if fn == "save" and m is not e and m is not e.sounds else f()
                except Exception:
                    try: getattr(m, fn)()
                    except Exception: pass
        try: s.save_config()
        except Exception: pass

    # ---- the tab strip
    def render_tabs(self):
        for w in self.tabrow.winfo_children(): w.destroy()
        for i, s in enumerate(self.sessions):
            on = s is self.cur
            col = TAB_ON if on else (TAB_ALERT if s.flag == "alert" else (TAB_NEW if s.rx != s.seen_rx else TAB_OFF))
            dot = "●" if s.sock else "○"
            f = tk.Frame(self.tabrow, bg=col); f.pack(side="left", padx=(2, 0), pady=(3, 0))
            lab = tk.Label(f, text=" %s %s " % (dot, s.tab_name()), bg=col, fg=("#7CFC00" if s.sock and on else FG), font=("Segoe UI", 9, "bold" if on else "normal"), cursor="hand2"); lab.pack(side="left")
            x = tk.Label(f, text="×", bg=col, fg="#cfcfcf", font=("Segoe UI", 9), cursor="hand2", padx=4); x.pack(side="left")
            for w in (f, lab): w.bind("<Button-1>", lambda e, s=s: self.select(s)); w.bind("<Double-Button-1>", lambda e, s=s: self.rename(s)); w.bind("<Button-2>", lambda e, s=s: self.close_tab(s))
            x.bind("<Button-1>", lambda e, s=s: self.close_tab(s))
            for w in (f, lab): w.bind("<Button-3>", lambda e, s=s: self.tab_menu(e, s))
        self._sig = self.sig()

    def sig(self): return tuple((s.tab_name(), bool(s.sock), s.flag, s.rx != s.seen_rx, s is self.cur) for s in self.sessions)
    def tab_menu(self, e, s):
        m = tk.Menu(self, tearoff=0); m.add_command(label="Rename", command=lambda: self.rename(s)); m.add_command(label="Close", command=lambda: self.close_tab(s))
        i = self.sessions.index(s)
        if i > 0: m.add_command(label="Move left", command=lambda: self.move(s, -1))
        if i < len(self.sessions) - 1: m.add_command(label="Move right", command=lambda: self.move(s, 1))
        m.tk_popup(e.x_root, e.y_root)
    def move(self, s, d):
        i = self.sessions.index(s); j = i + d
        if 0 <= j < len(self.sessions): self.sessions[i], self.sessions[j] = self.sessions[j], self.sessions[i]; self.render_tabs(); self.save_state()

    def pulse(self):
        try:
            if self.sessions and self.sig() != getattr(self, "_sig", None): self.render_tabs()
        except Exception: pass
        self.after(500, self.pulse)

    # ---- remembering the tabs
    def save_state(self):
        try:
            d = {"tabs": [{"name": s.label, "dir": os.path.relpath(s.data_dir, self.here) if s.data_dir else ""} for s in self.sessions], "current": self.sessions.index(self.cur) if self.cur in self.sessions else 0}
            with open(self.state_path, "w", encoding="utf-8") as fh: json.dump(d, fh, indent=1)
        except Exception: pass

    def restore(self):
        try:
            with open(self.state_path, encoding="utf-8") as fh: d = json.load(fh)
        except Exception: d = {}
        tabs = d.get("tabs") or [{"name": "", "dir": ""}]
        for i, t in enumerate(tabs):
            ddir = os.path.join(self.here, t["dir"]) if t.get("dir") and i else ""
            try: self.add_session(t.get("name", ""), ddir, copy=False, select=False)
            except Exception as ex: print("tab not restored:", ex)
        self.pick(int(d.get("current", 0)) if 0 <= int(d.get("current", 0)) < len(self.sessions) else 0)

    def on_close(self):
        self.save_state()
        for s in list(self.sessions): self.finish(s); s.shutdown()
        self.destroy()


def main():
    here = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, here)
    try:
        import ctypes; ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception: pass
    host = TabHost(here, os.path.join(here, "Default")); host.restore(); host.mainloop()


if __name__ == "__main__": main()
