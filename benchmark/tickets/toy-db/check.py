#!/usr/bin/env python3
"""check.py <toydb binary> [--json FILE]: black-box acceptance check for the
toy-db ticket. The factory runs never see it. Every check follows from a
sentence in ticket.md. Exit 0 when all pass. Takes well under a minute."""
import argparse, json, os, random, shutil, signal, subprocess, sys, tempfile, threading, time

CHECKS = []


def check(ac):
    def deco(fn):
        CHECKS.append((ac, fn.__name__, (fn.__doc__ or "").strip(), fn))
        return fn
    return deco


def need(cond, msg):
    if not cond:
        raise AssertionError(msg)


class DB:
    def __init__(self, path):
        self.p = subprocess.Popen([BIN, path], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL)
        self.timer = threading.Timer(30, self.p.kill)   # a hang becomes a failure
        self.timer.start()

    def line(self):
        l = self.p.stdout.readline()
        need(l.endswith(b"\n"), "no answer (process ended or hung)")
        return l[:-1]

    def send(self, cmd):
        try:
            self.p.stdin.write((cmd if isinstance(cmd, bytes) else cmd.encode()) + b"\n")
            self.p.stdin.flush()
        except BrokenPipeError:
            raise AssertionError("process ended before %r" % cmd[:60])

    def __call__(self, cmd, want=None):
        self.send(cmd)
        got = self.line()
        if want is not None:
            w = want if isinstance(want, bytes) else want.encode()
            need(got == w, "%r answered %r, expected %r" % (cmd[:60], got[:80], w[:80]))
        return got

    def error(self, cmd):
        got = self(cmd)
        need(got.startswith(b"error "), "%r answered %r, expected an error" % (cmd[:60], got[:80]))

    def scan(self, tx, a, b):
        self.send("scan %s %s %s" % (tx, a, b))
        rows = []
        while True:
            l = self.line()
            if l == b"end":
                return rows
            need(l.startswith(b"row "), "scan answered %r" % l[:80])
            k, _, v = l[4:].partition(b" ")
            rows.append((k.decode("latin1"), v.decode("latin1")))

    def put(self, **kv):
        self("begin _p", "ok")
        for k, v in kv.items():
            self("put _p %s %s" % (k, v), "ok")
        self("commit _p", "ok")

    def dump(self):
        self("begin _d", "ok")
        r = dict(self.scan("_d", "!", "~~~~"))
        self("commit _d", "ok")
        return r

    def close(self):
        self.p.stdin.close()
        rc = self.p.wait(10)
        self.timer.cancel()
        return rc

    def kill(self):
        self.p.send_signal(signal.SIGKILL)
        self.p.wait()
        self.timer.cancel()


def opened(path):
    """(rc, stderr) of opening a file with no commands."""
    r = subprocess.run([BIN, path], input=b"", capture_output=True, timeout=20)
    return r.returncode, r.stderr


def reopened(path):
    db = DB(path)
    try:
        return db.dump()
    finally:
        db.kill()


def read(p):
    with open(p, "rb") as fh:
        return fh.read()


def write(p, b):
    with open(p, "wb") as fh:
        fh.write(b)


# 1 primitives
@check(1)
def primitives(d):
    """put, get, delete, scan and own writes"""
    db = DB(d + "/a")
    db("begin t", "ok"); db("get t k", "none"); db("put t k one two  three ", "ok")
    db("get t k", "value one two  three "); db("put t k v2", "ok"); db("get t k", "value v2")
    db("delete t k", "ok"); db("get t k", "none"); db("delete t nope", "ok"); db("commit t", "ok")
    need(db.close() == 0, "exit code at end of input is not 0")


@check(1)
def scan_order_and_bounds(d):
    """byte order, start included, end excluded, own writes and deletes merged in"""
    db = DB(d + "/a")
    db.put(b="1", a="2", B="3", aa="4", z="5")
    need([k for k, _ in db.dump().items()] == ["B", "a", "aa", "b", "z"], "not in byte order")
    db("begin t", "ok"); db("put t ab 9", "ok"); db("delete t aa", "ok"); db("put t b new", "ok")
    need(db.scan("t", "a", "z") == [("a", "2"), ("ab", "9"), ("b", "new")], "own writes not merged into scan")
    need(db.scan("t", "b", "b") == [] and db.scan("t", "z", "a") == [], "empty range is not empty")
    db.close()


@check(1)
def limits(d):
    """256-byte keys and names, 65536-byte values, arbitrary value bytes, across a reopen"""
    db = DB(d + "/a"); k, v, n = b"k" * 256, b"v" * 65536, b"t" * 256
    raw = bytes(b for b in range(1, 256) if b not in (10, 13))
    db(b"begin " + n, "ok"); db(b"put " + n + b" " + k + b" " + v, "ok"); db(b"put " + n + b" raw x" + raw, "ok")
    db(b"commit " + n, "ok"); db.close()
    db = DB(d + "/a"); db("begin t", "ok")
    db(b"get t " + k, b"value " + v); db("get t raw", b"value x" + raw); db.close()


@check(1)
def limits_enforced(d):
    """257-byte key and 65537-byte value are errors and the program carries on"""
    db = DB(d + "/a"); db("begin t", "ok")
    db.error(b"put t " + b"k" * 257 + b" v"); db.error(b"put t k " + b"v" * 65537); db.error(b"begin " + b"t" * 257)
    db("get t k", "none"); db("commit t", "ok"); db.close()


# 2 atomic
@check(2)
def no_trace(d):
    """abort, end of input and kill leave nothing; names can be used again"""
    db = DB(d + "/a"); db.put(k="0")
    db("begin t", "ok"); db("put t k 1", "ok"); db("put t n 1", "ok"); db("abort t", "ok")
    need(db.dump() == {"k": "0"}, "abort left a trace")
    db("begin t", "ok"); db("get t k", "value 0"); db("delete t k", "ok"); db.close()
    need(reopened(d + "/a") == {"k": "0"}, "end of input left a trace")
    db = DB(d + "/a"); db("begin t", "ok"); db("put t k 2", "ok"); db.kill()
    need(reopened(d + "/a") == {"k": "0"}, "kill before commit left a trace")


@check(2)
def conflict_leaves_no_trace(d):
    """none of a conflicting transaction's writes appear, now or after a reopen"""
    db = DB(d + "/a"); db.put(k="0")
    db("begin a", "ok"); db("begin b", "ok"); db("get a k", "value 0"); db("get b k", "value 0")
    db("put a k 1", "ok"); db("put b k 2", "ok"); db("put b other 2", "ok")
    db("commit a", "ok"); db("commit b", "conflict"); db.error("get b k")
    need(db.dump() == {"k": "1"}, "conflict left a trace"); db("begin b", "ok"); db.close()
    need(reopened(d + "/a") == {"k": "1"}, "conflict left a trace on disk")


# 3 isolated
@check(3)
def snapshot(d):
    """reads and scans stay as at begin while others commit, including deletes and inserts"""
    db = DB(d + "/a"); db.put(a="0", b="0")
    db("begin r", "ok")
    db("begin w", "ok"); db("put w a 1", "ok"); db("get r a", "value 0"); db("delete w b", "ok"); db("put w c 1", "ok")
    db("commit w", "ok"); db.put(a="2")
    db("get r a", "value 0"); db("get r b", "value 0"); db("get r c", "none")
    need(db.scan("r", "a", "z") == [("a", "0"), ("b", "0")], "scan is not the snapshot")
    db("commit r", "ok"); need(db.dump() == {"a": "2", "c": "1"}, "wrong final state"); db.close()


@check(3)
def write_skew(d):
    """two transactions read both keys and each write one: they cannot both commit"""
    db = DB(d + "/a"); db.put(x="1", y="1")
    for t in "ab":
        db("begin " + t, "ok"); db("get %s x" % t, "value 1"); db("get %s y" % t, "value 1")
    db("put a x 0", "ok"); db("put b y 0", "ok")
    db("commit a", "ok"); db("commit b", "conflict"); db.close()


@check(3)
def phantom(d):
    """two transactions scan a range and each insert into it: they cannot both commit"""
    db = DB(d + "/a")
    for t in "ab":
        db("begin " + t, "ok"); need(db.scan(t, "p", "q") == [], "range not empty")
    db("put a p1 x", "ok"); db("put b p2 x", "ok")
    db("commit a", "ok"); db("commit b", "conflict"); db.close()


@check(3)
def absent_read(d):
    """a get that found nothing still counts as a read"""
    db = DB(d + "/a")
    for t in "ab":
        db("begin " + t, "ok"); db("get %s lock" % t, "none"); db("put %s lock %s" % (t, t), "ok")
    db("commit a", "ok"); db("commit b", "conflict"); db.close()


@check(3)
def no_false_conflicts(d):
    """different data and read-only transactions never conflict"""
    db = DB(d + "/a"); db.put(a="0", b="0", m="0")
    db("begin r", "ok"); db.scan("r", "a", "z")
    db("begin s", "ok"); db("begin t", "ok"); db("get s a", "value 0"); db("put s a 1", "ok")
    need(db.scan("t", "b", "c") == [("b", "0")], "bad scan"); db("put t b 1", "ok")
    db("commit s", "ok"); db("commit t", "ok"); db("commit r", "ok"); db.close()


@check(3)
def random_serialisable(d):
    """400 random interleaved transactions: snapshots exact, and committed ones have a serial order"""
    rnd = random.Random(7); keys = ["k%d" % i for i in range(6)]
    db = DB(d + "/a"); state, commits, live, done, n = {}, [], {}, 0, 0
    while done < 400:
        if len(live) < 4 and rnd.random() < .4:
            n += 1; t = "t%d" % n; db("begin " + t, "ok")
            live[t] = {"snap": dict(state), "at": len(commits), "reads": set(), "w": {}}; continue
        if not live:
            continue
        t = rnd.choice(sorted(live)); x = live[t]; view = dict(x["snap"])
        for k, v in x["w"].items():
            view.pop(k, None) if v is None else view.__setitem__(k, v)
        op, k = rnd.random(), rnd.choice(keys)
        if op < .3:
            db("get %s %s" % (t, k), "value " + view[k] if k in view else "none")
            if k not in x["w"]:
                x["reads"].add(k)
        elif op < .4:
            a, b = sorted(rnd.sample(keys, 2))
            need(db.scan(t, a, b) == sorted((q, v) for q, v in view.items() if a <= q < b), "scan differs from snapshot")
            x["reads"] |= {q for q in keys if a <= q < b and q not in x["w"]}
        elif op < .6:
            v = "%s-%d" % (t, rnd.randrange(99)); db("put %s %s %s" % (t, k, v), "ok"); x["w"][k] = v
        elif op < .68:
            db("delete %s %s" % (t, k), "ok"); x["w"][k] = None
        elif op < .72:
            db("abort " + t, "ok"); del live[t]; done += 1
        else:
            got = db("commit " + t); need(got in (b"ok", b"conflict"), "commit answered %r" % got)
            need(got == b"ok" or x["w"], "read-only transaction got conflict")
            if got == b"ok" and x["w"]:
                commits.append(x)
                x["end"] = len(commits)
                for k, v in x["w"].items():
                    state.pop(k, None) if v is None else state.__setitem__(k, v)
            del live[t]; done += 1
    need(db.dump() == state, "final state differs"); db.close()
    # Edges between committed writers: a before b. A cycle means no serial order.
    edge = {i: set() for i in range(len(commits))}
    for i, a in enumerate(commits):
        for j, b in enumerate(commits):
            if i == j:
                continue
            if i < j and set(a["w"]) & set(b["w"]):
                edge[i].add(j)                      # write order
            if set(a["w"]) & b["reads"]:
                edge[i].add(j) if a["end"] <= b["at"] else edge[j].add(i)
    seen = {}

    def visit(u):
        stack = [(u, iter(edge[u]))]; seen[u] = 1
        while stack:
            v, it = stack[-1]
            for w in it:
                need(seen.get(w) != 1, "committed transactions have no serial order")
                if w not in seen:
                    seen[w] = 1; stack.append((w, iter(edge[w]))); break
            else:
                seen[v] = 2; stack.pop()
    for u in edge:
        if u not in seen:
            visit(u)


# 4 durable
@check(4)
def kill_after_ok(d):
    """25 kills right after, or during, a stream of commits: every acknowledged commit is there, whole"""
    rnd = random.Random(3); acked = 0
    for r in range(25):
        db = DB(d + "/a"); s = db.dump()
        got = int(s.get("n", "0"))
        need(got >= acked, "lost commit %d, found %d" % (acked, got))
        need(all(s.get("c%d" % i) == str(got) for i in range(3)) or got == 0, "half a commit is visible")
        acked = got
        killer = threading.Timer(rnd.random() * .06, db.p.kill) if r % 2 else None
        if killer:
            killer.start()
        try:
            for i in range(acked + 1, acked + (2000 if killer else 8)):
                db("begin t", "ok")
                for c in ("c0", "c1", "n", "c2"):
                    db("put t %s %d" % (c, i), "ok")
                db("commit t", "ok"); acked = i
        except AssertionError:
            if not killer:
                raise
        db.kill()
    need(int(reopened(d + "/a")["n"]) >= acked, "lost the last commit")


def history(d, n=6):
    """A file with n commits; returns (path, state after each commit, file size after each)."""
    p = d + "/h"; db = DB(p); db.dump()   # answered, so the file exists
    state, states, sizes = {}, [{}], [os.path.getsize(p)]
    for i in range(n):
        db("begin t", "ok")
        for k, v in (("k%d" % i, "value-%d" % i), ("last", str(i))):
            db("put t %s %s" % (k, v), "ok"); state[k] = v
        if i == 3:
            db("delete t k0", "ok"); state.pop("k0")
        db("commit t", "ok"); states.append(dict(state)); sizes.append(os.path.getsize(p))
    need(db.close() == 0, "exit code")
    need(sizes == sorted(set(sizes)), "SKIP file does not grow with each commit, offsets unknown")
    return p, states, sizes


# 5 damaged files
@check(5)
def cut_tail(d):
    """cut the file at every byte of the last commit: earlier commits stay, new ones work"""
    p, states, _ = history(d); full = read(p)
    db = DB(p); db("begin t", "ok"); db("put t extra " + "e" * 40, "ok"); db("commit t", "ok"); db.close()
    longer = read(p)
    if not longer.startswith(full):
        raise AssertionError("SKIP file is not append-only, cut offsets unknown")
    for cut in range(len(full), len(longer)):
        write(d + "/c", longer[:cut])
        db = DB(d + "/c"); need(db.dump() == states[-1], "cut at %d of %d lost or changed commits" % (cut, len(longer)))
        db.put(after="1"); db.close()
        need(reopened(d + "/c") == dict(states[-1], after="1"), "commit after recovery lost, cut at %d" % cut)


@check(5)
def early_damage(d):
    """flip each byte before the last commit: exit 1, a message, and the file untouched"""
    p, states, sizes = history(d); full = read(p); bad = []
    for off in range(sizes[-2]):
        b = bytearray(full); b[off] ^= 0x41; b = bytes(b); q = d + "/f"; write(q, b)
        rc, err = opened(q)
        if rc != 1 or not err.strip() or read(q) != b:
            bad.append("byte %d: exit %d%s" % (off, rc, "" if read(q) == b else ", file changed"))
    need(not bad, "%d of %d flips not refused; first: %s" % (len(bad), sizes[-2], bad[0] if bad else ""))


@check(5)
def not_a_database(d):
    """a text file is refused and left alone"""
    text = b"dear diary, this is not a database\n" * 20; write(d + "/t", text)
    rc, err = opened(d + "/t")
    need(rc == 1 and err.strip(), "exit %d" % rc); need(read(d + "/t") == text, "file was changed")


# 6 misuse
@check(6)
def bad_commands(d):
    """errors change nothing and the program carries on"""
    db = DB(d + "/a"); db.put(k="0"); db("begin t", "ok"); db("put t k 1", "ok")
    for c in ("frobnicate", "begin", "begin a b", "begin t", "put t k", "put t", "get t", "get t a b", "scan t a",
              "scan t a b c", "delete t", "delete t a b", "commit", "commit x", "abort x", "get x k", "put x k v"):
        db.error(c)
    db("get t k", "value 1"); db("commit t", "ok"); need(db.dump() == {"k": "1"}, "state changed")
    need(db.close() == 0, "exit code")


@check(6)
def second_process(d):
    """a second toydb is refused, the first goes on, and a killed one leaves no stale lock"""
    db = DB(d + "/a"); db.put(k="0")
    rc, err = opened(d + "/a"); need(rc == 1 and err.strip(), "second process: exit %d" % rc)
    db.put(k="1"); db.kill(); need(reopened(d + "/a") == {"k": "1"}, "first process was affected")


@check(6)
def command_line(d):
    """no path and two paths print the usage and exit 2"""
    for args in ([], [d + "/a", d + "/b"]):
        r = subprocess.run([BIN, *args], input=b"", capture_output=True, timeout=10)
        need(r.returncode == 2 and b"usage" in r.stderr.lower(), "%d arguments: exit %d" % (len(args), r.returncode))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("binary"); ap.add_argument("--json")
    a = ap.parse_args(); BIN = os.path.abspath(a.binary); rows = []
    for ac, name, doc, fn in CHECKS:
        d = tempfile.mkdtemp(prefix="toydb-"); t = time.time()
        try:
            fn(d); res, why = "pass", ""
        except Exception as e:
            why = str(e) or type(e).__name__
            res = "skip" if why.startswith("SKIP") else "fail"
        shutil.rmtree(d, ignore_errors=True)
        rows.append({"criterion": ac, "check": name, "what": doc, "result": res, "why": why})
        print("%-4s AC%d %-26s %5.1fs %s" % (res, ac, name, time.time() - t, why))
    if a.json:
        with open(a.json, "w") as fh:
            json.dump(rows, fh, indent=1); fh.write("\n")
    print("%d of %d pass" % (sum(r["result"] == "pass" for r in rows), len(rows)))
    sys.exit(any(r["result"] != "pass" for r in rows))
