"""apex_chat: a separate chat window. It keeps every player-to-player message (tells, says, gossips, yells, broadcasts, whispers) in one place,
and has its own input that only sends chat. It never counts as 'you are typing', so a running script is not paused, and nothing you
type here can be mistaken for a game command.
Seen in real logs:  `Eeter telepaths: @join`   `Eeter says "@share"`   `You say "..."`.  Other channels use the usual MajorMUD wording
(`X gossips: ...`, `X yells: ...`, `X broadcasts: ...`, `X whispers: ...`) and are not yet confirmed on BirdEnuf."""
import collections, re, time

NAME = r"(?P<who>[A-Z][A-Za-z'\-]*(?: [A-Z][A-Za-z'\-]*)?)"            # a player or named NPC: capitalised, one or two words (monsters are lowercase)
PATTERNS = [
    ("tell",    re.compile(r"^" + NAME + r" telepaths?: (?P<msg>.*)$")),
    ("tell",    re.compile(r"^" + NAME + r" (?:tells you|pages you|whispers to you)[:,]? (?P<msg>.*)$")),
    ("say",     re.compile(r'^' + NAME + r' says? "(?P<msg>.*)"$')),
    ("gossip",  re.compile(r"^" + NAME + r" gossips?[:,]? ?\"?(?P<msg>.*?)\"?$")),
    ("yell",    re.compile(r"^" + NAME + r" (?:yells?|shouts?)[:,]? ?\"?(?P<msg>.*?)\"?$")),
    ("broadcast", re.compile(r"^" + NAME + r" broadcasts?[:,]? ?\"?(?P<msg>.*?)\"?$")),
    ("whisper", re.compile(r"^" + NAME + r" whispers?[:,]? ?\"?(?P<msg>.*?)\"?$")),
]
MINE = re.compile(r'^You (?P<verb>say|gossip|yell|shout|broadcast|whisper|telepath)\b[:,]? ?(?P<rest>.*)$')
NOISE_WHO = {"A", "An", "The", "Voice"}
KINDS = ("all", "tell", "say", "gossip", "yell", "broadcast", "whisper", "party")
CHANNELS = [("Say", "say"), ("Gossip", "gossip"), ("Telepath (to name)", "telepath"), ("Yell", "yell"), ("Broadcast", "broadcast"), ("Whisper (to name)", "whisper")]
NEEDS_TARGET = {"telepath", "whisper"}


def classify(ln):
    """-> (kind, who, msg, mine) or None.  kind 'party' = the @words other clients use to run a party (@join, @heal ...)."""
    ln = ln.strip()
    if not ln or len(ln) > 400: return None
    m = MINE.match(ln)
    if m and not ln.startswith("You say \"a"):                        # `You say "a thug"` is the game answering a mistyped command, not chat
        rest = m.group("rest").strip().strip('"')
        if rest and not re.match(r"^(?:a|an|the)\b", rest, re.I) or rest.startswith("@"):
            return ("party" if rest.startswith("@") else {"say": "say", "gossip": "gossip", "yell": "yell", "shout": "yell", "broadcast": "broadcast", "whisper": "whisper", "telepath": "tell"}[m.group("verb")], "You", rest, True)
    for kind, rx in PATTERNS:
        m = rx.match(ln)
        if not m: continue
        who = m.group("who")
        if who.split()[0] in NOISE_WHO: return None                  # 'A guardsman shouts out the time of day.', 'A voice shouts aloud ...'
        msg = m.group("msg").strip()
        if not msg or msg.lower().startswith(("out the time", "aloud")): return None
        return ("party" if msg.startswith("@") else kind, who, msg, False)
    return None


def compose(channel, target, text):
    """The one command to send for a chat line, or None. Only chat verbs are ever produced."""
    text = re.sub(r"[\x00-\x1f\x7f]", "", text or "").strip()[:200]
    if not text or channel not in {c for _l, c in CHANNELS}: return None
    if channel in NEEDS_TARGET:
        target = re.sub(r"[^A-Za-z'\-]", "", target or "")
        if not target: return None
        return "%s %s %s" % ("telepath" if channel == "telepath" else "whisper", target, text)
    return "%s %s" % (channel, text)


class ChatLog:
    def __init__(s, maxlen=3000):
        s.items = collections.deque(maxlen=maxlen); s.n = 0; s.last_tell_from = ""; s.unread = 0; s.beep = False
    def feed(s, ln, t):
        r = classify(ln)
        if not r: return None
        kind, who, msg, mine = r
        if mine and any(it[5] and t - it[1] < 6.0 and (msg == it[4] or it[4].endswith(msg)) for it in list(s.items)[-6:]): return r   # the game echoing what the Chat window just sent
        s.n += 1; s.items.append((s.n, t, kind, who, msg, mine))
        if not mine and kind == "tell": s.last_tell_from = who.split()[0]
        if not mine and kind != "party": s.unread += 1
        return r
    def add_mine(s, kind, msg, t):
        s.n += 1; s.items.append((s.n, t, kind, "You", msg, True))
    def since(s, n, kind="all"):
        return [it for it in s.items if it[0] > n and (kind == "all" or it[2] == kind)]
    def view(s, kind="all"):
        return [it for it in s.items if kind == "all" or it[2] == kind]


COLORS = {"tell": "#ff7ad9", "say": "#e6e6e6", "gossip": "#7fd1ff", "yell": "#ffb347", "broadcast": "#ffd34d", "whisper": "#c9a0ff", "party": "#7d8590"}


class ChatWindow:
    def __init__(s, eng, master):
        import tkinter as tk
        s.eng = eng; s.tk = tk; s.dead = False; s.shown = 0; s.kind = "all"; s.hist = []; s.hi = 0
        w = s.win = tk.Toplevel(master); w.title("ApexForge Chat"); w.geometry("520x420"); w.configure(bg="#1b1f27")
        w.protocol("WM_DELETE_WINDOW", s.close)
        bar = tk.Frame(w, bg="#1b1f27"); bar.pack(fill="x", padx=4, pady=(4, 0))
        s.kind_var = tk.StringVar(value="all")
        for k, label in (("all", "All"), ("tell", "Tells"), ("say", "Say"), ("gossip", "Gossip"), ("yell", "Yell"), ("broadcast", "Broadcast"), ("party", "@Party")):
            tk.Radiobutton(bar, text=label, value=k, variable=s.kind_var, indicatoron=0, command=s.refill, bg="#2b313c", fg="white", selectcolor="#3b6ea5", relief="flat", padx=6, font=("Segoe UI", 8)).pack(side="left", padx=1)
        s.beep_var = tk.IntVar(value=0)
        tk.Checkbutton(bar, text="Beep on tells", variable=s.beep_var, bg="#1b1f27", fg="#c8d0da", selectcolor="#2b313c", activebackground="#1b1f27", font=("Segoe UI", 8)).pack(side="right")
        s.txt = tk.Text(w, wrap="word", bg="#10141a", fg="#e6e6e6", relief="flat", font=("Consolas", 10), state="disabled")
        sb = tk.Scrollbar(w, command=s.txt.yview); s.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); s.txt.pack(fill="both", expand=True, padx=(4, 0), pady=4)
        for k, c in COLORS.items(): s.txt.tag_configure(k, foreground=c)
        s.txt.tag_configure("time", foreground="#6b7480"); s.txt.tag_configure("mine", font=("Consolas", 10, "italic"))
        row = tk.Frame(w, bg="#1b1f27"); row.pack(side="bottom", fill="x", padx=4, pady=4)
        s.chan = tk.StringVar(value=CHANNELS[0][0]); labels = [l for l, _c in CHANNELS]
        tk.OptionMenu(row, s.chan, *labels).pack(side="left")
        s.target = tk.StringVar(); te = tk.Entry(row, textvariable=s.target, width=11, bg="#2b313c", fg="white", insertbackground="white", relief="flat"); te.pack(side="left", padx=3)
        s.msg = tk.StringVar(); me = tk.Entry(row, textvariable=s.msg, bg="#2b313c", fg="white", insertbackground="white", relief="flat"); me.pack(side="left", fill="x", expand=True, padx=3)
        tk.Button(row, text="Send", command=s.send, bg="#2f9e44", fg="white", relief="flat", bd=0, padx=10).pack(side="left", padx=2)
        tk.Button(row, text="Reply", command=s.reply, bg="#3b6ea5", fg="white", relief="flat", bd=0, padx=8).pack(side="left", padx=2)
        s.me = me; s.note = tk.Label(w, text="Only chat is sent from here. It does not pause scripts or auto-play.", bg="#1b1f27", fg="#7d8590", font=("Segoe UI", 8)); s.note.pack(side="bottom", anchor="w", padx=6)
        for key, fn in (("<Return>", lambda _e: s.send()), ("<Up>", lambda _e: s.recall(-1)), ("<Down>", lambda _e: s.recall(1))):
            try: me.bind(key, fn)
            except Exception: pass
        s.refill(); me.focus_set(); s.poll()

    def kind_now(s): return s.kind_var.get()
    def refill(s):
        s.txt.configure(state="normal"); s.txt.delete("1.0", "end"); s.txt.configure(state="disabled")
        s.shown = 0; s.draw(s.eng.chat.view(s.kind_now()))
    def draw(self, items):
        if not items: return
        t = self.txt; t.configure(state="normal")
        for (n, ts, kind, who, msg, mine) in items:
            t.insert("end", time.strftime("%H:%M ", time.localtime(ts)), "time")
            tag = (kind, "mine") if mine else (kind,)
            t.insert("end", ("You: %s\n" % msg) if mine and kind != "tell" else ("%s: %s\n" % (who, msg)), tag)
            self.shown = max(self.shown, n)
        t.configure(state="disabled"); t.see("end")
    def poll(s):
        if s.dead: return
        try:
            ch = s.eng.chat; new = [it for it in ch.items if it[0] > s.shown]
            if new:
                s.shown = max(s.shown, new[-1][0])
                sel = [it for it in new if s.kind_now() == "all" or it[2] == s.kind_now()]
                s.draw(sel); s.shown = max(s.shown, new[-1][0])
                if s.beep_var.get() and any(it[2] == "tell" and not it[5] for it in new):
                    try: s.win.bell()
                    except Exception: pass
            ch.unread = 0
        except Exception: pass
        try: s.win.after(400, s.poll)
        except Exception: pass
    def reply(s):
        who = s.eng.chat.last_tell_from
        if who: s.chan.set("Telepath (to name)"); s.target.set(who); s.me.focus_set()
    def recall(s, d):
        if not s.hist: return
        s.hi = max(0, min(len(s.hist) - 1, s.hi + d)); s.msg.set(s.hist[s.hi])
    def send(s):
        ch = dict(CHANNELS).get(s.chan.get(), "say"); text = s.msg.get()
        cmd = compose(ch, s.target.get(), text)
        if not cmd: s.note.config(text="Nothing sent (a name is needed for telepath and whisper).", fg="#ffb347"); return
        ok = s.eng.chat_send(cmd, ch, text)
        s.note.config(text="Sent." if ok else "Not connected.", fg="#7d8590" if ok else "#ff6b6b")
        if ok: s.hist.append(text); s.hi = len(s.hist); s.msg.set("")
    def close(s):
        s.dead = True
        try: s.win.destroy()
        except Exception: pass


def open_chat(eng, master):
    w = getattr(eng, "_chat_win", None)
    if w is not None and not w.dead:
        try: w.win.lift(); return w
        except Exception: pass
    eng._chat_win = ChatWindow(eng, master); return eng._chat_win
