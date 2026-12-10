"""apex_servers: the server / BBS list, scripted logins for up to six character slots per server, and auto-reconnect.

No tkinter in here: the Dock page (apex_dock) and the engine hooks (apex_auto.attach) drive it, so it can be tested on its own.

Passwords are stored as PLAIN TEXT in apex_servers.json (the same as MegaMUD does). Keep that file to yourself.

A login script is plain text, one step per line:
    wait <text>          wait until the game prints this (any case).  wait re:<regex>  matches a regular expression
    send <text>          type this line.  {user} {pass} {char} are filled in from the slot.  A lone  send  sends just Enter
    enter                same as a lone send
    pause <seconds>      do nothing for a while
    timeout <seconds>    how long each later 'wait' may take (default 20)
    # anything           a comment
When the last line has run the client waits for the game's  [HP=..]:  prompt; that means "logged in".
"""
import json, os, re, time

PROFILES = [("stock", "Stock MajorMUD"), ("paramud", "ParaMUD"), ("stock+winterhawk", "Winter / Hybrid (stock + Winterhawk)"), ("stock+mudrev", "MudRev (stock + MudRev)")]
PROFILE_LABEL = dict(PROFILES)
SLOTS = 6
READY_RE = r"\[HP=\d+"
FAIL_PATTERNS = [r"password you have given is\s+incorrect", r"invalid (password|login|user)", r"(in|wrong)correct password", r"wrong password", r"login incorrect", r"no such (user|character)",
                 r"unknown user", r"already (logged|playing|in use|online|signed)", r"(system|server|bbs|game) (is )?full", r"too many (users|connections|players)",
                 r"you (are|have been) banned", r"access denied"]
RECONNECT_DELAYS = (8, 20, 45, 90, 180)       # (kept for old callers)
MAX_RECONNECTS = 100                          # at 10 minutes each that is over 16 hours of trying


def wait_secs(sl):
    """Minutes to wait after the connection drops, from the slot ('reconnect_wait', default 10)."""
    try: m = float(sl.get("reconnect_wait", 10))
    except (TypeError, ValueError): m = 10.0
    return int(max(0.1, m) * 60)

TEMPLATES = [
    ("BBS login, then /go majormud", "# Log in to the BBS, jump to the game, pick the character\n"
     "wait re:(login|user ?name|handle|your name)\nsend {user}\nwait password\nsend {pass}\npause 2\nsend /go majormud\npause 2\n"
     "wait re:(character|choose|select|enter)\nsend {char}\n"),
    ("BirdEnuf-style BBS (User-ID, paging prompts, menu 1, then E)", "# 'answer' lines reply whenever that text shows up, wherever the login is up to\n"
     "timeout 30\nanswer re:\\(N\\)onstop, \\(Q\\)uit, or \\(C\\)ontinue\\? => N\nanswer re:\\(Press ENTER to continue\\) =>\n"
     "wait re:(user-?id|login|user ?name|handle|your name|type it in)\nsend {user}\nwait password\nsend {pass}\n"
     "wait re:(make your selection|selection\\s*\\()\nsend 1\nwait re:\\[MAJORMUD\\]\nsend e\n"),
    ("BBS login, numbered menu (edit the number)", "# Same, but the BBS menu starts the game with a number instead of /go\n"
     "wait re:(login|user ?name|handle|your name)\nsend {user}\nwait password\nsend {pass}\npause 2\nsend 1\npause 2\n"
     "wait re:(character|choose|select|enter)\nsend {char}\n"),
    ("Straight into the game (no BBS menu)", "# The server asks for the character name and password directly\n"
     "wait re:(login|user ?name|handle|your name|character)\nsend {char}\nwait password\nsend {pass}\npause 1\nenter\n"),
    ("Blank (write it yourself)", "# wait <text>\n# send <text>\n"),
]


def clean_text(s):
    """The game draws some letters with backspaces ('nW<bs>orth'): keep what is left on the screen."""
    if "\b" in s:
        while True:
            d2 = re.sub(r"[^\n\x08]\x08", "", s)
            if d2 == s: break
            s = d2
        s = s.replace("\x08", "")
    return s.replace("\r", "")


def parse_script(text):
    """-> (steps, problems). steps are tuples: ('wait', pattern, timeout) ('send', text) ('pause', secs)."""
    steps, bad, tmo = [], [], 20.0
    for n, raw in enumerate((text or "").splitlines(), 1):
        ln = raw.strip()
        if not ln or ln.startswith("#"): continue
        word, _, rest = ln.partition(" "); w = word.lower(); rest = rest.strip()
        if w == "wait":
            if not rest: bad.append("line %d: 'wait' needs the text to wait for" % n); continue
            if rest.lower().startswith("re:"):
                if rest.lower().startswith("re:(login|user ?name|handle|your name"): rest = rest.replace("(login|user ?name|handle|your name", "(login|user-?id|user ?name|handle|your name|type it in", 1)    # BBSes that say 'User-ID'
                try: re.compile(rest[3:]); steps.append(("wait", rest, tmo))
                except re.error as ex: bad.append("line %d: bad regular expression (%s)" % (n, ex))
            else: steps.append(("wait", rest, tmo))
        elif w == "answer":                                                    # answer <text or re:regex> => <what to send>   (standing reply; empty = Enter)
            pat, arrow, reply = rest.partition("=>")
            pat = pat.strip()
            if not arrow or not pat: bad.append("line %d: use  answer <text> => <what to send>" % n); continue
            if pat.lower().startswith("re:"):
                try: re.compile(pat[3:])
                except re.error as ex: bad.append("line %d: bad regular expression (%s)" % (n, ex)); continue
            steps.append(("answer", pat, reply.strip()))
        elif w == "send": steps.append(("send", rest))
        elif w == "enter": steps.append(("send", ""))
        elif w in ("pause", "sleep", "delay"):
            try: steps.append(("pause", max(0.0, min(float(rest), 120.0))))
            except ValueError: bad.append("line %d: 'pause' needs a number of seconds" % n)
        elif w == "timeout":
            try: tmo = max(1.0, min(float(rest), 300.0))
            except ValueError: bad.append("line %d: 'timeout' needs a number of seconds" % n)
        else: bad.append("line %d: don't know '%s' (use wait / send / enter / answer / pause / timeout)" % (n, word))
    return steps, bad


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-") or "server"


def blank_slot(n=0):
    return {"label": "", "user": "", "password": "", "char": "", "steps": TEMPLATES[0][1], "start": "", "flags": "", "reconnect": True, "reconnect_wait": 10}


def slot_used(sl): return bool(sl.get("label") or sl.get("user") or sl.get("char"))
def slot_name(sl, i): return sl.get("label") or sl.get("char") or sl.get("user") or "Slot %d" % (i + 1)


class ServerBook:
    """apex_servers.json: [{name, host, port, profile, learned, slots:[6 x slot]}]"""
    NOTE = "ApexForge server list. Passwords are stored as plain text, keep this file private."

    def __init__(s, path):
        s.path, s.servers = path, []
        s.load()

    def load(s):
        try:
            with open(s.path, encoding="utf-8") as fh: d = json.load(fh)
            s.servers = [s._fix(x) for x in d.get("servers", []) if isinstance(x, dict)]
        except (OSError, ValueError): s.servers = []

    def _fix(s, x):
        x = dict(x); x.setdefault("name", "Server"); x.setdefault("host", ""); x["port"] = int(x.get("port") or 23)
        if x.get("profile") not in PROFILE_LABEL: x["profile"] = "stock"
        sl = [dict(blank_slot(), **q) for q in (x.get("slots") or []) if isinstance(q, dict)][:SLOTS]
        while len(sl) < SLOTS: sl.append(blank_slot())
        for q in sl:
            if "reconnect_wait" not in q: q["reconnect"] = True; q["reconnect_wait"] = 10      # older slots: reconnect is now on by default, after a 10 minute wait
        for q in sl:                                                            # saved copies of the old BirdEnuf template waited for 'make your selection', which this BBS does not always print
            if isinstance(q.get("steps"), str) and "wait re:make your selection" in q["steps"]:
                q["steps"] = q["steps"].replace("wait re:make your selection", "wait re:(make your selection|selection\\s*\\()")
        x["slots"] = sl; x.setdefault("learned", "")
        return x

    def save(s):
        try:
            tmp = s.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh: json.dump({"_note": s.NOTE, "servers": s.servers}, fh, indent=1)
            os.replace(tmp, s.path); return True
        except OSError: return False

    def learned_for(s, name, profile):
        """The learned-map file for a new server: the existing apex_learned.json goes to the first stock-type server, the rest get their own."""
        if profile.startswith("stock") and not any(x.get("learned") == "apex_learned.json" for x in s.servers): return "apex_learned.json"
        base = "apex_learned_%s" % _slug(name); fn = base + ".json"; n = 2
        while any(x.get("learned") == fn for x in s.servers): fn = "%s_%d.json" % (base, n); n += 1
        return fn

    def add(s, name, host, port, profile):
        x = s._fix({"name": name, "host": host, "port": port, "profile": profile})
        x["learned"] = s.learned_for(name, x["profile"]); s.servers.append(x); s.save(); return len(s.servers) - 1

    def delete(s, i):
        if 0 <= i < len(s.servers): del s.servers[i]; s.save()


class Login:
    """One scripted login. feed() gets the game's text, tick() is called about ten times a second. now is injectable for tests."""
    def __init__(s, steps, say, send, ctx, now=time.time, ready_re=READY_RE, fail=FAIL_PATTERNS, quiet=0.45, gap=0.5, ready_timeout=40.0, secret=()):
        s.steps, s.say, s.send, s.ctx, s.now = steps, say, send, ctx, now
        s.ready_re, s.fail, s.quiet, s.gap, s.ready_timeout = re.compile(ready_re), [re.compile(p, re.I) for p in fail], quiet, gap, ready_timeout
        s.secret = [x for x in secret if x]
        s.answers = [(st[1], st[2]) for st in s.steps if st[0] == "answer"]; s.steps = [st for st in s.steps if st[0] != "answer"]
        s.i, s.buf, s.state, s.why = 0, "", "run", ""
        t = now(); s.t_start = s.t_step = t; s.last_text = t; s.last_send = 0.0; s.seen = False; s.pause_to = None

    def mask(s, t):
        for x in s.secret: t = t.replace(x, "*" * len(x))
        return t

    def feed(s, plain):
        if s.state != "run": return
        s.buf += clean_text(plain); s.last_text = s.now(); s.seen = True
        for p in s.fail:
            m = p.search(s.buf)
            if m: s._fail("the game said: %s" % m.group(0).strip()); return
        if len(s.buf) > 6000: s.buf = s.buf[-3000:]
        s._advance()

    def tick(s):
        if s.state == "run": s._advance()

    def _fmt(s, t):
        try: return t.format(**s.ctx)
        except (KeyError, IndexError, ValueError): return t

    def _answer(s, t):
        """Standing replies ('answer ... => ...'): when the text shows up and the BBS has gone quiet, send the reply once and forget that text."""
        if not s.answers or t - s.last_text < s.quiet or t - s.last_send < s.gap: return False
        for pat, reply in s.answers:
            if pat.lower().startswith("re:"): m = re.search(pat[3:], s.buf, re.I); end = m.end() if m else -1
            else: k = s.buf.lower().find(pat.lower()); end = -1 if k < 0 else k + len(pat)
            if end >= 0:
                if s.buf[end:].strip():                                          # the game printed more after that prompt: it is no longer waiting there (answering now would hit the NEXT screen, e.g. a menu key)
                    s.buf = s.buf[end:]; continue
                s.buf = s.buf[end:]; s.send(reply); s.last_send = t; s.say("Login: answered '%s' with %s" % (pat[:30], ("'%s'" % reply) if reply else "<Enter>")); return True
        return False

    def _advance(s):
        t = s.now()
        if s._answer(t): return
        for _ in range(20):                                                   # several quick steps may complete in one go
            if s.state != "run": return
            if s.i >= len(s.steps):                                           # script finished: wait for the game's own prompt
                if s.ready_re.search(s.buf): s.state = "done"; s.say("Login: logged in (saw the game prompt)."); return
                if t - s.t_step > s.ready_timeout: s._fail("the game prompt [HP=..] never appeared after the last step. It printed: %s" % s._tail()); return
                return
            st = s.steps[s.i]
            if st[0] == "wait":
                pat = st[1]
                if pat.lower().startswith("re:"): m = re.search(pat[3:], s.buf, re.I)
                else: k = s.buf.lower().find(pat.lower()); m = None if k < 0 else type("M", (), {"end": lambda self, k=k: k + len(pat)})()
                if m:
                    s.buf = s.buf[m.end():]; s.say("Login: saw '%s'" % pat); s._next(); continue
                if t - s.t_step > st[2]: s._fail("waited %ds for '%s'. The game printed: %s" % (st[2], pat, s._tail())); return
                return
            if st[0] == "pause":
                if s.pause_to is None: s.pause_to = t + st[1]
                if t < s.pause_to: return
                s.pause_to = None; s._next(); continue
            if st[0] == "send":                                               # type only when the BBS has gone quiet: it drops keys it receives mid-print
                if not s.seen and t - s.t_start < 5.0: return
                if t - s.last_text < s.quiet or t - s.last_send < s.gap: return
                txt = s._fmt(st[1]); s.send(txt); s.last_send = t; s.buf = ""
                s.say("Login: sent '%s'" % (s.mask(txt) if txt else "<Enter>")); s._next(); return

    def _next(s): s.i += 1; s.t_step = s.now()

    def _tail(s):
        t = " ".join(s.buf.split())[-160:]
        return "'%s'" % s.mask(t) if t else "nothing"

    def _fail(s, why): s.state, s.why = "failed", why; s.say("Login FAILED: %s" % why)

    def cancel(s, why=""):
        if s.state == "run": s.state, s.why = "cancelled", why; s.say("Login stopped: %s" % why) if why else None


class LoginRecorder:
    """Learns a login script by watching you log in by hand: each prompt the server prints and the line you typed after it.
    Prompts answered the same way more than once (paging screens like '(N)onstop, (Q)uit, or (C)ontinue?') become standing 'answer' lines."""
    def __init__(s, ready_re=READY_RE):
        s.ready = re.compile(ready_re); s.buf = ""; s.items = []; s.state = "rec"; s.user = s.password = s.char = ""

    def feed(s, plain):
        if s.state != "rec": return
        s.buf += clean_text(plain)
        if len(s.buf) > 6000: s.buf = s.buf[-3000:]
        if s.items and s.ready.search(s.buf): s.state = "done"

    def typed(s, line):
        if s.state != "rec": return
        lines = [x.strip() for x in s.buf.split("\n") if x.strip()]
        prompt = " ".join(lines[-1].split()) if lines else ""
        if s.ready.search(prompt): return                                  # a game command, not part of the login
        s.items.append((prompt, line)); s.buf = ""

    @staticmethod
    def pattern(prompt):
        tail = prompt[-45:].strip()
        rx = re.escape(tail).replace("\\ ", "\\s+")
        return "re:" + re.sub(r"(?:\\\d)+|\d+", r"\\d+", rx) if tail else ""

    def role(s, prompt, reply):
        p = prompt.lower()
        if "password" in p: s.password = reply; return "{pass}"
        if re.search(r"user-?id|login|user ?name|handle|your name|type it in|\"new\"", p): s.user = reply; return "{user}"
        if re.search(r"character|choose|select a", p) and reply and not re.fullmatch(r"\d+|[a-z]", reply, re.I): s.char = reply; return "{char}"
        return reply

    def script(s):
        counts = {}
        for pr, rep in s.items:
            if pr and not any(w in pr.lower() for w in ("password", "user", "login")): counts[(pr, rep)] = counts.get((pr, rep), 0) + 1
        out = ["# recorded from a real login on %s" % time.strftime("%Y-%m-%d"), "timeout 30"]; steps = []; done = set()
        for (pr, rep), n in counts.items():
            if n >= 2: out.append("answer %s => %s" % (s.pattern(pr), rep)); done.add((pr, rep))
        for pr, rep in s.items:
            if (pr, rep) in done: continue
            what = s.role(pr, rep); pat = s.pattern(pr)
            if pat: steps.append("wait " + pat)
            steps.append("send " + what if what else "send")
        return "\n".join(out + steps) + "\n"


class Manager:
    """Connect a saved slot: switch the world profile, open the socket, run the login, then the start commands. Reconnects on a drop if the slot says so."""
    def __init__(s, book, connect, send, say, run_command, switch, set_flags, connected, now=time.time):
        s.book, s.connect, s.send, s.say, s.run_command, s.switch, s.set_flags, s.connected, s.now = book, connect, send, say, run_command, switch, set_flags, connected, now
        s.rec = None; s.rec_note = ""; s.login = None; s.active = None; s.test = False; s.attempt = 0; s.retry_at = None; s._opening = False; s.on_change = lambda: None; s.state = "idle"

    def check(s, si, sj):
        if not (0 <= si < len(s.book.servers)): return "No such server."
        sv = s.book.servers[si]
        if not sv["host"].strip(): return "'%s' has no host. Fill it in first." % sv["name"]
        sl = sv["slots"][sj]
        steps, bad = parse_script(sl["steps"])
        if bad: return "The login script has a problem: " + "; ".join(bad)
        if not steps: return "The login script is empty."
        return ""

    def connect_slot(s, si, sj, test=False, reconnect=False):
        err = s.check(si, sj)
        if err: s.say("Connect: " + err); return False
        sv = s.book.servers[si]; sl = sv["slots"][sj]
        if not reconnect: s.attempt = 0
        s.retry_at = None
        try: s.switch(sv["profile"], sv.get("learned") or "apex_learned.json")
        except Exception as ex: s.say("Could not load the '%s' maps: %s" % (sv["profile"], ex))
        steps, _ = parse_script(sl["steps"])
        s.active, s.test, s.state = (si, sj), test, "login"
        s.login = Login(steps, s.say, s.send, {"user": sl["user"], "pass": sl["password"], "char": sl["char"], "name": sl["char"]}, now=s.now, secret=[sl["password"]])
        s.say("%s %s as %s (%s:%d), profile: %s." % ("Testing" if test else "Connecting to", sv["name"], slot_name(sl, sj), sv["host"], sv["port"], PROFILE_LABEL[sv["profile"]]))
        s._opening = True
        try: s.connect(sv["host"].strip(), int(sv["port"]))
        finally: s._opening = False
        s.on_change(); return True

    def feed(s, plain):
        if s.rec is not None: s.rec.feed(plain)
        if s.login is not None: s.login.feed(plain)

    def start_record(s):
        s.rec = LoginRecorder(); s.say("Recording your login: connect to the server and log in by hand. When the game prompt [HP=..] shows, the script is saved to its first free slot.")

    def typed(s, line):
        if s.rec is not None: s.rec.typed(line)

    def _finish_record(s, server_key):
        r, s.rec = s.rec, None
        host, _, port = (server_key or "").partition(":"); port = int(port) if port.isdigit() else 23
        si = next((i for i, x in enumerate(s.book.servers) if x["host"].lower() == host.lower() and x["port"] == port), None)
        if si is None and host: si = s.book.add(host, host, port, "stock")
        if si is None: s.say("Recorded the login but don't know the server, so it was not saved. Script:\n" + r.script()); return
        sv = s.book.servers[si]; sj = next((j for j, q in enumerate(sv["slots"]) if not slot_used(q)), 0); sl = sv["slots"][sj]
        sl["steps"] = r.script()
        for k, v in (("user", r.user), ("password", r.password), ("char", r.char)):
            if v and not sl.get(k): sl[k] = v
        steps, bad = parse_script(sl["steps"]); s.book.save(); s.on_change()
        s.say("Login recorded into %s, slot %d (%d steps%s). Test it from the Servers page." % (sv["name"], sj + 1, len(steps), "; check: " + "; ".join(bad) if bad else ""))

    def tick(s, server_key=""):
        t = s.now()
        if s.rec is not None and s.rec.state == "done": s._finish_record(server_key)
        if s.login is not None:
            s.login.tick()
            if s.login.state == "done": s._logged_in()
            elif s.login.state in ("failed", "cancelled"):
                bad = s.login.state == "failed"; s.login_why = getattr(s.login, "why", ""); s.login = None
                if bad:
                    si, sj = s.active; sl = s.book.servers[si]["slots"][sj]
                    if s.attempt and sl.get("reconnect") and re.search(r"already|full|too many", s.login_why or "", re.I) and s.attempt < MAX_RECONNECTS:
                        s.retry_at = s.now() + wait_secs(sl); s.state = "waiting"; s.say("Reconnect: the BBS still holds the old session (%s). Trying again in %d minutes." % (s.login_why, wait_secs(sl) // 60)); s.attempt += 1
                    else: s.active = None; s.retry_at = None; s.state = "failed"
                    s.on_change()                                                                   # a wrong password or a stuck prompt: don't hammer the server
        if s.retry_at is not None and t >= s.retry_at and s.active is not None:
            s.retry_at = None
            if not s.connected(): s.connect_slot(s.active[0], s.active[1], s.test, reconnect=True)

    def _logged_in(s):
        si, sj = s.active; sl = s.book.servers[si]["slots"][sj]; s.login = None; s.attempt = 0; s.state = "in"
        if s.test: s.say("Test finished: the login works. Start commands were not run."); s.on_change(); return
        flags = [f.strip() for f in re.split(r"[,\s]+", sl.get("flags", "")) if f.strip()]
        if flags: s.set_flags(flags)
        for ln in (sl.get("start") or "").splitlines():
            if ln.strip(): s.run_command(ln.strip())
        s.on_change()

    def closed(s, user_initiated):
        """The connection ended (remote drop, failed connect or your own disconnect)."""
        if s._opening: return
        if s.login is not None: s.login.cancel("the connection closed during the login"); s.login = None; s.state = "idle"
        if s.active is None: return
        si, sj = s.active; sl = s.book.servers[si]["slots"][sj]
        if user_initiated or not sl.get("reconnect") or s.test:
            s.active = None; s.retry_at = None; s.state = "idle"; s.on_change(); return
        if s.attempt >= MAX_RECONNECTS: s.say("Reconnect: giving up after %d tries." % s.attempt); s.active = None; s.state = "idle"; s.on_change(); return
        d = wait_secs(sl); s.attempt += 1; s.retry_at = s.now() + d; s.state = "waiting"
        s.say("Reconnect: connection lost ([Connection closed by remote host.]). Waiting %d minutes, then logging back in (try %d)." % (d // 60, s.attempt)); s.on_change()

    def cancel(s, why="stopped"):
        """Forget the active slot (you connected somewhere else, or pressed Stop)."""
        if s.login is not None: s.login.cancel(why)
        s.login = None; s.active = None; s.retry_at = None; s.state = "idle"; s.on_change()
