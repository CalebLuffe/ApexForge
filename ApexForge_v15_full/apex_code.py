"""apex_code: a small scripting language for triggers, aliases and the Code page.

    // a comment
    set $x = 5                    set $name = "Eeter"      set @kills = @kills + 1      (@ = remembered between sessions, $ = this session)
    set $x += 1                   set $msg = "hp is $hp and I am in ${upper($room)}"
    if $hp_pct < 50 then          ...   elif $mana_pct < 20 then   ...   else   ...   end
    while $hp_pct < 90            ...   end           repeat 3   ...   end           for i in 1..5   ...   end        break / continue
    def heal(limit)               ...   return 1   end                                  call heal(40)    (the answer is in $result)
    send "bles"                   wait 2.5             waitfor "You feel lucky" timeout 10          (then $line, $g1.. hold the match)
    waitwalk                      (wait until a walk / goto / script has finished)
    say "text"   alert "text"   sound "chime"   exit
    #goto bank   #hunt Rhudaur   #on attack   #off all   #stop          (the same # commands triggers use)
    rest                          any other line is a game command ($x is filled in; ; separates several)
Use  send "wait"  for a game command that looks like a keyword.   Built-in values:  $hp $hpmax $hp_pct $mana $mana_pct $room $exits $me $leader $target
$monsters $fighting $resting $walking $kills $exp $level $party $time $line $args $0..$9 (the words after the name in  #run name words).
Functions: len lower upper trim int float str abs min max round rand contains startswith endswith replace word matches group rank seen
Safety: nothing runs until a trigger, alias or you start it; a loop that neither sends nor waits is stopped after 20,000 steps; Stop / #stop /
/stopcode end every script; a script only sends when the game is quiet and at its prompt (like triggers), one command at a time.
"""
import collections, json, os, random, re, time

MAX_TASKS = 6; MAX_DEPTH = 20; IDLE_LIMIT = 20000; PAUSE_EVERY = 150
KEYWORDS = {"set", "if", "elif", "else", "end", "while", "repeat", "for", "def", "call", "return", "break", "continue", "exit", "wait", "waitfor", "waitwalk", "send", "say", "alert", "sound", "print"}


class ScriptError(Exception):
    def __init__(s, msg, line=0): Exception.__init__(s, msg); s.msg = msg; s.line = line
    def __str__(s): return ("line %d: %s" % (s.line, s.msg)) if s.line else s.msg


# ------------------------------------------------------------------ expressions
TOK = re.compile(r"""\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<str>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|(?P<var>[$@][A-Za-z_]\w*|\$\d)|(?P<id>[A-Za-z_]\w*)|(?P<op>==|!=|<=|>=|&&|\|\||\.\.|[-+*/%<>(),!]))""")


def tokenize(text, line=0):
    pos = 0; out = []
    text = text.rstrip()
    while pos < len(text):
        m = TOK.match(text, pos)
        if not m or m.end() == pos: raise ScriptError("cannot read '%s'" % text[pos:pos + 12].strip(), line)
        pos = m.end(); k = m.lastgroup; v = m.group(k)
        if k == "num": out.append(("num", float(v) if "." in v else int(v)))
        elif k == "str": out.append(("str", bytes(v[1:-1], "utf-8").decode("unicode_escape") if "\\" in v else v[1:-1]))
        else: out.append((k, v))
    return out


class Parser:
    def __init__(s, toks, line=0): s.t = toks; s.i = 0; s.line = line
    def peek(s): return s.t[s.i] if s.i < len(s.t) else (None, None)
    def take(s): x = s.peek(); s.i += 1; return x
    def isop(s, *ops): k, v = s.peek(); return k == "op" and v in ops
    def isword(s, *ws): k, v = s.peek(); return k == "id" and v.lower() in ws
    def expect(s, op):
        if not s.isop(op): raise ScriptError("expected '%s'" % op, s.line)
        s.take()
    def parse(s):
        e = s.p_or()
        if s.i < len(s.t): raise ScriptError("unexpected '%s'" % (s.peek()[1],), s.line)
        return e
    def parse_until_end(s):
        e = s.p_or(); return e
    def p_or(s):
        a = s.p_and()
        while s.isop("||") or s.isword("or"): s.take(); a = ("bin", "or", a, s.p_and())
        return a
    def p_and(s):
        a = s.p_not()
        while s.isop("&&") or s.isword("and"): s.take(); a = ("bin", "and", a, s.p_not())
        return a
    def p_not(s):
        if s.isop("!") or s.isword("not"): s.take(); return ("un", "not", s.p_not())
        return s.p_cmp()
    def p_cmp(s):
        a = s.p_add()
        while True:
            if s.isop("==", "!=", "<", ">", "<=", ">="): op = s.take()[1]; a = ("bin", op, a, s.p_add())
            elif s.isword("contains"): s.take(); a = ("bin", "contains", a, s.p_add())
            else: return a
    def p_add(s):
        a = s.p_mul()
        while s.isop("+", "-"): op = s.take()[1]; a = ("bin", op, a, s.p_mul())
        return a
    def p_mul(s):
        a = s.p_un()
        while s.isop("*", "/", "%"): op = s.take()[1]; a = ("bin", op, a, s.p_un())
        return a
    def p_un(s):
        if s.isop("-"): s.take(); return ("un", "neg", s.p_un())
        return s.p_prim()
    def p_prim(s):
        k, v = s.take()
        if k == "num": return ("lit", v)
        if k == "str": return ("str", v)
        if k == "var": return ("var", v)
        if k == "op" and v == "(":
            e = s.p_or(); s.expect(")"); return e
        if k == "id":
            lw = v.lower()
            if lw in ("true", "false"): return ("lit", lw == "true")
            if lw == "null": return ("lit", None)
            if s.isop("("):
                s.take(); args = []
                if not s.isop(")"):
                    args.append(s.p_or())
                    while s.isop(","): s.take(); args.append(s.p_or())
                s.expect(")"); return ("fn", lw, args)
            raise ScriptError("'%s' is not a value (variables start with $ or @)" % v, s.line)
        raise ScriptError("expression expected", s.line)


def parse_expr(text, line=0):
    toks = tokenize(text, line)
    if not toks: raise ScriptError("expression expected", line)
    return Parser(toks, line).parse()


INTERP = re.compile(r"\$\{([^}]*)\}|([$@][A-Za-z_]\w*)|\$(\d)")


def num(v):
    if isinstance(v, bool): return int(v)
    if isinstance(v, (int, float)): return v
    try:
        f = float(str(v).strip()); return int(f) if f == int(f) and "." not in str(v) else f
    except Exception: return None


def truthy(v):
    if v is None or v is False: return False
    if isinstance(v, (int, float)): return v != 0
    return str(v).strip().lower() not in ("", "0", "false", "no", "null")


def show(v):
    if v is None: return ""
    if isinstance(v, bool): return "1" if v else "0"
    if isinstance(v, float) and v == int(v): return str(int(v))
    if isinstance(v, float): return ("%.3f" % v).rstrip("0").rstrip(".")
    return str(v)


# ------------------------------------------------------------------ statements
def parse_program(text):
    """-> (block, funcs). Raises ScriptError with the line number."""
    lines = []
    for n, raw in enumerate(text.replace("\r", "").split("\n"), 1):
        t = raw.strip()
        if not t or t.startswith("//"): continue
        lines.append((n, t))
    funcs = {}; pos = [0]

    def block(stop):
        out = []
        while pos[0] < len(lines):
            n, t = lines[pos[0]]; w = t.split(None, 1)[0].lower().rstrip("(") if t else ""
            if w in stop: return out
            pos[0] += 1
            out.append(stmt(n, t, w))
        if stop and "end" in stop: raise ScriptError("missing 'end'", lines[-1][0] if lines else 0)
        return out

    def stmt(n, t, w):
        rest = t[len(t.split(None, 1)[0]):].strip() if " " in t or "\t" in t else ""
        if w == "set":
            m = re.match(r"^set\s+([$@]?)([A-Za-z_]\w*)\s*(\+=|-=|=)\s*(.+)$", t, re.I)
            if not m: raise ScriptError("write it as  set $name = value", n)
            return ("set", ("@" if m.group(1) == "@" else "$") + m.group(2), m.group(3), parse_expr(m.group(4), n), n)
        if w == "if":
            conds = []; cond = re.sub(r"\s+then$", "", rest, flags=re.I)
            if not cond: raise ScriptError("if needs a condition", n)
            body = block({"elif", "else", "end"}); conds.append((parse_expr(cond, n), body)); els = None
            while True:
                if pos[0] >= len(lines): raise ScriptError("missing 'end' for if", n)
                n2, t2 = lines[pos[0]]; w2 = t2.split(None, 1)[0].lower(); pos[0] += 1
                if w2 == "elif":
                    c2 = re.sub(r"\s+then$", "", t2[4:].strip(), flags=re.I); body = block({"elif", "else", "end"}); conds.append((parse_expr(c2, n2), body))
                elif w2 == "else": els = block({"end"})
                else: break
            return ("if", conds, els, n)
        if w == "while":
            cond = re.sub(r"\s+do$", "", rest, flags=re.I)
            if not cond: raise ScriptError("while needs a condition", n)
            body = block({"end"}); pos[0] += 1; return ("while", parse_expr(cond, n), body, n)
        if w == "repeat":
            body = block({"end"}); pos[0] += 1; return ("repeat", parse_expr(rest or "1", n), body, n)
        if w == "for":
            m = re.match(r"^for\s+\$?([A-Za-z_]\w*)\s+in\s+(.+?)\s*(?:\.\.|\bto\b)\s*(.+)$", t, re.I)
            if not m: raise ScriptError("write it as  for i in 1..5", n)
            body = block({"end"}); pos[0] += 1; return ("for", m.group(1), parse_expr(m.group(2), n), parse_expr(m.group(3), n), body, n)
        if w == "def":
            m = re.match(r"^def\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*$", t, re.I) or re.match(r"^def\s+([A-Za-z_]\w*)\s*$", t, re.I)
            if not m: raise ScriptError("write it as  def name(a, b)", n)
            params = [p.strip().lstrip("$") for p in (m.group(2).split(",") if m.lastindex and m.lastindex > 1 else []) if p.strip()]
            body = block({"end"}); pos[0] += 1; funcs[m.group(1).lower()] = (params, body); return ("nop",)
        if w == "call":
            m = re.match(r"^call\s+([A-Za-z_]\w*)\s*(?:\((.*)\))?\s*$", t, re.I)
            if not m: raise ScriptError("write it as  call name(a, b)", n)
            args = split_args(m.group(2) or "", n); return ("call", m.group(1).lower(), args, n)
        if w == "return": return ("return", parse_expr(rest, n) if rest else None, n)
        if w in ("break", "continue", "exit", "waitwalk"):
            if w == "waitwalk" and rest: return ("waitwalk", parse_expr(rest, n), n)
            return (w, n) if w != "waitwalk" else ("waitwalk", None, n)
        if w in ("end", "elif", "else"): raise ScriptError("'%s' without a matching block" % w, n)
        if w == "wait": return ("wait", parse_expr(rest, n), n)
        if w == "waitfor":
            m = re.match(r"^waitfor\s+(.+?)(?:\s+timeout\s+(.+))?$", t, re.I)
            return ("waitfor", parse_expr(m.group(1), n), parse_expr(m.group(2), n) if m.group(2) else None, n)
        if w in ("send", "say", "alert", "sound", "print"): return (w if w != "print" else "say", parse_expr(rest, n), n)
        if t.startswith("#"): return ("hash", t, n)
        return ("raw", t, n)

    prog = block(set())
    return prog, funcs


def split_args(text, line):
    out = []; depth = 0; cur = ""; q = ""
    for ch in text:
        if q:
            cur += ch
            if ch == q: q = ""
            continue
        if ch in "\"'": q = ch; cur += ch
        elif ch == "(": depth += 1; cur += ch
        elif ch == ")": depth -= 1; cur += ch
        elif ch == "," and depth == 0: out.append(cur); cur = ""
        else: cur += ch
    if cur.strip(): out.append(cur)
    return [parse_expr(a, line) for a in out if a.strip()]


def check(text):
    """-> [] or ['line 3: ...'] (syntax only)."""
    try: parse_program(text); return []
    except ScriptError as ex: return [str(ex)]


# ------------------------------------------------------------------ the interpreter
class Interp:
    def __init__(s, code, name, prog, funcs, args=""):
        s.code = code; s.name = name; s.prog = prog; s.funcs = funcs; s.idle = 0; s.steps = 0; s.depth = 0; s.line = 0
        words = args.split(); loc = {"0": args, "args": args}
        for i, w in enumerate(words[:9], 1): loc[str(i)] = w
        s.top = loc

    # --- values
    def var(s, name, fr):
        k = name[1:]
        if name[0] == "@": return s.code.pvars.get(k)
        if k in fr: return fr[k]
        if k in s.top and fr is not s.top and k.isdigit(): return s.top[k]
        if k in s.code.vars: return s.code.vars[k]
        return s.code.builtin(k)
    def interp(s, text, fr):
        def rep(m):
            if m.group(1) is not None: return show(s.ev(parse_expr(m.group(1), s.line), fr))
            if m.group(2): return show(s.var(m.group(2), fr))
            return show(s.var("$" + m.group(3), fr))
        return INTERP.sub(rep, text)
    def ev(s, e, fr):
        k = e[0]
        if k == "lit": return e[1]
        if k == "str": return s.interp(e[1], fr)
        if k == "var": return s.var(e[1], fr)
        if k == "un":
            v = s.ev(e[2], fr)
            if e[1] == "not": return not truthy(v)
            n = num(v); return -n if n is not None else 0
        if k == "bin":
            op = e[1]
            if op == "and": a = s.ev(e[2], fr); return a if not truthy(a) else s.ev(e[3], fr)
            if op == "or": a = s.ev(e[2], fr); return a if truthy(a) else s.ev(e[3], fr)
            a = s.ev(e[2], fr); b = s.ev(e[3], fr)
            if op == "contains": return show(b).lower() in show(a).lower()
            if op in ("==", "!=", "<", ">", "<=", ">="):
                na, nb = num(a), num(b)
                x, y = (na, nb) if (na is not None and nb is not None) else (show(a).lower(), show(b).lower())
                return {"==": x == y, "!=": x != y, "<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
            na, nb = num(a), num(b)
            if op == "+":
                if na is not None and nb is not None and not (isinstance(a, str) and not a.strip().lstrip("-").replace(".", "", 1).isdigit()): return na + nb
                return show(a) + show(b)
            if na is None or nb is None: raise ScriptError("'%s' needs numbers (got '%s' and '%s')" % (op, show(a), show(b)), s.line)
            if op == "-": return na - nb
            if op == "*": return na * nb
            if op in ("/", "%"):
                if nb == 0: raise ScriptError("division by zero", s.line)
                return na / nb if op == "/" else na % nb
        if k == "fn": return s.code.call_builtin(e[1], [s.ev(a, fr) for a in e[2]], s.line)
        raise ScriptError("cannot evaluate", s.line)

    def count(s):
        s.steps += 1; s.idle += 1
        if s.idle > IDLE_LIMIT: raise ScriptError("runaway loop: %d steps without sending or waiting" % IDLE_LIMIT, s.line)

    def setvar(s, target, op, val, fr):
        k = target[1:]
        if op != "=":
            cur = num(s.var(target, fr)) or 0; v = num(val)
            if v is None: raise ScriptError("'%s' needs a number" % op, s.line)
            val = cur + v if op == "+=" else cur - v
        if target[0] == "@": s.code.pvars[k] = val; s.code.pdirty = True
        elif k in fr and fr is not s.top: fr[k] = val
        else: s.code.vars[k] = val

    # --- running
    def run(s, args=None):
        fr = s.top
        r = yield from s.block(s.prog, fr)

    def block(s, stmts, fr):
        for st in stmts:
            s.count()
            if s.idle % PAUSE_EVERY == 0: yield ("pause",)
            k = st[0]
            if k == "nop": continue
            s.line = st[-1] if isinstance(st[-1], int) else s.line
            if k == "set": s.setvar(st[1], st[2], s.ev(st[3], fr), fr)
            elif k == "raw":
                for c in s.interp(st[1], fr).split(";"):
                    if c.strip(): s.idle = 0; yield ("send", c.strip())
            elif k == "send": s.idle = 0; yield ("send", show(s.ev(st[1], fr)))
            elif k == "hash": s.idle = 0; yield ("hash", s.interp(st[1], fr))
            elif k == "say": s.code.say(show(s.ev(st[1], fr)), s.name)
            elif k == "alert": s.code.alert(show(s.ev(st[1], fr)))
            elif k == "sound": s.code.sound(show(s.ev(st[1], fr)))
            elif k == "wait":
                n = num(s.ev(st[1], fr))
                if n is None: raise ScriptError("wait needs a number of seconds", s.line)
                s.idle = 0; yield ("wait", max(0.0, min(3600.0, float(n))))
            elif k == "waitwalk":
                n = num(s.ev(st[1], fr)) if st[1] is not None else 120
                s.idle = 0; yield ("waitwalk", float(n or 120))
            elif k == "waitfor":
                pat = show(s.ev(st[1], fr)); to = num(s.ev(st[2], fr)) if st[2] is not None else 30
                s.idle = 0; res = yield ("waitfor", pat, float(to or 30))
                s.code.vars["timeout"] = 0 if res else 1
                if res:
                    s.code.vars["line"] = res[0]
                    for i, g in enumerate(res[1][:9], 1): s.code.vars["g%d" % i] = g
            elif k == "if":
                for cond, body in st[1]:
                    if truthy(s.ev(cond, fr)): r = yield from s.block(body, fr); break
                else:
                    r = (yield from s.block(st[2], fr)) if st[2] is not None else None
                if r: return r
            elif k == "while":
                while truthy(s.ev(st[1], fr)):
                    r = yield from s.block(st[2], fr)
                    if r:
                        if r[0] == "break": break
                        if r[0] == "continue": continue
                        return r
                    s.count()
                    if s.idle % PAUSE_EVERY == 0: yield ("pause",)
            elif k == "repeat":
                n = num(s.ev(st[1], fr)) or 0
                for _i in range(int(min(n, 100000))):
                    r = yield from s.block(st[2], fr)
                    if r:
                        if r[0] == "break": break
                        if r[0] == "continue": continue
                        return r
            elif k == "for":
                a = num(s.ev(st[2], fr)); b = num(s.ev(st[3], fr))
                if a is None or b is None: raise ScriptError("for needs numbers", s.line)
                i = a; step = 1 if b >= a else -1; loc = fr if fr is not s.top else s.code.vars
                while (i <= b) if step > 0 else (i >= b):
                    loc[st[1]] = i
                    r = yield from s.block(st[4], fr)
                    if r:
                        if r[0] == "break": break
                        if r[0] == "continue": i += step; continue
                        return r
                    i += step; s.count()
            elif k == "call":
                f = s.funcs.get(st[1]) or s.code.funcs.get(st[1])
                if f is None: raise ScriptError("no function called '%s'" % st[1], s.line)
                if s.depth >= MAX_DEPTH: raise ScriptError("functions call each other too deeply", s.line)
                params, body = f; vals = [s.ev(a, fr) for a in st[2]]
                nf = {p: (vals[i] if i < len(vals) else None) for i, p in enumerate(params)}
                s.depth += 1
                try: r = yield from s.block(body, nf)
                finally: s.depth -= 1
                s.code.vars["result"] = r[1] if r and r[0] == "return" else None
                if r and r[0] == "exit": return r
            elif k == "return": return ("return", s.ev(st[1], fr) if st[1] is not None else None)
            elif k in ("break", "continue", "exit"): return (k,)
        return None


class Task:
    def __init__(s, name, gen, interp):
        s.name = name; s.gen = gen; s.it = interp; s.wake = 0.0; s.wait = None; s.pending = None; s.started = time.time(); s.sent = 0; s.done = False; s.walkwait = None


class Code:
    def __init__(s, eng, scripts_path, vars_path):
        s.e = eng; s.sp = scripts_path; s.vp = vars_path; s.now = (eng.now if eng is not None else time.time)
        s.scripts = {}; s.funcs = {}; s.errors = {}; s.vars = {}; s.pvars = {}; s.tasks = []; s.log = collections.deque(maxlen=300); s.pdirty = False; s.sdirty = False
        s.last_line = ""; s.cache = {}; s.version = 0; s.saved_t = 0.0; s.stats = {"runs": 0, "errors": 0}
        s.load(); s.rebuild()

    # ---- storage
    def load(s):
        try:
            with open(s.sp, encoding="utf-8") as fh: s.scripts = {str(k): str(v) for k, v in json.load(fh).items()}
        except Exception: s.scripts = {}
        try:
            with open(s.vp, encoding="utf-8") as fh: s.pvars = dict(json.load(fh))
        except Exception: s.pvars = {}
    def save(s, final=False):
        for path, data, flag in ((s.sp, s.scripts, "sdirty"), (s.vp, s.pvars, "pdirty")):
            if not (getattr(s, flag) or final) or not path: continue
            try:
                tmp = path + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh: json.dump(data, fh, indent=1)
                os.replace(tmp, path); setattr(s, flag, False)
            except Exception: pass
    def autosave(s, t):
        if (s.pdirty or s.sdirty) and time.time() - s.saved_t > 20.0: s.saved_t = time.time(); s.save()

    def set_script(s, name, text): s.scripts[name] = text; s.sdirty = True; s.rebuild(); s.save()
    def delete_script(s, name): s.scripts.pop(name, None); s.cache.pop(name, None); s.sdirty = True; s.rebuild(); s.save()
    def rebuild(s):
        """Compile every script; collect the functions (def) so any script can call any other."""
        s.funcs = {}; s.errors = {}; s.cache = {}
        for name, text in s.scripts.items():
            try:
                prog, funcs = parse_program(text); s.cache[name] = (prog, funcs); s.funcs.update(funcs)
            except ScriptError as ex: s.errors[name] = str(ex)
        s.version += 1

    # ---- environment
    def builtin(s, k):
        e = s.e
        if e is None: return None
        try:
            if k in ("hp", "hpmax", "mana"): hp, mx, ma = e.vitals(); return {"hp": hp, "hpmax": mx, "mana": ma}[k]
            if k == "hp_pct": return int(e.frac())
            if k == "mana_pct": hp, mx, ma = e.vitals(); return int(e.mana_pct(ma))
            if k == "room": return e.title or ""
            if k == "exits": return e.exits or ""
            if k == "me": return ((e.char or {}).get("name", "") or "").split(" ")[0]
            if k == "leader": return (e.party.leader if e.party is not None else "") or ""
            if k == "target": return e.last_target or ""
            if k == "monsters": return len(e.monsters)
            if k == "fighting": return bool(e.fighting())
            if k == "resting": return bool(e.game_resting)
            if k == "walking": return bool(e.auto_move and e.queue)
            if k == "kills": return e.kills
            if k == "exp": return (e.char or {}).get("exp", 0)
            if k == "level": return (e.char or {}).get("level", 0)
            if k == "party": return len(e.party.members) if e.party is not None else 0
            if k == "time": return int(time.time())
        except Exception: return None
        return None

    def call_builtin(s, fn, a, line):
        def need(n):
            if len(a) < n: raise ScriptError("%s() needs %d value(s)" % (fn, n), line)
        try:
            if fn == "len": need(1); return len(show(a[0]))
            if fn == "lower": need(1); return show(a[0]).lower()
            if fn == "upper": need(1); return show(a[0]).upper()
            if fn == "trim": need(1); return show(a[0]).strip()
            if fn == "int": need(1); n = num(a[0]); return int(n) if n is not None else 0
            if fn == "float": need(1); n = num(a[0]); return float(n) if n is not None else 0.0
            if fn == "str": need(1); return show(a[0])
            if fn == "abs": need(1); return abs(num(a[0]) or 0)
            if fn == "round": need(1); return round(num(a[0]) or 0, int(num(a[1]) or 0) if len(a) > 1 else 0)
            if fn in ("min", "max"): need(1); v = [num(x) for x in a if num(x) is not None]; return (min if fn == "min" else max)(v) if v else 0
            if fn == "rand": need(2); return random.randint(int(num(a[0]) or 0), int(num(a[1]) or 0))
            if fn == "contains": need(2); return show(a[1]).lower() in show(a[0]).lower()
            if fn == "startswith": need(2); return show(a[0]).lower().startswith(show(a[1]).lower())
            if fn == "endswith": need(2); return show(a[0]).lower().endswith(show(a[1]).lower())
            if fn == "replace": need(3); return show(a[0]).replace(show(a[1]), show(a[2]))
            if fn == "word": need(2); w = show(a[0]).split(); i = int(num(a[1]) or 1); return w[i - 1] if 0 < i <= len(w) else ""
            if fn == "matches": need(2); return re.search(show(a[1]), show(a[0]), re.I) is not None
            if fn == "group":
                need(3); m = re.search(show(a[1]), show(a[0]), re.I); i = int(num(a[2]) or 0)
                return (m.group(i) if m and i <= (m.re.groups) else "") or ""
            if fn == "rank":
                need(1); p = getattr(s.e, "pdir", None); return p.rank_of(show(a[0])) if p is not None else "neutral"
            if fn == "seen":
                need(1); q = show(a[0]).lower(); return any(q in str(m).lower() for m in (s.e.monsters if s.e is not None else []))
        except ScriptError: raise
        except Exception as ex: raise ScriptError("%s(): %s" % (fn, ex), line)
        raise ScriptError("no function called %s()" % fn, line)

    # ---- output
    def say(s, text, name=""):
        s.log.append((time.time(), name, text)); s.version += 1
        if s.e is not None: s.e.say("[%s] %s" % (name or "script", text))
    def alert(s, text):
        s.log.append((time.time(), "alert", text))
        if s.e is not None: s.e.alert(text)
    def sound(s, name):
        e = s.e
        if e is not None and getattr(e, "sounds", None) is not None: e.sounds.play(name, why="script")
        elif e is not None: e.chime()

    # ---- running
    def run(s, name, args="", force=False):
        if name not in s.scripts: s.log.append((time.time(), name, "no script called '%s'" % name)); s.say("no script called '%s' (see the Code page)." % name, "code"); return None
        if name in s.errors: s.say("'%s' has an error: %s" % (name, s.errors[name]), "code"); return None
        if not force and any(t.name == name and not t.done for t in s.tasks): s.say("'%s' is already running (#stopcode %s to end it)." % (name, name), "code"); return None
        live = [t for t in s.tasks if not t.done]
        if len(live) >= MAX_TASKS: s.say("too many scripts running (%d)." % MAX_TASKS, "code"); return None
        prog, funcs = s.cache[name]; it = Interp(s, name, prog, funcs, args)
        t = Task(name, it.run(), it); s.tasks.append(t); s.stats["runs"] += 1; s.version += 1
        s.log.append((time.time(), name, "started" + ((" with: " + args) if args else "")))
        return t
    def run_text(s, text, args="", name="(typed)"):
        try: prog, funcs = parse_program(text)
        except ScriptError as ex: s.say(str(ex), name); return None
        s.funcs.update(funcs); it = Interp(s, name, prog, funcs, args); t = Task(name, it.run(), it); s.tasks.append(t); return t
    def running(s): return [t.name for t in s.tasks if not t.done]
    def stop(s, name=None):
        n = 0
        for t in s.tasks:
            if not t.done and (name is None or t.name == name): t.done = True; n += 1
        if n: s.log.append((time.time(), name or "all", "stopped")); s.version += 1
        s.tasks = [t for t in s.tasks if not t.done]
        return n

    def eval(s, text):
        """One expression, for /eval and the Code page."""
        it = Interp(s, "(eval)", [], {}); return it.ev(parse_expr(text), it.top)

    def feed(s, ln, t):
        s.last_line = ln
        for task in s.tasks:
            w = task.wait
            if w is not None and not task.done and w[0] == "line":
                try: m = re.search(w[1], ln, re.I)
                except re.error: m = None
                if m: task.wait = None; task.resume = (ln, list(m.groups())); task.wake = 0.0

    def hash(s, cmd, arg, name=""):
        """# commands for triggers / aliases:  #run name words   #set $x = expr   #stopcode [name]   #eval expr"""
        c = cmd.lower()
        if c == "run":
            w = arg.split(None, 1); return s.run(w[0], w[1] if len(w) > 1 else "") if w else None
        if c == "set":
            t = s.run_text("set " + arg, name="#set"); return t
        if c == "stopcode": s.stop(arg.strip() or None); return None
        return None

    def tick(s, t, ready=True):
        """Drive the scripts. Returns True when one game command was sent (the engine then ends its tick)."""
        e = s.e; sent = False
        for task in list(s.tasks):
            if task.done: continue
            if task.wait is not None:
                kind = task.wait[0]
                if kind == "line" and t >= task.wait[2]: task.wait = None; task.resume = None
                elif kind == "walk":
                    walking = bool(e is not None and e.auto_move and e.queue)
                    if not walking or t >= task.wait[1]: task.wait = None; task.resume = None
                    else: continue
                else: pass
                if task.wait is not None: continue
            if t < task.wake: continue
            budget = 12
            while budget > 0 and not task.done:
                budget -= 1
                try:
                    if task.pending is not None: item, task.pending = task.pending, None
                    else:
                        res = getattr(task, "resume", None); task.resume = None
                        item = task.gen.send(res) if getattr(task, "started_gen", False) else next(task.gen)
                        task.started_gen = True
                except StopIteration: task.done = True; s.log.append((time.time(), task.name, "finished")); s.version += 1; break
                except ScriptError as ex:
                    task.done = True; s.stats["errors"] += 1; s.say("stopped: %s" % ex, task.name)
                    if e is not None: e.alert("Script '%s' stopped: %s" % (task.name, ex))
                    break
                except Exception as ex: task.done = True; s.say("crashed: %s" % ex, task.name); break
                k = item[0]
                if k == "send":
                    if sent or not ready or e is None or not e.gate(): task.pending = item; break
                    e.send(item[1]); task.sent += 1; sent = True; task.wake = t + 0.4; break
                if k == "hash":
                    s.do_hash(item[1], task)
                    continue
                if k == "wait": task.wake = t + item[1]; break
                if k == "waitfor": task.wait = ("line", item[1], t + item[2]); break
                if k == "waitwalk": task.wait = ("walk", t + item[1]); break
                if k == "pause": task.wake = t; break
        s.tasks = [x for x in s.tasks if not x.done]
        return sent

    def do_hash(s, text, task):
        e = s.e; parts = text[1:].split(None, 1); cmd = (parts[0] if parts else "").lower(); arg = parts[1].strip() if len(parts) > 1 else ""
        if e is None: return
        try:
            if cmd == "goto": e.goto(arg)
            elif cmd == "hunt":
                f = e.find_script(arg)
                if f: e.select(f[0]); e.go_hunt(f[0])
                else: s.say("no MegaMUD script matching '%s'" % arg, task.name)
            elif cmd in ("run", "set", "stopcode"): s.hash(cmd, arg, task.name)
            elif e.triggers is not None: e.triggers._special(text, task.name)
        except Exception as ex: s.say("#%s failed: %s" % (cmd, ex), task.name)

    def special(s, text, name=""):
        """A '#run name words' / '#set $x = 1' / '#goto bank' written in a trigger, alias or timer action."""
        class _T: pass
        t = _T(); t.name = name or "trigger"; s.do_hash(text, t)

    def stop_all(s, why=""): return s.stop(None)
