#!/usr/bin/env python3
"""forge.py [--repo DIR] <command>: pull requests for a repository whose `origin` is a directory on this machine.

A benchmark run has no code host, and an epic needs one: a ticket is done when
its pull request is merged, and the next ticket starts from that. This keeps
pull requests as JSON files inside the origin (`<origin>/forge/`) and runs the
repository's tests as their one check, so nothing leaves the machine.

    init [--check "make test"] [--timeout 900]
    create --base B --head H --title T [--body TEXT | --body-file F] [--draft]
    view N | list [--state open|merged|closed|all] [--head H] | search WORDS
    diff N | files N
    edit N [--title T] [--body TEXT | --body-file F] | ready N | close N
    comment N (--body TEXT | --body-file F) | comments N | reviews N
    checks N | failed-jobs N | logs JOB [--tail N] | retry JOB
    merge N [--strategy squash|merge]

Everything but `diff` and `logs` prints JSON. Exit 1: refused, with the reason
on stderr. Exit 2: wrong use.

The check runs on the pull request merged into its base as the base is now, so
it runs again when the base moves. `merge` needs a pull request that is not a
draft, merges without a conflict and passes the check.
"""
import argparse
import contextlib
import datetime
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

IDENT = ["-c", "user.name=forge", "-c", "user.email=forge@example.invalid", "-c", "commit.gpgsign=false"]


class Refused(Exception):
    pass


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(repo, *args, check=True):
    r = subprocess.run(["git", "-C", repo] + IDENT + list(args), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       universal_newlines=True)
    if check and r.returncode:
        raise Refused("git %s: %s" % (" ".join(args[:2]), r.stdout.strip()[-400:]))
    return r.stdout if check else (r.returncode, r.stdout)


def load(path, default=None):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1)
        fh.write("\n")
    os.replace(path + ".tmp", path)


@contextlib.contextmanager
def locked(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        yield


class Forge:
    def __init__(self, repo):
        code, url = git(repo, "remote", "get-url", "origin", check=False)
        url = url.strip()[7:] if url.startswith("file://") else url.strip()
        if code or not os.path.isdir(url):
            print("forge.py: origin of %s is not a local directory; this only works on a local origin" % repo, file=sys.stderr)
            sys.exit(2)
        self.origin, self.dir = url, os.path.join(url, "forge")
        self.config = load(os.path.join(self.dir, "config.json"), {})

    # --- the origin ---

    def sha(self, ref):
        code, out = git(self.origin, "rev-parse", "--verify", "-q", ref + "^{commit}", check=False)
        return out.strip() if code == 0 else None

    def branch(self, name):
        return self.sha("refs/heads/" + name)

    @contextlib.contextmanager
    def merged(self, base_sha, head_sha, squash=False):
        """A scratch clone with head merged into base: yields (dir, None), or (dir, why) when they conflict."""
        tmp = tempfile.mkdtemp(prefix="forge-")
        try:
            subprocess.run(["git", "clone", "-q", "--no-checkout", self.origin, tmp], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            git(tmp, "checkout", "-q", "--detach", base_sha)
            code, out = git(tmp, "merge", "-q", "--squash" if squash else "--no-ff", "--no-edit", head_sha, check=False)
            yield tmp, (out.strip() or "merge failed") if code else None
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # --- pull requests ---

    def path(self, n):
        return os.path.join(self.dir, "pulls", "%s.json" % n)

    def pull(self, n):
        pr = load(self.path(n))
        if not pr:
            raise Refused("no pull request %s" % n)
        return pr

    def pulls(self):
        d = os.path.join(self.dir, "pulls")
        names = [f for f in (os.listdir(d) if os.path.isdir(d) else []) if f.endswith(".json")]
        return [load(os.path.join(d, f)) for f in sorted(names, key=lambda f: int(f[:-5]))]

    def shas(self, pr):
        if pr["state"] == "merged":
            return pr["base_sha"], pr["head_sha"]
        return self.branch(pr["base"]), self.branch(pr["head"]) or pr.get("head_sha")

    def show(self, pr, mergeable=False):
        base_sha, head_sha = self.shas(pr)
        out = dict(pr, head_sha=head_sha, base_sha=base_sha, url=self.path(pr["number"]))
        if mergeable:
            out["mergeable"] = None
            if pr["state"] == "open" and base_sha and head_sha:
                with self.merged(base_sha, head_sha) as (_, why):
                    out["mergeable"] = why is None
        return out

    # --- the check ---

    def job(self, pr):
        base_sha, head_sha = self.shas(pr)
        if not (base_sha and head_sha):
            raise Refused("branch %s or %s is gone from origin" % (pr["base"], pr["head"]))
        return "%s-%s" % (base_sha[:12], head_sha[:12]), base_sha, head_sha

    def job_path(self, job, ext):
        if not job.replace("-", "").isalnum():
            raise Refused("no such job: %s" % job)
        return os.path.join(self.dir, "checks", "%s.%s" % (job, ext))

    def check(self, pr, rerun=False):
        job, base_sha, head_sha = self.job(pr)
        with locked(self.job_path(job, "lock")):
            done = load(self.job_path(job, "json"))
            if done and not rerun:
                return done
            command, limit, started = self.config.get("check", "make test"), int(self.config.get("timeout", 900)), time.time()
            with self.merged(base_sha, head_sha) as (tmp, why):
                if why:
                    code, log = 1, "conflict with %s: rebase the branch onto it\n%s\n" % (pr["base"], why)
                else:
                    try:
                        r = subprocess.run(["bash", "-c", command], cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, timeout=limit, env=dict(os.environ, CI="1"))
                        code, log = r.returncode, r.stdout.decode("utf-8", "replace")
                    except subprocess.TimeoutExpired as e:
                        code, log = 124, (e.stdout or b"").decode("utf-8", "replace") + "\nstopped after %d seconds\n" % limit
            with open(self.job_path(job, "log"), "w", encoding="utf-8") as fh:
                fh.write(log)
            done = {"name": command, "state": "success" if code == 0 else "failure", "url": self.job_path(job, "log"),
                    "job": job, "exit_status": code, "duration": round(time.time() - started, 1), "at": now()}
            save(self.job_path(job, "json"), done)
            return done


def text(a):
    if a.body_file:
        with open(a.body_file, encoding="utf-8") as fh:
            return fh.read()
    return a.body


def create(f, a):
    if not f.branch(a.base):
        raise Refused("no branch %s on origin" % a.base)
    if not f.branch(a.head):
        raise Refused("no branch %s on origin: push it first" % a.head)
    if any(p["head"] == a.head and p["state"] == "open" for p in f.pulls()):
        raise Refused("branch %s already has an open pull request" % a.head)
    with locked(os.path.join(f.dir, "lock")):
        n = max([p["number"] for p in f.pulls()] or [0]) + 1
        pr = {"number": n, "title": a.title, "body": text(a) or "", "base": a.base, "head": a.head, "draft": bool(a.draft),
              "state": "open", "created_at": now(), "ready_at": None if a.draft else now(), "merged_at": None,
              "merged_sha": None, "comments": []}
        save(f.path(n), pr)
    return f.show(pr)


def change(f, n, **fields):
    with locked(os.path.join(f.dir, "lock")):
        pr = f.pull(n)
        pr.update({k: v for k, v in fields.items() if v is not None})
        save(f.path(n), pr)
    return pr


def merge(f, a):
    with locked(os.path.join(f.dir, "merge.lock")):
        pr = f.pull(a.n)
        if pr["state"] != "open":
            raise Refused("pull request %s is %s" % (a.n, pr["state"]))
        if pr["draft"]:
            raise Refused("pull request %s is a draft: mark it ready first" % a.n)
        job, base_sha, head_sha = f.job(pr)
        with f.merged(base_sha, head_sha, squash=a.strategy == "squash") as (tmp, why):
            if why:
                raise Refused("conflict with %s: rebase the branch onto it" % pr["base"])
            result = f.check(pr)
            if result["state"] != "success":
                raise Refused("the check `%s` fails on this pull request merged into %s; log: %s"
                              % (result["name"], pr["base"], result["url"]))
            if a.strategy == "squash":
                git(tmp, "commit", "-q", "-m", "%s (#%s)" % (pr["title"], a.n))
            else:
                git(tmp, "commit", "-q", "--amend", "-m", "Merge pull request #%s: %s" % (a.n, pr["title"]))
            git(tmp, "push", "-q", "origin", "HEAD:refs/heads/" + pr["base"])
            merged_sha = git(tmp, "rev-parse", "HEAD").strip()
    return f.show(change(f, a.n, state="merged", merged_at=now(), merged_sha=merged_sha, base_sha=base_sha, head_sha=head_sha))


def run(f, a):
    c = a.command
    if c == "init":
        save(os.path.join(f.dir, "config.json"), {"check": a.check, "timeout": a.timeout})
        return {"forge": f.dir, "check": a.check}
    if c == "create":
        return create(f, a)
    if c == "view":
        return f.show(f.pull(a.n), mergeable=True)
    if c in ("list", "search"):
        words = [w.lower() for w in getattr(a, "words", [])]
        return [f.show(p) for p in f.pulls()
                if (c == "search" or a.state in ("all", p["state"])) and (c == "search" or not a.head or p["head"] == a.head)
                and all(w in (p["title"] + " " + p["body"] + " " + p["head"]).lower() for w in words)]
    if c in ("diff", "files"):
        pr = f.pull(a.n)
        base_sha, head_sha = f.shas(pr)
        out = git(f.origin, "diff", "--name-only" if c == "files" else "--patch", "%s...%s" % (base_sha, head_sha))
        if c == "files":
            return out.split()
        sys.stdout.write(out)
        return None
    if c == "edit":
        return f.show(change(f, a.n, title=a.title, body=text(a)))
    if c == "ready":
        pr = f.pull(a.n)
        return f.show(change(f, a.n, draft=False, ready_at=pr["ready_at"] or now()))
    if c == "close":
        return f.show(change(f, a.n, state="closed", closed_at=now()))
    if c == "comment":
        pr = f.pull(a.n)
        return f.show(change(f, a.n, comments=pr["comments"] + [{"at": now(), "author": "factory", "body": text(a) or ""}]))
    if c == "comments":
        return f.pull(a.n)["comments"]
    if c == "reviews":
        f.pull(a.n)
        return []
    if c in ("checks", "failed-jobs"):
        pr = f.pull(a.n)
        result = f.check(pr)
        if c == "checks":
            return [{k: result[k] for k in ("name", "state", "url", "job")}]
        return [dict(result, id=result["job"])] if result["state"] != "success" else []
    if c == "logs":
        with open(f.job_path(a.job, "log"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        print("\n".join(lines[-a.tail:]))
        return None
    if c == "retry":
        pr = next((p for p in f.pulls() if p["state"] == "open" and f.job(p)[0] == a.job), None)
        if not pr:
            raise Refused("no open pull request has job %s now" % a.job)
        return f.check(pr, rerun=True)
    if c == "merge":
        return merge(f, a)
    raise Refused("unknown command")


def main():
    ap = argparse.ArgumentParser(prog="forge.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", default=".")
    sub = ap.add_subparsers(dest="command", required=True)

    def cmd(name, *args, n=True):
        p = sub.add_parser(name)
        if n:
            p.add_argument("n")
        for flags, kw in args:
            p.add_argument(*flags, **kw)
        return p

    body = [(["--body"], {}), (["--body-file"], {})]
    cmd("init", (["--check"], {"default": "make test"}), (["--timeout"], {"type": int, "default": 900}), n=False)
    cmd("create", (["--base"], {"required": True}), (["--head"], {"required": True}), (["--title"], {"required": True}),
        (["--draft"], {"action": "store_true"}), *body, n=False)
    cmd("list", (["--state"], {"default": "all", "choices": ["open", "merged", "closed", "all"]}), (["--head"], {}), n=False)
    cmd("search", (["words"], {"nargs": "*"}), n=False)
    for name in ("view", "diff", "files", "ready", "close", "comments", "reviews", "checks", "failed-jobs"):
        cmd(name)
    cmd("edit", (["--title"], {}), *body)
    cmd("comment", *body)
    cmd("merge", (["--strategy"], {"default": "squash", "choices": ["squash", "merge"]}))
    cmd("logs", (["job"], {}), (["--tail"], {"type": int, "default": 200}), n=False)
    cmd("retry", (["job"], {}), n=False)
    a = ap.parse_args()
    if a.command == "search":
        a.words = " ".join(a.words).split()
    try:
        out = run(Forge(a.repo), a)
    except Refused as e:
        print("forge.py: %s" % e, file=sys.stderr)
        return 1
    if out is not None:
        print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
