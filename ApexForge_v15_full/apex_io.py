"""apex_io: safe file saving and loading, log rotation, and a bounded input queue.

write_json: writes to a temporary file, keeps the previous good copy as <file>.bak, then swaps the new file in. A crash or power cut in the
middle of a save can no longer leave a half-written settings or map file.
read_json: reads the file; if it is damaged it falls back to the .bak copy.
rotate: when a log grows past a size it is renamed <file>.1 (the old .1 is dropped), so logs never grow without limit.
BudgetQueue: the game's incoming data queue, but one poll will only take a limited amount, so a flood of text can never freeze the window."""
import json, os, queue, shutil, time


def write_json(path, obj, **kw):
    tmp = "%s.tmp%d" % (path, os.getpid())
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, **kw); fh.flush()
            try: os.fsync(fh.fileno())
            except Exception: pass
        if os.path.exists(path) and os.path.getsize(path) > 2:
            try: shutil.copy2(path, path + ".bak")
            except Exception: pass
        os.replace(tmp, path); return True
    finally:
        if os.path.exists(tmp):
            try: os.remove(tmp)
            except Exception: pass


def read_json(path):
    """-> (data, source) where source is 'file', 'backup' or None."""
    for p, src in ((path, "file"), (path + ".bak", "backup")):
        try:
            with open(p, encoding="utf-8") as fh: return json.load(fh), src
        except FileNotFoundError: continue
        except Exception: continue
    return None, None


def rotate(path, max_bytes=5 * 1024 * 1024):
    try:
        if os.path.exists(path) and os.path.getsize(path) > max_bytes:
            if os.path.exists(path + ".1"): os.remove(path + ".1")
            os.replace(path, path + ".1"); return True
    except Exception: pass
    return False


def rotate_all(folder, names, max_bytes=5 * 1024 * 1024):
    for n in names: rotate(os.path.join(folder, n), max_bytes)
    try:                                                   # per-day logs and capture files: keep the newest 30 of each kind, drop the rest
        for sub, pre in (("logs", ""), ("", "apex_capture_")):
            d = os.path.join(folder, sub) if sub else folder
            if not os.path.isdir(d): continue
            fs = sorted((f for f in os.listdir(d) if f.startswith(pre) and f.endswith(".txt") and os.path.isfile(os.path.join(d, f)) and (sub or pre)), key=lambda f: os.path.getmtime(os.path.join(d, f)))
            for f in fs[:-30]:
                try: os.remove(os.path.join(d, f))
                except Exception: pass
            for f in fs[-30:]: rotate(os.path.join(d, f), max_bytes * 4)
    except Exception: pass


class BudgetQueue(queue.Queue):
    """A poll takes at most MAX_ITEMS items or about MAX_SECS seconds, then sees 'empty'; the rest waits for the next poll (30 ms later)."""
    MAX_ITEMS = 300; MAX_SECS = 0.04
    def __init__(s, *a, **k):
        queue.Queue.__init__(s, *a, **k); s._t0 = 0.0; s._last = 0.0; s._n = 0
    def get_nowait(s):
        now = time.perf_counter()
        if now - s._last > 0.025: s._t0 = now; s._n = 0                 # a new poll has begun
        s._last = now
        if s._n >= s.MAX_ITEMS or (s._n and now - s._t0 > s.MAX_SECS): raise queue.Empty
        s._n += 1
        return queue.Queue.get_nowait(s)
